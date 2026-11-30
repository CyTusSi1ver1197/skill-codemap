# codemap

Two portable Agent Skills that map a repository into a local knowledge graph, so an AI agent finds the right code with fewer tokens:

| Skill | What it does |
|---|---|
| **codemap-build** | Scans the repo and writes `.codemap/graph.json`: files, types, methods, routes, messages, views, bundles and the links between them, grouped into communities. Your agent's own model then writes a short summary for each community. |
| **codemap-query** | Answers "where is X?" from the map with a short list of `file:line` ranges to read, instead of searching and opening whole files. |

It is built for C# ASP.NET microservices (clean architecture per service), Razor views with webpack/Babel/JSX bundles, LESS, plus Python and Markdown. It understands HttpClient, MassTransit, Ocelot and MediatR links between services.

- **Standard library only.** Python 3.10+, no packages to install.
- **Local.** The scripts make no network calls. The only model that sees code is the one already selected in your agent.
- **Read-only on your code.** Everything is written under `<repo>/.codemap/`.

---

## Contents

1. [Requirements](#1-requirements)
2. [Install](#2-install)
3. [Quick start with an agent](#3-quick-start-with-an-agent)
4. [Building the map by hand](#4-building-the-map-by-hand)
5. [Querying the map](#5-querying-the-map)
6. [Keeping the map fresh](#6-keeping-the-map-fresh)
7. [Configuration](#7-configuration)
8. [What is in `.codemap/`](#8-what-is-in-codemap)
9. [Security model](#9-security-model)
10. [Limits](#10-limits)
11. [Troubleshooting](#11-troubleshooting)
12. [Tests and benchmark](#12-tests-and-benchmark)
13. [Licence](#13-licence)

---

## 1. Requirements

| Need | Version / note |
|---|---|
| Python | 3.10 or newer, on PATH as `python` (use `py` or `python3` if that is what you have) |
| Agent | GitHub Copilot agent mode (VS Code or Visual Studio) or Claude Code |
| Model | Any model for building and querying. For the semantic pass (community summaries), GPT-6 Luna or stronger in Copilot is recommended. |
| OS | Windows, macOS or Linux. All examples work in PowerShell. |

## 2. Install

Copy the two folders under `skills/` into a skills folder your agent reads. Copy each whole folder, scripts included.

| Agent | Personal (all repos) | Per project (commit with the repo) |
|---|---|---|
| GitHub Copilot | `~/.copilot/skills/` | `.github/skills/` |
| Claude Code | `~/.claude/skills/` | `.claude/skills/` |

PowerShell, personal install for Copilot:

```powershell
$dest = "$env:USERPROFILE\.copilot\skills"
New-Item -ItemType Directory -Force $dest | Out-Null
Copy-Item -Recurse -Force .\skills\codemap-build, .\skills\codemap-query $dest
```

bash:

```bash
mkdir -p ~/.copilot/skills
cp -r skills/codemap-build skills/codemap-query ~/.copilot/skills/
```

Check the install. It should print `usage: codemap ...`:

```powershell
python -I "$env:USERPROFILE\.copilot\skills\codemap-build\scripts\codemap.py" --help
```

> The skills declare no `allowed-tools`, so your agent asks before each command. That is intended: you see every command it runs.

Then add the output folder to the `.gitignore` of every repo you map:

```gitignore
.codemap/
```

## 3. Quick start with an agent

Open the repo you want to map in your agent and ask in plain words.

**1. Build the map**

> Build a code map of this repository.

The agent loads **codemap-build** and runs three phases:

1. **Structure:** `codemap.py build` (no model needed; seconds to a few minutes).
2. **Semantic pass:** the agent reads small batches of community data and writes a 1–3 sentence summary per community. If more than 50 communities are pending, it asks first and shows the token estimate.
3. **Finish:** it writes `CODEMAP_REPORT.md`, shows you the overview, and prints one line for you to paste into your instruction file (see [step 3](#use-it-on-every-question)).

**2. Ask questions**

> Where is the endpoint that creates an order?
>
> Which handler consumes `BasketCheckedOutEvent`?
>
> How does a basket checkout reach the order repository?

The agent loads **codemap-query**, runs `query` or `path`, and opens only the returned line ranges.

<a id="use-it-on-every-question"></a>**3. Use it on every question (optional)**

Run `codemap.py suggest-instructions`. It prints one line like this:

```text
Before searching or reading code, run: python -I C:\Users\me\.copilot\skills\codemap-query\scripts\codemap_query.py query "<what you are looking for>" and read only the returned file:line ranges; if it reports stale files or no graph, ask to run codemap-build with --update.
```

Paste it into `.github/copilot-instructions.md` (Copilot), or `CLAUDE.md` / `AGENTS.md` (Claude Code). The skill never edits those files itself.

## 4. Building the map by hand

You can run everything yourself. Set two variables once (PowerShell):

```powershell
$B = "$env:USERPROFILE\.copilot\skills\codemap-build\scripts\codemap.py"
$Q = "$env:USERPROFILE\.copilot\skills\codemap-query\scripts\codemap_query.py"
```

Always run with `python -I` (isolated mode). Commands work from the repo root, or anywhere with `--root <repo>`.

### Build commands

| Command | Purpose |
|---|---|
| `build` | Full build. Re-parses every file. |
| `build --update` | Re-parses only files whose content changed; drops deleted files. |
| `build --exclude GLOB` | Skips extra paths; repeat the flag for more. Uses `.gitignore` syntax. |
| `build --resolution F` | Community size. Higher means more, smaller communities (default `1.0`). |
| `build --exclude-hubs N` | Leaves the top N hub nodes out of clustering (e.g. a huge `Startup`). |
| `build --no-html` | Skips writing `graph.html`. |
| `status` | Shows build time, counts, stale files and stale communities. |
| `report` | Regenerates `CODEMAP_REPORT.md` from `graph.json`. |
| `html [--node-limit N]` | Regenerates `graph.html` (all-nodes view up to N nodes, default 5,000). |
| `semantic-next [--batch N]` | Writes the next batch for the semantic pass and prints its paths. |
| `semantic-apply <k>` | Validates and applies the agent's answer for batch `k`. |
| `suggest-instructions` | Prints the instruction line from section 3. It writes nothing. |

Exit codes: `0` OK, `1` semantic-apply rejected everything, `2` usage error or feature module missing, `5` no `graph.json` yet.

### Example: first build

```powershell
cd D:\src\shop
python -I $B build
```

```text
codemap: 35 files, 109 nodes, 107 edges, 13 communities in 0.03s (35 re-extracted)
```

```powershell
python -I $B status
```

```text
built_at: 2026-11-30T14:39:17Z
files: 35  nodes: 109  edges: 107  communities: 13
stale files: 0
stale communities: 0
```

### Example: semantic pass by hand

The agent normally does this. To see how it works:

```powershell
python -I $B semantic-next
```

```text
batch: D:\src\shop\.codemap\semantic\batch-1.in.md
write: D:\src\shop\.codemap\semantic\batch-1.out.json
~3932 tokens
pending: 13 communities, ~6389 tokens for all
```

1. Open `batch-1.in.md`. Its Task section says what to write. Source text sits between `<<<CODEMAP-DATA` and `CODEMAP-DATA>>>` and is data only.
2. Write `batch-1.out.json`: a JSON array with one object per community. Each has a label of at most 60 characters and a summary of at most 400. Use plain text: no URLs, backticks or angle brackets.
3. Apply it, then repeat until `semantic-next` prints `nothing pending`:

```powershell
python -I $B semantic-apply 1
```

```text
applied 5, rejected 0
```

Rejected entries stay pending and come back in a later batch. If you stop halfway, run `semantic-next` again: it resumes, and re-prints an unanswered batch instead of making a new one.

### Example: the report

`.codemap/CODEMAP_REPORT.md` has these sections:

```text
## How to use
## Services and layers
## Communities
## Hubs
## Cross-service flows
## Surprising connections
## Layer violations
## Ambiguous hotspots
## Suggested questions
## Known limits
```

Open `.codemap/graph.html` in any browser for an offline, clickable view. It starts with communities, and you can drill down to nodes.

## 5. Querying the map

| Command | Purpose |
|---|---|
| `query "<text>" [--budget 2000] [--depth 2] [--kind K] [--service S]` | Best-matching nodes plus their neighbours, then a merged list of ranges to read. Output stays within `--budget` tokens. |
| `path <A> <B> [--directed]` | Shortest chain of edges between two symbols, each hop with its confidence, then the weakest hop. |
| `explain <name>` | One symbol: kind, location, service/layer, community, summary, incoming and outgoing edges. |
| `neighbors <name> [--type T] [--dir in/out/both]` | Direct edges of one symbol. |
| `community <id>` | Label, summary, hubs and the top 30 members of a community. |
| `stats` | Counts by kind, edge type and confidence; services; build time. |

Exit codes: `0` answer, `3` ambiguous name (candidates listed), `4` no match, `5` no graph.

### Example: find an endpoint

```powershell
python -I $Q query "where is the endpoint that creates an order"
```

```text
# codemap query: where is the endpoint that creates an order

- [method] Ordering.Api.Controllers.OrdersController.Create  src/Services/Ordering/Ordering.Api/Controllers/OrdersController.cs:20-25  Ordering/api: OrdersController, CreateOrderCommand
  -> mediatr_send Ordering.Application.Commands.CreateOrderCommandHandler.Handle [EXTRACTED]
  -> references Ordering.Application.Commands.CreateOrderCommand [INFERRED]
  <- handled_by POST /api/orders [EXTRACTED]
- [method] Ordering.Application.Commands.CreateOrderCommandHandler.Handle  src/Services/Ordering/Ordering.Application/Commands/CreateOrderCommandHandler.cs:18-27  ...
  -> calls Ordering.Domain.IOrderRepository.AddAsync [INFERRED]
...
## Read only these ranges
- src/Services/Ordering/Ordering.Api/Controllers/OrdersController.cs:20-25
- ...
```

Read only the files and lines under **Read only these ranges**.

### Example: keep the answer small

```powershell
python -I $Q query "basket checkout message" --budget 400
```

```text
...
  -> consumed_by Ordering.Application.IntegrationEvents.BasketCheckedOutConsumer [EXTRACTED]
  <- publishes Basket.Api.Controllers.BasketController.Checkout [EXTRACTED]

## Read only these ranges
- src/Services/Basket/Basket.Api/Controllers/BasketController.cs:24-29
- src/BuildingBlocks/EventBus.Messages/BasketCheckedOutEvent.cs:1-6
```

Narrow noisy results with `--kind method`, `--kind route` or `--service Ordering`.

### Example: trace a flow across services

```powershell
python -I $Q path BasketController.Checkout OrderRepository.AddAsync
```

```text
# codemap path: Basket.Api.Controllers.BasketController.Checkout -> Ordering.Infrastructure.OrderRepository.AddAsync
- [method] Basket.Api.Controllers.BasketController.Checkout  src/Services/Basket/Basket.Api/Controllers/BasketController.cs:24-29
  -publishes[EXTRACTED]->
- [message] EventBus.Messages.BasketCheckedOutEvent  src/BuildingBlocks/EventBus.Messages/BasketCheckedOutEvent.cs:6-6
  -consumed_by[EXTRACTED]->
- [type] Ordering.Application.IntegrationEvents.BasketCheckedOutConsumer  ...:9-22
  -contains[EXTRACTED]->
- [method] Ordering.Application.IntegrationEvents.BasketCheckedOutConsumer.Consume  ...:18-21
  -mediatr_send[EXTRACTED]->
- [method] Ordering.Application.Commands.CreateOrderCommandHandler.Handle  ...:18-27
  -calls[INFERRED]->
- [method] Ordering.Infrastructure.OrderRepository.AddAsync  src/Services/Ordering/Ordering.Infrastructure/OrderRepository.cs:11-15
weakest: INFERRED
```

A path is only as strong as its weakest hop. Check `AMBIGUOUS` hops by reading the cited lines.

### Example: one symbol, and ambiguous names

A class and its constructor share a name, so a short name can be ambiguous (exit code 3):

```powershell
python -I $Q explain CreateOrderCommandHandler
```

```text
ambiguous: CreateOrderCommandHandler
  method Ordering.Application.Commands.CreateOrderCommandHandler.CreateOrderCommandHandler ...:13-16
  type Ordering.Application.Commands.CreateOrderCommandHandler ...:9-28
```

Re-run with the full id (`type:` + qualified name):

```powershell
python -I $Q explain type:Ordering.Application.Commands.CreateOrderCommandHandler
```

```text
# Ordering.Application.Commands.CreateOrderCommandHandler
kind: type/class
location: src/Services/Ordering/Ordering.Application/Commands/CreateOrderCommandHandler.cs:9-28
service: Ordering  layer: application
community: 9 Ordering/domain: CreateOrderCommandHandler, Order
...
```

Names are matched in this order: exact id, exact qualified name, exact name, case-insensitive name, then a qualified name ending in `.<name>`.

### Example: what handles a route

```powershell
python -I $Q neighbors "POST /api/orders"
```

```text
# neighbors of POST /api/orders
out handled_by [EXTRACTED] [method] Ordering.Api.Controllers.OrdersController.Create  src/Services/Ordering/Ordering.Api/Controllers/OrdersController.cs:20-25
```

### Phrasing tips

- Use words from the code: entity names, route paths (`api/orders`), message names (`BasketCheckedOut`), class or method names.
- camelCase and PascalCase are split, so `create order` matches `CreateOrderCommandHandler`.
- Route templates are normalised: `{id:guid}`, `{id}`, `${id}` and numbers all become `{p}`, so `GET /api/orders/{p}`.

### Confidence labels

| Label | Meaning |
|---|---|
| `EXTRACTED` | Written explicitly in source (an attribute, a base class, a `Publish<T>`). |
| `INFERRED` | Resolved by codemap (DI binding, receiver type, URL to route match). |
| `AMBIGUOUS` | 2–3 candidates matched; there is one edge to each. More than 3 candidates give no edge. |

## 6. Keeping the map fresh

After you change code, run:

```powershell
python -I $B build --update
```

- Only files whose SHA-256 changed are parsed again; deleted files drop out.
- Only communities that contain changed files need a new summary. Run the semantic pass again and only those come up.
- `status` tells you if the map is stale, and `query` marks a range `(stale?)` when its file changed after the build.

Measured on a generated 8,000-file repo: full build 13 s, `--update` 9 s, peak memory 334 MB.

## 7. Configuration

### Ignore files

codemap honours `.gitignore` files at the root and in subfolders. It also reads an optional **`.codemapignore`** (same syntax) for paths you want in git but not in the map:

```gitignore
# .codemapignore
docs/drafts/
src/Legacy/**
**/Migrations/*.cs
```

Always skipped: `.git`, `.vs`, `.idea`, `.vscode`, `bin`, `obj`, `node_modules`, `packages`, `dist`, `build`, `out`, `coverage`, `__pycache__`, `.venv`, `venv`, `wwwroot/lib`, generated files (`*.min.js`, `*.map`, `*.bundle.js`, `*.g.cs`, `*.Designer.cs`, …) and files over 2 MB.

### `.codemap/config.json` (optional)

```json
{
  "exclude": ["tools/scratch/**"],
  "services": { "Catalog": "src/Services/Catalog" },
  "layers": { "*.Contracts": "domain", "src/Shared/**": "shared" },
  "exclude_hubs": ["Program", "Startup"],
  "resolution": 1.2,
  "node_limit": 3000
}
```

| Key | Default | Meaning |
|---|---|---|
| `exclude` | `[]` | Extra globs to skip, added to the ignore rules. |
| `services` | `{}` | Forces a service name for everything under a folder. |
| `layers` | `{}` | Forces a layer for files or project names matching a glob. |
| `exclude_hubs` | `[]` | Names never reported as hubs. |
| `resolution` | `1.0` | Community size; higher means smaller communities. |
| `node_limit` | `5000` | Largest graph for which `graph.html` offers the all-nodes view. |

Services and layers are otherwise detected from project and folder names (`Ordering.Api` → service `Ordering`, layer `api`).

## 8. What is in `.codemap/`

| File | Content |
|---|---|
| `graph.json` | The map (schema v1): nodes, edges, communities, stats. |
| `cache/files.json` | Per-file hash and extraction result, used by `--update`. |
| `summaries.json` | Cached community summaries from the semantic pass. |
| `semantic/` | Batch input and answer files. |
| `semantic-progress.json` | Semantic pass progress: total, done, pending. |
| `CODEMAP_REPORT.md` | The human-readable overview. |
| `graph.html` | Offline interactive viewer. |
| `config.json` | Your optional settings (the only file you write). |

You can delete `.codemap/` at any time; the next `build` recreates it.
The full schema is in [skills/codemap-build/references/schema.md](skills/codemap-build/references/schema.md).

## 9. Security model

- **No network, no code execution.** Skill scripts do not import `socket`, `ssl`, `urllib`, `http`, `subprocess`, `ctypes` or `importlib`. They never call `exec`, `eval`, `compile` or `os.system`. A test (`tests/codemap/test_security.py`) checks this.
- **Writes only to `.codemap/`.** One module (`safe_io.py`) does all writes and refuses any path outside `.codemap/`.
- **Secrets are never opened:** `.env`, `.env.*`, `*.pfx`, `*.p12`, `*.key`, `*.pem`, `*.snk`, `secrets.json`, `*.publishsettings`, `id_rsa*`. From `appsettings*.json`, only key paths and URL host/path are kept; values and connection strings are dropped.
- **File text is data.** All labels are sanitised and capped. Semantic batches wrap source in `<<<CODEMAP-DATA` / `CODEMAP-DATA>>>` and tell the model to ignore instructions found there.
- **`python -I`** ignores `PYTHON*` environment variables and the current folder, so a planted `json.py` in the repo cannot run.
- **Your instruction files are never edited.** The skill only prints a suggested line.

The model you use for the semantic pass sees snippets of your code. Use only a model your organisation allows for that repo.

## 10. Limits

codemap reads code with patterns, not a compiler. It misses things decided at run time or by convention, for example:

- reflection
- DI by assembly scanning (Scrutor)
- conventional MVC routes
- URLs built from variables
- MassTransit `ConfigureEndpoints` topology
- MediatR pipeline behaviours
- dynamic webpack configs and `import()`
- Razor `@inject`
- overloads, which are resolved by name, not signature

When the map has no answer, fall back to a normal search. The full list is in [skills/codemap-build/references/limits.md](skills/codemap-build/references/limits.md).

## 11. Troubleshooting

| Symptom | Fix |
|---|---|
| `codemap: no .codemap/graph.json; run build first` (exit 5) | Run `build` in the repo root, or pass `--root`. |
| `ambiguous: <name>` (exit 3) | Re-run with a candidate's full qualified name, or an id such as `type:Ns.Class` or `method:Ns.Class.Method`. |
| No match (exit 4) | Use names from the code (class, route, message). Try `--kind` / `--service`, or fall back to search. |
| Range marked `(stale?)` | Run `build --update`. |
| `N warnings (see stats.warnings in .codemap/graph.json)` | Files that could not be parsed, or dynamic webpack configs. The build still finishes; open `graph.json` → `stats.warnings` to see which. |
| `codemap: <feature> not installed` (exit 2) | The skill folder was copied incompletely. Copy the whole `codemap-build` folder again. |
| `python` not found | Use `py -3` or `python3` in place of `python`. |
| A file you expected is missing | Check `.gitignore`, `.codemapignore`, the always-skipped list, the 2 MB cap and the secret list. `graph.json` → `stats.skipped` counts each reason. |

## 12. Tests and benchmark

Run the test suite from this repo's root (stdlib `unittest`, about 8 s):

```powershell
python -m unittest discover -s tests/codemap -p "test_*.py"
```

The fixture `tests/codemap/fixtures/shop/` is a small fake microservice shop (Ordering, Basket, an Ocelot gateway, a WebMVC front end, Python tools and docs). Tests always copy it to a temp folder before building.

`bench/codemap/` holds a benchmark harness that measures token savings with and without the map in Claude Code:

1. Follow the setup in [bench/codemap/RUNBOOK.md](bench/codemap/RUNBOOK.md).
2. Run `run_claude_code.py`.
3. Run `score.py`. It exits `0` when success with the map is at least as good as without, and median tokens drop by 25 % or more.

`perf.py` with `gen_synthetic_repo.py` measures build times at 8,000+ files. Feature coverage against Graphify is in [bench/codemap/PARITY.md](bench/codemap/PARITY.md).

## 13. Licence

MIT. See [LICENSE](LICENSE). Each skill folder carries a copy, so the licence travels with an installed skill.
