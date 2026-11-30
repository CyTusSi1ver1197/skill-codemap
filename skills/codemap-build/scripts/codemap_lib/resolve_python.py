"""Resolve Python imports/calls and Markdown links/mentions (resolve_docs)."""
import posixpath
from collections import defaultdict

from .lang_python import module_name

MENTION_CAP = 50


def _ev(f):
    return f"{f['file']}:{f['line']}"


def resolve(index, facts, ctx):
    nodes = index.nodes
    py = [f for f in facts if f.get("file", "").endswith(".py")]
    for f in py:
        if f["kind"] == "warning":
            ctx["stats"].setdefault("warnings", []).append(f["target"])
    mods = {}  # dotted -> module id
    for mid in sorted(index.by_kind.get("module", ())):
        rel = nodes[mid].get("file") or ""
        if rel.endswith(".py") and mid == f"module:{rel}":
            mods[module_name(rel)] = mid

    def module_of(dotted):
        return mods.get(dotted)

    bindings = defaultdict(dict)  # file -> {local: ("module", dotted) | ("symbol", module dotted, name)}
    for f in py:
        if f["kind"] != "import":
            continue
        x = f.get("extra") or {}
        target = f["target"] or ""
        hit = module_of(target) or (module_of(target.rpartition(".")[0]) if x.get("plain") else None)
        if hit:
            index.add_edge(f["from"], hit, "imports", "EXTRACTED", _ev(f))
        for local, name in sorted((x.get("bindings") or {}).items()):
            if x.get("plain"):
                bindings[f["file"]][local] = ("module", target if local != name else name)
                continue
            sub = module_of(f"{target}.{name}")
            if sub:
                index.add_edge(f["from"], sub, "imports", "EXTRACTED", _ev(f))
                bindings[f["file"]][local] = ("module", f"{target}.{name}")
            else:
                bindings[f["file"]][local] = ("symbol", target, name)

    def symbol(mod, name):
        for prefix in ("function:", "type:"):
            sid = f"{prefix}{mod}.{name}"
            if sid in nodes and nodes[sid].get("lang") == "py":
                return sid
        return None

    def lookup(rel, name):
        """A bare name in file `rel` -> function/type id: imported binding, else same module."""
        b = bindings[rel].get(name)
        if b and b[0] == "symbol":
            return symbol(b[1], b[2])
        if b:
            return None
        return symbol(module_name(rel), name)

    for f in py:
        if f["kind"] != "call" or f["from"] not in nodes:
            continue
        rel, x = f["file"], f.get("extra") or {}
        recv, name = x.get("receiver"), x.get("name") or f["target"]
        dst = None
        if recv is None:
            dst = lookup(rel, name)
        elif recv == "self" and nodes[f["from"]]["kind"] == "method":
            cls = nodes[f["from"]]["qname"].rpartition(".")[0]
            dst = f"method:{cls}.{name}"
        elif recv.endswith("()") and "." not in recv:
            t = lookup(rel, recv[:-2])
            if t and t.startswith("type:"):
                dst = f"method:{t[5:]}.{name}"
        else:
            b = bindings[rel].get(recv.split(".")[0])
            if b and b[0] == "module":
                dst = symbol(b[1] + recv[len(recv.split(".")[0]):], name)
        if dst and dst in nodes and dst != f["from"]:
            index.add_edge(f["from"], dst, "calls", "INFERRED", _ev(f))
    resolve_docs(index, facts, ctx)


def resolve_docs(index, facts, ctx):
    nodes = index.nodes
    count = defaultdict(int)
    for f in facts:
        if not f.get("file", "").lower().endswith(".md") or f["from"] not in nodes:
            continue
        if f["kind"] == "link":
            path = posixpath.normpath(posixpath.join(posixpath.dirname(f["file"]), f["target"]))
            if f"file:{path}" in nodes:
                index.add_edge(f["from"], f"file:{path}", "references", "EXTRACTED", _ev(f))
        elif f["kind"] == "mention" and count[f["from"]] < MENTION_CAP:
            t = f["target"]
            hits = sorted(i for i in index.by_qname.get(t, ()) if nodes[i]["kind"] not in ("doc", "file"))
            if not hits:
                hits = sorted(i for i in index.by_name.get(t.lower(), ())
                              if nodes[i]["name"] == t and nodes[i]["kind"] not in ("doc", "file"))
            # a constructor (method named like its class) is the same symbol as the class
            hits = [i for i in hits if not (nodes[i]["kind"] == "method"
                                            and "type:" + (nodes[i]["qname"] or "").rpartition(".")[0] in hits)]
            if len(hits) == 1:
                index.add_edge(f["from"], hits[0], "mentions", "INFERRED", _ev(f))
                count[f["from"]] += 1
