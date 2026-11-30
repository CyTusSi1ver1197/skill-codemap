"""Optional user config: <root>/.codemap/config.json."""
import copy
import json
import sys
from pathlib import Path

DEFAULTS = {"exclude": [], "services": {}, "layers": {}, "exclude_hubs": [], "resolution": 1.0, "node_limit": 5000}


def load_config(root) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    path = Path(root) / ".codemap" / "config.json"
    if not path.is_file():
        return cfg
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        if not isinstance(data, dict):
            raise ValueError("not an object")
    except ValueError:
        print("codemap: warning: .codemap/config.json is invalid; using defaults", file=sys.stderr)
        return cfg
    for key in DEFAULTS:
        if key in data and isinstance(data[key], type(DEFAULTS[key])):
            cfg[key] = data[key]
        elif key == "resolution" and isinstance(data.get(key), int):
            cfg[key] = float(data[key])
    return cfg
