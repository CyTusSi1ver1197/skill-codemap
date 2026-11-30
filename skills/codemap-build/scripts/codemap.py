"""codemap-build CLI. Run: python -I codemap.py <command> [--root <target>]

Exit codes: 0 OK, 2 usage error or feature module not installed, 5 no graph.json."""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from codemap_lib import cache, config, model, registry, safe_io, walk  # noqa: E402

GRAPH = "graph.json"


def _parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=".", help="target repository root (default: current directory)")
    p = argparse.ArgumentParser(prog="codemap", description="Build a code map of a repository.")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", parents=[common], help="extract and write .codemap/graph.json")
    b.add_argument("--update", action="store_true", help="re-parse only changed files")
    b.add_argument("--exclude", action="append", default=[], metavar="GLOB")
    b.add_argument("--resolution", type=float)
    b.add_argument("--exclude-hubs", type=int)
    b.add_argument("--no-html", action="store_true")
    sub.add_parser("report", parents=[common])
    h = sub.add_parser("html", parents=[common])
    h.add_argument("--node-limit", type=int)
    sn = sub.add_parser("semantic-next", parents=[common])
    sn.add_argument("--batch", type=int)
    sa = sub.add_parser("semantic-apply", parents=[common])
    sa.add_argument("n", type=int)
    sub.add_parser("status", parents=[common])
    sub.add_parser("suggest-instructions", parents=[common])
    return p


def _read_graph(root):
    g = safe_io.read_json(root, GRAPH)
    if not isinstance(g, dict):
        print("codemap: no .codemap/graph.json; run build first", file=sys.stderr)
        return None
    return g


def _extractor_id(fn):
    return f"{fn.__module__.rsplit('.', 1)[-1]}.{fn.__name__}" if fn else "-"


def _decode(data: bytes) -> str:
    text = data.decode("utf-8", errors="replace")
    return text[1:] if text.startswith("﻿") else text


def _extract(sf, data, fn, root, cfg, warnings) -> dict:
    text = _decode(data)
    lines = text.count("\n") + (0 if not text or text.endswith("\n") else 1)
    res = {"nodes": [], "edges": [], "facts": []}
    if fn is not None:
        try:
            out = fn(sf.rel, text, {"root": root, "config": cfg, "rel": sf.rel}) or {}
            res = {k: list(out.get(k, [])) for k in ("nodes", "edges", "facts")}
        except Exception as e:  # one bad file must not stop the build
            warnings.append(f"extract failed: {sf.rel}: {type(e).__name__}")
    res["lines"] = max(lines, 1)
    return res


def _merge(index, sf, result, facts):
    rel = sf.rel
    remap = {}
    fid = index.add_node(model.make_node(id=f"file:{rel}", kind="file", name=rel.rsplit("/", 1)[-1], qname=rel,
                                         file=rel, line_start=1, line_end=result.get("lines", 1), lang=sf.lang))
    remap[f"file:{rel}"] = fid
    for n in result.get("nodes", []):
        remap[n["id"]] = index.add_node({"file": rel, "lang": sf.lang, **n})
    for e in result.get("edges", []):
        index.add_edge(remap.get(e["src"], e["src"]), remap.get(e["dst"], e["dst"]), e["type"],
                       e.get("confidence", "EXTRACTED"), e.get("evidence"))
    for f in result.get("facts", []):
        facts.append({**f, "from": remap.get(f.get("from"), f.get("from")), "file": rel})


def cmd_build(root: Path, args) -> int:
    t0 = time.perf_counter()
    cfg = config.load_config(root)
    files, skipped = walk.walk(root, cfg, args.exclude)
    old = cache.load(root) if args.update else {}
    new, facts, by_lang = {}, [], {}
    warnings = list(registry.WARNINGS)
    index = model.GraphIndex()
    reextracted = 0
    for sf in files:
        data = (root / sf.rel).read_bytes()
        digest = cache.sha256_bytes(data)
        fn = registry.EXTRACTORS.get(sf.lang)
        xid = _extractor_id(fn)
        ent = old.get(sf.rel)
        if isinstance(ent, dict) and ent.get("sha256") == digest and ent.get("extractor") == xid:
            result = ent["result"]
        else:
            reextracted += 1
            result = _extract(sf, data, fn, root, cfg, warnings)
        new[sf.rel] = {"sha256": digest, "size": sf.size, "extractor": xid, "result": result}
        by_lang[sf.lang] = by_lang.get(sf.lang, 0) + 1
        _merge(index, sf, result, facts)
    stats = {"files": len(files), "by_lang": by_lang, "skipped": skipped, "reextracted": reextracted,
             "warnings": warnings, "layer_violations": None, "cross_service_direct": None}
    ctx = {"root": root, "config": cfg, "rel": None, "stats": stats, "args": args}
    for resolve in registry.RESOLVERS:
        resolve(index, facts, ctx)
    stats["nodes"] = len(index.nodes)
    stats["edges"] = sum(1 for k in index.edges if k[0] in index.nodes and k[1] in index.nodes)
    communities = None
    cl = registry.FEATURES.get("cluster")
    if cl is not None:
        res = args.resolution if args.resolution is not None else cfg["resolution"]
        communities = cl.cluster(index, res, file_hashes={rel: e["sha256"] for rel, e in new.items()})
        cl.hubs(index, exclude_n=args.exclude_hubs or 0, exclude_names=cfg["exclude_hubs"],
                communities=communities)
    stats["seconds"] = round(time.perf_counter() - t0, 2)
    graph = index.to_json(stats, communities)
    _attach_summaries(root, graph)
    safe_io.write_json(root, GRAPH, graph, compact=True)
    cache.save(root, new)
    if "report" in registry.FEATURES:
        registry.FEATURES["report"].write_report(root, graph)
    if "html" in registry.FEATURES and not args.no_html:
        registry.FEATURES["html"].write_html(root, graph, cfg["node_limit"])
    print(f"codemap: {stats['files']} files, {stats['nodes']} nodes, {stats['edges']} edges, "
          f"{len(communities or [])} communities in {stats['seconds']}s ({reextracted} re-extracted)")
    if warnings:
        print(f"codemap: {len(warnings)} warnings (see stats.warnings in .codemap/graph.json)", file=sys.stderr)
    return 0


def _attach_summaries(root, graph):
    """Cached community summaries (F1-S05 plugs in through FEATURES; no-op until it is installed)."""
    sem = registry.FEATURES.get("semantic")
    if sem is not None and hasattr(sem, "attach_cached"):
        sem.attach_cached(root, graph)


def current_hashes(root: Path, cfg: dict) -> dict:
    files, _ = walk.walk(root, cfg)
    return {sf.rel: cache.sha256_bytes((root / sf.rel).read_bytes()) for sf in files}


def stale_files(root: Path, cfg: dict, hashes=None) -> list:
    hashes = current_hashes(root, cfg) if hashes is None else hashes
    old = cache.load(root)
    stale = [rel for rel, h in hashes.items() if old.get(rel, {}).get("sha256") != h]
    return sorted(stale + [rel for rel in old if rel not in hashes])


def stale_communities(graph: dict, hashes: dict) -> list:
    cl = registry.FEATURES.get("cluster")
    if cl is None:
        return []
    files = {}
    for n in graph.get("nodes", []):
        if n.get("community") is not None and n.get("file"):
            files.setdefault(n["community"], set()).add(n["file"])
    return [c for c in graph.get("communities") or []
            if cl.community_key(files.get(c["id"], ()), hashes) != c.get("key")]


def cmd_status(root: Path, args) -> int:
    g = _read_graph(root)
    if g is None:
        return 5
    s = g.get("stats", {})
    hashes = current_hashes(root, config.load_config(root))
    print(f"built_at: {g.get('built_at')}")
    print(f"files: {s.get('files')}  nodes: {s.get('nodes')}  edges: {s.get('edges')}  "
          f"communities: {len(g.get('communities') or [])}")
    print(f"stale files: {len(stale_files(root, None, hashes))}")
    stale = stale_communities(g, hashes)
    print(f"stale communities: {len(stale)}")
    for c in stale[:20]:
        print(f"  C{c['id']} {_clean(c.get('label'))}")
    return 0


def _clean(x) -> str:
    t = "".join(ch if ch.isprintable() else " " for ch in str(x))
    return t[:120]


def cmd_suggest(root: Path, args) -> int:
    q = Path(__file__).resolve().parents[2] / "codemap-query" / "scripts" / "codemap_query.py"
    path = str(q) if q.is_file() else "<codemap-query>/scripts/codemap_query.py"
    print(f'Before searching or reading code, run: python -I {path} query "<what you are looking for>" and read '
          "only the returned file:line ranges; if it reports stale files or no graph, ask to run codemap-build "
          "with --update.")
    return 0


FEATURE_OF = {"report": "report", "html": "html", "semantic-next": "semantic", "semantic-apply": "semantic"}


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"codemap: --root is not a directory: {args.root}", file=sys.stderr)
        return 2
    if args.cmd == "build":
        return cmd_build(root, args)
    if args.cmd == "status":
        return cmd_status(root, args)
    if args.cmd == "suggest-instructions":
        return cmd_suggest(root, args)
    feature = FEATURE_OF[args.cmd]
    if feature not in registry.FEATURES:
        print(f"codemap: {feature} not installed", file=sys.stderr)
        return 2
    mod = registry.FEATURES[feature]
    if args.cmd == "semantic-next":
        rc = mod.next_batch(root, args.batch if args.batch is not None else 8)
        return rc if isinstance(rc, int) else 0
    if args.cmd == "semantic-apply":
        rc = mod.apply_batch(root, args.n)
        return rc if isinstance(rc, int) else 0
    g = _read_graph(root)
    if g is None:
        return 5
    if args.cmd == "report":
        _attach_summaries(root, g)
        mod.write_report(root, g)
        print(f"codemap: wrote {safe_io.codemap_dir(root) / 'CODEMAP_REPORT.md'}")
        return 0
    limit = args.node_limit if args.node_limit is not None else config.load_config(root)["node_limit"]
    mod.write_html(root, g, limit)
    print(f"codemap: wrote {safe_io.codemap_dir(root) / 'graph.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
