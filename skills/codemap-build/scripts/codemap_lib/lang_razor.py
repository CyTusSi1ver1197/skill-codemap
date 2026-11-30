"""Razor (.cshtml) extractor: one view node per file; facts for model, layout, partials,
view components, sections and asset loads. Uses `re` on the raw text (Razor mixes HTML and C#)."""
import bisect
import posixpath
import re

from .model import make_node

_MODEL = re.compile(r"^[ \t]*@model[ \t]+([\w.<>,\[\]? ]+?)[ \t]*\r?$", re.M)
_LAYOUT = re.compile(r"\bLayout\s*=\s*(?:\"([^\"\n]*)\"|(null)\b)")
_PARTIAL = re.compile(r"\bHtml\.(?:Partial|PartialAsync|RenderPartial|RenderPartialAsync)\s*\(\s*\"([^\"\n]+)\"")
_PARTIAL_TAG = re.compile(r"<partial\b[^>]*?\bname\s*=\s*[\"']([^\"'\n]+)[\"']", re.I)
_VC = re.compile(r"\bComponent\.InvokeAsync\s*\(\s*\"([^\"\n]+)\"")
_VC_TAG = re.compile(r"<vc:([a-z0-9-]+)", re.I)
_SECTION = re.compile(r"@RenderSection(?:Async)?\s*\(\s*\"([^\"\n]+)\"|@section\s+(\w+)")
_SCRIPT = re.compile(r"<script\b[^>]*?\bsrc\s*=\s*[\"']([^\"'\n]+)[\"']", re.I)
_LINK = re.compile(r"<link\b[^>]*>", re.I)
_REL_CSS = re.compile(r"\brel\s*=\s*[\"']stylesheet[\"']", re.I)
_HREF = re.compile(r"\bhref\s*=\s*[\"']([^\"'\n]+)[\"']", re.I)


def subkind(rel: str) -> str:
    name = posixpath.basename(rel)
    if name.startswith("_Layout"):
        return "layout"
    if name.startswith("_"):
        return "partial"
    if re.search(r"(^|/)Components/[^/]+/[^/]+$", rel):
        return "viewcomponent"
    return "page"


def extract(rel, text, ctx):
    vid = f"view:{rel}"
    starts = [0] + [m.end() for m in re.finditer("\n", text)]
    nlines = max(1, text.count("\n") + (0 if not text or text.endswith("\n") else 1))
    stem = posixpath.basename(rel).rsplit(".", 1)[0]
    viewstart = stem.lower() == "_viewstart"
    facts = []

    def fact(fkind, target, off, **extra):
        facts.append({"kind": fkind, "from": vid, "target": target, "line": bisect.bisect_right(starts, off),
                      "extra": extra})

    for m in _MODEL.finditer(text):
        fact("model", m.group(1).strip(), m.start(1))
    for m in _LAYOUT.finditer(text):
        target = None if m.group(2) else m.group(1)
        if viewstart:
            fact("default_layout", target, m.start(), folder=posixpath.dirname(rel))
        else:
            fact("layout", target, m.start())
    for rx in (_PARTIAL, _PARTIAL_TAG):
        for m in rx.finditer(text):
            fact("render_partial", m.group(1), m.start(1))
    for m in _VC.finditer(text):
        fact("render_vc", m.group(1), m.start(1))
    for m in _VC_TAG.finditer(text):
        fact("render_vc", "".join(p[:1].upper() + p[1:] for p in m.group(1).split("-") if p), m.start(1))
    for m in _SECTION.finditer(text):
        fact("section", m.group(1) or m.group(2), m.start(), defines=m.group(2) is not None)
    for m in _SCRIPT.finditer(text):
        fact("load_asset", m.group(1), m.start(1), kind="js")
    for m in _LINK.finditer(text):
        h = _HREF.search(m.group())
        if h and _REL_CSS.search(m.group()):
            fact("load_asset", h.group(1), m.start() + h.start(1), kind="css")
    facts.sort(key=lambda f: (f["line"], f["kind"], f["target"] or ""))
    node = make_node(id=vid, kind="view", subkind=subkind(rel), name=stem, qname=rel, file=rel,
                     line_start=1, line_end=nlines, lang="cshtml")
    return {"nodes": [node], "edges": [], "facts": facts}
