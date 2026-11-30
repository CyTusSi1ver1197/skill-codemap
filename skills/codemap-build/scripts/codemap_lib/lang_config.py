"""Config reader (R4): appsettings*.json keeps only key paths + URL host/path; ocelot*.json gateway
routes; docker-compose*.yml services (line scan, no YAML library). Every other value is dropped."""
import json
import posixpath
import re

from .model import make_node
from .textutil import normalize_template

# re instead of urllib (R2). Groups: scheme, userinfo (dropped), host, port, path.
URL_RX = re.compile(r"^(https?)://([^/@\s]+@)?([^/:?#\s]+)(:\d+)?(/[^?#\s]*)?", re.I)


def url_hostpath(value):
    """'http://user:pw@host:80/a?q' -> 'host:80/a' (no scheme, userinfo, query); None if not a URL."""
    m = URL_RX.match(value.strip()) if isinstance(value, str) else None
    if not m:
        return None
    return f"{m.group(3).lower()}{m.group(4) or ''}{m.group(5) or '/'}"


def _line_of(text, needle, start=0):
    i = text.find(needle, start)
    return (text.count("\n", 0, i) + 1, i + 1) if i >= 0 else (1, start)


def _appsettings(rel, text):
    cid = f"config:{rel}"
    nodes = [make_node(id=cid, kind="config", name=posixpath.basename(rel), qname=rel, file=rel,
                       line_start=1, line_end=max(1, text.count("\n") + 1), lang="config")]
    facts = []
    try:
        data = json.loads(text)
    except ValueError:
        return {"nodes": nodes, "edges": [], "facts": facts}
    stack = [("", data)]
    while stack:
        key, v = stack.pop()
        if isinstance(v, dict):
            stack += [(f"{key}:{k}" if key else str(k), x) for k, x in v.items()]
        elif isinstance(v, list):
            stack += [(f"{key}:{i}", x) for i, x in enumerate(v)]
        else:
            hp = url_hostpath(v)
            if hp:  # only URL host/path survives; the raw value is never stored
                line, _ = _line_of(text, '"' + key.rsplit(":", 1)[-1] + '"')
                facts.append({"kind": "config_url", "from": cid, "target": key, "line": line,
                              "extra": {"key": key, "hostpath": hp}})
    facts.sort(key=lambda f: f["target"])
    return {"nodes": nodes, "edges": [], "facts": facts}


def _ocelot(rel, text):
    try:
        data = json.loads(text)
    except ValueError:
        return {"nodes": [], "edges": [], "facts": []}
    gw = posixpath.dirname(rel)
    routes = (data.get("Routes") or data.get("ReRoutes") or []) if isinstance(data, dict) else []
    nodes, facts, pos = {}, [], 0
    for r in routes:
        if not isinstance(r, dict) or not isinstance(r.get("UpstreamPathTemplate"), str):
            continue
        up = r["UpstreamPathTemplate"]
        line, pos = _line_of(text, '"' + up + '"', pos)
        tpl = normalize_template(up)
        hosts = sorted({h["Host"] for h in r.get("DownstreamHostAndPorts") or []
                        if isinstance(h, dict) and isinstance(h.get("Host"), str)})
        down = r.get("DownstreamPathTemplate") if isinstance(r.get("DownstreamPathTemplate"), str) else None
        for verb in sorted({str(v).upper() for v in r.get("UpstreamHttpMethod") or []} or {"ANY"}):
            rid = f"route:GW {verb} {tpl}@{gw}"
            nodes[rid] = make_node(id=rid, kind="route", subkind="gateway", name=f"GW {verb} {tpl}",
                                   qname=f"GW {verb} {tpl}@{gw}", file=rel, line_start=line, line_end=line,
                                   lang="config")
            facts.append({"kind": "gateway_route", "from": rid, "target": down, "line": line,
                          "extra": {"verb": verb, "downstream_template": down, "hosts": hosts}})
    return {"nodes": [nodes[k] for k in sorted(nodes)], "edges": [], "facts": facts}


_KEY = re.compile(r"^(\s*)([\w.-]+)\s*:\s*(.*?)\s*$")


def _compose(rel, text):
    base = posixpath.dirname(rel)
    facts, cur, in_services, svc_indent, build_indent = [], None, False, None, None

    def flush():
        if cur and cur.get("context") is not None:
            ctxp = posixpath.normpath(posixpath.join(base, cur["context"])) if base else posixpath.normpath(cur["context"])
            facts.append({"kind": "compose_service", "from": f"file:{rel}", "target": cur["name"], "line": cur["line"],
                          "extra": {"name": cur["name"], "context": "" if ctxp == "." else ctxp,
                                    "dockerfile": cur.get("dockerfile")}})

    for no, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        m = _KEY.match(raw)
        indent = len(raw) - len(raw.lstrip())
        if indent == 0:
            flush()
            cur, build_indent = None, None
            in_services = bool(m) and m.group(2) == "services"
            continue
        if not in_services or not m:
            continue
        key, val = m.group(2), m.group(3).strip("'\"")
        if svc_indent is None:
            svc_indent = indent
        if indent == svc_indent:
            flush()
            cur, build_indent = {"name": key, "line": no}, None
        elif cur is None:
            continue
        elif build_indent is not None and indent > build_indent and key in ("context", "dockerfile"):
            cur[key] = val
        elif key == "build":
            build_indent = indent
            if val:
                cur["context"] = val
        elif build_indent is not None and indent <= build_indent:
            build_indent = None  # environment: and other keys are never read
    flush()
    return {"nodes": [], "edges": [], "facts": facts}


def extract(rel, text, ctx):
    name = posixpath.basename(rel).lower()
    if name.startswith("appsettings") and name.endswith(".json"):
        return _appsettings(rel, text)
    if name.startswith("ocelot") and name.endswith(".json"):
        return _ocelot(rel, text)
    if name.startswith("docker-compose"):
        return _compose(rel, text)
    return {"nodes": [], "edges": [], "facts": []}
