"""codemap-query: read-only queries over <root>/.codemap/graph.json (stdlib only).

Exit codes: 0 answer, 3 ambiguous name, 4 no match, 5 no graph.
"""
import argparse
import json
import math
import re
import sys
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

RANK = {"EXTRACTED": 3, "INFERRED": 2, "AMBIGUOUS": 1}
STOP = set("the a an of to in for where which what how is are does do find show code file".split())
ANSI = r"\x1b(?:\[[0-?]*[ -/]*[@-~]|[@-Z\\-_])"


class Exit(Exception):
    def __init__(self, code):
        self.code = code


def clean(v, cap=120):
    """Sanitise file-derived text: no ANSI/control characters, capped length (R7)."""
    s = "" if v is None else str(v)
    s = re.sub(ANSI, "", s)
    s = "".join(c for c in s if c == "\t" or (c >= " " and c != "\x7f"))
    return s if len(s) <= cap else s[: cap - 1] + "…"


def toks(s, query=False):
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s or "")
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", s)
    out = []
    for t in re.findall(r"[A-Za-z0-9]+", s):
        t = t.lower()
        if len(t) < 2 or (query and t in STOP):
            continue
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        out.append(t)
    return out


class Graph:
    def __init__(self, data):
        self.data = data
        self.nodes = {n["id"]: n for n in data.get("nodes", []) if "id" in n}
        self.edges = [e for e in data.get("edges", []) if e.get("src") in self.nodes and e.get("dst") in self.nodes]
        self.out, self.inn = {}, {}
        for e in sorted(self.edges, key=lambda e: (e["src"], e["dst"], e["type"])):
            self.out.setdefault(e["src"], []).append(e)
            self.inn.setdefault(e["dst"], []).append(e)
        self.comm = {str(c.get("id")): c for c in data.get("communities", [])}
        self.built = None
        try:
            b = datetime.fromisoformat(str(data.get("built_at")).replace("Z", "+00:00"))
            self.built = (b if b.tzinfo else b.replace(tzinfo=timezone.utc)).timestamp()
        except ValueError:
            pass

    def resolve(self, s):
        ns = sorted(self.nodes.values(), key=lambda n: n["id"])
        steps = [
            lambda n: n["id"] == s,
            lambda n: n.get("qname") == s,
            lambda n: n.get("name") == s,
            lambda n: (n.get("name") or "").lower() == s.lower(),
            lambda n: (n.get("qname") or "").endswith("." + s),
        ]
        for f in steps:
            hit = [n for n in ns if f(n)]
            if len(hit) == 1:
                return hit[0]
            if hit:
                print("ambiguous: " + clean(s))
                for n in hit[:10]:
                    print("  %s %s %s" % (clean(n.get("kind")), clean(n.get("qname") or n.get("name") or n["id"]), self.rng(n)))
                raise Exit(3)
        print("no match: " + clean(s))
        raise Exit(4)

    def label(self, n):
        return clean(n.get("qname") or n.get("name") or n["id"])

    def rng(self, n):
        f = n.get("file")
        if not f:
            return "-"
        a, b = n.get("line_start"), n.get("line_end")
        if a is None:
            return clean(f)
        return "%s:%s-%s" % (clean(f), a, b if b is not None else a)

    def clabel(self, n):
        c = self.comm.get(str(n.get("community")))
        return clean(c.get("label")) if c else ""

    def stale(self, root, rel):
        if self.built is None:
            return False
        try:
            return (Path(root) / rel).stat().st_mtime > self.built
        except OSError:
            return False

    def edges_of(self, nid):
        return [e for e in self.out.get(nid, []) + self.inn.get(nid, []) if e["type"] != "contains"]


def load(root):
    p = Path(root) / ".codemap" / "graph.json"
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return Graph(json.load(f))
    except (OSError, ValueError):
        print("codemap: no graph; run codemap-build")
        raise Exit(5)


def edge_line(g, e, nid):
    if e["src"] == nid:
        return "-> %s %s [%s]" % (e["type"], g.label(g.nodes[e["dst"]]), clean(e.get("confidence")))
    return "<- %s %s [%s]" % (e["type"], g.label(g.nodes[e["src"]]), clean(e.get("confidence")))


def merge_ranges(g, nodes):
    by, order = {}, []
    for n in nodes:
        if n.get("file") and n.get("line_start") is not None:
            if n["file"] not in by:
                by[n["file"]] = []
                order.append(n["file"])
            by[n["file"]].append((n["line_start"], n.get("line_end") or n["line_start"]))
    res = []
    for f in order:
        cur = None
        for a, b in sorted(by[f]):
            if cur and a <= cur[1] + 1:
                cur[1] = max(cur[1], b)
            else:
                cur = [a, b]
                res.append((f, cur))
    return [(f, c[0], c[1]) for f, c in res][:15]


def cmd_query(g, a):
    qt = sorted(set(toks(a.text, True)))
    nodes = list(g.nodes.values())
    fields, df = {}, {}
    for n in nodes:
        fs = [(set(toks(n.get("name"))), 3), (set(toks(n.get("qname"))), 2), (set(toks(n.get("file"))), 1),
              (set(toks(n.get("summary")) + toks(g.clabel(n))), 1)]
        fields[n["id"]] = fs
        for t in set().union(*[f for f, _ in fs]):
            df[t] = df.get(t, 0) + 1
    idf = {t: math.log(1 + len(nodes) / c) for t, c in df.items()}
    scored = []
    for n in nodes:
        if (a.kind and n.get("kind") != a.kind) or (a.service and n.get("service") != a.service):
            continue
        sc = sum(idf[t] * w for t in qt if t in idf for f, w in fields[n["id"]] if t in f)
        if sc > 0:
            scored.append((-sc, n["id"]))
    seeds = [(i, -s) for s, i in sorted(scored)[:5]]
    if not seeds:
        print("no match: " + clean(a.text))
        raise Exit(4)
    depth = max(1, min(6, a.depth))
    prio = {}
    for sid, sc in seeds:
        seen, q = {sid: 0}, [sid]
        for d in range(depth):
            nxt = []
            for u in q:
                for e in g.edges_of(u):
                    v = e["dst"] if e["src"] == u else e["src"]
                    if v not in seen:
                        seen[v] = d + 1
                        nxt.append(v)
            q = nxt
        for v, d in seen.items():
            prio[v] = max(prio.get(v, 0), sc * 0.5 ** d)
        for e in g.inn.get(sid, []):
            if e["type"] == "contains":
                prio[e["src"]] = max(prio.get(e["src"], 0), sc * 0.5)
    order = sorted(prio, key=lambda i: (-prio[i], i))
    limit = a.budget * 4

    def render(sel):
        L = ["# codemap query: " + clean(a.text), ""]
        for n in sel:
            L.append("- [%s] %s  %s  %s" % (clean(n.get("kind")), g.label(n), g.rng(n), g.clabel(n)))
            for e in sorted(g.edges_of(n["id"]), key=lambda e: (e["src"] != n["id"], -RANK.get(e.get("confidence"), 0), e["type"]))[:3]:
                L.append("  " + edge_line(g, e, n["id"]))
        L += ["", "## Read only these ranges"]
        stale = False
        for f, s, e in merge_ranges(g, sel):
            st = g.stale(a.root, f)
            stale = stale or st
            L.append("- %s:%d-%d%s" % (clean(f), s, e, " (stale?)" if st else ""))
        if stale:
            L += ["", "note: some files changed after the map was built; run codemap-build --update"]
        return "\n".join(L)

    sel, text = [], ""
    for i in order:
        t = render(sel + [g.nodes[i]])
        if sel and len(t) > limit:
            break
        sel.append(g.nodes[i])
        text = t
    print(text)


def find_path(g, a, b, directed):
    prev, q = {a: None}, deque([a])
    while q:
        u = q.popleft()
        if u == b:
            break
        steps = [(e, e["dst"], True) for e in g.out.get(u, [])]
        if not directed:
            steps += [(e, e["src"], False) for e in g.inn.get(u, [])]
        for e, v, fwd in steps:
            # contains only downward (type -> method): upward hops would shortcut through file nodes
            if (fwd or e["type"] != "contains") and v not in prev:
                prev[v] = (u, e, fwd)
                q.append(v)
    if b not in prev:
        return None
    hops, v = [], b
    while prev[v]:
        u, e, fwd = prev[v]
        hops.append((e, fwd))
        v = u
    return hops[::-1]


def cmd_path(g, a):
    A, B = g.resolve(a.a), g.resolve(a.b)
    hops = find_path(g, A["id"], B["id"], True)
    note = ""
    if hops is None and not a.directed:
        hops, note = find_path(g, A["id"], B["id"], False), " (undirected)"
    if hops is None:
        print("no path: %s -> %s" % (clean(a.a), clean(a.b)))
        raise Exit(4)
    print("# codemap path: %s -> %s%s" % (g.label(A), g.label(B), note))
    cur = A
    print("- [%s] %s  %s" % (clean(cur.get("kind")), g.label(cur), g.rng(cur)))
    for e, fwd in hops:
        nxt = g.nodes[e["dst"] if fwd else e["src"]]
        arrow = "-%s[%s]->" if fwd else "<-%s[%s]-"
        print("  " + arrow % (e["type"], clean(e.get("confidence"))))
        print("- [%s] %s  %s" % (clean(nxt.get("kind")), g.label(nxt), g.rng(nxt)))
    print("weakest: " + (min((clean(e.get("confidence")) for e, _ in hops), key=lambda c: RANK.get(c, 0)) if hops else "n/a"))


def cmd_explain(g, a):
    n = g.resolve(a.name)
    c = g.comm.get(str(n.get("community")))
    print("# %s" % g.label(n))
    print("kind: %s%s" % (clean(n.get("kind")), "/" + clean(n["subkind"]) if n.get("subkind") else ""))
    print("location: " + g.rng(n))
    print("service: %s  layer: %s" % (clean(n.get("service")), clean(n.get("layer"))))
    if c:
        print("community: %s %s" % (clean(c.get("id")), clean(c.get("label"))))
    summ = n.get("summary") or (c or {}).get("summary")
    if summ:
        print("summary: " + clean(summ, 400))
    for title, es, end in (("incoming", g.inn.get(n["id"], []), "src"), ("outgoing", g.out.get(n["id"], []), "dst")):
        print("\n## " + title)
        groups = {}
        for e in es:
            groups.setdefault(e["type"], []).append(e)
        for t in sorted(groups):
            print("%s:" % t)
            for e in groups[t][:10]:
                o = g.nodes[e[end]]
                print("  - [%s] %s  %s [%s]" % (clean(o.get("kind")), g.label(o), g.rng(o), clean(e.get("confidence"))))
            if len(groups[t]) > 10:
                print("  +%d more" % (len(groups[t]) - 10))


def cmd_neighbors(g, a):
    n = g.resolve(a.name)
    print("# neighbors of " + g.label(n))
    rows = []
    for e in g.out.get(n["id"], []):
        if a.dir in ("out", "both"):
            rows.append(("out", e, g.nodes[e["dst"]]))
    for e in g.inn.get(n["id"], []):
        if a.dir in ("in", "both"):
            rows.append(("in", e, g.nodes[e["src"]]))
    for d, e, o in rows:
        if not a.type or e["type"] == a.type:
            print("%s %s [%s] [%s] %s  %s" % (d, e["type"], clean(e.get("confidence")), clean(o.get("kind")), g.label(o), g.rng(o)))


def cmd_community(g, a):
    c = g.comm.get(str(a.id))
    if not c:
        print("no match: community " + clean(a.id))
        raise Exit(4)
    print("# community %s: %s" % (clean(c.get("id")), clean(c.get("label"))))
    if c.get("summary"):
        print("summary: " + clean(c["summary"], 400))
    print("hubs: " + ", ".join(g.label(g.nodes[h]) for h in c.get("hubs") or [] if h in g.nodes))
    mem = [n for n in g.nodes.values() if str(n.get("community")) == str(a.id)]
    mem.sort(key=lambda n: (-len(g.out.get(n["id"], [])) - len(g.inn.get(n["id"], [])), n["id"]))
    print("members: %d" % len(mem))
    for n in mem[:30]:
        print("- [%s] %s  %s" % (clean(n.get("kind")), g.label(n), g.rng(n)))


def cmd_stats(g, a):
    def count(items):
        d = {}
        for x in items:
            d[x] = d.get(x, 0) + 1
        return ", ".join("%s=%d" % (clean(k), d[k]) for k in sorted(d, key=str))
    print("# codemap stats")
    print("built_at: " + clean(g.data.get("built_at")))
    print("nodes: %d  edges: %d" % (len(g.nodes), len(g.edges)))
    print("kinds: " + count(n.get("kind") for n in g.nodes.values()))
    print("edge types: " + count(e["type"] for e in g.edges))
    print("confidence: " + count(e.get("confidence") for e in g.edges))
    print("services: " + ", ".join(sorted({clean(n.get("service")) for n in g.nodes.values() if n.get("service")})))


def main(argv=None):
    p = argparse.ArgumentParser(prog="codemap_query")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, *args):
        sp = sub.add_parser(name)
        sp.add_argument("--root", default=".")
        for a, kw in args:
            sp.add_argument(a, **kw)
        sp.set_defaults(fn=fn)

    add("query", cmd_query, ("text", {}), ("--budget", {"type": int, "default": 2000}), ("--depth", {"type": int, "default": 2}),
        ("--kind", {}), ("--service", {}))
    add("path", cmd_path, ("a", {}), ("b", {}), ("--directed", {"action": "store_true"}))
    add("explain", cmd_explain, ("name", {}))
    add("neighbors", cmd_neighbors, ("name", {}), ("--type", {}), ("--dir", {"choices": ["in", "out", "both"], "default": "both"}))
    add("community", cmd_community, ("id", {}))
    add("stats", cmd_stats)
    a = p.parse_args(argv)
    try:
        a.fn(load(a.root), a)
    except Exit as x:
        return x.code
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    sys.exit(main())
