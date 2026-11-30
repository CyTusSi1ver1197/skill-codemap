"""Cross-service links: HttpClient -> routes, Ocelot -> downstream routes, MassTransit messages, MediatR handlers."""
import posixpath
import re
from collections import defaultdict

from .lang_config import url_hostpath
from .model import make_node
from .resolve_csharp import find_types, simple
from .textutil import normalize_template

_NEW_URI = re.compile(r"\bnew\s+Uri\s*\(\s*@?\"([^\"]*)\"")
_CFG_KEY = re.compile(r"(?:\[\s*\"([^\"]+)\"\s*\]|GetValue\s*<\s*string\s*>\s*\(\s*\"([^\"]+)\"|"
                      r"GetSection\s*\(\s*\"([^\"]+)\")")
_SUFFIXES = ("-service", "-svc", "-api", ".api", "api")


def _norm(name):
    s = (name or "").lower()
    while True:
        for suf in _SUFFIXES:
            if s.endswith(suf) and len(s) > len(suf):
                s = s[:-len(suf)]
                break
        else:
            return s.replace("-", "").replace(".", "")


def _split_hostpath(hp):
    host, _, path = hp.partition("/")
    return host.split(":", 1)[0], "/" + path


def _ev(f):
    return f"{f['file']}:{f['line']}"


def resolve(index, facts, ctx):
    nodes, stats = index.nodes, ctx["stats"]
    by_kind = defaultdict(list)
    usings = defaultdict(list)
    for f in facts:
        by_kind[f["kind"]].append(f)
        if f["kind"] == "using":
            usings[f["file"]].append(f["target"])

    def find(f, name):
        return find_types(index, name, usings[f["file"]], (f.get("extra") or {}).get("ns"))

    services = sorted({n["name"] for n in nodes.values() if n["kind"] == "service"})
    owner = {}
    for (src, dst, typ) in index.edges:
        if typ == "contains" and src in nodes and dst in nodes and nodes[src]["kind"] == "type" \
                and nodes[dst]["kind"] == "method":
            owner[dst] = src

    # ---- service host map: compose name -> service (via build context), plus fuzzy names
    host_service = {}
    for f in sorted(by_kind["compose_service"], key=lambda f: (f["file"], f["line"])):
        c = f["extra"].get("context") or ""
        svc = next((nodes[p].get("service") for p in sorted(index.by_kind.get("project", ()))
                    if posixpath.dirname(nodes[p].get("file") or "") == c), None)
        if svc is None:
            svc = next((nodes[i].get("service") for r in sorted(index.by_file)
                        if r.startswith(c + "/") for i in sorted(index.by_file[r]) if nodes[i].get("service")), None)
        if svc:
            host_service.setdefault(f["extra"]["name"].lower(), svc)

    def service_for_host(host):
        host = (host or "").lower()
        if host in host_service:
            return host_service[host]
        hits = [s for s in services if _norm(s) == _norm(host)]
        return hits[0] if len(hits) == 1 else None

    # ---- routes per service
    routes = defaultdict(list)  # service -> [(verb, tpl, id)]
    gw_routes = []
    for rid in sorted(index.by_kind.get("route", ())):
        n = nodes[rid]
        if n.get("subkind") == "gateway":
            continue
        verb, _, tpl = (n.get("name") or "").partition(" ")
        routes[n.get("service")].append((verb, tpl, rid))

    def match(cands, verb, tpl, any_verb_fallback=False):
        hits = [r for v, t, r in cands if t == tpl and (v == verb or "ANY" in (v, verb) or not verb)]
        if not hits and any_verb_fallback:
            hits = [r for v, t, r in cands if t == tpl]
        return hits

    def link(src, hits, typ, f, single="INFERRED"):
        if len(hits) == 1:
            index.add_edge(src, hits[0], typ, single, _ev(f))
        elif 1 < len(hits) <= 3:
            for h in hits:
                index.add_edge(src, h, typ, "AMBIGUOUS", _ev(f))
        return 0 < len(hits) <= 3

    # ---- HttpClient: typed client class/interface -> (service, base path)
    cfg_urls = by_kind["config_url"]
    clients = {}
    for f in by_kind["http_client"]:
        x = f["extra"]
        args = x.get("args") or ""
        hp = None
        m = _NEW_URI.search(args)
        if m:
            hp = url_hostpath(m.group(1))
        if hp is None:
            for km in _CFG_KEY.finditer(args):
                key = next(g for g in km.groups() if g)
                proj = posixpath.dirname(f["file"])
                near = lambda c: (posixpath.dirname(c["file"]) != proj, c["file"])  # noqa: E731
                cands = sorted([c for c in cfg_urls if c["target"] == key], key=near) \
                    or sorted([c for c in cfg_urls if c["target"].endswith(":" + key)], key=near)
                if cands:
                    hp = cands[0]["extra"]["hostpath"]
                    break
        if hp is None:
            continue
        host, base = _split_hostpath(hp)
        svc = service_for_host(host)
        if svc is None:
            continue
        for name in (x.get("impl"), x.get("iface")):
            for tid, _ in find(f, name) if name else ():
                clients.setdefault(tid, (svc, base))

    def join(base, url):
        if url.startswith("/"):
            return url
        return base.rstrip("/") + "/" + url

    for f in sorted(by_kind["http_call"], key=lambda f: (f["file"], f["line"], str(f["from"]))):
        if f["from"] not in nodes:
            continue
        x = f.get("extra") or {}
        url, verb = x.get("url") or f.get("target") or "", (x.get("verb") or "").upper()
        if f["file"].endswith(".cs"):
            hp = url_hostpath(url)
            if hp:
                host, path = _split_hostpath(hp)
                svc = service_for_host(host)
            elif owner.get(f["from"]) in clients:
                svc, base = clients[owner[f["from"]]]
                path = join(base, url)
            else:
                continue
            if svc is None:
                continue
            if not link(f["from"], match(routes.get(svc, []), verb, normalize_template(path)), "http_calls", f):
                sid = f"service:{svc}"
                if sid in nodes:
                    index.add_edge(f["from"], sid, "http_calls", "AMBIGUOUS", _ev(f))
        elif not re.match(r"^[a-z]+://", url, re.I):
            # JS/TS: gateway routes first, then routes of the web app's own service
            tpl = normalize_template(url)
            gw = [(v, t, r) for r in sorted(index.by_kind.get("route", ())) if nodes[r].get("subkind") == "gateway"
                  for v, t in [(nodes[r]["name"].split(" ", 2)[1], nodes[r]["name"].split(" ", 2)[2])]]
            own = (nodes.get(f"file:{f['file']}") or {}).get("service")
            if not (link(f["from"], match(gw, verb, tpl), "http_calls", f)
                    or (own and link(f["from"], match(routes.get(own, []), verb, tpl), "http_calls", f))):
                stats["warnings"].append(f"unresolved http_call: {f['file']}:{f['line']}")

    # ---- Ocelot: gateway route -> downstream route
    for f in sorted(by_kind["gateway_route"], key=lambda f: str(f["from"])):
        x = f["extra"]
        if f["from"] not in nodes or not x.get("downstream_template"):
            continue
        tpl = normalize_template(x["downstream_template"])
        for host in x.get("hosts") or []:
            svc = service_for_host(host)
            if svc and link(f["from"], match(routes.get(svc, []), x.get("verb"), tpl, True), "routes_to", f):
                break

    # ---- variable type lookup ([decl] facts of the same method, then the owner type's fields)
    decls = defaultdict(dict)
    for f in by_kind["decl"]:
        decls[f["extra"].get("scope_method") or f["from"]][f["extra"]["name"]] = f["extra"]["type"]

    def type_of(f, literal=None):
        """(type name, confidence) for a message/request argument."""
        if literal:
            return literal, "EXTRACTED"
        name = f.get("target")
        t = decls[f["from"]].get(name) or decls[owner.get(f["from"])].get(name)
        if t:
            return t, "INFERRED"
        return name, "EXTRACTED"

    # ---- MassTransit
    msg_ids = {}

    def msg(f, name):
        name = simple(name).rsplit(".", 1)[-1]
        if not name:
            return None
        mid = f"msg:{name}"
        if mid not in msg_ids:
            hits = find(f, name)
            t = nodes[hits[0][0]] if len(hits) == 1 else {}
            msg_ids[mid] = index.add_node(make_node(
                id=mid, kind="message", name=name, qname=t.get("qname") or name, file=t.get("file"),
                line_start=t.get("line_start"), line_end=t.get("line_end"), lang=t.get("lang"),
                service=t.get("service"), layer=t.get("layer")))
        return msg_ids[mid]

    for kind, etype in (("publish", "publishes"), ("send", "sends")):
        for f in by_kind[kind]:
            if f["from"] in nodes:
                name, conf = type_of(f)
                m = msg(f, name)
                if m:
                    index.add_edge(f["from"], m, etype, conf, _ev(f))
    for f in by_kind["request_client"]:
        m = msg(f, f["target"])
        if m and f["from"] in nodes:
            index.add_edge(f["from"], m, "sends", "INFERRED", _ev(f))
    for f in by_kind["consume"]:
        m = msg(f, f["target"])
        if m and f["from"] in nodes:
            index.add_edge(m, f["from"], "consumed_by", "EXTRACTED", _ev(f))

    # ---- MediatR
    # ponytail: handler map keyed by simple request type name; key by resolved type id if names collide
    handlers = defaultdict(list)
    for f in by_kind["mediatr_handler"]:
        hs = [m for m, t in owner.items() if t == f["from"] and nodes[m]["name"] == "Handle"]
        handlers[(f["extra"].get("handler_kind"), simple(f["target"]).rsplit(".", 1)[-1])] += sorted(hs)

    for kind, hkind in (("mediatr_send", "request"), ("mediatr_publish", "notification")):
        for f in by_kind[kind]:
            if f["from"] not in nodes or not f.get("target"):
                continue
            name, conf = type_of(f, f["extra"].get("type"))
            hs = sorted(set(handlers.get((hkind, simple(name).rsplit(".", 1)[-1]), [])))
            if not hs:
                hits = find(f, name)
                if len(hits) <= 3:
                    for t, _ in hits:
                        index.add_edge(f["from"], t, "references", "AMBIGUOUS", _ev(f))
            elif kind == "mediatr_publish" or len(hs) == 1:
                for h in hs:
                    index.add_edge(f["from"], h, kind, conf, _ev(f))
            elif len(hs) <= 3:
                for h in hs:
                    index.add_edge(f["from"], h, kind, "AMBIGUOUS", _ev(f))
