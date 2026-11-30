"""Static plug-in registry. A missing module is skipped with one warning; a real import
error inside an existing module still fails. No importlib (security rule R2).
Note: `from . import x` raises plain ImportError on Python 3.11 when x is missing,
so absolute `import codemap_lib.x as x` is used to get ModuleNotFoundError(name=...)."""

WARNINGS = []


def _missing(e, name):
    if e.name != f"{__package__}.{name}":
        raise e
    WARNINGS.append(f"module {name} not installed")
    return None


try:
    import codemap_lib.lang_csharp as lang_csharp
except ModuleNotFoundError as e:
    lang_csharp = _missing(e, "lang_csharp")
try:
    import codemap_lib.lang_razor as lang_razor
except ModuleNotFoundError as e:
    lang_razor = _missing(e, "lang_razor")
try:
    import codemap_lib.lang_js as lang_js
except ModuleNotFoundError as e:
    lang_js = _missing(e, "lang_js")
try:
    import codemap_lib.lang_webpack as lang_webpack
except ModuleNotFoundError as e:
    lang_webpack = _missing(e, "lang_webpack")
try:
    import codemap_lib.lang_less as lang_less
except ModuleNotFoundError as e:
    lang_less = _missing(e, "lang_less")
try:
    import codemap_lib.lang_python as lang_python
except ModuleNotFoundError as e:
    lang_python = _missing(e, "lang_python")
try:
    import codemap_lib.lang_markdown as lang_markdown
except ModuleNotFoundError as e:
    lang_markdown = _missing(e, "lang_markdown")
try:
    import codemap_lib.lang_config as lang_config
except ModuleNotFoundError as e:
    lang_config = _missing(e, "lang_config")
try:
    import codemap_lib.resolve_csharp as resolve_csharp
except ModuleNotFoundError as e:
    resolve_csharp = _missing(e, "resolve_csharp")
try:
    import codemap_lib.resolve_web as resolve_web
except ModuleNotFoundError as e:
    resolve_web = _missing(e, "resolve_web")
try:
    import codemap_lib.resolve_python as resolve_python
except ModuleNotFoundError as e:
    resolve_python = _missing(e, "resolve_python")
try:
    import codemap_lib.layers as layers
except ModuleNotFoundError as e:
    layers = _missing(e, "layers")
try:
    import codemap_lib.xservice as xservice
except ModuleNotFoundError as e:
    xservice = _missing(e, "xservice")
try:
    import codemap_lib.cluster as cluster
except ModuleNotFoundError as e:
    cluster = _missing(e, "cluster")
try:
    import codemap_lib.report as report
except ModuleNotFoundError as e:
    report = _missing(e, "report")
try:
    import codemap_lib.semantic as semantic
except ModuleNotFoundError as e:
    semantic = _missing(e, "semantic")
try:
    import codemap_lib.html as html
except ModuleNotFoundError as e:
    html = _missing(e, "html")


def _fn(mod, attr):
    return getattr(mod, attr) if mod is not None else None


EXTRACTORS = {lang: fn for lang, fn in (
    ("cs", _fn(lang_csharp, "extract")),
    ("csproj", _fn(lang_csharp, "extract_csproj")),
    ("cshtml", _fn(lang_razor, "extract")),
    ("js", _fn(lang_js, "extract")),
    ("ts", _fn(lang_js, "extract")),
    ("webpack", _fn(lang_webpack, "extract")),
    ("less", _fn(lang_less, "extract")),
    ("py", _fn(lang_python, "extract")),
    ("md", _fn(lang_markdown, "extract")),
    ("config", _fn(lang_config, "extract")),
    ("compose", _fn(lang_config, "extract")),
) if fn is not None}

RESOLVERS = [m.resolve for m in (resolve_csharp, resolve_web, resolve_python, layers, xservice) if m is not None]

FEATURES = {name: m for name, m in (("cluster", cluster), ("report", report), ("semantic", semantic),
                                    ("html", html)) if m is not None}
