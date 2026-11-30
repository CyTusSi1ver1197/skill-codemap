"""Config reader, services/layers and cross-service edges (F1-S03) on the shop fixture."""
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
from codemap_lib import lang_config  # noqa: E402

BAD_DOMAIN = """using Ordering.Infrastructure;

namespace Ordering.Domain;

public class BadDomainService
{
    public void Make()
    {
        var repo = new OrderRepository();
    }
}
"""


def build(extra=None):
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name) / "shop"
    shutil.copytree(FIXTURE, root)
    for rel, text in (extra or {}).items():
        (root / rel).write_text(text, encoding="utf-8")
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        assert codemap.main(["build", "--root", str(root)]) == 0
    graph_text = (root / ".codemap" / "graph.json").read_text(encoding="utf-8")
    cache_text = (root / ".codemap" / "cache" / "files.json").read_text(encoding="utf-8")
    return tmp, json.loads(graph_text), cache_text


class XServiceFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp, cls.g, cls.cache_text = build()
        cls.nodes = {n["id"]: n for n in cls.g["nodes"]}
        cls.edges = {(e["src"], e["dst"], e["type"]): e for e in cls.g["edges"]}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def edge(self, src, dst, typ, conf=None):
        e = self.edges.get((src, dst, typ))
        self.assertIsNotNone(e, f"missing edge {src} -{typ}-> {dst}")
        if conf:
            self.assertEqual(e["confidence"], conf)

    def test_no_secrets(self):
        # stats.skipped counts files by reason; its reason name "secret" is a label, not fixture data
        g = dict(self.g)
        g["stats"] = {**g["stats"], "skipped": sorted(g["stats"]["skipped"].values())}
        for text in (json.dumps(g), self.cache_text):
            for bad in ("secret", "Password", "sa;", "Server=db"):
                self.assertNotIn(bad, text)

    def test_services_and_layers(self):
        self.assertIn("service:Ordering", self.nodes)
        self.assertIn("service:Basket", self.nodes)
        repo = self.nodes["type:Ordering.Infrastructure.OrderRepository"]
        self.assertEqual((repo["layer"], repo["service"]), ("infrastructure", "Ordering"))
        self.edge("service:Ordering", "project:Ordering.Domain", "contains", "EXTRACTED")
        self.assertEqual(self.nodes["type:EventBus.Messages.BasketCheckedOutEvent"]["layer"], "shared")
        self.assertEqual(self.g["stats"]["layer_violations"], [])
        self.assertIsInstance(self.g["stats"]["cross_service_direct"], list)

    def test_http_and_gateway(self):
        self.edge("method:Basket.Api.Clients.OrderingClient.GetOrder", "route:GET /api/orders/{p}", "http_calls",
                  "INFERRED")
        self.edge("route:GW GET /ordering/api/orders/{p}@src/ApiGateways/Web.Bff", "route:GET /api/orders/{p}",
                  "routes_to", "INFERRED")

    def test_message_chain(self):
        msg = "msg:BasketCheckedOutEvent"
        consumer = "type:Ordering.Application.IntegrationEvents.BasketCheckedOutConsumer"
        handle = "method:Ordering.Application.Commands.CreateOrderCommandHandler.Handle"
        self.assertEqual(self.nodes[msg]["file"], "src/BuildingBlocks/EventBus.Messages/BasketCheckedOutEvent.cs")
        self.edge("method:Basket.Api.Controllers.BasketController.Checkout", msg, "publishes", "EXTRACTED")
        self.edge(msg, consumer, "consumed_by", "EXTRACTED")
        self.edge(consumer, f"{consumer.replace('type:', 'method:')}.Consume", "contains")
        self.edge(f"{consumer.replace('type:', 'method:')}.Consume", handle, "mediatr_send", "EXTRACTED")
        self.edge(handle, "method:Ordering.Infrastructure.OrderRepository.AddAsync", "calls")

    def test_layer_violation(self):
        tmp, g, _ = build({"src/Services/Ordering/Ordering.Domain/BadDomainService.cs": BAD_DOMAIN})
        tmp.cleanup()
        v = g["stats"]["layer_violations"]
        self.assertEqual(len(v), 1, v)
        self.assertEqual(v[0]["dst"], "type:Ordering.Infrastructure.OrderRepository")


class ConfigReader(unittest.TestCase):
    def test_appsettings_keeps_hostpath_only(self):
        text = json.dumps({"A": {"B": "https://user:pw@host:8080/x/y?k=v"}, "C": "Password=p", "D": [1, "ftp://z"]})
        facts = lang_config.extract("appsettings.Development.json", text, {})["facts"]
        self.assertEqual([(f["target"], f["extra"]["hostpath"]) for f in facts], [("A:B", "host:8080/x/y")])
        self.assertNotIn("pw", json.dumps(facts))

    def test_compose(self):
        text = "version: '3'\nservices:\n  a-api:\n    build: ./a\n    environment:\n      PASS: x\n" \
               "  b:\n    image: b\nvolumes:\n  data:\n"
        facts = lang_config.extract("deploy/docker-compose.yml", text, {})["facts"]
        self.assertEqual([f["extra"]["context"] for f in facts], ["deploy/a"])


if __name__ == "__main__":
    unittest.main()
