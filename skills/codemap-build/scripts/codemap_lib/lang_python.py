"""Python extractor (stdlib `ast`): module, class, function and method nodes; import and call facts."""
import ast

from .model import make_node


def module_name(rel: str) -> str:
    parts = rel[:-3].split("/") if rel.endswith(".py") else rel.split("/")
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else None
    if isinstance(node, ast.Call):
        base = _dotted(node.func)
        return f"{base}()" if base and "(" not in base else None
    return None


def extract(rel, text, ctx):
    try:
        tree = ast.parse(text, filename=rel)
    except (SyntaxError, ValueError) as e:
        line = getattr(e, "lineno", None) or 1
        return {"nodes": [], "edges": [], "facts": [
            {"kind": "warning", "from": f"file:{rel}", "target": f"python syntax error: {rel}:{line}",
             "line": line, "extra": {}}]}
    mod = module_name(rel)
    is_pkg = rel.endswith("__init__.py")
    mid = f"module:{rel}"
    nlines = max(1, text.count("\n") + (0 if not text or text.endswith("\n") else 1))
    nodes = [make_node(id=mid, kind="module", name=mod.rsplit(".", 1)[-1] or rel, qname=mod, file=rel,
                       line_start=1, line_end=nlines, lang="py")]
    edges, facts = [], []

    def add(nid, kind, n, qname, parent, subkind=None):
        nodes.append(make_node(id=nid, kind=kind, subkind=subkind, name=n.name, qname=qname, file=rel,
                               line_start=n.lineno, line_end=getattr(n, "end_lineno", None) or n.lineno, lang="py"))
        edges.append({"src": parent, "dst": nid, "type": "contains", "confidence": "EXTRACTED",
                      "evidence": f"{rel}:{n.lineno}"})

    def calls(fid, fn):
        for c in ast.walk(fn):
            if isinstance(c, ast.Call):
                if isinstance(c.func, ast.Name):
                    recv, name = None, c.func.id
                elif isinstance(c.func, ast.Attribute):
                    recv, name = _dotted(c.func.value), c.func.attr
                else:
                    continue
                facts.append({"kind": "call", "from": fid, "target": name, "line": c.lineno,
                              "extra": {"receiver": recv, "name": name}})

    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fid = f"function:{mod}.{n.name}"
            add(fid, "function", n, f"{mod}.{n.name}", mid)
            calls(fid, n)
        elif isinstance(n, ast.ClassDef):
            tq = f"{mod}.{n.name}"
            add(f"type:{tq}", "type", n, tq, mid, "class")
            for b in n.body:
                if isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    meth = f"method:{tq}.{b.name}"
                    add(meth, "method", b, f"{tq}.{b.name}", f"type:{tq}")
                    calls(meth, b)

    pkg = mod if is_pkg else mod.rpartition(".")[0]
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                local, bound = (a.asname, a.name) if a.asname else (a.name.split(".")[0], a.name.split(".")[0])
                facts.append({"kind": "import", "from": mid, "target": a.name, "line": n.lineno,
                              "extra": {"bindings": {local: bound}, "module": a.name, "plain": True}})
        elif isinstance(n, ast.ImportFrom):
            if n.level:
                parts = pkg.split(".") if pkg else []
                base = parts[:len(parts) - (n.level - 1)] if n.level - 1 <= len(parts) else None
                if base is None:
                    continue
                target = ".".join(base + ([n.module] if n.module else []))
            else:
                target = n.module or ""
            facts.append({"kind": "import", "from": mid, "target": target, "line": n.lineno,
                          "extra": {"bindings": {(a.asname or a.name): a.name for a in n.names}, "module": target,
                                    "plain": False}})
    facts.sort(key=lambda f: (f["line"], f["kind"], f["target"] or ""))
    return {"nodes": nodes, "edges": edges, "facts": facts}
