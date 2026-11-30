"""Resolve web facts: JS/LESS imports, JSX renders, webpack bundles, Razor layouts/partials/
view components/assets/models, and MVC action -> view by convention. http_call facts are left for xservice."""
import posixpath
from collections import defaultdict

try:
    from .resolve_csharp import find_types
except ImportError:  # resolve_csharp not installed: no C# links
    find_types = None

JS_EXT = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx")
TRY_EXT = ("", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".less", ".css",
           "/index.js", "/index.jsx", "/index.ts", "/index.tsx")


def _ev(f):
    return f"{f['file']}:{f['line']}"


def _norm(p):
    p = posixpath.normpath(p)
    return "" if p == "." else p


def _app_root(rel):
    parts = rel.split("/")
    for i in range(len(parts) - 2, -1, -1):
        if parts[i] in ("Views", "Pages"):
            return "/".join(parts[:i])
    return posixpath.dirname(rel)


def _join(*parts):
    return _norm("/".join(p for p in parts if p))


def _confidence(hits, single):
    if len(hits) == 1:
        return [(hits[0], single)]
    if 1 < len(hits) <= 3:
        return [(h, "AMBIGUOUS") for h in hits]
    return []


def resolve(index, facts, ctx):
    nodes = index.nodes
    warnings = ctx["stats"].setdefault("warnings", [])
    by_kind = defaultdict(list)
    for f in facts:
        by_kind[f["kind"]].append(f)

    def target_node(rel):
        for prefix in ("module:", "stylesheet:"):
            if prefix + rel in nodes:
                return prefix + rel
        return None

    def find_path(base):
        for ext in TRY_EXT:
            t = target_node(_norm(base + ext)) if base else None
            if t:
                return t
        return None

    # ---- webpack: warnings, aliases, bundles
    for f in by_kind["webpack_ambiguous"]:
        warnings.append(f"webpack: {f['file']}:{f['line']}: non-literal {f['target']}")
    aliases = defaultdict(dict)  # webapp_dir -> {alias: path from root}
    for f in by_kind["alias"]:
        x = f.get("extra") or {}
        if "webapp_dir" not in x:
            continue
        aliases[x["webapp_dir"]][f["target"]] = _join(x["webapp_dir"], x["path"])
    webapps = sorted({(f.get("extra") or {}).get("webapp_dir") for k in ("webpack_entry", "alias", "webpack_ambiguous")
                      for f in by_kind[k]} - {None}, key=len, reverse=True)

    def webapp_of(rel):
        for w in webapps:
            if not w or rel.startswith(w + "/"):
                return w
        return None

    bundles = []  # (bundle id, webapp dir, served path)
    for f in by_kind["webpack_entry"]:
        x = f["extra"]
        mod = find_path(_join(x["webapp_dir"], x["entry_path"]))
        if mod:
            index.add_edge(f["from"], mod, "bundles", "EXTRACTED", _ev(f))
        path = x["bundle_id"][len("bundle:"):]
        served = path[len(x["webapp_dir"]) + 1:] if x["webapp_dir"] else path
        if served.startswith("wwwroot/"):
            served = served[len("wwwroot/"):]
        bundles.append((f["from"], x["webapp_dir"], served))
    bundles = sorted(set(bundles))

    # ---- JS / LESS imports
    bindings = defaultdict(dict)  # file -> {local: (module id, imported)}
    for f in by_kind["import"]:
        rel, spec = f["file"], f["target"] or ""
        if not rel.lower().endswith(JS_EXT):
            continue
        base = None
        w = webapp_of(rel)
        for key in sorted(aliases.get(w, {}), key=len, reverse=True):
            if spec == key or spec.startswith(key + "/"):
                base = aliases[w][key] + spec[len(key):]
                break
        if base is None and spec.startswith("."):
            base = posixpath.join(posixpath.dirname(rel), spec)
        dst = find_path(base) if base is not None else None
        if not dst:
            continue
        index.add_edge(f["from"], dst, "imports", "EXTRACTED", _ev(f))
        for local, imported in (f["extra"].get("bindings") or {}).items():
            bindings[rel][local] = (dst, imported)
    for f in by_kind["less_import"]:
        spec = f["target"]
        if spec.startswith(("~", "http:", "https:", "//", "data:")):
            continue
        base = posixpath.join(posixpath.dirname(f["file"]), spec)
        for ext in ("", ".less", ".css"):
            dst = f"stylesheet:{_norm(base + ext)}"
            if dst in nodes:
                index.add_edge(f["from"], dst, "imports", "EXTRACTED", _ev(f))
                break

    # ---- JSX renders
    comps = defaultdict(list)  # name -> component ids
    comps_in = defaultdict(list)  # module rel -> component ids
    for cid in sorted(index.by_kind.get("component", ())):
        n = nodes[cid]
        comps[n["name"]].append(cid)
        comps_in[n["file"]].append(cid)
    for f in by_kind["render"]:
        rel, name = f["file"], f["target"]
        head, _, tail = name.partition(".")
        hit = None
        bound = bindings[rel].get(head)
        if bound and bound[0].startswith("module:"):
            mrel = bound[0][len("module:"):]
            cands = comps_in.get(mrel, [])
            want = tail if bound[1] == "*" and tail else (head if bound[1] == "default" else bound[1])
            named = [c for c in cands if nodes[c]["name"] == want]
            if named:
                hit = named[0]
            elif bound[1] == "default" and len(cands) == 1:
                hit = cands[0]
        if hit:
            index.add_edge(f["from"], hit, "renders", "EXTRACTED", _ev(f))
            continue
        w = webapp_of(rel)
        want = tail or head
        same = [c for c in comps.get(want, []) if w is None or not w or nodes[c]["file"].startswith(w + "/")]
        for c, conf in _confidence([c for c in same if c != f["from"]], "INFERRED"):
            index.add_edge(f["from"], c, "renders", conf, _ev(f))

    # ---- Razor
    views = {nodes[v]["file"]: v for v in sorted(index.by_kind.get("view", ())) if nodes[v].get("file")}

    def find_view(from_rel, name, app=None):
        """ASP.NET search: explicit path, own folder (Views/<Controller>), Views/Shared, Pages/Shared."""
        if not name:
            return None
        app = _app_root(from_rel) if app is None else app
        if name.startswith(("~/", "/")):
            cands = [_join(app, name.lstrip("~/"))]
        elif name.lower().endswith(".cshtml"):
            cands = [_join(posixpath.dirname(from_rel), name)]
        else:
            cands = [_join(posixpath.dirname(from_rel), name + ".cshtml"),
                     _join(app, "Views/Shared", name + ".cshtml"), _join(app, "Pages/Shared", name + ".cshtml")]
        for c in cands:
            if not c.lower().endswith(".cshtml"):
                c += ".cshtml"
            if c in views:
                return views[c]
        return None

    has_layout = {f["file"] for f in by_kind["layout"] if f["file"].endswith(".cshtml")}
    for f in by_kind["layout"] + by_kind["render_partial"]:
        if f["file"].endswith(".cshtml"):
            v = find_view(f["file"], f["target"])
            if v:
                index.add_edge(f["from"], v, "renders", "EXTRACTED", _ev(f))
    starts = []  # (folder, layout view id, fact)
    for f in by_kind["default_layout"]:
        v = find_view(f["file"], f["target"])
        if v:
            starts.append((f["extra"]["folder"], v, f))
    starts.sort(key=lambda s: len(s[0]), reverse=True)
    for rel, vid in sorted(views.items()):
        base = posixpath.basename(rel)
        if rel in has_layout or base.startswith("_"):
            continue
        for folder, lay, f in starts:
            if (not folder or rel.startswith(folder + "/")) and lay != vid:
                index.add_edge(vid, lay, "renders", "INFERRED", _ev(f))
                break
    for f in by_kind["render_vc"]:
        if not f["file"].endswith(".cshtml"):
            continue
        app = _app_root(f["file"])
        v = views.get(_join(app, "Views/Shared/Components", f["target"], "Default.cshtml"))
        if v:
            index.add_edge(f["from"], v, "renders", "EXTRACTED", _ev(f))
        if find_types:
            for t, conf in _confidence([t for t, _ in find_types(index, f["target"] + "ViewComponent")],
                                       "EXTRACTED"):
                index.add_edge(f["from"], t, "renders", conf, _ev(f))
    for f in by_kind["load_asset"]:
        if not f["file"].endswith(".cshtml"):
            continue
        src = (f["target"] or "").split("?", 1)[0].split("#", 1)[0]
        if src.startswith(("http:", "https:", "//")):
            continue
        app = _app_root(f["file"])
        clean = src.lstrip("~").lstrip("/")
        if clean.startswith("wwwroot/"):
            clean = clean[len("wwwroot/"):]
        hits = [b for b, _, served in bundles if served == clean] or \
            [b for b, _, served in bundles if posixpath.basename(served) == posixpath.basename(clean)]
        local = [b for b, w, _ in bundles if b in hits and (not app or w == app or w.startswith(app + "/"))]
        hits = sorted(set(local or hits))
        if hits:
            for b, conf in _confidence(hits, "EXTRACTED"):
                index.add_edge(f["from"], b, "loads", conf, _ev(f))
            continue
        if clean.lower().endswith((".less", ".css")):
            base = posixpath.dirname(f["file"]) if not src.startswith(("~", "/")) else app
            for c in (_join(base, clean), _join(base, "wwwroot", clean)):
                if f"stylesheet:{c}" in nodes:
                    index.add_edge(f["from"], f"stylesheet:{c}", "loads", "EXTRACTED", _ev(f))
                    break
    if find_types:
        for f in by_kind["model"]:
            if f["file"].endswith(".cshtml"):
                for t, conf in find_types(index, f["target"]):
                    index.add_edge(f["from"], t, "uses_model", "AMBIGUOUS" if conf == "AMBIGUOUS" else "INFERRED",
                                   _ev(f))

    # ---- MVC convention: action -> view
    projects = sorted({posixpath.dirname(nodes[i]["file"]) for i in index.by_kind.get("file", ())
                       if (nodes[i].get("file") or "").lower().endswith(".csproj")}, key=len, reverse=True)
    for f in by_kind["view_return"]:
        x = f.get("extra") or {}
        rel = f["file"]
        app = next((p for p in projects if not p or rel.startswith(p + "/")), None)
        if app is None:
            app = rel.split("/Controllers/", 1)[0] if "/Controllers/" in rel else posixpath.dirname(rel)
        name = x.get("view") or x.get("action")
        if not name:
            continue
        if name.startswith(("~/", "/")) or name.lower().endswith(".cshtml"):
            path = _join(app, name.lstrip("~/"))
            v = views.get(path if path.lower().endswith(".cshtml") else path + ".cshtml")
            if v:
                index.add_edge(f["from"], v, "renders", "EXTRACTED", _ev(f))
            continue
        for c in (_join(app, "Views", x.get("controller") or "", name + ".cshtml"),
                  _join(app, "Views/Shared", name + ".cshtml")):
            if c in views:
                index.add_edge(f["from"], views[c], "renders", "INFERRED", _ev(f))
                break
