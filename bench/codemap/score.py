"""Score codemap benchmark results: condition A (no map) vs B (map).

python bench/codemap/score.py results.csv [more.csv ...] [--min-reduction 25]

Rows are paired by (repo, commit, model, task_id); repeated runs pair in file order.
PASS when success rate B >= A and the median token reduction (input+output tokens, or lines_read when tokens are
blank) over pairs where both succeeded is >= --min-reduction percent. Exit 0 PASS, 1 FAIL, 2 bad input.
"""
import argparse
import csv
import statistics
import sys

COLUMNS = ["run_id", "date", "tool", "model", "repo", "commit", "task_id", "condition", "success", "tool_calls",
           "files_opened", "lines_read", "input_tokens", "output_tokens", "seconds", "notes"]
TRUE = {"1", "true", "yes", "y", "pass", "ok"}


def num(v):
    v = "" if v is None else str(v).strip()
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        return None


def tokens(r):
    i, o = num(r.get("input_tokens")), num(r.get("output_tokens"))
    return None if i is None or o is None else i + o


def reduction(a, b):
    """Percent reduction from a to b, or None when it cannot be computed."""
    if a is None or b is None or a <= 0:
        return None
    return (a - b) / a * 100


def load(paths):
    rows = []
    for p in paths:
        with open(p, newline="", encoding="utf-8-sig") as f:
            rd = csv.DictReader(f)
            missing = [c for c in ("repo", "commit", "model", "task_id", "condition", "success") if c not in (rd.fieldnames or [])]
            if missing:
                raise ValueError(f"{p}: missing columns {missing}")
            rows += list(rd)
    return rows


def score(rows, min_reduction=25.0):
    by = {}
    for r in rows:
        cond = (r.get("condition") or "").strip().upper()
        if cond in ("A", "B"):
            r["_ok"] = (r.get("success") or "").strip().lower() in TRUE
            key = tuple((r.get(k) or "").strip() for k in ("repo", "commit", "model", "task_id"))
            by.setdefault(key, {"A": [], "B": []})[cond].append(r)
    rate = {}
    for c in ("A", "B"):
        rs = [r for v in by.values() for r in v[c]]
        rate[c] = (sum(r["_ok"] for r in rs) / len(rs)) if rs else 0.0
    red = {"tokens": [], "tool_calls": [], "seconds": []}
    basis = set()
    pairs = 0
    for key in sorted(by):
        for a, b in zip(by[key]["A"], by[key]["B"]):
            pairs += 1
            if not (a["_ok"] and b["_ok"]):
                continue
            ta, tb = tokens(a), tokens(b)
            if ta is not None and tb is not None:
                basis.add("tokens")
            else:
                ta, tb = num(a.get("lines_read")), num(b.get("lines_read"))
                basis.add("lines_read")
            for name, x, y in (("tokens", ta, tb), ("tool_calls", num(a.get("tool_calls")), num(b.get("tool_calls"))),
                               ("seconds", num(a.get("seconds")), num(b.get("seconds")))):
                v = reduction(x, y)
                if v is not None:
                    red[name].append(v)
    med = {k: (statistics.median(v) if v else None) for k, v in red.items()}
    ok = med["tokens"] is not None and med["tokens"] >= min_reduction and rate["B"] >= rate["A"]
    return {"pairs": pairs, "both_ok": len(red["tokens"]), "rate": rate, "median": med,
            "basis": "+".join(sorted(basis)) or "-", "pass": ok}


def fmt(v):
    return "n/a" if v is None else f"{v:.1f}%"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("csv", nargs="+")
    ap.add_argument("--min-reduction", type=float, default=25.0)
    a = ap.parse_args(argv)
    try:
        s = score(load(a.csv), a.min_reduction)
    except (OSError, ValueError) as e:
        print(f"score: {e}", file=sys.stderr)
        return 2
    print(f"pairs: {s['pairs']}  both succeeded: {s['both_ok']}")
    print(f"success A: {s['rate']['A'] * 100:.1f}%  success B: {s['rate']['B'] * 100:.1f}%")
    print(f"median reduction tokens ({s['basis']}): {fmt(s['median']['tokens'])}")
    print(f"median reduction tool_calls: {fmt(s['median']['tool_calls'])}")
    print(f"median reduction seconds: {fmt(s['median']['seconds'])}")
    print(f"{'PASS' if s['pass'] else 'FAIL'} (thresholds: reduction >= {a.min_reduction:g}%, success B >= A)")
    return 0 if s["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
