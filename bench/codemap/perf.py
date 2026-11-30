"""In-process build / --update timing for codemap (bench only).

python bench/codemap/perf.py --repo DIR

Runs `codemap.py build`, appends a method to one C# file, runs `build --update`, and prints
build_s, update_s, files, nodes, edges and peak memory. Timings run without tracemalloc (it slows Python 2-3x);
peak memory comes from one extra traced `build --update`. Writes only DIR/.codemap and the one file.
"""
import argparse
import contextlib
import io
import json
import sys
import time
import tracemalloc
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "codemap-build" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import codemap  # noqa: E402


def timed(argv):
    t0 = time.perf_counter()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        rc = codemap.main(argv)
    if rc != 0:
        raise SystemExit(f"perf: codemap {' '.join(argv)} exited {rc}")
    return round(time.perf_counter() - t0, 2)


def touch_one(root: Path) -> str:
    p = next(p for p in sorted(root.rglob("*Repository.cs")) if ".codemap" not in p.parts)
    text = p.read_text(encoding="utf-8")
    cut = text.rstrip().rfind("}")
    p.write_text(text[:cut] + "    public int PerfProbe() => 42;\n}\n", encoding="utf-8", newline="\n")
    return p.relative_to(root).as_posix()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", required=True)
    a = ap.parse_args(argv)
    root = Path(a.repo).resolve()
    build_s = timed(["build", "--root", str(root)])
    changed = touch_one(root)
    update_s = timed(["build", "--update", "--root", str(root)])
    s = json.loads((root / ".codemap" / "graph.json").read_text(encoding="utf-8"))["stats"]
    tracemalloc.start()
    timed(["build", "--update", "--root", str(root)])
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    print(f"build_s={build_s}")
    print(f"update_s={update_s}")
    print(f"files={s['files']} nodes={s['nodes']} edges={s['edges']} reextracted={s['reextracted']}")
    print(f"peak_mem_mb={peak / 1e6:.1f} (traced --update run)")
    print(f"changed={changed}")
    ok = build_s < 300 and update_s < 30
    print("PASS" if ok else "FAIL", "(limits: build_s < 300, update_s < 30)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
