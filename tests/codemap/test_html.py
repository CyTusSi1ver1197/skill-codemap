"""Offline graph.html (F4-S01)."""
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[1] / "skills" / "codemap-build" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from codemap_lib import html as cmhtml  # noqa: E402

GRAPH = json.loads((HERE / "fixtures" / "graph_small.json").read_text(encoding="utf-8"))
CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:")


class HtmlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def render(self, graph=GRAPH, limit=5000):
        self.assertEqual(cmhtml.write_html(self.tmp, graph, limit), "graph.html")
        text = (self.tmp / ".codemap" / "graph.html").read_text(encoding="utf-8")
        m = re.search(r'<script type="application/json" id="codemap-data">(.*?)</script>', text, re.S)
        return text, json.loads(m.group(1).replace("<\\/", "</"))

    def test_self_contained(self):
        text, data = self.render()
        self.assertIn(CSP, text)
        self.assertIsNone(re.search(r"https?://", text))
        for bad in ("innerHTML", "eval(", "new Function", "Function("):
            self.assertNotIn(bad, text)
        self.assertEqual(len(data["nodes"]), len(GRAPH["nodes"]))
        self.assertEqual(len(data["communities"]), len(GRAPH["communities"]))
        self.assertTrue(data["allEnabled"])

    def test_sanitised_labels(self):
        g = json.loads(json.dumps(GRAPH))
        g["nodes"][0]["name"] = "</script><script>alert(1)</script>"
        g["nodes"][1]["name"] = "see https://evil.example/x\x1b[31m" + "y" * 500
        text, data = self.render(g)
        self.assertEqual(text.count("</script><script>"), 0)
        self.assertEqual(text.count("</script>"), 2)
        self.assertIn("<\/script><script>alert(1)<\/script>", text)
        for n in data["nodes"]:
            self.assertLessEqual(len(n[2]), 200)
            self.assertNotRegex(n[2], r"[\x00-\x1f]")
        self.assertIsNone(re.search(r"https?://", text))

    def test_node_limit(self):
        _, data = self.render(limit=1)
        self.assertFalse(data["allEnabled"])
        self.assertEqual(data["nodeLimit"], 1)

    def test_deterministic(self):
        a, _ = self.render()
        b, _ = self.render()
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
