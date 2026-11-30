"""Service + layer detection, layer violations and cross-service direct dependencies."""
import posixpath
from fnmatch import fnmatchcase

from .model import make_node

LAYER_OF = {"domain": "domain", "application": "application", "infrastructure": "infrastructure",
            "persistence": "infrastructure", "data": "infrastructure", "api": "api", "web": "api",
            "webmvc": "api", "bff": "api", "host": "api", "gateway": "api", "contracts": "shared",
            "messages": "shared"}
ALLOWED = {"domain": {"domain", "shared"}, "application": {"application", "domain", "shared"},
           "infrastructure": {"infrastructure", "application", "domain", "shared"},
           "api": {"api", "application", "domain", "infrastructure", "shared"}}
CHECKED = {"references", "calls", "inherits", "implements", "injects", "imports"}
CROSS = {"references", "calls", "inherits"}


def _under(rel, d):
    return not d or rel == d or rel.startswith(d + "/")


def resolve(index, facts, ctx):
    nodes, cfg = index.nodes, ctx.get("config") or {}
    projects = {}  # dir -> project node
    for pid in sorted(index.by_kind.get("project", ())):
        p = nodes[pid]
        if p.get("file"):
            projects.setdefault(posixpath.dirname(p["file"]), p)
    proj_dirs = sorted(projects, key=len, reverse=True)
    cfg_services = sorted((cfg.get("services") or {}).items(), key=lambda kv: (-len(kv[1].strip("/")), kv[0]))
    cfg_layers = sorted((cfg.get("layers") or {}).items(), key=lambda kv: (-len(kv[0]), kv[0]))
    files = sorted(index.by_file)

    def project_of(rel):
        return next((projects[d] for d in proj_dirs if _under(rel, d) and rel != d), None)

    proj_service = {}
    for d, p in projects.items():
        name = p["name"]
        if any(_under(f, d) and posixpath.basename(f).lower().startswith("ocelot")
               and f.lower().endswith(".json") for f in files):
            # ponytail: gateway check runs before the suffix rule so `X.Bff` gateways are not named `X`
            proj_service[d] = f"Gateway:{name}"
        elif "." in name and name.rsplit(".", 1)[1].lower() in LAYER_OF:
            proj_service[d] = name.rsplit(".", 1)[0]
        else:
            proj_service[d] = name

    def service_of(rel, proj):
        for name, d in cfg_services:
            if _under(rel, d.strip("/")):
                return name
        return proj_service[posixpath.dirname(proj["file"])] if proj else None

    def layer_of(rel, proj):
        for pat, layer in cfg_layers:
            if fnmatchcase(rel, pat) or (proj and fnmatchcase(proj["name"], pat)):
                return layer
        segs = rel.split("/")
        if "BuildingBlocks" in segs[:-1]:
            return "shared"
        if proj:
            low = proj["name"].lower()
            hit = LAYER_OF.get(low) or LAYER_OF.get(low.rsplit(".", 1)[-1])
            if hit:
                return hit
        for s in reversed(segs[:-1]):
            if s.lower() in LAYER_OF:
                return LAYER_OF[s.lower()]
        return None

    memo = {}
    for nid in sorted(nodes):
        n = nodes[nid]
        rel = n.get("file")
        if not rel:
            continue
        if rel not in memo:
            proj = project_of(rel)
            memo[rel] = (service_of(rel, proj), layer_of(rel, proj))
        svc, layer = memo[rel]
        if n.get("service") is None:
            n["service"] = svc
        if n.get("layer") is None:
            n["layer"] = layer

    for d in sorted(projects):
        p = projects[d]
        svc = p.get("service")
        if svc:
            sid = index.add_node(make_node(id=f"service:{svc}", kind="service", name=svc, qname=svc, service=svc))
            index.add_edge(sid, p["id"], "contains", "EXTRACTED", f"{p['file']}:1")

    # owner type of a method, and the layers each type's abstractions live in
    owner, abstractions = {}, {}
    for (src, dst, typ) in index.edges:
        if src not in nodes or dst not in nodes:
            continue
        if typ == "contains" and nodes[src]["kind"] == "type" and nodes[dst]["kind"] == "method":
            owner[dst] = src
        elif typ in ("implements", "inherits"):
            abstractions.setdefault(src, set()).add(nodes[dst].get("layer"))

    violations, cross = [], []
    for (src, dst, typ), e in sorted(index.edges.items()):
        if typ not in CHECKED or src not in nodes or dst not in nodes:
            continue
        a, b = nodes[src], nodes[dst]
        sa, sb, la, lb = a.get("service"), b.get("service"), a.get("layer"), b.get("layer")
        if not sa or not sb:
            continue
        rec = {"src": src, "dst": dst, "type": typ, "evidence": e.get("evidence")}
        if sa == sb:
            if la in ALLOWED and lb and lb not in ALLOWED[la]:
                # DI-resolved injects/calls go through an abstraction; only a concrete dependency counts
                via = abstractions.get(owner.get(dst, dst), set()) if typ in ("injects", "calls") else set()
                if not via & ALLOWED[la]:
                    violations.append(rec)
        elif typ in CROSS and "shared" not in (la, lb) \
                and not sa.startswith("Gateway:") and not sb.startswith("Gateway:"):
            cross.append(rec)
    ctx["stats"]["layer_violations"] = violations
    ctx["stats"]["cross_service_direct"] = cross
