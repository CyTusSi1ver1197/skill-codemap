"""Resolve C# facts into edges: inherits/implements, injects, calls, references, handled_by, csproj references."""
import posixpath
import re
from collections import defaultdict

from .model import make_node
from .textutil import normalize_template

BCL = {"ToString", "Equals", "GetHashCode", "Add", "Remove", "Contains", "Where", "Select", "First",
       "FirstOrDefault", "Any", "Count", "ToList", "ConfigureAwait", "Dispose"}


def simple(name: str) -> str:
    return re.sub(r"<.*", "", name or "", flags=re.S).replace("[]", "").strip().rstrip("?")


class Types:
    """Type lookup over C# type nodes; cached on the index as `index._cs_types`."""

    def __init__(self, index):
        self.index = index
        self.by_simple = defaultdict(list)
        for nid in sorted(index.by_kind.get("type", ())):
            n = index.nodes[nid]
            if n.get("lang") == "cs":
                self.by_simple[n["name"]].append(nid)

    def find(self, name, usings=(), ns=None) -> list:
        """[(type_id, confidence)]: same namespace, then usings, then anywhere; > 3 candidates -> []."""
        name = simple(name)
        if not name:
            return []
        if "." in name:
            exact = sorted(i for i in self.index.by_qname.get(name, ()) if self.index.nodes[i]["kind"] == "type")
            if len(exact) == 1:
                return [(exact[0], "EXTRACTED")]
            name = name.rsplit(".", 1)[1]
        cands = self.by_simple.get(name, [])
        if not cands:
            return []
        q = {}
        for c in cands:
            q.setdefault(self.index.nodes[c]["qname"], c)
        if ns:
            parts = ns.split(".")
            for k in range(len(parts), 0, -1):
                hit = q.get(".".join(parts[:k]) + "." + name)
                if hit:
                    return [(hit, "EXTRACTED")]
        hits = sorted({q[u + "." + name] for u in usings if u + "." + name in q})
        if len(hits) == 1:
            return [(hits[0], "EXTRACTED")]
        if 1 < len(hits) <= 3:
            return [(h, "AMBIGUOUS") for h in hits]
        if len(cands) == 1:
            return [(cands[0], "INFERRED")]
        if len(cands) <= 3:
            return [(c, "AMBIGUOUS") for c in cands]
        return []


def find_types(index, name, usings=(), ns=None) -> list:
    t = getattr(index, "_cs_types", None)
    if t is None:
        t = index._cs_types = Types(index)
    return t.find(name, usings, ns)


def resolve(index, facts, ctx):
    cs = [f for f in facts if f.get("file", "").endswith((".cs", ".csproj"))]
    index._cs_types = types = Types(index)
    nodes = index.nodes
    usings = defaultdict(list)
    for f in cs:
        if f["kind"] == "using":
            usings[f["file"]].append(f["target"])

    def ev(f):
        return f"{f['file']}:{f['line']}"

    def find(f, name):
        return types.find(name, usings[f["file"]], (f.get("extra") or {}).get("ns"))

    # methods per type, owners
    owner, methods_of, methods_by_name = {}, defaultdict(lambda: defaultdict(list)), defaultdict(list)
    for (src, dst, typ) in list(index.edges):
        if typ == "contains" and src in nodes and dst in nodes and nodes[src]["kind"] == "type" \
                and nodes[dst]["kind"] == "method" and nodes[dst].get("lang") == "cs":
            owner[dst] = src
            methods_of[src][nodes[dst]["name"]].append(dst)
            methods_by_name[nodes[dst]["name"]].append(dst)

    # project folders (nearest .csproj)
    proj_dirs = sorted({posixpath.dirname(nodes[p]["file"]) for p in index.by_kind.get("project", ())
                        if nodes[p].get("file")}, key=len, reverse=True)

    def project_dir(rel):
        for d in proj_dirs:
            if not d or rel.startswith(d + "/"):
                return d
        return posixpath.dirname(rel)

    # bases
    bases = defaultdict(list)
    for f in cs:
        if f["kind"] != "base":
            continue
        for tid, conf in find(f, f["target"]):
            if tid == f["from"]:
                continue
            bases[f["from"]].append(tid)
            typ = "implements" if nodes[tid].get("subkind") == "interface" else "inherits"
            index.add_edge(f["from"], tid, typ, conf, ev(f))

    # DI bindings
    bindings = defaultdict(list)
    for f in cs:
        if f["kind"] == "di_bind":
            impls = [t for t, _ in find(f, f["extra"].get("impl"))]
            for i, _ in find(f, f["target"]):
                bindings[i] += [t for t in impls if t != i and t not in bindings[i]]

    for f in cs:
        if f["kind"] != "inject":
            continue
        for i, conf in find(f, f["target"]):
            if bindings.get(i):
                for t in bindings[i][:3]:
                    if t != f["from"]:
                        index.add_edge(f["from"], t, "injects", "INFERRED", ev(f))
            elif i != f["from"]:
                index.add_edge(f["from"], i, "injects", conf, ev(f))

    # declarations
    local_decl, field_decl = defaultdict(dict), defaultdict(dict)
    for f in cs:
        if f["kind"] == "decl":
            x = f["extra"]
            (local_decl[x["scope_method"]] if x.get("scope_method") else field_decl[f["from"]])[x["name"]] = x["type"]

    def lookup(type_ids, name):
        out, seen, todo = [], set(), [(t, 0) for t in type_ids]
        while todo:
            t, d = todo.pop(0)
            if t in seen or d > 3:
                continue
            seen.add(t)
            out += [m for m in methods_of[t].get(name, []) if m not in out]
            todo += [(b, d + 1) for b in bases.get(t, [])] + [(b, d + 1) for b in bindings.get(t, [])]
        return out

    def name_only(f, name):
        if name in BCL:
            return
        pd = project_dir(f["file"])
        cands = [m for m in methods_by_name.get(name, []) if m != f["from"] and project_dir(nodes[m]["file"]) == pd]
        if len(cands) == 1:
            index.add_edge(f["from"], cands[0], "calls", "INFERRED", ev(f))
        elif 1 < len(cands) <= 3:
            for c in cands:
                index.add_edge(f["from"], c, "calls", "AMBIGUOUS", ev(f))

    for f in cs:
        if f["kind"] != "call" or f["from"] not in nodes:
            continue
        mid, x = f["from"], f["extra"]
        name, recv, tid = x["name"], x.get("receiver"), owner.get(f["from"])
        if recv in (None, "this", "base"):
            start = bases.get(tid, []) if recv == "base" else ([tid] if tid else [])
            targets = [t for t in lookup(start, name) if t != mid]
            if targets:
                if len(targets) <= 3:
                    for t in targets:
                        index.add_edge(mid, t, "calls", "INFERRED", ev(f))
            elif recv is None:
                name_only(f, name)
            continue
        dtype = local_decl.get(mid, {}).get(recv) or field_decl.get(tid, {}).get(recv)
        if dtype is None and recv[:1].isupper():
            dtype = recv
        if dtype is not None:
            found = [t for t, _ in find(f, dtype)]
            targets = lookup(found, name) if found else []
            if 0 < len(targets) <= 3:
                for t in targets:
                    index.add_edge(mid, t, "calls", "INFERRED", ev(f))
            continue
        name_only(f, name)

    # new T(
    for f in cs:
        if f["kind"] == "new" and f["from"] in nodes:
            hits = find(f, f["target"])
            for t, conf in hits:
                if t != f["from"]:
                    index.add_edge(f["from"], t, "references", "INFERRED" if len(hits) == 1 else "AMBIGUOUS", ev(f))

    # routes
    for f in cs:
        if f["kind"] != "route" or f["from"] not in nodes:
            continue
        verb = f["extra"].get("verb", "ANY")
        tpl = normalize_template(f["target"])
        action = nodes[f["from"]]
        if action["kind"] == "method":
            ls, le = action["line_start"], action["line_end"]
        else:
            ls = le = f["line"]
        rid = index.add_node(make_node(id=f"route:{verb} {tpl}", kind="route", subkind="http",
                                       name=f"{verb} {tpl}", qname=f"{verb} {tpl}", file=f["file"],
                                       line_start=ls, line_end=le, lang="cs"))
        index.add_edge(rid, f["from"], "handled_by", "EXTRACTED", ev(f))

    # csproj project references
    for f in cs:
        if f["kind"] == "project_ref":
            for p in sorted(index.by_file.get(f["target"], ())):
                if nodes[p]["kind"] == "project" and p != f["from"]:
                    index.add_edge(f["from"], p, "references", "EXTRACTED", ev(f))
