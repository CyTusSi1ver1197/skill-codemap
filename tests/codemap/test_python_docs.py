"""Python + Markdown tests (F2-S02): lang_python, lang_markdown and resolve_python on the shop fixture."""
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
from codemap_lib import lang_markdown, lang_python  # noqa: E402

ADR = "doc:docs/adr/0001-use-masstransit.md#decision"
PROGRAM = "file:src/Services/Ordering/Ordering.Api/Program.cs"


def build(root):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        assert codemap.main(["build", "--root", str(root)]) == 0
    return json.loads((root / ".codemap" / "graph.json").read_text(encoding="utf-8"))


class PythonDocsFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name) / "shop"
        shutil.copytree(FIXTURE, cls.root)
        g = build(cls.root)
        cls.nodes = {n["id"]: n for n in g["nodes"]}
        cls.edges = {(e["src"], e["dst"], e["type"]): e for e in g["edges"]}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def edge(self, src, dst, typ, conf=None):
        e = self.edges.get((src, dst, typ))
        self.assertIsNotNone(e, f"missing edge {src} -{typ}-> {dst}")
        if conf:
            self.assertEqual(e["confidence"], conf)

    def test_python(self):
        n = self.nodes["method:tools.seed.db.Seeder.run"]
        self.assertEqual((n["line_start"], n["line_end"]), (9, 10))
        self.edge("function:tools.seed.seed.main", "function:tools.seed.db.connect", "calls", "INFERRED")
        self.edge("module:tools/seed/seed.py", "module:tools/seed/db.py", "imports", "EXTRACTED")
        self.edge("method:tools.seed.db.Seeder.run", "method:tools.seed.db.Seeder.insert", "calls", "INFERRED")

    def test_docs(self):
        self.assertEqual(self.nodes[ADR]["subkind"], "adr")
        self.assertEqual(self.nodes["doc:README.md#shop"]["subkind"], "readme")
        handler = [i for i in self.nodes if i.endswith(".CreateOrderCommandHandler") and i.startswith("type:")]
        if handler:
            self.edge(ADR, handler[0], "mentions", "INFERRED")
        if PROGRAM in self.nodes:
            self.edge(ADR, PROGRAM, "references", "EXTRACTED")

    def test_syntax_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "shop"
            shutil.copytree(FIXTURE, root)
            (root / "tools" / "seed" / "broken.py").write_text("def broken(:\n    pass\n", encoding="utf-8")
            g = build(root)
            self.assertTrue([w for w in g["stats"]["warnings"] if "broken.py" in w])
            self.assertEqual([n["id"] for n in g["nodes"] if n["file"] == "tools/seed/broken.py"],
                             ["file:tools/seed/broken.py"])


class Units(unittest.TestCase):
    def test_relative_imports(self):
        out = lang_python.extract("a/b/c.py", "from ..x import y\nfrom . import z\nimport os.path as p\n", {})
        self.assertEqual([f["target"] for f in out["facts"]], ["a.x", "a.b", "os.path"])
        self.assertEqual(lang_python.module_name("a/b/__init__.py"), "a.b")

    def test_markdown_sections(self):
        text = "intro\n# Top\n## Sub A\nx\n```\n# not a heading\n```\n## Sub B\n# Next\nSee [l](http://x) `Foo.Bar`\n"
        out = lang_markdown.extract("docs/guide.md", text, {})
        ranges = {n["id"]: (n["line_start"], n["line_end"]) for n in out["nodes"]}
        self.assertEqual(ranges, {"doc:docs/guide.md#": (1, 1), "doc:docs/guide.md#top": (2, 8),
                                  "doc:docs/guide.md#sub-a": (3, 7), "doc:docs/guide.md#sub-b": (8, 8),
                                  "doc:docs/guide.md#next": (9, 10)})
        self.assertEqual([(f["kind"], f["target"]) for f in out["facts"]], [("mention", "Foo.Bar")])
        self.assertEqual(out["nodes"][0]["subkind"], "doc")


if __name__ == "__main__":
    unittest.main()
