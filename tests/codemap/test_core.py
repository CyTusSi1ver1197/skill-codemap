"""Core pipeline tests (F1-S01): walk, ignore rules, safe_io, scanner, cache, build --update."""
import builtins
import contextlib
import io
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[1] / "skills" / "codemap-build" / "scripts"
FIXTURE = HERE / "fixtures" / "shop"
sys.path.insert(0, str(SCRIPTS))

import codemap  # noqa: E402
from codemap_lib import config, safe_io, textutil, walk  # noqa: E402
from codemap_lib.gitignore import IgnoreRules  # noqa: E402


def quiet_main(argv):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return codemap.main(argv)


class TempRepo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "shop"
        shutil.copytree(FIXTURE, self.root)

    def tearDown(self):
        self._tmp.cleanup()

    def put(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def graph(self):
        return json.loads((self.root / ".codemap" / "graph.json").read_text(encoding="utf-8"))


class IgnoreTests(TempRepo):
    def test_ignore_rules(self):
        self.put("sub/.gitignore", "*.tmp\n!keep.tmp\n/only_here.txt\n")
        self.put(".codemapignore", "docs/drafts/\nlogs/**\n")
        rules = IgnoreRules.load(self.root, extra=["**/gen/*.cs"])
        self.assertTrue(rules.ignored("sub/a.tmp"))
        self.assertTrue(rules.ignored("sub/deep/a.tmp"))
        self.assertFalse(rules.ignored("sub/keep.tmp"))
        self.assertFalse(rules.ignored("a.tmp"))  # pattern only applies under sub/
        self.assertTrue(rules.ignored("sub/only_here.txt"))
        self.assertFalse(rules.ignored("sub/x/only_here.txt"))
        self.assertTrue(rules.ignored("docs/drafts", True))
        self.assertTrue(rules.ignored("docs/drafts/a.md"))
        self.assertTrue(rules.ignored("logs/x/y.cs"))
        self.assertTrue(rules.ignored("src/gen/X.cs"))
        self.assertTrue(rules.ignored("src/Ignored/Skip.cs"))
        self.assertTrue(rules.ignored("app.log"))


class WalkTests(TempRepo):
    def test_walk_filters(self):
        keep = ["src/Ok.cs", "src/Web/app.jsx", "src/Web/webpack.config.js", "src/Web/site.less",
                "src/Api/appsettings.Development.json", "docker-compose.yml", "README.md", "tools/x.py",
                "src/Api/Api.csproj", "src/Web/a.ts"]
        drop = ["bin/Gen.cs", "src/Api/obj/X.cs", "docs/drafts/d.md", "app.log", "x.min.js", "Foo.Designer.cs",
                "src/Web/wwwroot/lib/jquery.js", "src/Web/types.d.ts", "secrets.json", "cert.pfx",
                ".env.local", "id_rsa", "data.bin", "gen/skip.cs"]
        for rel in keep + drop:
            self.put(rel, "x\n")
        (self.root / "Big.cs").write_bytes(b"/" * (walk.MAX_SIZE + 1))
        files, skipped = walk.walk(self.root, config.load_config(self.root), ["gen/"])
        rels = [f.rel for f in files]
        self.assertEqual(rels, sorted(rels))
        for rel in keep:
            self.assertIn(rel, rels)
        for rel in drop + ["Big.cs", ".env", "src/Ignored/Skip.cs"]:
            self.assertNotIn(rel, rels)
        langs = {f.rel: f.lang for f in files}
        self.assertEqual(langs["src/Web/webpack.config.js"], "webpack")
        self.assertEqual(langs["src/Api/appsettings.Development.json"], "config")
        self.assertEqual(langs["docker-compose.yml"], "compose")
        self.assertEqual(langs["src/Web/app.jsx"], "js")
        self.assertEqual(langs["src/Web/a.ts"], "ts")
        self.assertGreaterEqual(skipped["secret"], 4)
        self.assertEqual(skipped["too_large"], 1)

    def test_secret_never_opened(self):
        self.put("src/A.cs", "class A {}\n")
        seen = []
        real_open, real_path_open = builtins.open, pathlib.Path.open

        def spy_open(file, *a, **k):
            seen.append(str(file))
            return real_open(file, *a, **k)

        def spy_path_open(self_, *a, **k):
            seen.append(str(self_))
            return real_path_open(self_, *a, **k)

        with mock.patch("builtins.open", spy_open), mock.patch.object(pathlib.Path, "open", spy_path_open):
            self.assertEqual(quiet_main(["build", "--root", str(self.root)]), 0)
            self.assertEqual(quiet_main(["status", "--root", str(self.root)]), 0)
        self.assertTrue(any(s.endswith("A.cs") for s in seen))
        self.assertFalse([s for s in seen if Path(s).name == ".env"])


class SafeIoTests(unittest.TestCase):
    def test_writes_only_under_codemap(self):
        with tempfile.TemporaryDirectory() as d:
            p = safe_io.write_text(d, "sub/a.txt", "hi\n")
            self.assertEqual(p.read_bytes(), b"hi\n")
            safe_io.write_json(d, "x.json", {"b": 1, "a": 2}, compact=True)
            self.assertEqual(safe_io.read_json(d, "x.json"), {"a": 2, "b": 1})
            self.assertEqual((Path(d) / ".codemap" / "x.json").read_text(), '{"a":2,"b":1}\n')
            for bad in ["../x", "/abs", "..\\x", "a/../../x", str(Path(d) / "abs.txt"), "", "."]:
                with self.assertRaises(safe_io.UnsafeWriteError, msg=bad):
                    safe_io.write_text(d, bad, "no")
            self.assertFalse((Path(d) / "x").exists())


class ScanTests(unittest.TestCase):
    def test_cs(self):
        text = ('// class Fake\nvar s = "class Fake";\n/* class Fake\n */ class Real {}\n'
                'var v = @"a""b"; var i = $"x{y["k"]}z"; var r = """raw "q" """; char c = \'"\'; char e = \'\\\'\';\n'
                'string after = "ok";\n')
        sc = textutil.scan(text, "cs")
        self.assertEqual(len(sc.code), len(text))
        self.assertEqual([i for i, c in enumerate(sc.code) if c == "\n"], [i for i, c in enumerate(text) if c == "\n"])
        self.assertNotIn("Fake", sc.code)
        self.assertIn("class Real {}", sc.code)
        self.assertIn("string after = ", sc.code)
        vals = [s.value for s in sc.strings]
        self.assertEqual(vals[0], "class Fake")
        self.assertEqual(sc.strings[0].line, 2)
        self.assertIn('a"b', vals)
        self.assertIn('raw "q" ', vals)
        self.assertEqual(vals[-1], "ok")
        self.assertEqual(sc.strings[-1].line, 6)
        self.assertEqual(text[sc.strings[0].start:sc.strings[0].end], '"class Fake"')
        self.assertEqual(textutil.line_at(sc, text.index("class Real")), 4)

    def test_js_and_less(self):
        text = ("const u = `/api/orders/${id}`; // c\nconst re = /\"[a/b]\"/g; const d = a / b / c;\n"
                "const j = <p>Don't</p>;\nconst s = 'x';\n")
        sc = textutil.scan(text, "js")
        vals = [s.value for s in sc.strings]
        self.assertEqual(vals[0], "/api/orders/${}")
        self.assertIn("x", vals)
        self.assertIn("a / b / c", sc.code)
        self.assertNotIn('"', sc.code[sc.code.index("re ="):sc.code.index("const d")])
        less = textutil.scan('// @import "no.less";\n@import "x.less"; /* b */ .a { color: red; }\n', "less")
        self.assertEqual([s.value for s in less.strings], ["x.less"])
        self.assertEqual(less.strings[0].line, 2)

    def test_match(self):
        code = "a { b { c } d { } } e"
        self.assertEqual(textutil.match_brace(code, 2), len(code) - 3)
        self.assertEqual(textutil.match_brace("{ {", 0), -1)
        self.assertEqual(textutil.match_paren("f(a(b), c) x", 1), 9)

    def test_large_file_fast(self):
        body = "".join(f'    public int M{i}(int x) {{ /* c{{ */ var s = "}}{i}"; return x; }} // {{\n'
                       for i in range(3998))
        text = "namespace N {\n" + body + "}\n"
        self.assertEqual(text.count("\n"), 4000)
        t = time.perf_counter()
        sc = textutil.scan(text, "cs")
        end = textutil.match_brace(sc.code, sc.code.index("{"))
        last = textutil.line_at(sc, end)
        elapsed = time.perf_counter() - t
        self.assertEqual(last, 4000)
        self.assertLess(elapsed, 0.5)


class BuildTests(TempRepo):
    def test_build_update_and_delete(self):
        self.put("src/A.cs", "class A {}\n")
        self.put("src/B.cs", "class B {}\n")
        self.assertEqual(quiet_main(["build", "--root", str(self.root)]), 0)
        g = self.graph()
        ids = {n["id"] for n in g["nodes"]}
        self.assertIn("file:src/A.cs", ids)
        self.assertNotIn("file:src/Ignored/Skip.cs", ids)
        self.assertEqual(g["schema_version"], 1)
        self.assertEqual(g["stats"]["reextracted"], g["stats"]["files"])
        self.assertTrue((self.root / ".codemap" / "cache" / "files.json").is_file())

        self.put("src/A.cs", "class A { int x; }\n")
        self.assertEqual(quiet_main(["build", "--update", "--root", str(self.root)]), 0)
        self.assertEqual(self.graph()["stats"]["reextracted"], 1)

        (self.root / "src" / "B.cs").unlink()
        self.assertEqual(quiet_main(["build", "--update", "--root", str(self.root)]), 0)
        g = self.graph()
        self.assertEqual(g["stats"]["reextracted"], 0)
        self.assertNotIn("file:src/B.cs", {n["id"] for n in g["nodes"]})
        cache_text = (self.root / ".codemap" / "cache" / "files.json").read_text(encoding="utf-8")
        self.assertNotIn("src/B.cs", cache_text)
        for text in (json.dumps(g), cache_text):
            self.assertNotIn("not-real", text)
            self.assertNotIn("FAKE_SECRET", text)

    def test_deterministic(self):
        self.put("src/A.cs", "class A {}\n")
        quiet_main(["build", "--root", str(self.root)])
        a = self.graph()
        quiet_main(["build", "--root", str(self.root)])
        b = self.graph()
        for g in (a, b):
            g.pop("built_at")
            g["stats"].pop("seconds")
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))

    def test_cli_isolated_mode(self):
        script = str(SCRIPTS / "codemap.py")
        r = subprocess.run([sys.executable, "-I", script, "build", "--root", str(self.root)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("codemap:", r.stdout)
        with tempfile.TemporaryDirectory() as empty:
            r = subprocess.run([sys.executable, "-I", script, "status", "--root", empty], capture_output=True)
            self.assertEqual(r.returncode, 5)
        r = subprocess.run([sys.executable, "-I", script, "nope"], capture_output=True)
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
