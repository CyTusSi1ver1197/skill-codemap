"""Markdown extractor: one doc node per ATX heading section (+ preamble), link and mention facts."""
import posixpath
import re

from .model import make_node

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE = re.compile(r"^\s{0,3}(```|~~~)")
_LINK = re.compile(r"\[[^\]\n]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_TICK = re.compile(r"`([^`\n]+)`")
_WORD = re.compile(r"(?<![\w.])(?:[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)+|[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+)(?![\w.])")
_SYMBOL = re.compile(r"[A-Za-z_][\w.]*")


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def doc_subkind(rel: str) -> str:
    name = posixpath.basename(rel)
    if "/adr/" in "/" + rel.lower() or re.match(r"\d{4}-", name):
        return "adr"
    if name.lower() == "readme.md":
        return "readme"
    return "doc"


def extract(rel, text, ctx):
    lines = text.splitlines()
    n = max(1, len(lines))
    heads, in_fence = [], False  # (line, level, title)
    for i, ln in enumerate(lines, 1):
        if _FENCE.match(ln):
            in_fence = not in_fence
            continue
        m = None if in_fence else _HEADING.match(ln)
        if m:
            heads.append((i, len(m.group(1)), m.group(2)))
    sub = doc_subkind(rel)
    nodes, edges, sections, used = [], [], [], {}

    def add(did, name, a, b):
        nodes.append(make_node(id=did, kind="doc", subkind=sub, name=name, qname=did[4:], file=rel,
                               line_start=a, line_end=b, lang="md"))
        edges.append({"src": f"file:{rel}", "dst": did, "type": "contains", "confidence": "EXTRACTED",
                      "evidence": f"{rel}:{a}"})
        sections.append((a, did))

    first = heads[0][0] if heads else n + 1
    if any(ln.strip() for ln in lines[:first - 1]):
        add(f"doc:{rel}#", posixpath.basename(rel), 1, max(1, first - 1))
    for k, (line, level, title) in enumerate(heads):
        end = next((h[0] - 1 for h in heads[k + 1:] if h[1] <= level), n)
        slug = slugify(title)
        used[slug] = used.get(slug, 0) + 1
        if used[slug] > 1:
            slug = f"{slug}-{used[slug]}"
        add(f"doc:{rel}#{slug}", title[:120] or slug, line, end)

    def section(line):
        best = None
        for a, did in sections:
            if a <= line:
                best = did
        return best

    facts, seen, in_fence = [], set(), False
    for i, ln in enumerate(lines, 1):
        if _FENCE.match(ln):
            in_fence = not in_fence
            continue
        did = section(i)
        if in_fence or did is None:
            continue
        for m in _LINK.finditer(ln):
            url = m.group(1)
            if re.match(r"[a-z][a-z0-9+.-]*:", url, re.I) or url.startswith(("#", "/")):
                continue
            path = url.split("#", 1)[0].split("?", 1)[0]
            if path:
                facts.append({"kind": "link", "from": did, "target": path, "line": i, "extra": {}})
        plain = _LINK.sub(" ", ln)
        tokens = [t for m in _TICK.finditer(plain) for t in _SYMBOL.findall(m.group(1))[:1]]
        tokens += _WORD.findall(_TICK.sub(" ", plain))
        for t in tokens:
            t = t.strip(".")
            if len(t) >= 4 and (did, t) not in seen:
                seen.add((did, t))
                facts.append({"kind": "mention", "from": did, "target": t, "line": i, "extra": {}})
    return {"nodes": nodes, "edges": edges, "facts": facts}
