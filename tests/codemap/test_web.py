"""Web front-end tests (F2-S01): Razor, JSX, webpack, LESS and resolve_web on the WebMVC fixture."""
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
from codemap_lib import lang_js, lang_razor, lang_webpack  # noqa: E402

WEB = "src/Web/WebMVC"
INDEX = f"view:{WEB}/Views/Orders/Index.cshtml"
LAYOUT = f"view:{WEB}/Views/Shared/_Layout.cshtml"
ROW = f"view:{WEB}/Views/Orders/_OrderRow.cshtml"
JS = f"bundle:{WEB}/wwwroot/dist/orders.js"
CSS = f"bundle:{WEB}/wwwroot/dist/orders.css"
ENTRY = f"module:{WEB}/src/orders/index.jsx"
LIST = f"module:{WEB}/src/orders/OrderList.jsx"
LESS = f"stylesheet:{WEB}/src/orders/orders.less"
CTRL = "method:WebMVC.Controllers.OrdersController"


def build(root):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        assert codemap.main(["build", "--root", str(root)]) == 0
    return json.loads((root / ".codemap" / "graph.json").read_text(encoding="utf-8"))


class WebFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name) / "shop"
        shutil.copytree(FIXTURE, cls.root)
        g = build(cls.root)
        cls.graph = g
        cls.nodes = {n["id"]: n for n in g["nodes"]}
        cls.edges = {(e["src"], e["dst"], e["type"]): e for e in g["edges"]}
        cache = json.loads((cls.root / ".codemap" / "cache" / "files.json").read_text(encoding="utf-8"))
        cls.facts = [{**f, "file": rel} for rel, ent in cache.items() if isinstance(ent, dict)
                     for f in ent.get("result", {}).get("facts", [])]

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def edge(self, src, dst, typ, conf=None):
        e = self.edges.get((src, dst, typ))
        self.assertIsNotNone(e, f"missing edge {src} -{typ}-> {dst}")
        if conf:
            self.assertEqual(e["confidence"], conf)
        return e

    def test_razor_nodes(self):
        self.assertEqual(self.nodes[INDEX]["subkind"], "page")
        self.assertEqual(self.nodes[LAYOUT]["subkind"], "layout")
        self.assertEqual(self.nodes[ROW]["subkind"], "partial")

    def test_razor_edges(self):
        self.edge(INDEX, ROW, "renders", "EXTRACTED")
        self.edge(INDEX, JS, "loads", "EXTRACTED")
        self.edge(LAYOUT, CSS, "loads", "EXTRACTED")
        self.edge(INDEX, LAYOUT, "renders", "INFERRED")

    def test_webpack_and_js(self):
        self.assertEqual(self.nodes[JS]["kind"], "bundle")
        self.edge(JS, ENTRY, "bundles", "EXTRACTED")
        self.edge(ENTRY, LIST, "imports", "EXTRACTED")
        self.edge(ENTRY, LESS, "imports", "EXTRACTED")
        comp = f"component:{WEB}/src/orders/OrderList.jsx#OrderList"
        self.assertEqual(self.nodes[comp]["kind"], "component")
        srcs = [k[0] for k in self.edges if k[1] == comp and k[2] == "renders"]
        self.assertTrue(any(s == ENTRY or s.startswith(f"component:{WEB}/src/orders/index.jsx#") for s in srcs))

    def test_http_call_fact(self):
        calls = [f for f in self.facts if f["kind"] == "http_call" and f["file"].endswith(".jsx")] or \
            [f for f in self.facts if f["kind"] == "http_call" and "OrderList" in str(f.get("from"))]
        hits = [f for f in calls if f["extra"].get("url") == "/ordering/api/orders/{p}"
                and f["extra"].get("verb") == "GET"]
        self.assertTrue(hits, calls)

    def test_mvc_convention(self):
        self.edge(f"{CTRL}.Index", INDEX, "renders", "INFERRED")
        self.assertFalse([k for k in self.edges if k[0] == f"{CTRL}.Detail" and k[2] == "renders"])

    def test_webpack_non_literal_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "shop"
            shutil.copytree(FIXTURE, root)
            cfg = root / WEB / "webpack.config.js"
            cfg.write_text(cfg.read_text(encoding="utf-8").replace(
                "entry: { orders: './src/orders/index.jsx' }", "entry: getEntries()"), encoding="utf-8")
            g = build(root)
            self.assertTrue([w for w in g["stats"]["warnings"] if "webpack" in w and "getEntries" in w])
            self.assertFalse([n for n in g["nodes"] if n["kind"] == "bundle"])


class WebUnits(unittest.TestCase):
    def test_razor_facts(self):
        text = ('@model Foo.Bar\n@{ Layout = null; }\n@await Html.PartialAsync("_A")\n'
                '@Html.Partial("_B")\n<vc:shopping-cart />\n@section Scripts {}\n'
                '<link href="/a.css" rel="stylesheet">\n')
        out = lang_razor.extract("Views/Home/Index.cshtml", text, {})
        kinds = {(f["kind"], f["target"]) for f in out["facts"]}
        for k in [("model", "Foo.Bar"), ("layout", None), ("render_partial", "_A"), ("render_partial", "_B"),
                  ("render_vc", "ShoppingCart"), ("section", "Scripts"), ("load_asset", "/a.css")]:
            self.assertIn(k, kinds)
        vc = lang_razor.extract("Views/Shared/Components/Cart/Default.cshtml", "", {})
        self.assertEqual(vc["nodes"][0]["subkind"], "viewcomponent")

    def test_js_decls_and_http(self):
        text = ("import * as api from './api';\nimport x, { a as b } from \"./m\";\nconst y = require('./y');\n"
                "export const Card = ({ t }) => <div>{t}</div>;\nconst add = (a, b) => a + b;\n"
                "class Box { render() { return <Card />; } }\n"
                "async function load() { await axios.post('/api/x'); $.getJSON(`/api/y/${1}?q=1`);\n"
                "  fetch('/api/z', { method: 'DELETE' }); $.ajax({ url: '/api/w', type: 'put' }); }\n")
        out = lang_js.extract("app/a.tsx", text, {})
        ids = {n["id"] for n in out["nodes"]}
        self.assertTrue({"component:app/a.tsx#Card", "component:app/a.tsx#Box", "function:app/a.add",
                         "function:app/a.load"} <= ids)
        imps = {f["target"]: f["extra"]["bindings"] for f in out["facts"] if f["kind"] == "import"}
        self.assertEqual(imps["./api"], {"api": "*"})
        self.assertEqual(imps["./m"], {"x": "default", "b": "a"})
        self.assertIn("./y", imps)
        calls = {(f["extra"]["verb"], f["extra"]["url"]) for f in out["facts"] if f["kind"] == "http_call"}
        self.assertEqual(calls, {("POST", "/api/x"), ("GET", "/api/y/{p}"), ("DELETE", "/api/z"),
                                 ("PUT", "/api/w")})

    def test_webpack_shapes(self):
        text = ("module.exports = { entry: ['./a.js', './b.js'], resolve: { alias: "
                "{ '@c': path.resolve(__dirname, 'src/c') } } };\n")
        out = lang_webpack.extract("web/webpack.config.js", text, {})
        self.assertEqual([n["id"] for n in out["nodes"]], ["bundle:web/dist/main.js"])
        self.assertEqual(sorted(f["target"] for f in out["facts"] if f["kind"] == "webpack_entry"), ["a.js", "b.js"])
        self.assertIn(("alias", "@c", "src/c"),
                      {(f["kind"], f["target"], f["extra"].get("path")) for f in out["facts"]})
        out = lang_webpack.extract("webpack.config.js", "module.exports = { entry: { x: { import: './x' } } };", {})
        self.assertEqual([n["id"] for n in out["nodes"]], ["bundle:dist/x.js"])


if __name__ == "__main__":
    unittest.main()
