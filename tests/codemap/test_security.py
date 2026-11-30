"""Security rules R2, R3, R5 and R7 (F1-S06 DC-1)."""
import ast
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SKILLS = REPO / "skills"
SCRIPT_DIRS = [SKILLS / "codemap-build" / "scripts", SKILLS / "codemap-query" / "scripts"]
SAFE_IO = SKILLS / "codemap-build" / "scripts" / "codemap_lib" / "safe_io.py"
QUERY = SKILLS / "codemap-query" / "scripts" / "codemap_query.py"
GRAPH_SMALL = HERE / "fixtures" / "graph_small.json"

BANNED_IMPORTS = {"socket", "ssl", "urllib", "http", "ftplib", "smtplib", "xmlrpc", "subprocess", "ctypes", "importlib"}
BANNED_BUILTINS = {"exec", "eval", "compile", "__import__"}
BANNED_OS = {"system", "popen"}


def py_files():
    return sorted(p for d in SCRIPT_DIRS for p in d.rglob("*.py"))


def _mode(call):
    """The mode argument of an open() call, or None when absent (default read)."""
    func = call.func
    pos = 1 if isinstance(func, ast.Name) else 0  # open(path, mode) vs Path(..).open(mode)
    for kw in call.keywords:
        if kw.arg == "mode":
            return kw.value
    return call.args[pos] if len(call.args) > pos else None


def _is_write_open(call):
    func = call.func
    if not ((isinstance(func, ast.Name) and func.id == "open") or (isinstance(func, ast.Attribute) and func.attr == "open")):
        return False
    m = _mode(call)
    if m is None:
        return False
    if isinstance(m, ast.Constant) and isinstance(m.value, str):
        return any(c in m.value for c in "wax+")
    return True  # computed mode: treat as a write


def violations(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
    in_safe_io = path.resolve() == SAFE_IO.resolve()
    out = []
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Import):
            out += [f"{line}: import {a.name}" for a in node.names if a.name.split(".")[0] in BANNED_IMPORTS]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module.split(".")[0] in BANNED_IMPORTS:
                out.append(f"{line}: from {node.module} import")
        elif isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name) and f.id in BANNED_BUILTINS:
                out.append(f"{line}: call {f.id}()")
            if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "os" and f.attr in BANNED_OS:
                out.append(f"{line}: call os.{f.attr}()")
            if in_safe_io:
                continue
            if _is_write_open(node):
                out.append(f"{line}: write-mode open() outside safe_io")
            if isinstance(f, ast.Attribute) and f.attr in ("write_text", "write_bytes"):
                if not (isinstance(f.value, ast.Name) and f.value.id == "safe_io"):
                    out.append(f"{line}: .{f.attr}() outside safe_io")
            if isinstance(f, ast.Attribute) and f.attr == "replace" and isinstance(f.value, ast.Name) and f.value.id == "os":
                out.append(f"{line}: os.replace() outside safe_io")
    return out


def frontmatter(path):
    lines = path.read_text(encoding="utf-8").split("\n")
    assert lines[0].strip() == "---", path
    end = lines.index("---", 1)
    meta = {}
    for ln in lines[1:end]:
        if ":" in ln and not ln.startswith((" ", "\t")):
            k, v = ln.split(":", 1)
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            meta[k.strip()] = v
    return meta, lines[end + 1:]


class AstRules(unittest.TestCase):
    def test_files_found(self):
        names = {p.name for p in py_files()}
        self.assertIn("safe_io.py", names)
        self.assertIn("codemap_query.py", names)
        self.assertIn("codemap.py", names)

    def test_no_banned_imports_calls_or_writes(self):
        bad = {str(p.relative_to(REPO)): v for p in py_files() if (v := violations(p))}
        self.assertEqual(bad, {})

    def test_checker_catches_violations(self):
        src = ("import subprocess\nfrom urllib import request\nimport re\nre.compile('x')\neval('1')\ncompile('1','f','exec')\n"
               "os.system('x')\nopen('f', 'w')\nopen('f')\nPath('f').write_text('x')\nos.replace('a','b')\n"
               "safe_io.write_text(r, 'g', 'x')\nPath('f').open('a')\n")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bad.py"
            p.write_text(src, encoding="utf-8")
            found = violations(p)
        self.assertEqual([v.split(":")[0] for v in found], ["1", "2", "5", "6", "7", "8", "10", "11", "13"])


class SkillFrontmatter(unittest.TestCase):
    def test_skill_md(self):
        for name in ("codemap-build", "codemap-query"):
            with self.subTest(skill=name):
                meta, body = frontmatter(SKILLS / name / "SKILL.md")
                self.assertEqual(meta.get("name"), name)
                self.assertRegex(name, r"^[a-z0-9]+(-[a-z0-9]+)*$")
                self.assertTrue(meta.get("description"))
                self.assertEqual(meta.get("license"), "MIT")
                self.assertNotIn("allowed-tools", meta)
                self.assertLess(len(body), 500)


class Sanitising(unittest.TestCase):
    def test_explain_strips_control_chars_and_caps_label(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / ".codemap").mkdir()
            shutil.copy(GRAPH_SMALL, Path(d) / ".codemap" / "graph.json")
            r = subprocess.run([sys.executable, "-I", str(QUERY), "explain", "OrderList", "--root", d],
                               capture_output=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse([c for c in r.stdout if ord(c) < 32 and c not in "\n\r\t" or c == "\x7f"])
        comm = [ln for ln in r.stdout.splitlines() if ln.startswith("community: ")]
        self.assertEqual(len(comm), 1)
        label = comm[0].split(" ", 2)[2]
        self.assertLessEqual(len(label), 120)
        self.assertNotIn("\x1b", r.stdout)
        raw = [c["label"] for c in json.loads(GRAPH_SMALL.read_text(encoding="utf-8"))["communities"]]
        self.assertTrue(any("\x1b[31m" in s and len(s) >= 300 for s in raw))  # the input really is hostile


if __name__ == "__main__":
    unittest.main()
