"""bench/codemap/score.py and the runner's parsers on synthetic data (F1-S06 DC-4)."""
import contextlib
import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
BENCH = HERE.parents[1] / "bench" / "codemap"
sys.path.insert(0, str(BENCH))

import run_claude_code  # noqa: E402
import score  # noqa: E402


def row(task, cond, ok, inp="", out="", lines="", calls="", secs="", model="m1"):
    return {"run_id": "r1", "date": "2026-11-30", "tool": "claude-code", "model": model, "repo": "shop",
            "commit": "abc", "task_id": task, "condition": cond, "success": ok, "tool_calls": calls,
            "files_opened": "", "lines_read": lines, "input_tokens": inp, "output_tokens": out, "seconds": secs,
            "notes": ""}


class ScoreTests(unittest.TestCase):
    def run_score(self, rows, *extra):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "r.csv"
            with open(p, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=score.COLUMNS)
                w.writeheader()
                w.writerows(rows)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = score.main([str(p), *extra])
        return rc, buf.getvalue()

    def test_pass_with_token_medians(self):
        rows = [
            row("T1", "A", "1", 1000, 0, calls=10, secs=100), row("T1", "B", "1", 500, 0, calls=5, secs=50),    # 50 %
            row("T2", "A", "1", 900, 100, calls=8, secs=80), row("T2", "B", "1", 700, 100, calls=8, secs=40),  # 20 %
            row("T3", "A", "1", 2000, 0, calls=4, secs=10), row("T3", "B", "1", 800, 0, calls=2, secs=10),     # 60 %
            row("T4", "A", "0", 5000, 0), row("T4", "B", "1", 100, 0),  # A failed: not a pair for medians
        ]
        s = score.score([dict(r) for r in rows])
        self.assertEqual(s["pairs"], 4)
        self.assertEqual(s["both_ok"], 3)
        self.assertAlmostEqual(s["median"]["tokens"], 50.0)
        self.assertAlmostEqual(s["median"]["tool_calls"], 50.0)
        self.assertAlmostEqual(s["median"]["seconds"], 50.0)
        self.assertEqual((s["rate"]["A"], s["rate"]["B"]), (0.75, 1.0))
        rc, out = self.run_score(rows)
        self.assertEqual(rc, 0)
        self.assertIn("PASS", out)
        self.assertIn("median reduction tokens (tokens): 50.0%", out)

    def test_fail_on_low_reduction(self):
        rows = [row("T1", "A", "1", 1000, 0), row("T1", "B", "1", 900, 0)]
        rc, out = self.run_score(rows)
        self.assertEqual(rc, 1)
        self.assertIn("FAIL", out)
        self.assertEqual(self.run_score(rows, "--min-reduction", "10")[0], 0)

    def test_fail_when_map_loses_success(self):
        rows = [row("T1", "A", "1", 1000, 0), row("T1", "B", "1", 100, 0),
                row("T2", "A", "1", 1000, 0), row("T2", "B", "0", 100, 0)]
        rc, out = self.run_score(rows)
        self.assertEqual(rc, 1)
        self.assertIn("success A: 100.0%  success B: 50.0%", out)

    def test_lines_read_fallback_and_pairing_key(self):
        rows = [row("T1", "A", "yes", lines=400), row("T1", "B", "yes", lines=100),        # 75 %
                row("T2", "A", "true", lines=300), row("T2", "B", "true", lines=200),      # 33.3 %
                row("T1", "B", "1", lines=1, model="other")]                                # unpaired model
        s = score.score([dict(r) for r in rows])
        self.assertEqual(s["basis"], "lines_read")
        self.assertEqual(s["pairs"], 2)
        self.assertAlmostEqual(s["median"]["tokens"], (75.0 + 100 / 3) / 2)

    def test_bad_csv(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.csv"
            p.write_text("a,b\n1,2\n", encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(score.main([str(p)]), 2)

    def test_template_header(self):
        header = (BENCH / "results-template.csv").read_text(encoding="utf-8").strip()
        self.assertEqual(header.split(","), score.COLUMNS)
        self.assertEqual(run_claude_code.COLUMNS, score.COLUMNS)


class RunnerParsers(unittest.TestCase):
    def test_tasks_md(self):
        tasks = run_claude_code.parse_tasks(BENCH / "tasks.md")
        self.assertEqual([t["id"] for t in tasks], [f"T{i}" for i in range(1, 11)])
        for t in tasks:
            self.assertTrue(t.get("prompt") and t.get("kind") and t.get("expected"), t)

    def test_parse_claude_json(self):
        out = json.dumps({"type": "result", "is_error": False, "num_turns": 7, "duration_ms": 12340,
                          "result": "It is in src\\Ordering.Api\\Controllers\\OrdersController.cs (Create).",
                          "usage": {"input_tokens": 100, "cache_read_input_tokens": 900,
                                    "cache_creation_input_tokens": 0, "output_tokens": 50}})
        r = run_claude_code.parse_result(out)
        self.assertEqual((r["tool_calls"], r["input_tokens"], r["output_tokens"], r["seconds"]), (7, 1000, 50, 12.3))
        self.assertTrue(run_claude_code.found("src/Ordering.Api/Controllers/OrdersController.cs", r["text"]))
        self.assertFalse(run_claude_code.found("src/Basket.Api/BasketController.cs", r["text"]))
        self.assertFalse(run_claude_code.found("<path/to/Controller.cs>", r["text"]))


if __name__ == "__main__":
    unittest.main()
