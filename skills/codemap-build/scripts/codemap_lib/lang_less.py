"""LESS extractor: stylesheet node + @import facts (quoted or url(...))."""
import re

from .model import make_node
from .textutil import line_at, scan

_IMPORT = re.compile(r"@import\s*(?:\(([^)]*)\)\s*)?(?:(['\"])|url\(\s*(['\"]?))")


def extract(rel, text, ctx):
    s = scan(text, "less")
    lit = {st.start: st for st in s.strings}
    nlines = max(1, text.count("\n") + (0 if not text or text.endswith("\n") else 1))
    sid = f"stylesheet:{rel}"
    facts = []
    for m in _IMPORT.finditer(s.code):
        q = m.start(2) if m.group(2) else (m.start(3) if m.group(3) else None)
        if q is not None:
            st = lit.get(q)
            path = st.value if st else None
        else:  # unquoted url(path)
            close = s.code.find(")", m.end())
            path = text[m.end():close].strip() if close > 0 else None
        if path:
            opts = [o.strip() for o in (m.group(1) or "").split(",") if o.strip()]
            facts.append({"kind": "less_import", "from": sid, "target": path, "line": line_at(s, m.start()),
                          "extra": {"options": opts}})
    node = make_node(id=sid, kind="stylesheet", name=rel.rsplit("/", 1)[-1], qname=rel, file=rel, line_start=1,
                     line_end=nlines, lang="less")
    return {"nodes": [node], "edges": [], "facts": facts}
