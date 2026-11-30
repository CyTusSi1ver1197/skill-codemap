"""webpack.config.js extractor (static): literal entry/output/MiniCssExtractPlugin/resolve.alias.
Anything non-literal -> a webpack_ambiguous fact (resolve_web turns it into a warning)."""
import posixpath
import re

from .model import make_node
from .textutil import line_at, match_brace, scan

_KEY = re.compile(r"\s*(?:([A-Za-z_$][\w$]*)|(['\"]))")
_RESOLVE = re.compile(r"path\.resolve\s*\(")
_OPEN = {"(": ")", "[": "]", "{": "}"}


class Ambiguous(Exception):
    pass


class _Parser:
    def __init__(self, text):
        self.s = scan(text, "js")
        self.code = self.s.code
        self.lit = {st.start: st for st in self.s.strings}

    def split(self, a, b):
        """Comma-separated top-level segments of code[a:b] (empty ones dropped)."""
        out, depth, seg = [], 0, a
        for i in range(a, b):
            c = self.code[i]
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth -= 1
            elif c == "," and depth == 0:
                out.append((seg, i))
                seg = i + 1
        out.append((seg, b))
        return [(x, y) for x, y in out if self.code[x:y].strip()]

    def close(self, i):
        depth, want = 0, _OPEN[self.code[i]]
        for j in range(i, len(self.code)):
            c = self.code[j]
            if c in _OPEN:
                depth += 1
            elif c in ")]}":
                depth -= 1
                if depth == 0:
                    return j if c == want else -1
        return -1

    def props(self, open_idx):
        """{key: (value_start, value_end)} for an object literal opening at code[open_idx] == '{'."""
        end = match_brace(self.code, open_idx)
        if end < 0:
            raise Ambiguous("unbalanced object")
        out = {}
        for a, b in self.split(open_idx + 1, end):
            m = _KEY.match(self.code, a)
            if not m:
                raise Ambiguous("object key")
            if m.group(1):
                key, k = m.group(1), m.end()
            else:
                st = self.lit.get(m.start(2))
                if st is None:
                    raise Ambiguous("object key")
                key, k = st.value, st.end
            colon = re.compile(r"\s*:").match(self.code, k)
            if not colon:
                raise Ambiguous(f"object entry {key}")
            out[key] = (colon.end(), b)
        return out

    def value(self, a, b):
        while a < b and self.code[a].isspace():
            a += 1
        while b > a and self.code[b - 1].isspace():
            b -= 1
        if a >= b:
            raise Ambiguous("empty value")
        c = self.code[a]
        if c in "'\"`":
            st = self.lit.get(a)
            if st is None or st.end != b or (c == "`" and "${}" in st.value):
                raise Ambiguous("non-literal string")
            return st.value
        if c == "[" and self.close(a) == b - 1:
            return [self.value(x, y) for x, y in self.split(a + 1, b - 1)]
        if c == "{" and self.close(a) == b - 1:
            return {k: self.value(x, y) for k, (x, y) in self.props(a).items()}
        m = _RESOLVE.match(self.code, a)
        if m and self.close(m.end() - 1) == b - 1:
            args = self.split(m.end(), b - 1)
            if not args or self.code[args[0][0]:args[0][1]].strip() != "__dirname":
                raise Ambiguous("path.resolve without __dirname")
            parts = [self.value(x, y) for x, y in args[1:]]
            if not all(isinstance(p, str) for p in parts):
                raise Ambiguous("path.resolve argument")
            return posixpath.normpath(posixpath.join(".", *parts)) if parts else "."
        raise Ambiguous(f"non-literal {self.code[a:min(b, a + 40)].split()[0]!r}")

    def find_value(self, rx):
        """(start, end) of the value after the first match of `rx` (which ends at the value)."""
        m = re.compile(rx).search(self.code)
        if not m:
            return None
        a = m.end()
        while a < len(self.code) and self.code[a].isspace():
            a += 1
        if a < len(self.code) and self.code[a] in _OPEN:
            e = self.close(a)
            return (a, e + 1) if e >= 0 else None
        segs = self.split(a, self._stmt_end(a))
        return segs[0] if segs else None

    def _stmt_end(self, a):
        depth = 0
        for j in range(a, len(self.code)):
            c = self.code[j]
            if c in _OPEN:
                depth += 1
            elif c in ")]}":
                depth -= 1
                if depth < 0:
                    return j
            elif depth == 0 and c in ",;":
                return j
        return len(self.code)


def _rel(path: str) -> str:
    p = posixpath.normpath(path.replace("\\", "/"))
    return "" if p == "." else p


def extract(rel, text, ctx):
    p = _Parser(text)
    webapp = posixpath.dirname(rel)
    nodes, facts = [], []

    def fact(kind, frm, target, off, **extra):
        facts.append({"kind": kind, "from": frm, "target": target, "line": line_at(p.s, off), "extra": extra})

    def ambiguous(what, off):
        fact("webpack_ambiguous", f"file:{rel}", what, off, webapp_dir=webapp)

    def get(span, what, default=None):
        if span is None:
            return default
        try:
            return p.value(*span)
        except Ambiguous as e:
            ambiguous(f"{what}: {e}", span[0])
            return default

    def prop_of(obj_span, key, what):
        if obj_span is None:
            return None
        try:
            props = p.props(obj_span[0]) if p.code[obj_span[0]] == "{" else None
        except Ambiguous as e:
            ambiguous(f"{what}: {e}", obj_span[0])
            return None
        if props is None:
            ambiguous(f"{what}: not an object literal", obj_span[0])
            return None
        return props.get(key)

    out_span = p.find_value(r"\boutput\s*:")
    out_path = get(prop_of(out_span, "path", "output"), "output.path", "dist")
    out_name = get(prop_of(out_span, "filename", "output"), "output.filename", "[name].js")
    css_name = None
    css = re.search(r"\bnew\s+MiniCssExtractPlugin\s*\(", p.code)
    if css:
        span = p.find_value(r"\bnew\s+MiniCssExtractPlugin\s*\(\s*(?=\{)")
        css_name = get(prop_of(span, "filename", "MiniCssExtractPlugin"), "MiniCssExtractPlugin.filename",
                       "[name].css") if span else "[name].css"
    res_span = p.find_value(r"\bresolve\s*:\s*(?=\{)")
    alias_span = prop_of(res_span, "alias", "resolve") if res_span else None
    if alias_span:
        aliases = get(alias_span, "resolve.alias", {})
        if isinstance(aliases, dict):
            for k in sorted(aliases):
                if isinstance(aliases[k], str):
                    fact("alias", f"file:{rel}", k, alias_span[0], path=_rel(aliases[k]), webapp_dir=webapp)

    entry_span = p.find_value(r"\bentry\s*:")
    entry = get(entry_span, "entry") if entry_span else None
    if entry_span is None:
        ambiguous("entry: not found", 0)
    entries = {}
    if isinstance(entry, str):
        entries["main"] = [entry]
    elif isinstance(entry, list):
        entries["main"] = entry
    elif isinstance(entry, dict):
        for name, v in entry.items():
            if isinstance(v, dict):
                v = v.get("import")
            entries[name] = [v] if isinstance(v, str) else v
    line = line_at(p.s, entry_span[0]) if entry_span else 1
    for name in sorted(entries):
        paths = entries[name]
        if not isinstance(paths, list) or not all(isinstance(x, str) for x in paths):
            ambiguous(f"entry {name}: not a path", entry_span[0])
            continue
        for pattern in [x for x in (out_name, css_name) if isinstance(x, str)]:
            fname = pattern.replace("[name]", name)
            bpath = "/".join(x for x in (webapp, _rel(out_path) if isinstance(out_path, str) else "dist", fname)
                             if x)
            bid = f"bundle:{bpath}"
            nodes.append(make_node(id=bid, kind="bundle",
                                   name=posixpath.basename(bpath), qname=bpath, file=rel, line_start=line,
                                   line_end=line, lang="js"))
            for ep in paths:
                facts.append({"kind": "webpack_entry", "from": bid, "target": _rel(ep), "line": line,
                              "extra": {"bundle_id": bid, "entry_path": _rel(ep), "webapp_dir": webapp}})
    nodes = sorted({n["id"]: n for n in nodes}.values(), key=lambda n: n["id"])
    return {"nodes": nodes, "edges": [], "facts": facts}
