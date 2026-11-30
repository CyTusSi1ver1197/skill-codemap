"""The only module that writes files. Every write lands under <root>/.codemap/."""
import json
import os
import tempfile
from pathlib import Path


class UnsafeWriteError(Exception):
    pass


def codemap_dir(root) -> Path:
    return Path(root) / ".codemap"


def _target(root, rel) -> Path:
    rel = str(rel).replace("\\", "/")
    p = Path(rel)
    if not rel or p.is_absolute() or p.anchor or p.drive:
        raise UnsafeWriteError(f"absolute path not allowed: {rel!r}")
    base = codemap_dir(root).resolve()
    t = (base / p).resolve()
    if t == base or not t.is_relative_to(base):
        raise UnsafeWriteError(f"path escapes .codemap: {rel!r}")
    return t


def write_text(root, rel, text: str) -> Path:
    t = _target(root, rel)
    t.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=t.parent, prefix=".tmp-", suffix=".part")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, t)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return t


def write_json(root, rel, obj, compact: bool = False) -> Path:
    if compact:
        text = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    else:
        text = json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=2)
    return write_text(root, rel, text + "\n")


def read_json(root, rel, default=None):
    try:
        t = _target(root, rel)
        return json.loads(t.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError, UnsafeWriteError):
        return default
