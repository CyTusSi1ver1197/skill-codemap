"""CODEMAP_REPORT.md: a short, data-derived overview of the graph for agents."""
import re
from collections import Counter, defaultdict

from . import cluster, safe_io
from .model import GraphIndex

REL = "CODEMAP_REPORT.md"
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
FLOW_TYPES = ("http_calls", "routes_to")
MSG_OUT = ("publishes", "sends")


def _s(x, cap=120) -> str:
    """R7: file-derived text is data; strip control characters and cap the length."""
    t = _CTRL.sub(" ", str(x if x is not None else "(none)")).strip()
    return t if len(t) <= cap else t[:cap - 1] + "…"


def _loc(n):
    if not n.get("file"):
        return "(no file)"
    a, b = n.get("line_start"), n.get("line_end")
    return _s(f"{n['file']}:{a}-{b}" if a and b and b != a else f"{n['file']}:{a or 1}")


def _name(n):
    nid = n["id"]
    return _s(nid.split(":", 1)[1] if n["kind"] == "route" else (n.get("name") or nid))


def _top_hubs(idx, communities, top=20):
    """Global top hubs, honouring the exclusions used at build time: a unit missing from its community's
    hub list although it outranks that list's last entry (or the list is not full) was excluded."""
    deg = cluster.degrees(idx, cluster.units(idx))
    ranked = sorted((u for u in deg if deg[u] > 0), key=lambda u: (-deg[u], u))
    if not communities:
        return [(u, deg[u]) for u in ranked[:top]]
    pos = {u: i for i, u in enumerate(ranked)}
    chubs = {c["id"]: c.get("hubs") or [] for c in communities}
    out = []
    for u in ranked:
        hs = chubs.get(idx.nodes[u].get("community"), [])
        if u in hs or (len(hs) >= 5 and pos[u] > pos.get(hs[-1], -1)):
            out.append((u, deg[u]))
            if len(out) == top:
                break
    return out


def _cycles(adj, limit):
    color, out = {}, []
    for s in sorted(adj):
        if s in color:
            continue
        color[s], path, stack = 1, [s], [(s, iter(sorted(adj[s])))]
        while stack:
            v, it = stack[-1]
            w = next(it, None)
            if w is None:
                stack.pop()
                path.pop()
                color[v] = 2
            elif color.get(w) == 1:
                if len(out) < limit:
                    out.append(path[path.index(w):] + [w])
            elif w not in color:
                color[w] = 1
                path.append(w)
                stack.append((w, iter(sorted(adj.get(w, ())))))
    return out


def _capped(lines, cap, empty="None found."):
    if not lines:
        return [empty]
    return lines[:cap] + ([f"+{len(lines) - cap} more"] if len(lines) > cap else [])


def build_report(graph) -> str:
    idx = GraphIndex.from_json(graph)
    nodes = idx.nodes
    edges = [e for e in graph.get("edges", []) if e["src"] in nodes and e["dst"] in nodes]
    comms = sorted(graph.get("communities") or [], key=lambda c: c["id"])
    cby = {c["id"]: c for c in comms}
    stats = graph.get("stats") or {}
    svc = lambda nid: nodes[nid].get("service") or "(none)"  # noqa: E731
    L = ["# Codemap report", "",
         f"- Generator: {_s(graph.get('generator'))}; built at {_s(graph.get('built_at'))}",
         f"- Files: {stats.get('files')}, nodes: {len(nodes)}, edges: {len(edges)}",
         "- Languages: " + (", ".join(f"{_s(k)} {v}" for k, v in sorted((stats.get("by_lang") or {}).items()))
                            or "(none)"), "",
         "## How to use", "",
         "Query the map with the codemap-query skill (`codemap_query.py query \"<what you look for>\"`).",
         "Then read only the returned `file:line` ranges instead of whole files.", "",
         "## Services and layers", ""]
    table = Counter((svc(n), nodes[n].get("layer") or "(none)") for n in nodes)
    layers = sorted({l for _, l in table})
    L.append("| service | " + " | ".join(layers) + " |")
    L.append("|---" * (len(layers) + 1) + "|")
    for s in sorted({s for s, _ in table}):
        L.append(f"| {_s(s).replace('|', '/')} | " + " | ".join(str(table.get((s, l), 0)) for l in layers) + " |")

    L += ["", "## Communities", ""]
    rows = []
    for c in sorted(comms, key=lambda c: (-c["size"], c["id"])):
        hub_names = ", ".join(_name(nodes[h]) for h in c.get("hubs") or [] if h in nodes) or "-"
        rows.append(f"- C{c['id']} {_s(c.get('label'))} (size {c['size']}; hubs: {_s(hub_names)}): "
                    f"{_s(c.get('summary'), 300) if c.get('summary') else '(not summarised)'}")
    L += _capped(rows, 60, "No communities (cluster module not installed).")

    L += ["", "## Hubs", ""]
    hubs = _top_hubs(idx, comms)
    L += _capped([f"- {_name(nodes[u])} ({nodes[u]['kind']}, degree {d}) — {_loc(nodes[u])}" for u, d in hubs], 20)

    L += ["", "## Cross-service flows", ""]
    flows = []
    for e in edges:
        a, b = svc(e["src"]), svc(e["dst"])
        if e["type"] in FLOW_TYPES and a != b:
            flows.append((a, b, f"{e['type']} {_name(nodes[e['src']])} → {_name(nodes[e['dst']])}"))
    pubs, cons = defaultdict(list), defaultdict(list)
    for e in edges:
        if e["type"] in MSG_OUT:
            pubs[e["dst"]].append(e["src"])
        elif e["type"] == "consumed_by":
            cons[e["src"]].append(e["dst"])
    for m in sorted(pubs):
        for p in pubs[m]:
            for c in cons.get(m, []):
                if svc(p) != svc(c):
                    flows.append((svc(p), svc(c), f"message {_name(nodes[m])}: {_name(nodes[p])} → "
                                                  f"consumed by {_name(nodes[c])}"))
    L += _capped([f"- {_s(a)} → {_s(b)}: {t}" for a, b, t in sorted(flows)], 40)

    L += ["", "## Surprising connections", ""]
    sur = [f"- cross-service direct: {_name(nodes[v['src']]) if v['src'] in nodes else _s(v['src'])} → "
           f"{_name(nodes[v['dst']]) if v['dst'] in nodes else _s(v['dst'])} ({_s(v.get('type'))}) "
           f"at {_s(v.get('evidence'))}" for v in stats.get("cross_service_direct") or []]
    unit = cluster.units(idx)
    comm = lambda nid: nodes[nid].get("community")  # noqa: E731
    pair_edges = defaultdict(list)
    adj = defaultdict(set)
    for e in edges:
        ca, cb = comm(e["src"]), comm(e["dst"])
        if e["type"] == "contains" or ca is None or cb is None or ca == cb:
            continue
        pair_edges[tuple(sorted((ca, cb)))].append(e)
        if ca in cby and cb in cby and cby[ca].get("service") == cby[cb].get("service"):
            adj[ca].add(cb)
    for pair in sorted(pair_edges):
        es = pair_edges[pair]
        if len(es) > 2:
            continue
        for e in es:
            ua, ub = unit[e["src"]], unit[e["dst"]]
            if ua in cby.get(comm(e["src"]), {}).get("hubs", []) and ub in cby.get(comm(e["dst"]), {}).get("hubs", []):
                sur.append(f"- weak bridge: {_name(nodes[e['src']])} (C{comm(e['src'])}) -{e['type']}-> "
                           f"{_name(nodes[e['dst']])} (C{comm(e['dst'])}) at {_s(e.get('evidence'))}")
    for cyc in _cycles(adj, 10):
        sur.append(f"- community cycle in {_s(cby[cyc[0]].get('service'))}: " + " → ".join(f"C{c}" for c in cyc))
    L += _capped(sur, 30)

    L += ["", "## Layer violations", ""]
    viol = stats.get("layer_violations") or []
    L += _capped([f"- {_s(v['src'])} → {_s(v['dst'])} ({_s(v.get('type'))}) at {_s(v.get('evidence'))}"
                  for v in viol], 30)

    L += ["", "## Ambiguous hotspots", ""]
    amb = Counter()
    for e in edges:
        if e.get("confidence") == "AMBIGUOUS":
            amb[e["src"]] += 1
            amb[e["dst"]] += 1
    L += _capped([f"- {_name(nodes[n])} ({nodes[n]['kind']}): {c} AMBIGUOUS edges — {_loc(nodes[n])}"
                  for n, c in sorted(amb.items(), key=lambda kv: (-kv[1], kv[0]))[:10]], 10)

    L += ["", "## Suggested questions", ""]
    qs = [f"Which consumers handle {_name(nodes[m])}?" for m in sorted(cons)[:2]]
    qs += [f"How does {_name(nodes[r])} reach the database?"
           for r in sorted({e["src"] for e in edges if e["type"] == "handled_by"})[:2]]
    qs += [f"Which pages load bundle {_name(nodes[b])}?" for b in sorted(idx.by_kind.get("bundle", ()))[:2]]
    qs += [f"Why does {_name(nodes[v['src']])} depend on {_name(nodes[v['dst']])}?"
           for v in viol[:2] if v["src"] in nodes and v["dst"] in nodes]
    qs += [f"What does {_name(nodes[u])} depend on across layers?" for u, _ in hubs[:max(2, 5 - len(qs))]]
    L += [f"{i}. {q}" for i, q in enumerate(qs[:10], 1)] or ["None (graph is empty)."]

    L += ["", "## Known limits", "",
          "See `references/limits.md` in the codemap-build skill for patterns the map cannot see.", ""]
    return "\n".join(L)


def write_report(root, graph) -> str:
    text = build_report(graph)
    safe_io.write_text(root, REL, text)
    return text
