"""Minimal .gitignore / .codemapignore matcher (standard library only)."""
import os
import re
from pathlib import Path

_FLAGS = re.IGNORECASE if os.name == "nt" else 0


def _translate(pat: str) -> str:
    """Translate one gitignore glob (no leading/trailing slash) to a regex."""
    out, i, n = [], 0, len(pat)
    while i < n:
        c = pat[i]
        if c == "*":
            if pat.startswith("**/", i):
                out.append("(?:.*/)?")
                i += 3
                continue
            if pat.startswith("**", i):
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            j = pat.find("]", i + 2)
            if j < 0:
                out.append(re.escape(c))
            else:
                body = pat[i + 1:j].replace("\\", "\\\\")
                if body.startswith("!"):
                    body = "^" + body[1:]
                out.append("[" + body + "]")
                i = j + 1
                continue
        elif c == "\\" and i + 1 < n:
            out.append(re.escape(pat[i + 1]))
            i += 2
            continue
        else:
            out.append(re.escape(c))
        i += 1
    return "".join(out)


def _compile(line: str, base: str):
    line = line.rstrip("\r\n").rstrip(" ")
    if not line or line.startswith("#"):
        return None
    neg = line.startswith("!")
    if neg:
        line = line[1:]
    if line.startswith("\\"):
        line = line[1:]
    dir_only = line.endswith("/")
    line = line.rstrip("/")
    if not line:
        return None
    anchored = "/" in line
    rx = _translate(line.lstrip("/"))
    if not anchored:
        rx = "(?:.*/)?" + rx
    return (base, re.compile(rx, _FLAGS), neg, dir_only)


class IgnoreRules:
    def __init__(self):
        self.rules = []  # (base_dir_rel, regex, negate, dir_only); last match wins

    def add(self, patterns, base: str = ""):
        for p in patterns:
            r = _compile(p, base)
            if r:
                self.rules.append(r)

    @classmethod
    def load(cls, root: Path, names=(".gitignore", ".codemapignore"), extra=(), skip_dirs=()):
        """Collect pattern files at the root and in subdirectories (each relative to its own folder)."""
        self = cls()
        root = Path(root)
        skip = {s.lower() for s in skip_dirs}
        for dirpath, dirnames, filenames in os.walk(root):
            rel = Path(dirpath).relative_to(root).as_posix()
            rel = "" if rel == "." else rel
            for name in names:
                if name in filenames:
                    try:
                        text = (Path(dirpath) / name).read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        continue
                    self.add(text.splitlines(), rel)
            keep = []
            for d in sorted(dirnames):
                drel = f"{rel}/{d}" if rel else d
                if d.lower() in skip or self.ignored(drel, True, check_parents=False):
                    continue
                keep.append(d)
            dirnames[:] = keep
        self.add(extra, "")
        return self

    def _match(self, rel: str, is_dir: bool) -> bool:
        result = False
        for base, rx, neg, dir_only in self.rules:
            if dir_only and not is_dir:
                continue
            if base:
                if not rel.startswith(base + "/"):
                    continue
                sub = rel[len(base) + 1:]
            else:
                sub = rel
            if rx.fullmatch(sub):
                result = not neg
        return result

    def ignored(self, rel: str, is_dir: bool = False, check_parents: bool = True) -> bool:
        rel = rel.replace("\\", "/").strip("/")
        if check_parents:
            parts = rel.split("/")
            for k in range(1, len(parts)):
                if self._match("/".join(parts[:k]), True):
                    return True
        return self._match(rel, is_dir)
