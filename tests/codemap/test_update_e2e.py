"""build --update end to end, status and suggest-instructions (F1-S04)."""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[1] / "skills" / "codemap-build" / "scripts"
FIXTURE = HERE / "fixtures" / "shop"
sys.path.insert(0, str(SCRIPTS))

import codemap  # noqa: E402

REPO = "src/Services/Ordering/Ordering.Infrastructure/OrderRepository.cs"
BASKET_PROGRAM = "src/Services/Basket/Basket.Api/Program.cs"


def run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        rc = codemap.main(list(argv))
    return rc, out.getvalue()


def listing(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


class UpdateE2E(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "shop"
        shutil.copytree(FIXTURE, self.root)

    def tearDown(self):
        self._tmp.cleanup()

    def build(self, *extra):
        rc, _ = run("build", "--root", str(self.root), *extra)
        self.assertEqual(rc, 0)
        return json.loads((self.root / ".codemap" / "graph.json").read_text(encoding="utf-8"))

    def test_update(self):
        g1 = self.build()
        files = {}
        for n in g1["nodes"]:
            files.setdefault(n["community"], set()).add(n["file"])
        untouched = {c["key"] for c in g1["communities"] if REPO not in files[c["id"]]}
        self.assertTrue(untouched)

        p = self.root / REPO
        text = p.read_text(encoding="utf-8")
        cut = text.rstrip().rfind("}")
        p.write_text(text[:cut] + "\n    public int Count() => _orders.Count;\n}\n", encoding="utf-8")
        rc, out = run("status", "--root", str(self.root))
        self.assertEqual(rc, 0)
        self.assertIn("stale files: 1", out)
        self.assertNotIn("stale communities: 0", out)

        g2 = self.build("--update")
        self.assertEqual(g2["stats"]["reextracted"], 1)
        self.assertIn("method:Ordering.Infrastructure.OrderRepository.Count", {n["id"] for n in g2["nodes"]})
        self.assertLessEqual(untouched, {c["key"] for c in g2["communities"]})
        rc, out = run("status", "--root", str(self.root))
        self.assertIn("stale communities: 0", out)

        (self.root / BASKET_PROGRAM).unlink()
        g3 = self.build("--update")
        self.assertFalse([n["id"] for n in g3["nodes"] if n["file"] == BASKET_PROGRAM])
        self.assertTrue((self.root / ".codemap" / "CODEMAP_REPORT.md").is_file())

    def test_suggest_instructions(self):
        before = listing(self.root)
        rc, out = run("suggest-instructions", "--root", str(self.root))
        self.assertEqual(rc, 0)
        lines = out.strip().split("\n")
        self.assertEqual(len(lines), 1)
        self.assertIn("codemap_query.py", lines[0])
        self.assertTrue(lines[0].startswith("Before searching or reading code, run: python -I "))
        self.assertEqual(listing(self.root), before)

    def test_commands_without_graph(self):
        self.assertEqual(run("report", "--root", str(self.root))[0], 5)
        self.assertEqual(run("status", "--root", str(self.root))[0], 5)


if __name__ == "__main__":
    unittest.main()
