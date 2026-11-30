"""Comment/string scanner. `code` keeps offsets and newlines; comment text and string
contents are blanked to spaces (string delimiters stay). String literals are returned
with their full span [start, end) and raw inner text."""
import bisect
import re
from dataclasses import dataclass


@dataclass
class StrLit:
    start: int  # offset of the literal's first char (prefix or opening quote)
    end: int    # offset after the closing delimiter
    line: int   # 1-based line of `start`
    value: str  # raw text between the delimiters (template holes become ${})


@dataclass
class Scanned:
    code: str
    strings: list
    line_starts: list


_NOT_NL = re.compile(r"[^\n]")
_REGEX_PREV = set("(,=:[!&|?{};+-*%<>~^")
_REGEX_WORDS = {"return", "typeof", "case", "in", "of", "void", "delete", "throw", "new", "yield", "await"}


class _State:
    def __init__(self, text):
        self.text = text
        self.buf = list(text)
        self.strings = []
        self.line_starts = [0] + [m.end() for m in re.finditer("\n", text)]

    def blank(self, a, b):
        if b > a:
            self.buf[a:b] = _NOT_NL.sub(" ", self.text[a:b])

    def add(self, start, cstart, cend, end, value=None):
        line = bisect.bisect_right(self.line_starts, start)
        self.strings.append(StrLit(start, end, line, self.text[cstart:cend] if value is None else value))
        self.blank(cstart, cend)


def _skip_hole(text, j, n):
    """text[j] == '{'; return index after the matching '}' (skips simple quoted strings)."""
    depth = 0
    while j < n:
        c = text[j]
        if c in "\"'`":
            k = j + 1
            while k < n and text[k] != c and text[k] != "\n":
                k += 2 if text[k] == "\\" else 1
            j = k + 1
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return n


_CS_START = re.compile(r"//|/\*|[@$]{1,4}\"|\"|'")


def _scan_cs(s):
    text = s.text
    n, i = len(text), 0
    while True:
        m = _CS_START.search(text, i)
        if not m:
            return
        a, tok = m.start(), m.group()
        if tok == "//":
            j = text.find("\n", a)
            j = n if j < 0 else j
            s.blank(a, j)
            i = j
        elif tok == "/*":
            j = text.find("*/", a + 2)
            j = n if j < 0 else j + 2
            s.blank(a, j)
            i = j
        elif tok == "'":
            j = a + 2 if a + 1 < n and text[a + 1] == "\\" else a + 1
            k = text.find("'", j + 1, min(n, a + 12))
            if k < 0 or "\n" in text[a:k]:
                i = a + 1
                continue
            s.add(a, a + 1, k, k + 1)
            i = k + 1
        else:
            prefix, q = tok[:-1], m.end() - 1
            qn = 0
            while q + qn < n and text[q + qn] == '"':
                qn += 1
            if qn >= 3:  # raw string literal
                k = text.find('"' * qn, q + qn)
                k = n if k < 0 else k
                end = min(n, k + qn)
                s.add(a, q + qn, k, end)
                i = end
                continue
            verbatim, interp = "@" in prefix, "$" in prefix
            j = q + 1
            while j < n:
                c = text[j]
                if verbatim and c == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        j += 2
                        continue
                    break
                if not verbatim:
                    if c == "\\":
                        j += 2
                        continue
                    if c in '"\n':
                        break
                if interp and c == "{":
                    if j + 1 < n and text[j + 1] == "{":
                        j += 2
                        continue
                    j = _skip_hole(text, j, n)
                    continue
                j += 1
            j = min(j, n)
            end = j + 1 if j < n and text[j] == '"' else j
            value = text[q + 1:j].replace('""', '"') if verbatim else None
            s.add(a, q + 1, j, end, value)
            i = end


_JS_START = re.compile(r"//|/\*|[\"'`/]")


def _prev_significant(s, a):
    k = a - 1
    while k >= 0 and s.buf[k] in " \t\r\n":
        k -= 1
    if k < 0:
        return "", ""
    c = s.buf[k]
    word = ""
    if c.isalpha():
        e = k + 1
        while k >= 0 and (s.buf[k].isalnum() or s.buf[k] in "_$"):
            k -= 1
        word = "".join(s.buf[k + 1:e])
    return c, word


def _scan_js(s, less=False):
    text = s.text
    n, i = len(text), 0
    start_rx = re.compile(r"//|/\*|[\"']") if less else _JS_START
    while True:
        m = start_rx.search(text, i)
        if not m:
            return
        a, tok = m.start(), m.group()
        if tok == "//":
            j = text.find("\n", a)
            j = n if j < 0 else j
            s.blank(a, j)
            i = j
        elif tok == "/*":
            j = text.find("*/", a + 2)
            j = n if j < 0 else j + 2
            s.blank(a, j)
            i = j
        elif tok in "\"'":
            j = a + 1
            while j < n and text[j] != tok and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            j = min(j, n)
            end = j + 1 if j < n and text[j] == tok else j
            s.add(a, a + 1, j, end)
            i = end
        elif tok == "`":
            j, parts, seg = a + 1, [], a + 1
            while j < n and text[j] != "`":
                if text[j] == "\\":
                    j += 2
                elif text.startswith("${", j):
                    parts.append(text[seg:j] + "${}")
                    j = _skip_hole(text, j + 1, n)
                    seg = j
                else:
                    j += 1
            j = min(j, n)
            parts.append(text[seg:j])
            end = j + 1 if j < n else j
            s.add(a, a + 1, j, end, "".join(parts))
            i = end
        else:  # "/" : regex literal or division
            c, word = _prev_significant(s, a)
            if not (c == "" or c in _REGEX_PREV or word in _REGEX_WORDS):
                i = a + 1
                continue
            j, in_class = a + 1, False
            while j < n and text[j] != "\n":
                ch = text[j]
                if ch == "\\":
                    j += 2
                    continue
                if ch == "[":
                    in_class = True
                elif ch == "]":
                    in_class = False
                elif ch == "/" and not in_class:
                    break
                j += 1
            if j >= n or text[j] != "/":
                i = a + 1
                continue
            s.blank(a + 1, j)
            i = j + 1


def scan(text: str, mode: str) -> Scanned:
    """mode: 'cs', 'js' or 'less'."""
    s = _State(text)
    if mode == "cs":
        _scan_cs(s)
    elif mode == "js":
        _scan_js(s)
    elif mode == "less":
        _scan_js(s, less=True)
    else:
        raise ValueError(f"unknown scan mode: {mode}")
    return Scanned("".join(s.buf), s.strings, s.line_starts)


def line_at(scanned: Scanned, offset: int) -> int:
    return bisect.bisect_right(scanned.line_starts, offset)


_TPL_PARAM = re.compile(r"\$\{[^}]*\}|\{[^}]*\}")


def normalize_template(t: str) -> str:
    """Route/URL template normalisation shared by all resolvers: lowercase; strip leading `~`
    and query string; `{id:int}`, `{id}`, `${expr}` and numeric segments -> `{p}`; no trailing `/`."""
    t = (t or "").strip().lower().lstrip("~")
    t = t.split("?", 1)[0].split("#", 1)[0]
    t = _TPL_PARAM.sub("{p}", t)
    segs = ["{p}" if s.isdigit() else s for s in t.split("/") if s]
    return "/" + "/".join(segs)


_BRACES = re.compile(r"[{}]")
_PARENS = re.compile(r"[()]")


def _match(code, open_idx, rx, opener):
    depth = 0
    for m in rx.finditer(code, open_idx):
        if m.group() == opener:
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return m.start()
    return -1


def match_brace(code: str, open_idx: int) -> int:
    return _match(code, open_idx, _BRACES, "{")


def match_paren(code: str, open_idx: int) -> int:
    return _match(code, open_idx, _PARENS, "(")
