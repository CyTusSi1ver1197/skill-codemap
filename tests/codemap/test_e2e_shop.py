"""Full fixture end to end: every language, every link type, the UI -> gateway -> API chain (F1-S06 DC-2)."""
import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SCRIPTS = REPO / "skills" / "codemap-build" / "scripts"
QUERY = REPO / "skills" / "codemap-query" / "scripts" / "codemap_query.py"
FIXTURE = HERE / "fixtures" / "shop"
sys.path.insert(0, str(SCRIPTS))

import codemap  # noqa: E402

LANGS = {"cs", "cshtml", "js", "less", "py", "md", "config"}
EDGE_TYPES = {"handled_by", "renders", "loads", "bundles", "imports", "http_calls", "routes_to", "publishes",
              "consumed_by", "mediatr_send", "mentions"}


class ShopE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name) / "shop"
        shutil.copytree(FIXTURE, cls.root)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = codemap.main(["build", "--root", str(cls.root)])
        assert rc == 0
        cls.g = json.loads((cls.root / ".codemap" / "graph.json").read_text(encoding="utf-8"))
        cls.nodes = {n["id"]: n for n in cls.g["nodes"]}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def query(self, *args):
        r = subprocess.run([sys.executable, "-I", str(QUERY), *args, "--root", str(self.root)],
                           capture_output=True, encoding="utf-8", errors="replace")
        return r.returncode, r.stdout

    def test_every_language(self):
        self.assertLessEqual(LANGS, {n["lang"] for n in self.g["nodes"]})

    def test_every_edge_type(self):
        self.assertLessEqual(EDGE_TYPES, {e["type"] for e in self.g["edges"]})

    def test_ui_gateway_api_chain(self):
        out = {}
        for e in self.g["edges"]:
            out.setdefault((e["src"], e["type"]), []).append(e["dst"])
        comp = [i for i, n in self.nodes.items() if n["kind"] == "component" and n["name"] == "OrderList"]
        self.assertEqual(len(comp), 1)
        gw = [d for d in out.get((comp[0], "http_calls"), [])
              if d.startswith("route:GW GET /ordering/api/orders/{p}@")]
        self.assertEqual(len(gw), 1)
        self.assertIn("route:GET /api/orders/{p}", out.get((gw[0], "routes_to"), []))
        self.assertIn("method:Ordering.Api.Controllers.OrdersController.Get",
                      out.get(("route:GET /api/orders/{p}", "handled_by"), []))

    def test_query_create_order_endpoint(self):
        rc, out = self.query("query", "create order endpoint", "--budget", "2000")
        self.assertEqual(rc, 0)
        self.assertIn("Ordering.Api/Controllers/OrdersController.cs:", out)
        self.assertLessEqual(len(out), 8000)

    def test_path_checkout_to_repository(self):
        rc, out = self.query("path", "BasketController.Checkout", "OrderRepository.AddAsync")
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"(?m)^weakest: (EXTRACTED|INFERRED|AMBIGUOUS)$")

    def test_html_offline(self):
        html = (self.root / ".codemap" / "graph.html").read_text(encoding="utf-8")
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)


if __name__ == "__main__":
    unittest.main()
