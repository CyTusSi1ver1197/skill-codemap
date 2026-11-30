"""JS/JSX/TS/TSX extractor: module node, top-level functions/classes/components, import,
JSX render and http_call facts."""
import bisect
import posixpath
import re

from .model import make_node
from .textutil import line_at, match_brace, match_paren, normalize_template, scan

ID = r"[A-Za-z_$][\w$]*"
_FUNC = re.compile(rf"\b(?:export\s+(?:default\s+)?)?(?:async\s+)?function\b\s*\*?\s*({ID})\s*(?:<[^>()]*>)?\s*\(")
_CLASS = re.compile(rf"\b(?:export\s+(?:default\s+)?)?class\s+({ID})\b[^{{;]*\{{")
_ARROW = re.compile(rf"\b(?:export\s+)?(?:const|let|var)\s+({ID})\s*(?::[^=;]+)?=\s*(?:async\s+)?"
                    rf"(?:\((?:[^()]|\([^()]*\))*\)|{ID})\s*(?::\s*[^=;]+?)?=>\s*")
_JSX = re.compile(r"(?:\breturn\b|=>)\s*\(?\s*<[A-Za-z]")
_IMPORT_FROM = re.compile(rf"\bimport\s+(?!\()(?:type\s+)?([^;'\"`]*?)\s*\bfrom\s*(['\"])")
_IMPORT_BARE = re.compile(r"\bimport\s*(['\"])")
_IMPORT_CALL = re.compile(r"\b(?:require|import)\s*\(\s*(['\"`])")
_EXPORT_FROM = re.compile(r"\bexport\s+(?:type\s+)?(\*(?:\s+as\s+[\w$]+)?|\{[^}]*\})\s*from\s*(['\"])")
_RENDER = re.compile(r"<([A-Z][\w$.]*)")
_FETCH = re.compile(r"\bfetch\s*\(\s*(?=['\"`])")
_AXIOS_VERB = re.compile(r"\baxios\.(get|post|put|delete|patch)\s*\(\s*(?=['\"`])")
_AXIOS_CFG = re.compile(r"\baxios\s*\(\s*\{")
_AJAX = re.compile(r"\$\.ajax\s*\(\s*\{")
_JQ = re.compile(r"\$\.(get|post|getJSON)\s*\(\s*(?=['\"`])")
_PROP = r"\b{}\s*:\s*(?=['\"`])"
_JQ_VERB = {"get": "GET", "post": "POST", "getJSON": "GET"}


def _bindings(clause: str) -> dict:
    """`X, { a as b, c }` / `* as ns` -> {local: imported}."""
    out = {}
    clause = clause.strip()
    m = re.search(r"\{([^}]*)\}", clause)
    if m:
        for part in m.group(1).split(","):
            bits = part.replace("type ", " ").split()
            if bits:
                out[bits[-1]] = bits[0]
        clause = (clause[:m.start()] + clause[m.end():]).strip()
    for part in [p.strip() for p in clause.split(",") if p.strip()]:
        ns = re.match(rf"\*\s+as\s+({ID})$", part)
        if ns:
            out[ns.group(1)] = "*"
        elif re.match(rf"{ID}$", part):
            out[part] = "default"
    return out


def _expr_end(code: str, i: int) -> int:
    """End of an arrow expression body starting at i: `;` or newline at depth 0, or a closing bracket."""
    depth, n = 0, len(code)
    while i < n:
        c = code[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth < 0:
                return i
        elif depth == 0 and c in ";,":
            return i
        elif depth == 0 and c == "\n":
            nxt = code[i + 1:i + 200].lstrip()
            if not nxt[:1] or nxt[:1] not in ".?:&|+-*/":
                return i
        i += 1
    return n


def extract(rel, text, ctx):
    s = scan(text, "js")
    code = s.code
    mod = posixpath.splitext(rel)[0]
    mid = f"module:{rel}"
    lang = "ts" if rel.lower().endswith((".ts", ".tsx")) else "js"
    nlines = max(1, text.count("\n") + (0 if not text or text.endswith("\n") else 1))
    nodes = [make_node(id=mid, kind="module", name=posixpath.basename(rel), qname=rel, file=rel, line_start=1,
                       line_end=nlines, lang=lang)]
    edges, facts = [], []
    lit_at = {st.start: st for st in s.strings}
    braces = sorted((m.start(), 1 if m.group() == "{" else -1) for m in re.finditer(r"[{}]", code))
    pos = [b[0] for b in braces]
    cum, d = [], 0
    for _, v in braces:
        d += v
        cum.append(d)

    def depth(o):
        k = bisect.bisect_left(pos, o)
        return cum[k - 1] if k else 0

    decls = []  # (start, end, name)
    for m in _FUNC.finditer(code):
        close = match_paren(code, m.end() - 1)
        ob = code.find("{", close) if close >= 0 else -1
        if ob >= 0:
            decls.append((m.start(), match_brace(code, ob), m.group(1)))
    for m in _CLASS.finditer(code):
        decls.append((m.start(), match_brace(code, m.end() - 1), m.group(1)))
    for m in _ARROW.finditer(code):
        b = m.end()
        end = match_brace(code, b) if code.startswith("{", b) else _expr_end(code, b)
        decls.append((m.start(), end, m.group(1)))
    seen, ranges = set(), []
    for a, b, name in sorted(decls):
        if b < 0 or depth(a) != 0 or name in seen:
            continue
        seen.add(name)
        is_comp = name[:1].isupper() and _JSX.search(text, a, b + 1) is not None
        did = f"component:{rel}#{name}" if is_comp else f"function:{mod}.{name}"
        nodes.append(make_node(id=did, kind="component" if is_comp else "function", name=name,
                               qname=f"{mod}.{name}", file=rel, line_start=line_at(s, a),
                               line_end=line_at(s, max(a, b)), lang=lang))
        edges.append({"src": mid, "dst": did, "type": "contains", "confidence": "EXTRACTED",
                      "evidence": f"{rel}:{line_at(s, a)}"})
        ranges.append((a, b, did, is_comp))

    def owner(o, comp_only=False):
        best = None
        for a, b, did, is_comp in ranges:
            if a <= o <= b and (is_comp or not comp_only):
                best = did
        return best

    def fact(kind, frm, target, off, **extra):
        facts.append({"kind": kind, "from": frm, "target": target, "line": line_at(s, off), "extra": extra})

    def lit(o, allow_tpl=False):
        st = lit_at.get(o)
        if st is None or (code[o] == "`" and "${}" in st.value and not allow_tpl):
            return None
        return st.value

    for m in _IMPORT_FROM.finditer(code):
        p = lit(m.start(2))
        if p is not None:
            fact("import", mid, p, m.start(), bindings=_bindings(m.group(1)))
    for m in _IMPORT_BARE.finditer(code):
        p = lit(m.start(1))
        if p is not None:
            fact("import", mid, p, m.start(), side_effect=True, bindings={})
    for m in _IMPORT_CALL.finditer(code):
        p = lit(m.start(1))
        if p is not None:
            fact("import", mid, p, m.start(), dynamic=True, bindings={})
    for m in _EXPORT_FROM.finditer(code):
        p = lit(m.start(2))
        if p is not None:
            fact("import", mid, p, m.start(), reexport=True, bindings=_bindings(m.group(1)))
    for m in _RENDER.finditer(code):
        comp = owner(m.start(), comp_only=True)
        if comp:
            fact("render", comp, m.group(1), m.start())

    def http(off, verb, url_off):
        url = lit(url_off, allow_tpl=True)
        if url is None:
            return
        fact("http_call", owner(off) or mid, normalize_template(url), off, verb=verb,
             url=normalize_template(url), raw=url)

    def prop(open_idx, names):
        close = match_brace(code, open_idx)
        for name in names:
            pm = re.compile(_PROP.format(name)).search(code, open_idx, close if close > 0 else len(code))
            if pm:
                return pm.end()
        return None

    for m in _FETCH.finditer(code):
        verb = "GET"
        close = match_paren(code, code.find("(", m.start()))
        vm = re.compile(_PROP.format("method")).search(code, m.end(), close if close > 0 else len(code))
        if vm and lit(vm.end()):
            verb = lit(vm.end()).upper()
        http(m.start(), verb, m.end())
    for m in _AXIOS_VERB.finditer(code):
        http(m.start(), m.group(1).upper(), m.end())
    for rx, verb_keys in ((_AXIOS_CFG, ("method",)), (_AJAX, ("type", "method"))):
        for m in rx.finditer(code):
            u = prop(m.end() - 1, ("url",))
            v = prop(m.end() - 1, verb_keys)
            if u is not None:
                http(m.start(), (lit(v) or "GET").upper(), u)
    for m in _JQ.finditer(code):
        http(m.start(), _JQ_VERB[m.group(1)], m.end())
    facts.sort(key=lambda f: (f["line"], f["kind"], f["target"] or ""))
    return {"nodes": nodes, "edges": edges, "facts": facts}
