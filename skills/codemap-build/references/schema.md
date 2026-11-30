# codemap schema (version 1)

All files live in `<target>/.codemap/`. Paths are POSIX, relative to the target root. Lines are 1-based and inclusive. Fields not yet known are `null`.

## graph.json

```
{"schema_version": 1, "generator": "codemap-build 1.0.0", "built_at": "<ISO UTC>",
 "nodes": [{"id", "kind", "subkind", "name", "qname", "file", "line_start", "line_end",
            "lang", "service", "layer", "community", "summary"}],
 "edges": [{"src", "dst", "type", "confidence", "evidence"}],
 "communities": [{"id", "key", "label", "service", "layer", "size", "hubs", "summary"}],
 "stats": {"files", "nodes", "edges", "by_lang", "skipped", "reextracted", "warnings",
           "seconds", "layer_violations", "cross_service_direct"}}
```

Output is deterministic: identical input gives byte-identical `graph.json`, apart from `built_at` and `stats.seconds`.

### Node ids

`file:<rel>`, `project:<Name>`, `service:<Name>`, `type:<qname>`, `method:<qname>` (overloads get `#2`, `#3`... in source order), `function:<module>.<name>`, `component:<rel>#<Name>`, `module:<rel>`, `view:<rel>`, `bundle:<webapp-dir>/<file>`, `stylesheet:<rel>`, `route:<VERB> <template>` (gateway routes: `route:GW <VERB> <template>@<gateway-dir>`), `msg:<TypeName>`, `config:<rel>`, `doc:<rel>#<slug>`. On a duplicate id from a different file, `@<rel>` is appended.

### Node kinds

file, project, service, type (subkind class/interface/record/struct/enum), method, function, component, module, view (subkind page/partial/layout/viewcomponent), bundle, stylesheet, route, message, config, doc (subkind adr/readme/doc).

`summary` on a `file` node is its community's summary once the semantic pass has run.

### Edge types (src -> dst)

| type | meaning |
|---|---|
| contains | parent -> child (file -> type -> method) |
| imports | file/module -> imported module |
| inherits, implements | type -> base type / interface |
| calls, references | method -> method / type |
| injects | type -> injected dependency |
| handled_by | route -> controller action |
| uses_model | view -> model type |
| renders | view -> partial/layout/view component; component -> component |
| loads | view -> bundle / stylesheet |
| bundles | bundle -> entry module |
| http_calls | method/component -> route or service |
| routes_to | gateway route -> downstream route |
| publishes, sends | method -> message |
| consumed_by | message -> consumer type |
| mediatr_send, mediatr_publish | method -> handler method |
| mentions | doc -> symbol |

`confidence`: `EXTRACTED` (explicit in source), `INFERRED` (resolved by codemap), `AMBIGUOUS` (2-3 candidates, one edge to each; more than 3 candidates give no edge). Order: EXTRACTED > INFERRED > AMBIGUOUS. `evidence` is `"<rel>:<line>"`.

Route and URL templates are normalised: lowercase; leading `~` and query string stripped; `{id:int}`, `{id}`, `${expr}` and numeric segments become `{p}`; no trailing `/`.

### Communities

`key` is the SHA-1 of the sorted `"<rel>:<sha256>"` lines of the community's member files, so it changes when a member file changes or membership changes. `hubs` holds up to 5 node ids; `label` is generated (`<service>/<layer>: <hub names>`) unless the semantic pass supplied one.

## summaries.json

```
{"<community key>": {"community_label": "<label or null>", "summary": "<text>",
                     "files": ["<rel>", ...], "hashes": {"<rel>": "<sha256>"},
                     "carried": false, "last_seen_built_at": "<built_at>"}}
```

- An exact `key` match reuses the summary.
- Otherwise the previous entry with the highest Jaccard similarity of member file sets (at least 0.8), and with every overlapping file's hash unchanged, is carried over and stored under the new key with `carried: true`.
- Entries not used by a build are kept for one more build, then dropped.

## semantic-progress.json

```
{"total": <communities>, "done": <with summary>, "pending": <without>, "last_batch": <k or null>}
```

## semantic/

`batch-<k>.in.md` (written by `semantic-next`) and `batch-<k>.out.json` (written by the agent). See `semantic-pass.md`.

## cache/files.json

`{rel: {sha256, size, extractor, result}}`, used by `build --update` to skip unchanged files.

## config.json (optional, written by the user)

| key | type | default | meaning |
|---|---|---|---|
| exclude | list of globs | `[]` | extra paths to skip (added to `.gitignore` rules) |
| services | object name -> dir | `{}` | force a service name for files under a directory |
| layers | object glob -> layer | `{}` | force a layer for files or project names matching a glob |
| exclude_hubs | list of names | `[]` | names never reported as hubs |
| resolution | number | `1.0` | Louvain resolution; higher gives more, smaller communities |
| node_limit | integer | `5000` | largest graph for which `graph.html` offers the all-nodes view |
