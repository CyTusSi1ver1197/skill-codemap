"""C# and .csproj extractor: regex + brace matching over the scanned code (standard library only)."""
import posixpath
import re
from bisect import bisect_left, bisect_right

from . import textutil
from .model import make_node

MODS = (r"(?:public|private|protected|internal|static|virtual|override|abstract|sealed|async|extern|unsafe|new|"
        r"partial|readonly|required|file|const|volatile|event)")
_TYPE = re.compile(r"\b(?:(?:public|internal|private|protected|static|sealed|abstract|partial|readonly|unsafe|file|new)"
                   r"\s+)*(class|interface|record(?:\s+struct|\s+class)?|struct|enum)\s+([A-Za-z_]\w*)\s*(<[^>{]*>)?"
                   r"([^{;]*)")
_NS_BLOCK = re.compile(r"\bnamespace\s+([\w.]+)\s*\{")
_NS_FILE = re.compile(r"\bnamespace\s+([\w.]+)\s*;")
_USING = re.compile(r"^\s*(?:global\s+)?using\s+(?:static\s+)?([A-Za-z_][\w.]*)\s*;", re.M)
_CAND = re.compile(r"(?<![\w.])([A-Za-z_]\w*(?:\s*\.\s*[A-Za-z_]\w*)*)\s*(<[^<>(){};=]*(?:<[^<>(){};=]*>[^<>(){};=]*)*>)?\s*\(")
_MODS_PREFIX = re.compile(rf"^(?:{MODS}\s+)*")
_RET = re.compile(r"^(?:[A-Za-z_][\w.]*\s*(?:<.*>)?(?:\s*\[[\s,]*\])*\s*\??|\(.*\)\??)$", re.S)
_ATTR = re.compile(r"\[[^\[\]]*(?:\[[^\[\]]*\][^\[\]]*)*\]")
_SKIP_WS = re.compile(r"(?:\s|#[^\n]*)*")
_BRACE = re.compile(r"[{}]")
_DECL = re.compile(r"(?<![\w.<>])([A-Za-z_][\w.]*(?:\s*<[^;=(){}]*>)?(?:\s*\[[\s,]*\])*\??)\s+([A-Za-z_]\w*)\s*"
                   r"(?=;|=(?![=>])|\{|=>)")
_VAR_NEW = re.compile(r"\bvar\s+([A-Za-z_]\w*)\s*=\s*(?:await\s+)?new\s+([A-Za-z_][\w.]*)")
_CALL = re.compile(r"(?:(\b[A-Za-z_]\w*)\s*\.\s*)?\b([A-Za-z_]\w*)\s*(?:<([^<>()]*)>)?\s*\(")
_NEW = re.compile(r"\bnew\s+([A-Za-z_][\w.]*)\s*(?:<[^<>(){}]*>)?\s*[({\[]")
_NEW_ARG = re.compile(r"\s*new\s+([A-Za-z_][\w.]*)")
_IDENT_ARG = re.compile(r"\s*([A-Za-z_]\w*)\s*[,)]")
_MAP = re.compile(r"\.\s*Map(Get|Post|Put|Delete|Patch)\s*\(\s*")
_DI_GEN = re.compile(r"\bAdd(?:Scoped|Transient|Singleton)\s*<\s*([^<>,()]+(?:<[^<>()]*>)?)\s*"
                     r"(?:,\s*([^<>,()]+(?:<[^<>()]*>)?)\s*)?>\s*\(")
_DI_TYPEOF = re.compile(r"\bAdd(?:Scoped|Transient|Singleton)\s*\(\s*typeof\s*\(\s*([\w.<>, ]+?)\s*\)\s*,\s*"
                        r"typeof\s*\(\s*([\w.<>, ]+?)\s*\)")
_HTTP_CLIENT = re.compile(r"\bAddHttpClient\s*(?:<\s*([\w.]+)\s*(?:,\s*([\w.]+)\s*)?>)?\s*\(")
_PKG_USE = re.compile(r"\bAdd(MediatR|MassTransit)\b")
_ROUTE_ATTR = re.compile(r"\b(Http(Get|Post|Put|Delete|Patch)|Route)(?:Attribute)?\b\s*(?:\(\s*@?\"([^\"]*)\")?")
_PARAM_MODS = re.compile(r"^(?:(?:this|ref|out|in|params|scoped|readonly)\s+)*")

KEYWORDS = {"if", "for", "foreach", "while", "switch", "catch", "using", "lock", "return", "nameof", "typeof",
            "sizeof", "default", "new", "base", "this", "when", "await", "throw", "else", "do", "in", "is", "as",
            "fixed", "checked", "unchecked", "stackalloc", "var", "get", "set", "init", "with", "where", "yield",
            "case", "goto", "out", "ref", "operator", "delegate", "class", "struct", "interface", "enum", "record",
            "namespace", "static", "const", "public", "private", "protected", "internal", "readonly", "async", "not",
            "and", "or", "event", "params", "null", "true", "false"}
MEDIATOR_TYPES = {"IMediator", "ISender", "IPublisher"}
HTTP_VERBS = {"GetAsync": "GET", "GetFromJsonAsync": "GET", "GetStringAsync": "GET", "PostAsync": "POST",
              "PostAsJsonAsync": "POST", "PutAsync": "PUT", "PutAsJsonAsync": "PUT", "DeleteAsync": "DELETE",
              "PatchAsync": "PATCH", "SendAsync": "SEND"}
HANDLER_BASES = {"IRequestHandler": "request", "INotificationHandler": "notification"}


def split_top(s: str, sep: str = ",") -> list:
    """Split on `sep` at nesting depth 0 of <>, (), []."""
    out, depth, cur = [], 0, []
    for c in s:
        if c in "<([":
            depth += 1
        elif c in ">)]":
            depth -= 1
        if c == sep and depth == 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(c)
    out.append("".join(cur))
    return [x.strip() for x in out if x.strip()]


def generic_args(t: str) -> list:
    i = t.find("<")
    return split_top(t[i + 1:t.rfind(">")]) if i >= 0 and t.rfind(">") > i else []


def bare(t: str) -> str:
    return re.sub(r"<.*", "", t or "").strip()


class _File:
    def __init__(self, rel, text):
        self.rel, self.text = rel, text
        self.sc = textutil.scan(text, "cs")
        self.code = self.sc.code
        self.str_starts = [s.start for s in self.sc.strings]
        self.str_by_start = {s.start: s for s in self.sc.strings}
        self.br_pos, self.br_cum, cur = [], [], 0
        for m in _BRACE.finditer(self.code):
            cur += 1 if m.group() == "{" else -1
            self.br_pos.append(m.start())
            self.br_cum.append(cur)

    def line(self, off):
        return textutil.line_at(self.sc, off)

    def depth(self, off):
        i = bisect_left(self.br_pos, off)
        return self.br_cum[i - 1] if i else 0

    def restore(self, a, b):
        """code[a:b] with string literals put back (comments stay blank)."""
        out, pos, i = [], a, bisect_left(self.str_starts, a)
        strings = self.sc.strings
        while i < len(strings) and strings[i].start < b:
            s = strings[i]
            out.append(self.code[pos:s.start])
            out.append(self.text[s.start:min(s.end, b)])
            pos = min(s.end, b)
            i += 1
        out.append(self.code[pos:b])
        return "".join(out)

    def decl_start(self, o):
        c = self.code
        k = max(c.rfind(";", 0, o), c.rfind("{", 0, o), c.rfind("}", 0, o)) + 1
        return _SKIP_WS.match(c, k).end()

    def string_at(self, off):
        return self.str_by_start.get(off)

    def stmt_end(self, k):
        """Index of the next ';' at nesting depth 0 from k."""
        depth = 0
        for m in re.compile(r"[;(){}\[\]]").finditer(self.code, k):
            ch = m.group()
            if ch in "({[":
                depth += 1
            elif ch in ")}]":
                depth -= 1
            elif depth <= 0:
                return m.start()
        return len(self.code) - 1


def _parse_params(text):
    out = []
    for p in split_top(text):
        p = _ATTR.sub("", p).split("=", 1)[0].strip()
        p = _PARAM_MODS.sub("", p)
        m = re.match(r"^(.*?)\s*\b([A-Za-z_]\w*)\s*$", p, re.S)
        if m and m.group(1).strip():
            out.append((" ".join(m.group(1).split()), m.group(2)))
    return out


def extract(rel, text, ctx):
    f = _File(rel, text)
    code = f.code
    fid = f"file:{rel}"
    nodes, edges, facts = {}, [], []

    def fact(kind, frm, target, off, **extra):
        facts.append({"kind": kind, "from": frm, "target": target, "line": f.line(off), "extra": extra})

    def edge(src, dst, typ, off):
        edges.append({"src": src, "dst": dst, "type": typ, "confidence": "EXTRACTED", "evidence": f"{rel}:{f.line(off)}"})

    m = _NS_FILE.search(code)
    file_ns = m.group(1) if m else ""
    blocks = []
    for m in _NS_BLOCK.finditer(code):
        end = textutil.match_brace(code, m.end() - 1)
        blocks.append((m.end() - 1, end if end >= 0 else len(code), m.group(1)))

    def ns_at(o):
        return ".".join([file_ns] * bool(file_ns) + [n for a, b, n in blocks if a < o < b])

    usings = []
    for m in _USING.finditer(code):
        usings.append(m.group(1))
        fact("using", fid, m.group(1), m.start(1))

    # ---- types
    types = []
    for m in _TYPE.finditer(code):
        name, e = m.group(2), m.end()
        if name in KEYWORDS or e >= len(code) or code[e] not in "{;":
            continue
        start = m.start()
        parents = [t for t in types if t["bstart"] < start < t["bend"]]
        parent = max(parents, key=lambda t: t["bstart"]) if parents else None
        ns = ns_at(start)
        qname = f"{parent['qname']}.{name}" if parent else (f"{ns}.{name}" if ns else name)
        if code[e] == "{":
            bend = textutil.match_brace(code, e)
            bstart, bend = e, (bend if bend >= 0 else len(code) - 1)
        else:
            bstart = bend = e
        rest, pos_params = m.group(4), None
        lead = len(rest) - len(rest.lstrip())
        if rest.lstrip().startswith("("):
            p = m.start(4) + lead
            pend = textutil.match_paren(code, p)
            if pend > 0:
                pos_params = code[p + 1:pend]
                rest = code[pend + 1:e]
        bases = []
        if ":" in rest:
            base_text = re.split(r"\bwhere\b", rest.split(":", 1)[1])[0]
            bases = [re.sub(r"\(.*\)$", "", b, flags=re.S).strip() for b in split_top(base_text)]
        kind_word = m.group(1).split()[0]
        dstart = f.decl_start(start)
        t = {"id": f"type:{qname}", "qname": qname, "name": name, "ns": ns, "bstart": bstart, "bend": bend,
             "inner": f.depth(bstart + 1) if bstart != bend else -1, "dstart": dstart, "name_off": m.start(2),
             "kind": kind_word, "bases": [" ".join(b.split()) for b in bases], "pos_params": pos_params,
             "fields": {}}
        types.append(t)
        nodes[t["id"]] = make_node(id=t["id"], kind="type", subkind=kind_word, name=name, qname=qname, file=rel,
                                   line_start=f.line(dstart), line_end=f.line(bend), lang="cs")
        edge(parent["id"] if parent else fid, t["id"], "contains", start)
        for b in t["bases"]:
            fact("base", t["id"], b, start, ns=ns)
            bn, args = bare(b).rsplit(".", 1)[-1], generic_args(b)
            if bn == "IConsumer" and args:
                fact("consume", t["id"], args[0], start, ns=ns)
            if bn in HANDLER_BASES and args:
                fact("mediatr_handler", t["id"], args[0], start, ns=ns, handler_kind=HANDLER_BASES[bn],
                     response=args[1] if len(args) > 1 else None)

    def owner(o):
        hits = [t for t in types if t["bstart"] < o < t["bend"]]
        return max(hits, key=lambda t: t["bstart"]) if hits else None

    # ---- members (depth 1 inside a type body)
    methods, seen = [], {}
    for m in _CAND.finditer(code):
        o = m.start()
        t = owner(o)
        if t is None or f.depth(o) != t["inner"]:
            continue
        name = re.sub(r"\s+", "", m.group(1)).rsplit(".", 1)[-1]
        if name in KEYWORDS:
            continue
        dstart = f.decl_start(o)
        prefix = _ATTR.sub(" ", code[dstart:o]).strip()
        prefix = _MODS_PREFIX.sub("", prefix + " ").strip()
        ctor = prefix == "" and name == t["name"]
        if not ctor and (not prefix or not _RET.match(prefix) or prefix.split(".")[0].split("<")[0] in KEYWORDS):
            continue
        p = m.end() - 1
        pend = textutil.match_paren(code, p)
        if pend < 0:
            continue
        k = _SKIP_WS.match(code, pend + 1).end()
        if ctor and code.startswith(":", k):
            q = code.find("(", k)
            qe = textutil.match_paren(code, q) if q >= 0 else -1
            k = _SKIP_WS.match(code, qe + 1).end() if qe >= 0 else k
        if code.startswith("where", k):
            stops = [x for x in (code.find("{", k), code.find("=>", k), code.find(";", k)) if x >= 0]
            k = min(stops) if stops else k
        if code.startswith("{", k):
            end = textutil.match_brace(code, k)
            body = (k, end if end >= 0 else len(code) - 1)
        elif code.startswith("=>", k):
            body = (k, f.stmt_end(k + 2))
        elif code.startswith(";", k):
            body = None
        else:
            continue
        end = body[1] if body else k
        base_id = f"method:{t['qname']}.{name}"
        seen[base_id] = seen.get(base_id, 0) + 1
        mid = base_id if seen[base_id] == 1 else f"{base_id}#{seen[base_id]}"
        meth = {"id": mid, "name": name, "t": t, "body": body, "ctor": ctor, "dstart": dstart, "name_off": o,
                "params": _parse_params(code[p + 1:pend]), "locals": {}}
        methods.append(meth)
        nodes[mid] = make_node(id=mid, kind="method", subkind="constructor" if ctor else "method", name=name,
                               qname=f"{t['qname']}.{name}", file=rel, line_start=f.line(dstart),
                               line_end=f.line(end), lang="cs")
        edge(t["id"], mid, "contains", o)
    bodies = sorted((mt["body"][0], mt["body"][1], i) for i, mt in enumerate(methods) if mt["body"])
    body_starts = [b[0] for b in bodies]

    def method_at(o):
        i = bisect_right(body_starts, o) - 1
        return methods[bodies[i][2]] if i >= 0 and bodies[i][0] < o < bodies[i][1] else None

    def from_at(o):
        mt = method_at(o)
        if mt:
            return mt["id"]
        t = owner(o)
        return t["id"] if t else fid

    # ---- declarations: parameters, primary constructors, fields/properties, locals
    def add_decl(typ, name, frm, scope, off, t, meth):
        fact("decl", frm, typ, off, type=typ, name=name, scope_method=scope, ns=t["ns"] if t else ns_at(off))
        bucket = meth["locals"] if meth else (t["fields"] if t else None)
        if bucket is not None:
            bucket[name] = typ
        if bare(typ) == "IRequestClient" and generic_args(typ):
            fact("request_client", frm, generic_args(typ)[0], off, ns=t["ns"] if t else ns_at(off))

    for t in types:
        if t["pos_params"]:
            for typ, name in _parse_params(t["pos_params"]):
                if t["kind"] != "record":
                    fact("inject", t["id"], typ, t["name_off"], type=typ, name=name, ns=t["ns"])
                add_decl(typ, name, t["id"], None, t["name_off"], t, None)
    for mt in methods:
        for typ, name in mt["params"]:
            if mt["ctor"]:
                fact("inject", mt["t"]["id"], typ, mt["name_off"], type=typ, name=name, ns=mt["t"]["ns"])
            add_decl(typ, name, mt["id"], mt["id"], mt["name_off"], mt["t"], mt)
    for m in _DECL.finditer(code):
        o = m.start()
        typ, name = " ".join(m.group(1).split()), m.group(2)
        if typ.split(".")[0].split("<")[0] in KEYWORDS or name in KEYWORDS:
            continue
        pre = _MODS_PREFIX.sub("", _ATTR.sub(" ", code[f.decl_start(o):o]).strip() + " ").strip()
        if pre:
            continue
        mt = method_at(o)
        if mt:
            add_decl(typ, name, mt["id"], mt["id"], o, mt["t"], mt)
            continue
        t = owner(o)
        if t is not None and f.depth(o) == t["inner"]:
            add_decl(typ, name, t["id"], None, o, t, None)
    for m in _VAR_NEW.finditer(code):
        mt = method_at(m.start())
        if mt:
            add_decl(m.group(2), m.group(1), mt["id"], mt["id"], m.start(), mt["t"], mt)

    # ---- routes on controllers
    for mt in methods:
        t = mt["t"]
        attrs = list(_ROUTE_ATTR.finditer(f.restore(mt["dstart"], mt["name_off"])))
        if not attrs:
            continue
        cls_routes = [a.group(3) or "" for a in _ROUTE_ATTR.finditer(f.restore(t["dstart"], t["name_off"]))
                      if a.group(1) == "Route"] or [""]
        m_routes = [a.group(3) or "" for a in attrs if a.group(1) == "Route"]
        verbs = [(a.group(2).upper(), a.group(3)) for a in attrs if a.group(2)]
        pairs = []
        for verb, tpl in verbs:
            pairs += [(verb, tpl)] if tpl is not None or not m_routes else [(verb, r) for r in m_routes]
        if not verbs:
            pairs = [("ANY", r) for r in m_routes]
        ctrl = t["name"][:-10] if t["name"].endswith("Controller") else t["name"]
        for verb, tpl in pairs:
            tpl = tpl or ""
            for ct in cls_routes:
                full = tpl if tpl.startswith(("/", "~/")) else "/".join(x for x in (ct, tpl) if x)
                full = re.sub(r"\[controller\]", ctrl, full, flags=re.I)
                full = re.sub(r"\[action\]", mt["name"], full, flags=re.I)
                fact("route", mt["id"], full, mt["name_off"], verb=verb, template=full, controller_template=ct)

    # ---- whole-file patterns
    for m in _MAP.finditer(code):
        s = f.string_at(m.end())
        if s:
            fact("route", from_at(m.start()), s.value, m.start(), verb=m.group(1).upper(), template=s.value,
                 controller_template=None)
    for m in _DI_GEN.finditer(code):
        iface = " ".join(m.group(1).split())
        fact("di_bind", from_at(m.start()), iface, m.start(), impl=" ".join((m.group(2) or iface).split()),
             ns=ns_at(m.start()))
    for m in _DI_TYPEOF.finditer(code):
        fact("di_bind", from_at(m.start()), bare(m.group(1)), m.start(), impl=bare(m.group(2)), ns=ns_at(m.start()))
    for m in _HTTP_CLIENT.finditer(code):
        p = m.end() - 1
        pend = textutil.match_paren(code, p)
        args = f.restore(p + 1, pend if pend > 0 else p + 1)[:300]
        name_lit = f.string_at(_SKIP_WS.match(code, p + 1).end())
        fact("http_client", from_at(m.start()), m.group(2) or m.group(1) or (name_lit.value if name_lit else None),
             m.start(), iface=m.group(1) if m.group(2) else None, impl=m.group(2) or m.group(1),
             name=name_lit.value if name_lit else None, args=args, ns=ns_at(m.start()))
    for m in _PKG_USE.finditer(code):
        fact("package_use", from_at(m.start()), m.group(1), m.start())
    for m in _NEW.finditer(code):
        if m.group(1) not in KEYWORDS:
            fact("new", from_at(m.start()), m.group(1), m.start(), ns=ns_at(m.start()))

    # ---- calls inside method bodies
    for mt in methods:
        if not mt["body"]:
            continue
        t = mt["t"]
        scope = {**t["fields"], **mt["locals"]}
        ctor_params = {n: ty for c in methods if c["t"] is t and c["ctor"] for ty, n in c["params"]}
        mediators = {n for n, ty in {**ctor_params, **scope}.items() if bare(ty) in MEDIATOR_TYPES}
        mediators |= {"_" + n for n in mediators}
        a, b = mt["body"]
        for m in _CALL.finditer(code, a, b):
            recv, name, gen = m.group(1), m.group(2), m.group(3)
            if name in KEYWORDS or code[max(0, m.start() - 6):m.start()].rstrip().endswith("new"):
                continue
            if recv in KEYWORDS - {"this", "base"}:
                recv = None
            p = m.end() - 1
            pend = textutil.match_paren(code, p)
            pend = pend if 0 < pend <= b else min(b, p + 200)
            args = f.restore(p + 1, pend)[:200]
            arg0 = _SKIP_WS.match(code, p + 1).end()
            new_arg = _NEW_ARG.match(code, p + 1)
            ns = t["ns"]
            fact("call", mt["id"], name, m.start(2), receiver=recv, name=name, args_text=args, ns=ns)
            if name in ("Send", "Publish") and recv in mediators:
                var = _IDENT_ARG.match(code, p + 1)
                fact("mediatr_send" if name == "Send" else "mediatr_publish", mt["id"],
                     new_arg.group(1) if new_arg else (var.group(1) if var else None), m.start(2),
                     type=new_arg.group(1) if new_arg else None, var=None if new_arg or not var else var.group(1),
                     ns=ns)
            elif name in ("Publish", "Send") and (gen or new_arg):
                fact("publish" if name == "Publish" else "send", mt["id"], bare(gen) if gen else new_arg.group(1),
                     m.start(2), receiver=recv, ns=ns)
            elif name in HTTP_VERBS:
                s = f.string_at(arg0)
                if s is not None:
                    fact("http_call", mt["id"], s.value, m.start(2), verb=HTTP_VERBS[name], url=s.value,
                         receiver=recv, method=name)
            elif name in ("View", "PartialView") and recv is None:
                s = f.string_at(arg0)
                ctrl = t["name"][:-10] if t["name"].endswith("Controller") else t["name"]
                fact("view_return", mt["id"], s.value if s else None, m.start(2), view=s.value if s else None,
                     controller=ctrl, action=mt["name"], partial=name == "PartialView")

    return {"nodes": [nodes[k] for k in sorted(nodes)], "edges": edges, "facts": facts}


def extract_csproj(rel, text, ctx):
    stem = posixpath.splitext(posixpath.basename(rel))[0]
    m = re.search(r"<AssemblyName>\s*([^<\s]+)\s*</AssemblyName>", text)
    name = m.group(1) if m else stem
    pid = f"project:{name}"
    nlines = max(1, text.count("\n") + (0 if text.endswith("\n") else 1))
    nodes = [make_node(id=pid, kind="project", name=name, qname=name, file=rel, line_start=1, line_end=nlines,
                       lang="csproj")]
    edges = [{"src": pid, "dst": f"file:{rel}", "type": "contains", "confidence": "EXTRACTED", "evidence": f"{rel}:1"}]
    facts = []
    base = posixpath.dirname(rel)
    for m in re.finditer(r"<ProjectReference\s+Include\s*=\s*\"([^\"]+)\"", text):
        path = posixpath.normpath(posixpath.join(base, m.group(1).replace("\\", "/")))
        facts.append({"kind": "project_ref", "from": pid, "target": path, "line": text.count("\n", 0, m.start()) + 1,
                      "extra": {}})
    for m in re.finditer(r"<PackageReference\s+(?:Include|Update)\s*=\s*\"([^\"]+)\"", text):
        pkg = m.group(1)
        if pkg == "MediatR" or pkg.startswith(("MediatR.", "MassTransit", "Ocelot")):
            facts.append({"kind": "package", "from": pid, "target": pkg, "line": text.count("\n", 0, m.start()) + 1,
                          "extra": {}})
    return {"nodes": nodes, "edges": edges, "facts": facts}
