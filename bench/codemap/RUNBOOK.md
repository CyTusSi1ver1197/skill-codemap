# codemap benchmark runbook

Measures whether the code map lets an agent find the intended code location with fewer tokens.
10 tasks (`tasks.md`) x 2 conditions: **A** = no map, **B** = map + codemap-query skill. Scored by `score.py`:
PASS when success rate B >= A and the median reduction of input+output tokens (or lines read) is >= 25 %.

The harness is not shipped in the skills. `run_claude_code.py` uses `subprocess` and the network (through `claude`); the skill scripts do not.

## Home (DC-8): Claude Code on a public .NET microservices repo

Needs: git, Python 3.10+, the `claude` CLI logged in, network access, and your token budget (about 20 runs per repeat).
Commands are PowerShell, run from the root of this skills repo.

1. Pick the repo. Suggested: `dotnet-architecture/eShopOnContainers` (archived, so its default branch is frozen; MVC/Razor, MediatR, MassTransit-style integration events, Ocelot/Envoy gateways). Any public repo with the same mix works.
2. Make two clean clones at the same pinned commit, outside this repo:
   ```powershell
   $W = "$env:USERPROFILE\cm-bench"
   git clone https://github.com/dotnet-architecture/eShopOnContainers "$W\A"
   git clone https://github.com/dotnet-architecture/eShopOnContainers "$W\B"
   $C = git -C "$W\A" rev-parse HEAD; git -C "$W\B" checkout $C; $C
   ```
   Record the commit `$C`; `run_claude_code.py` writes it into every CSV row and refuses clones at different commits.
3. Build the map in clone B only (structure, then the semantic pass):
   ```powershell
   python -I skills\codemap-build\scripts\codemap.py build --root "$W\B"
   ```
   For the semantic pass, open Claude Code in `$W\B` with the codemap-build skill available (for example copy `skills\codemap-build` to `$W\B\.claude\skills\codemap-build`), ask it to run the codemap-build Phase 2 semantic pass until `semantic-next` prints `nothing pending`, then **delete** `$W\B\.claude\skills\codemap-build` again.
4. Install codemap-query in clone B as a project skill and add the instruction line:
   ```powershell
   New-Item -ItemType Directory -Force "$W\B\.claude\skills" | Out-Null
   Copy-Item -Recurse skills\codemap-query "$W\B\.claude\skills\codemap-query"
   Add-Content "$W\B\CLAUDE.md" 'Before searching or reading code, run: python -I .claude/skills/codemap-query/scripts/codemap_query.py query "<what you are looking for>" and read only the returned file:line ranges.'
   ```
   Clone A gets nothing: no `.codemap/`, no codemap skills, no instruction line. Make sure neither clone gets codemap skills from your personal `~/.claude/skills` (move them aside for the run).
5. Fill the tasks: `Copy-Item bench\codemap\tasks.md bench\codemap\tasks-home.md`, then replace every `<...>` in `tasks-home.md` with real routes, messages, commands and the expected `path :: symbol` from the pinned commit. Find the answers by reading the code yourself, not with the map, so B is not favoured.
6. Run (each task once per condition; add `--repeat 3` to reduce noise):
   ```powershell
   python bench\codemap\run_claude_code.py --repo-a "$W\A" --repo-b "$W\B" --tasks bench\codemap\tasks-home.md --out bench\codemap\results-home.csv --model opus --repo-name eShopOnContainers
   ```
   Each run is `claude -p "<prompt>" --output-format json --model <m> --allowedTools "Read,Grep,Glob,Bash(python -I:*)"` with `cwd` = the clone. From the JSON: `num_turns` -> tool_calls, `usage` input (+ cache creation + cache read) and output tokens -> input_tokens / output_tokens, `duration_ms` -> seconds. Success = the expected path appears in the answer. If your `claude` version prints a different JSON shape, adapt `parse_result()` and note it.
7. Score:
   ```powershell
   python bench\codemap\score.py bench\codemap\results-home.csv
   ```
   Exit 0 = PASS. On FAIL, keep the CSV, look at the per-task rows (which tasks B lost or spent more on) and open a fix stage (usually query ranking); do not lower `--min-reduction`.

## Work (DC-12, after the plan): Copilot agent mode

Run on a non-sensitive repo with GitHub Copilot agent mode and GPT-6 Luna (or stronger), by hand:

1. Build the map in the repo (`codemap-build` skill: structure + semantic pass). Fill a copy of `tasks.md` for that repo.
2. For each of the 10 tasks, two **fresh chats**:
   - Condition A: codemap skills disabled or removed, no instruction line.
   - Condition B: map built, codemap-query installed, the `suggest-instructions` line pasted into `copilot-instructions.md`.
3. Paste the prompt unchanged. Record one CSV row per chat in a copy of `results-template.csv`: `tool=copilot`, `model`, `repo`, `commit`, `task_id`, `condition`, `success` (1 if the answer names the expected path), `tool_calls`, `files_opened`, `lines_read`, and `input_tokens`/`output_tokens` if the UI shows them (leave blank otherwise; `score.py` falls back to `lines_read`).
4. `python bench\codemap\score.py <your.csv>`.

## Files

| File | Purpose |
|---|---|
| `tasks.md` | 10 task templates (T1-T10); copy and fill per repo |
| `results-template.csv` | CSV header used by the runner and by hand |
| `run_claude_code.py` | home runner (Claude Code CLI) |
| `score.py` | pairs A/B rows, prints success rates and median reductions, PASS/FAIL |
| `gen_synthetic_repo.py`, `perf.py` | DC-11 performance check on a generated 8,000-file repo |
| `PARITY.md` | feature checklist versus Graphify |
