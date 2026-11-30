"""Home benchmark runner: Claude Code `claude -p` per task x condition (bench only; uses subprocess and network).

python bench/codemap/run_claude_code.py --repo-a CLONE_A --repo-b CLONE_B --tasks bench/codemap/tasks.md \
    --out bench/codemap/results-home.csv --model <name> [--repeat 1] [--timeout 900]

Clone A: no .codemap/ and no codemap skills. Clone B: .codemap/ built (structure + semantic pass),
.claude/skills/codemap-query installed and the suggested instruction line in CLAUDE.md. See RUNBOOK.md.
"""
import argparse
import csv
import datetime as dt
import json
import re
import subprocess
import sys
import time
from pathlib import Path

COLUMNS = ["run_id", "date", "tool", "model", "repo", "commit", "task_id", "condition", "success", "tool_calls",
           "files_opened", "lines_read", "input_tokens", "output_tokens", "seconds", "notes"]
DEFAULT_TOOLS = "Read,Grep,Glob,Bash(python -I:*)"


def parse_tasks(path):
    """`## <id>` sections with `- kind:`, `- prompt:`, `- expected: <path> :: <symbol>` lines."""
    tasks, cur = [], None
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        m = re.match(r"^##\s+(T\d+)\b", line)
        if m:
            cur = {"id": m.group(1)}
            tasks.append(cur)
            continue
        m = re.match(r"^-\s+(kind|prompt|expected):\s*(.*)$", line)
        if cur is not None and m:
            cur[m.group(1)] = m.group(2).strip()
    for t in tasks:
        path_part = t.get("expected", "").split("::")[0].strip().strip("`")
        t["expected_path"] = path_part.replace("\\", "/")
    return tasks


def parse_result(stdout):
    """Map `claude -p --output-format json` output to CSV fields. Tolerates a JSON array of events."""
    data = json.loads(stdout)
    if isinstance(data, list):  # stream-style array: take the final result event
        data = next((d for d in reversed(data) if isinstance(d, dict) and d.get("type") == "result"), {})
    u = data.get("usage") or {}
    inp = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    return {"text": str(data.get("result") or ""), "tool_calls": data.get("num_turns"),
            "input_tokens": inp if u else "", "output_tokens": u.get("output_tokens", ""),
            "seconds": round((data.get("duration_ms") or 0) / 1000, 1), "is_error": bool(data.get("is_error"))}


def found(expected_path, text):
    if not expected_path or expected_path.startswith("<"):
        return False
    return expected_path in text.replace("\\", "/")


def commit_of(repo):
    try:
        return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def run_one(cwd, prompt, model, tools, timeout):
    cmd = ["claude", "-p", prompt, "--output-format", "json", "--model", model, "--allowedTools", tools]
    t0 = time.perf_counter()
    r = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout)
    wall = round(time.perf_counter() - t0, 1)
    if r.returncode != 0 and not r.stdout.strip():
        raise RuntimeError(f"claude exited {r.returncode}: {r.stderr.strip()[:300]}")
    res = parse_result(r.stdout)
    res["seconds"] = res["seconds"] or wall
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo-a", required=True)
    ap.add_argument("--repo-b", required=True)
    ap.add_argument("--tasks", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--repo-name", help="repo label in the CSV (default: folder name of --repo-a)")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--allowed-tools", default=DEFAULT_TOOLS)
    a = ap.parse_args(argv)
    clones = {"A": Path(a.repo_a).resolve(), "B": Path(a.repo_b).resolve()}
    if (clones["A"] / ".codemap").exists():
        print("run: clone A must not contain .codemap/", file=sys.stderr)
        return 2
    if not (clones["B"] / ".codemap" / "graph.json").is_file():
        print("run: clone B has no .codemap/graph.json; build the map first", file=sys.stderr)
        return 2
    tasks = parse_tasks(a.tasks)
    unfilled = [t["id"] for t in tasks if not t.get("expected_path") or t["expected_path"].startswith("<")]
    if not tasks or unfilled:
        print(f"run: fill `expected` in {a.tasks} first (missing: {', '.join(unfilled) or 'all'})", file=sys.stderr)
        return 2
    commit = commit_of(clones["A"])
    if commit != commit_of(clones["B"]):
        print("run: clones A and B are at different commits", file=sys.stderr)
        return 2
    repo = a.repo_name or clones["A"].name
    out = Path(a.out)
    new = not out.exists()
    run_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    with open(out, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        if new:
            w.writeheader()
        for rep in range(a.repeat):
            for t in tasks:
                for cond in ("A", "B"):  # ponytail: fixed A-then-B order; alternate if cache warm-up skews results
                    row = {"run_id": f"{run_id}-{rep}", "date": dt.date.today().isoformat(), "tool": "claude-code",
                           "model": a.model, "repo": repo, "commit": commit, "task_id": t["id"], "condition": cond}
                    try:
                        res = run_one(clones[cond], t["prompt"], a.model, a.allowed_tools, a.timeout)
                        ok = found(t["expected_path"], res["text"]) and not res["is_error"]
                        row.update(success=int(ok), tool_calls=res["tool_calls"], input_tokens=res["input_tokens"],
                                   output_tokens=res["output_tokens"], seconds=res["seconds"],
                                   notes="error" if res["is_error"] else "")
                    except (RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
                        row.update(success=0, notes=f"{type(e).__name__}: {str(e)[:120]}")
                    w.writerow(row)
                    f.flush()
                    print(f"{t['id']} {cond} success={row['success']} tokens={row.get('input_tokens', '')}"
                          f"+{row.get('output_tokens', '')} turns={row.get('tool_calls', '')}")
    print(f"run: wrote {out}; next: python bench/codemap/score.py {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
