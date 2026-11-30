# codemap vs Graphify: feature parity

Status is taken from the implementation in `skills/codemap-build` and `skills/codemap-query` (F1-S01 to F4-S01).

| Graphify feature | codemap equivalent | Status (done/partial/not planned) | Note |
|---|---|---|---|
| AST extraction (~40 languages) | Standard-library extractors for 7 targeted languages: C#, Razor `.cshtml`, JS/JSX/TS/TSX, LESS, Python (`ast`), Markdown, config (csproj, appsettings URL reader, docker-compose, ocelot.json, webpack.config.js) | partial | Targeted at .NET microservices + webpack front ends; no tree-sitter (R1: stdlib only). C#/JS are pattern-based, Python uses `ast`. |
| calls / imports / inherits edges | `calls`, `imports`, `inherits`, `implements`, `references`, `injects`, `contains` | done | Cross-file resolution in `resolve_csharp`, `resolve_web`, `resolve_python`. |
| Confidence labels | `EXTRACTED` / `INFERRED` / `AMBIGUOUS` on every edge, with `evidence` `file:line` | done | AMBIGUOUS = 2-3 candidates, one edge each; > 3 candidates gives no edge. |
| Leiden communities | Deterministic Louvain per service, seeded by layer (`cluster.py`) | partial | Louvain instead of Leiden (simpler in pure Python); `--resolution` supported. |
| Community labels | Labels from hub nodes; semantic pass lets the agent's model write label + summary per community | done | Cached in `summaries.json`, re-run only for changed communities. |
| God nodes | "Hubs" section of `CODEMAP_REPORT.md`; `--exclude-hubs N` | done | |
| Surprising connections | "Surprising connections" + "Layer violations" + "Cross-service flows" report sections | done | |
| Suggested questions | "Suggested questions" report section | done | |
| GRAPH_REPORT.md | `.codemap/CODEMAP_REPORT.md` | done | |
| graph.html | `.codemap/graph.html`: offline, no CDN; community overview, drill-down, all-nodes view up to `--node-limit` (default 5,000) | done | |
| graph.json | `.codemap/graph.json`, schema v1, deterministic | done | |
| query / path / explain | `codemap_query.py query`, `path`, `explain`, plus `neighbors`, `community`, `stats` | done | `path` prints its weakest confidence. |
| budget / depth | `query --budget` (default 2,000 tokens) and `--depth` | done | |
| `--update` | `build --update`: sha256 cache, re-extracts changed files only | done | 8,000 files: update 8.9 s (perf.py). |
| `--cluster-only` | - | not planned | A full `--update` is fast enough. |
| watch mode | - | not planned | Run `build --update` on demand. |
| git hooks | - | not planned | Security: no hooks (DC-7). |
| MCP server | - | not planned | Security: no MCP, no network (DC-7). |
| merge-graphs | - | not planned | One repo with many `.csproj` (Q-26). |
| PR tools | - | not planned | Later. |
| `--wiki` / SVG / Mermaid export | - | not planned | Later. |
| Ignore files | `.gitignore` + `.codemapignore` + `build --exclude GLOB`; secret files never read | done | |
| Semantic extraction of docs / PDF / images | Markdown only: headings become `doc` nodes with `mentions` edges; semantic summaries per community | partial | No PDF or image extraction. |
| Framework links (not in Graphify) | Razor views/partials/layouts (`renders`, `uses_model`, `loads`), webpack bundles (`bundles`), LESS `@import` chain, Ocelot gateway (`routes_to`), HttpClient (`http_calls`), MassTransit (`publishes`, `sends`, `consumed_by`), MediatR (`mediatr_send`, `mediatr_publish`), clean-architecture layers and layer violations | done | codemap-only. |
