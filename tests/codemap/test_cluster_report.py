"""Clustering, hubs and CODEMAP_REPORT.md (F1-S04) on the shop fixture."""
import contextlib
import io
import json
import random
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
from codemap_lib import cluster, model  # noqa: E402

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
HEADINGS = ["# Codemap report", "## How to use", "## Services and layers", "## Communities", "## Hubs",
            "## Cross-service flows", "## Surprising connections", "## Layer violations", "## Ambiguous hotspots",
            "## Suggested questions", "## Known limits"]


def copy_fixture(extra=None):
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name) / "shop"
    shutil.copytree(FIXTURE, root)
    for rel, text in (extra or {}).items():
        (root / rel).write_text(text, encoding="utf-8")
    return tmp, root


def run(*argv):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return codemap.main(list(argv))


def build(root, *extra):
    assert run("build", "--root", str(root), *extra) == 0
    graph = json.loads((root / ".codemap" / "graph.json").read_text(encoding="utf-8"))
    report = (root / ".codemap" / "CODEMAP_REPORT.md").read_text(encoding="utf-8")
    return graph, report


def section(report, heading):
    lines = report.split("\n")
    start = lines.index(heading) + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines))
    return [l for l in lines[start:end] if l.strip()]


class ClusterReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp, cls.root = copy_fixture({"src/Services/Ordering/Ordering.Domain/BadDomainService.cs": BAD_DOMAIN})
        cls.g, cls.report = build(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_deterministic(self):
        tmp1, r1 = copy_fixture()
        tmp2, r2 = copy_fixture()
        try:
            g1, _ = build(r1)
            g2, _ = build(r2)
        finally:
            tmp1.cleanup()
            tmp2.cleanup()
        self.assertTrue(g1["communities"])
        self.assertEqual(g1["communities"], g2["communities"])
        self.assertEqual([(n["id"], n["community"]) for n in g1["nodes"]],
                         [(n["id"], n["community"]) for n in g2["nodes"]])

    def test_communities(self):
        comms = self.g["communities"]
        self.assertEqual([c["id"] for c in comms], list(range(len(comms))))
        services = {}
        for n in self.g["nodes"]:
            self.assertIsNotNone(n["community"], n["id"])
            services.setdefault(n["community"], set()).add(n["service"])
        for c in comms:
            self.assertEqual(services[c["id"]], {c["service"]}, c["label"])
            for k in ("key", "label", "layer", "size", "hubs", "summary"):
                self.assertIn(k, c)
            self.assertEqual(len(c["key"]), 40)
            self.assertLessEqual(len(c["hubs"]), 5)
        self.assertEqual(sum(c["size"] for c in comms), len(self.g["nodes"]))

    def test_exclude_hubs(self):
        top = section(self.report, "## Hubs")[0]
        tmp, root = copy_fixture({"src/Services/Ordering/Ordering.Domain/BadDomainService.cs": BAD_DOMAIN})
        try:
            _, report = build(root, "--exclude-hubs", "1")
            self.assertNotIn(top, section(report, "## Hubs"))
            self.assertEqual(section(report, "## Hubs")[0], section(self.report, "## Hubs")[1])
            # the regenerated report (from graph.json only) keeps the exclusion
            self.assertEqual(run("report", "--root", str(root)), 0)
            again = (root / ".codemap" / "CODEMAP_REPORT.md").read_text(encoding="utf-8")
            self.assertEqual(again, report)
        finally:
            tmp.cleanup()

    def test_report(self):
        pos = [self.report.find("\n" + h + "\n") if i else self.report.find(h) for i, h in enumerate(HEADINGS)]
        self.assertNotIn(-1, pos, pos)
        self.assertEqual(pos, sorted(pos))
        qs = section(self.report, "## Suggested questions")
        self.assertGreaterEqual(len(qs), 5, qs)
        self.assertTrue(all(q.endswith("?") for q in qs))
        viol = "\n".join(section(self.report, "## Layer violations"))
        self.assertIn("BadDomainService", viol)
        self.assertIn("OrderRepository", viol)
        self.assertLessEqual(len(self.report.split("\n")), 400)
        self.assertNotIn("\x1b", self.report)

    def test_synthetic_speed(self):
        rng = random.Random(1)
        index = model.GraphIndex()
        n = 20000
        for i in range(n):
            index.add_node({"id": f"type:T{i:05d}", "kind": "type", "name": f"T{i}", "service": "S",
                            "layer": ("domain", "application", "infrastructure", "api")[i % 4]})
        for _ in range(60000):
            a = rng.randrange(n)
            b = a + rng.randrange(-50, 51) if rng.random() < 0.8 else rng.randrange(n)
            b = min(max(b, 0), n - 1)
            if a != b:
                index.add_edge(f"type:T{a:05d}", f"type:T{b:05d}", "calls")
        t0 = time.perf_counter()
        comms = cluster.cluster(index, 1.0)
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 20, elapsed)
        self.assertGreater(len(comms), 1)
        self.assertEqual(sum(c["size"] for c in comms), n)


if __name__ == "__main__":
    unittest.main()
