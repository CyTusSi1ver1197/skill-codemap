"""Per-file extraction cache: .codemap/cache/files.json = {rel: {sha256, size, extractor, result}}."""
import hashlib

from . import safe_io

REL = "cache/files.json"


def load(root) -> dict:
    data = safe_io.read_json(root, REL, {})
    return data if isinstance(data, dict) else {}


def save(root, data: dict):
    safe_io.write_json(root, REL, data, compact=True)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()
