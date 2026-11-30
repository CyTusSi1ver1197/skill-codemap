"""C# extractor + resolver tests (F1-S02) on the Ordering fixture."""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[1] / "skills" / "codemap-build" / "scripts"
FIXTURE = HERE / "fixtures" / "shop"
sys.path.insert(0, str(SCRIPTS))

import codemap  # noqa: E402
from codemap_lib import lang_csharp  # noqa: E402

API = "Ordering.Api.Controllers.OrdersController"
HANDLER = "Ordering.Application.Commands.CreateOrderCommandHandler"


class CSharpFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name) / "shop"
        shutil.copytree(FIXTURE, cls.root)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            assert codemap.main(["build", "--root", str(cls.root)]) == 0
        g = json.loads((cls.root / ".codemap" / "graph.json").read_text(encoding="utf-8"))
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
        return e

    def test_declarations(self):
        n = self.nodes[f"method:{API}.Create"]
        src = (self.root / n["file"]).read_text(encoding="utf-8").splitlines()
        self.assertIn("[HttpPost]", src[n["line_start"] - 1])
        self.assertEqual(src[n["line_end"] - 1].strip(), "}")
        self.assertIn("Create(", "\n".join(src[n["line_start"] - 1:n["line_start"] + 1]))
        self.assertEqual(self.nodes["type:Ordering.Domain.IOrderRepository"]["subkind"], "interface")
        self.assertEqual(self.nodes["type:Ordering.Application.Commands.CreateOrderCommand"]["subkind"], "record")
        self.assertTrue("method:Ordering.Domain.Order.AddItem#2" in self.nodes)
        self.assertTrue("method:Ordering.Domain.IOrderRepository.AddAsync" in self.nodes)
        self.assertFalse([i for i in self.nodes if "Fake" in i])

    def test_edges(self):
        self.edge("type:Ordering.Infrastructure.OrderRepository", "type:Ordering.Domain.IOrderRepository",
                  "implements")
        self.edge(f"type:{HANDLER}", "type:Ordering.Infrastructure.OrderRepository", "injects", "INFERRED")
        self.edge(f"method:{HANDLER}.Handle", "method:Ordering.Infrastructure.OrderRepository.AddAsync",
                  "calls", "INFERRED")
        self.edge(f"method:{HANDLER}.Handle", "type:Ordering.Domain.Order", "references")
        self.edge("route:POST /api/orders", f"method:{API}.Create", "handled_by", "EXTRACTED")
        self.edge("route:GET /api/orders/{p}", f"method:{API}.Get", "handled_by")
        self.assertTrue("route:GET /api/orders/health" in self.nodes)
        self.edge("project:Ordering.Api", "project:Ordering.Application", "references", "EXTRACTED")
        self.edge("project:Ordering.Infrastructure", "project:Ordering.Domain", "references")


class CSharpFacts(unittest.TestCase):
    def test_facts(self):
        text = (FIXTURE / "src/Services/Ordering/Ordering.Api/Controllers/OrdersController.cs").read_text()
        facts = lang_csharp.extract("x/OrdersController.cs", text, {})["facts"]
        kinds = {f["kind"] for f in facts}
        self.assertTrue({"using", "base", "route", "inject", "decl", "call", "new", "mediatr_send"} <= kinds)
        send = [f for f in facts if f["kind"] == "mediatr_send"][0]
        self.assertEqual(send["target"], "CreateOrderCommand")
        src = """namespace N { class C {
  void M() {
    services.AddScoped<IA, A>();
    services.AddHttpClient<IOrderingClient, OrderingClient>(c => c.BaseAddress = new Uri("http://ordering-api/"));
    services.AddMassTransit(x => {});
    _bus.Publish<BasketCheckedOut>(new {});
    _endpoint.Send(new Ping());
    var r = _http.GetAsync($"api/orders/{id}");
    return View("Detail");
  }
  IRequestClient<CheckOrder> _client;
} class H : IConsumer<BasketCheckedOut>, INotificationHandler<Evt> { } }"""
        facts = lang_csharp.extract("a.cs", src, {})["facts"]
        by = {}
        for f in facts:
            by.setdefault(f["kind"], []).append(f)
        self.assertEqual(by["di_bind"][0]["extra"]["impl"], "A")
        self.assertIn("http://ordering-api/", by["http_client"][0]["extra"]["args"])
        self.assertEqual(by["publish"][0]["target"], "BasketCheckedOut")
        self.assertEqual(by["send"][0]["target"], "Ping")
        self.assertEqual(by["http_call"][0]["extra"]["url"], "api/orders/{id}")
        self.assertEqual(by["view_return"][0]["extra"]["view"], "Detail")
        self.assertEqual(by["request_client"][0]["target"], "CheckOrder")
        self.assertEqual(by["consume"][0]["target"], "BasketCheckedOut")
        self.assertEqual(by["mediatr_handler"][0]["target"], "Evt")
        self.assertEqual(by["package_use"][0]["target"], "MassTransit")

    def test_perf_4000_lines(self):
        parts = ["using System;\nnamespace Big.Space\n{\n    public class Big : IBig\n    {\n"]
        for i in range(200):
            parts.append(f"""        // method {i}
        public int Method{i}(int x, string name)
        {{
            var s = "text {{ {i}";
            int y = x + {i};
            if (y > 10)
            {{
                y = Method{max(i - 1, 0)}(y, name);
            }}
            Helper.Run(name, y);
            _repo.Save(y);
            return y;
        }}
            /* block */
        private static int Field{i} = {i};

""")
        parts.append("    }\n}\n")
        text = "".join(parts)
        lines = text.count("\n")
        text += "// pad\n" * (4000 - lines)
        self.assertEqual(text.count("\n"), 4000)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "Big.cs"
            p.write_text(text, encoding="utf-8")
            t = time.perf_counter()
            res = lang_csharp.extract("Big.cs", p.read_text(encoding="utf-8"), {})
            elapsed = time.perf_counter() - t
        self.assertEqual(len([n for n in res["nodes"] if n["kind"] == "method"]), 200)
        self.assertLess(elapsed, 2.0)


if __name__ == "__main__":
    unittest.main()
