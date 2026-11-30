"""Communities (deterministic Louvain per service, seeded by layer) and hub ranking."""
import hashlib
from collections import Counter, defaultdict

WEIGHT = {"calls": 1.0, "inherits": 2.0, "implements": 2.0, "injects": 1.5, "imports": 0.5, "references": 0.5,
          "renders": 1.0, "loads": 1.0, "bundles": 1.0, "handled_by": 1.0, "http_calls": 1.0, "routes_to": 1.0,
          "publishes": 1.0, "sends": 1.0, "consumed_by": 1.0, "mediatr_send": 1.0, "mediatr_publish": 1.0,
          "mentions": 0.3}
CONF_FACTOR = {"EXTRACTED": 1.0, "INFERRED": 0.7, "AMBIGUOUS": 0.3}
MAX_PASSES = 20
MAX_LEVELS = 20


def community_key(member_files, file_hashes) -> str:
    lines = sorted(f"{rel}:{file_hashes.get(rel, '')}" for rel in set(member_files) if rel)
    return hashlib.sha1("\n".join(lines).encode("utf-8")).hexdigest()


def units(index) -> dict:
    """node id -> unit id. A method folds into its type, a type into its top-level type,
    a route into its handling action's type; every other node is its own unit."""
    nodes = index.nodes
    parent, handler = {}, {}
    for (s, d, t) in sorted(index.edges):
        if s not in nodes or d not in nodes:
            continue
        if t == "contains" and nodes[s]["kind"] == "type" and nodes[d]["kind"] in ("type", "method"):
            parent.setdefault(d, s)
        elif t == "handled_by" and nodes[s]["kind"] == "route":
            handler.setdefault(s, d)

    def top(n):
        seen = set()
        while n in parent and n not in seen:
            seen.add(n)
            n = parent[n]
        return n

    return {nid: top(handler.get(nid, nid)) if n["kind"] in ("type", "method", "route") else nid
            for nid, n in nodes.items()}


def degrees(index, unit) -> Counter:
    deg = Counter()
    for (s, d, t) in index.edges:
        if t == "contains" or s not in unit or d not in unit:
            continue
        us, ud = unit[s], unit[d]
        if us != ud:
            deg[us] += 1
            deg[ud] += 1
    return deg


def _local_move(adj, part, res):
    k = [sum(r.values()) for r in adj]
    m2 = sum(k)
    if m2 <= 0:
        return False
    tot = defaultdict(float)
    for i, c in enumerate(part):
        tot[c] += k[i]
    any_moved = False
    for _ in range(MAX_PASSES):
        moved = False
        for i, row in enumerate(adj):
            ci, ki = part[i], k[i]
            if ki == 0:
                continue
            w = defaultdict(float)
            for j, x in row.items():
                if j != i:
                    w[part[j]] += x
            tot[ci] -= ki
            best, gain = ci, w.get(ci, 0.0) - res * tot[ci] * ki / m2
            for c, x in w.items():
                g = x - res * tot[c] * ki / m2
                if g > gain + 1e-12:  # strict: stay unless clearly better; w order is deterministic
                    best, gain = c, g
            tot[best] += ki
            if best != ci:
                part[i] = best
                moved = True
        if not moved:
            break
        any_moved = True
    return any_moved


def _louvain(adj, init, res):
    """adj: list of {j: weight} (symmetric). init: initial community per node. Returns a community per node."""
    membership = list(range(len(adj)))
    part = list(init)
    for level in range(MAX_LEVELS):
        moved = _local_move(adj, part, res)
        if level > 0 and not moved:
            break
        ids = {}
        part = [ids.setdefault(c, len(ids)) for c in part]
        membership = [part[m] for m in membership]
        new = [defaultdict(float) for _ in ids]
        for i, row in enumerate(adj):
            ci = part[i]
            for j, w in row.items():
                new[ci][part[j]] += w
        adj = [dict(r) for r in new]
        part = list(range(len(adj)))
    return membership


def _label(c, nodes):
    head = f"{c['service'] or '(none)'}/{c['layer'] or '(none)'}"
    names = [nodes[h].get("name") or h for h in c.get("hubs", [])[:2] if h in nodes]
    return f"{head}: {', '.join(names)}" if names else head


def cluster(index, resolution=1.0, file_hashes=None) -> list:
    """Assign node["community"] for every node and return the community list (ids 0..n-1)."""
    nodes = index.nodes
    unit = units(index)
    groups = defaultdict(set)
    for u in set(unit.values()):
        groups[nodes[u].get("service") or "(none)"].add(u)
    weights = defaultdict(float)
    for (s, d, t), e in sorted(index.edges.items()):
        w = WEIGHT.get(t)
        if not w or s not in unit or d not in unit:
            continue
        weights[(unit[s], unit[d])] += w * CONF_FACTOR.get(e.get("confidence"), 1.0)
    by_unit = {}
    for svc in sorted(groups):
        order = sorted(groups[svc])
        pos = {u: i for i, u in enumerate(order)}
        adj = [defaultdict(float) for _ in order]
        for (a, b), w in sorted(weights.items()):
            if a in pos and b in pos:
                i, j = pos[a], pos[b]
                adj[i][j] += w
                adj[j][i] += w
        layer_ids = {}
        init = [layer_ids.setdefault(nodes[u].get("layer") or "", len(layer_ids)) for u in order]
        for u, c in zip(order, _louvain([dict(r) for r in adj], init, resolution)):
            by_unit[u] = (svc, c)
    members = defaultdict(list)
    for nid in sorted(nodes):
        members[by_unit[unit[nid]]].append(nid)
    hashes = file_hashes or {}
    comms = []
    for (svc, _), ids in members.items():
        layers = Counter(nodes[n].get("layer") for n in ids if nodes[n].get("layer"))
        layer = min(layers, key=lambda l: (-layers[l], l)) if layers else None
        comms.append({"id": None, "key": community_key([nodes[n].get("file") for n in ids], hashes),
                      "label": None, "service": None if svc == "(none)" else svc, "layer": layer,
                      "size": len(ids), "hubs": [], "summary": None, "_members": ids})
    comms.sort(key=lambda c: (c["service"] or "", c["layer"] or "", -c["size"], c["key"]))
    for i, c in enumerate(comms):
        c["id"] = i
        for n in c.pop("_members"):
            nodes[n]["community"] = i
    hubs(index, communities=comms)
    return comms


def hubs(index, top=20, exclude_n=0, exclude_names=(), communities=None) -> list:
    """Top hub units overall [{"id", "degree"}]; fills community["hubs"] (top 5) and label when given."""
    nodes = index.nodes
    deg = degrees(index, units(index))
    ranked = sorted((u for u in deg if deg[u] > 0), key=lambda u: (-deg[u], u))
    names = {n for n in exclude_names if n}
    excluded = set(ranked[:max(exclude_n or 0, 0)])
    excluded |= {u for u in ranked if {u, nodes[u].get("name"), nodes[u].get("qname")} & names}
    kept = [u for u in ranked if u not in excluded]
    if communities is not None:
        per = defaultdict(list)
        for u in kept:
            c = nodes[u].get("community")
            if len(per[c]) < 5:
                per[c].append(u)
        for c in communities:
            c["hubs"] = per.get(c["id"], [])
            c["label"] = _label(c, nodes)
    return [{"id": u, "degree": deg[u]} for u in kept[:top]]
