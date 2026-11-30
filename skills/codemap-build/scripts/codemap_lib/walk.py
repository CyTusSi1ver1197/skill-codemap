"""File discovery: ignore rules, secret list, generated files, size cap. Never opens a source file."""
import os
import stat
from collections import Counter
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from .gitignore import IgnoreRules

SKIP_DIRS = {".git", ".vs", ".idea", ".vscode", "bin", "obj", "node_modules", "packages", "dist", "build",
             "out", "coverage", ".codemap", "__pycache__", ".venv", "venv"}
SKIP_REL_DIRS = ("wwwroot/lib",)
SECRET_GLOBS = [".env", ".env.*", "*.pfx", "*.p12", "*.key", "*.pem", "*.snk", "secrets.json",
                "*.publishsettings", "id_rsa*"]
GENERATED_GLOBS = ["*.min.js", "*.map", "*.bundle.js", "*.g.cs", "*.g.i.cs", "*.designer.cs", "*.assemblyinfo.cs"]
MAX_SIZE = 2_000_000
EXT_LANG = {".cs": "cs", ".cshtml": "cshtml", ".js": "js", ".jsx": "js", ".mjs": "js", ".cjs": "js",
            ".ts": "ts", ".tsx": "ts", ".less": "less", ".py": "py", ".md": "md", ".csproj": "csproj"}


@dataclass
class SourceFile:
    rel: str
    lang: str
    size: int


def _any(name: str, globs) -> bool:
    return any(fnmatchcase(name, g) for g in globs)


def detect_lang(name: str):
    low = name.lower()
    if low.endswith(".json") and (low.startswith("appsettings") or low.startswith("ocelot")):
        return "config"
    if low.startswith("docker-compose") and low.endswith((".yml", ".yaml")):
        return "compose"
    if fnmatchcase(low, "webpack*.config.js"):
        return "webpack"
    if low.endswith(".d.ts"):
        return None
    return EXT_LANG.get(os.path.splitext(low)[1])


def is_secret(name: str) -> bool:
    return _any(name.lower(), SECRET_GLOBS)


def _is_link(entry) -> bool:
    if entry.is_symlink():
        return True
    try:
        attrs = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    except OSError:
        return True
    return bool(attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)  # Windows junctions


def walk(root: Path, cfg: dict, extra_excludes=()):
    """Return (files sorted by rel, skipped counts by reason)."""
    root = Path(root)
    excludes = list(cfg.get("exclude", [])) + list(extra_excludes)
    rules = IgnoreRules.load(root, extra=excludes, skip_dirs=SKIP_DIRS)
    files, skipped = [], Counter()
    stack = [""]
    while stack:
        rd = stack.pop()
        try:
            it = os.scandir(root / rd if rd else root)
        except OSError:
            skipped["unreadable"] += 1
            continue
        with it:
            for e in it:
                rel = f"{rd}/{e.name}" if rd else e.name
                if _is_link(e):
                    skipped["link"] += 1
                    continue
                if e.is_dir(follow_symlinks=False):
                    if e.name == ".codemap" and not rd:
                        continue  # own output; not counted, so stats stay deterministic
                    if e.name.lower() in SKIP_DIRS or rel.lower().endswith(SKIP_REL_DIRS):
                        skipped["skip_dir"] += 1
                    elif rules.ignored(rel, True, check_parents=False):
                        skipped["ignored"] += 1
                    else:
                        stack.append(rel)
                    continue
                if not e.is_file(follow_symlinks=False):
                    continue
                low = e.name.lower()
                if _any(low, SECRET_GLOBS):
                    skipped["secret"] += 1
                elif rules.ignored(rel, False, check_parents=False):
                    skipped["ignored"] += 1
                elif _any(low, GENERATED_GLOBS):
                    skipped["generated"] += 1
                elif not (lang := detect_lang(e.name)):
                    skipped["unsupported"] += 1
                else:
                    size = e.stat(follow_symlinks=False).st_size
                    if size > MAX_SIZE:
                        skipped["too_large"] += 1
                    else:
                        files.append(SourceFile(rel, lang, size))
    files.sort(key=lambda f: f.rel)
    return files, dict(sorted(skipped.items()))
