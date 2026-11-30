import ast
import contextlib
import io
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "skills" / "codemap-query" / "scripts"))
import codemap_query  # noqa: E402

FIXTURE = HERE / "fixtures" / "graph_small.json"
SCRIPT = REPO / "skills" / "codemap-query" / "scripts" / "codemap_query.py"
SKILL = REPO / "skills" / "codemap-query" / "SKILL.md"


class QueryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (Path(self.tmp) / ".codemap").mkdir()
        shutil.copy(FIXTURE, Path(self.tmp) / ".codemap" / "graph.json")

    def run_q(self, *args, root=None):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = codemap_query.main(list(args) + ["--root", root or self.tmp])
        return code, buf.getvalue()

    def test_ambiguous(self):
        code, out = self.run_q("explain", "Create")
        self.assertEqual(code, 3)
        self.assertIn("OrdersController.Create", out)
        self.assertIn("BasketController.Create", out)

    def test_explain_incoming(self):
        code, out = self.run_q("explain", "OrdersController.Create")
        self.assertEqual(code, 0)
        self.assertIn("## incoming", out)
        self.assertIn("handled_by:", out)

    def test_query_and_budget(self):
        code, out = self.run_q("query", "create order endpoint")
        self.assertEqual(code, 0)
        self.assertIn("OrdersController.cs:", out)
        self.assertIn("Read only these ranges", out)
        self.assertLessEqual(len(out), 2000 * 4)
        code, small = self.run_q("query", "create order endpoint", "--budget", "200")
        self.assertEqual(code, 0)
        self.assertLess(len(small), len(out))
        self.assertLessEqual(len(small), 200 * 4)

    def test_query_no_match(self):
        self.assertEqual(self.run_q("query", "zzzz")[0], 4)
        self.assertEqual(self.run_q("explain", "NoSuchThing")[0], 4)

    def test_no_graph(self):
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty, True)
        code, out = self.run_q("stats", root=empty)
        self.assertEqual(code, 5)
        self.assertIn("no graph", out)

    def test_path_weakest(self):
        code, out = self.run_q("path", "BasketController.Checkout", "OrderRepository.AddAsync")
        self.assertEqual(code, 0)
        self.assertIn("weakest: INFERRED", out)
        self.assertNotIn("(undirected)", out)

    def test_path_undirected(self):
        code, out = self.run_q("path", "OrderRepository.AddAsync", "BasketController.Checkout")
        self.assertEqual(code, 0)
        self.assertIn("(undirected)", out)
        self.assertEqual(self.run_q("path", "OrderRepository.AddAsync", "BasketController.Checkout", "--directed")[0], 4)

    def test_neighbors_community_stats(self):
        code, out = self.run_q("neighbors", "OrdersController.Create", "--type", "handled_by", "--dir", "in")
        self.assertEqual(code, 0)
        self.assertIn("in handled_by", out)
        code, out = self.run_q("community", "0")
        self.assertEqual(code, 0)
        self.assertIn("Ordering orders", out)
        self.assertEqual(self.run_q("community", "99")[0], 4)
        code, out = self.run_q("stats")
        self.assertEqual(code, 0)
        self.assertIn("AMBIGUOUS=1", out)
        self.assertIn("built_at: 2026-01-01", out)

    def test_sanitised(self):
        for args in (("community", "1"), ("explain", "OrderList"), ("query", "basket checkout")):
            code, out = self.run_q(*args)
            self.assertEqual(code, 0)
            self.assertNotIn("\x1b", out)
            self.assertNotIn("x" * 121, out)
        self.assertEqual(len(codemap_query.clean("a" * 300)), 120)

    def test_stale(self):
        f = Path(self.tmp) / "src/Ordering/Api/Controllers/OrdersController.cs"
        f.parent.mkdir(parents=True)
        f.write_text("x", encoding="utf-8")
        os.utime(f, (time.time(), time.time()))
        code, out = self.run_q("query", "create order endpoint")
        self.assertIn("(stale?)", out)
        self.assertIn("codemap-build --update", out)

    def test_skill_frontmatter(self):
        text = SKILL.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\n"))
        fm = text.split("---\n")[1]
        self.assertIn("name: codemap-query\n", fm)
        self.assertIn("license: MIT", fm)
        self.assertIn("description:", fm)
        self.assertNotIn("allowed-tools", fm)
        self.assertLess(len(text.splitlines()), 500)

    def test_r2_static(self):
        bad = {"socket", "ssl", "urllib", "http", "ftplib", "smtplib", "xmlrpc", "subprocess", "ctypes", "importlib"}
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                self.assertFalse(bad & {a.name.split(".")[0] for a in n.names})
            elif isinstance(n, ast.ImportFrom):
                self.assertNotIn((n.module or "").split(".")[0], bad)
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
                self.assertNotIn(n.func.id, {"exec", "eval", "compile", "__import__"})


if __name__ == "__main__":
    unittest.main()
