# performance-optimizer

[日本語](README.ja.md)

A skill that teaches AI coding agents to make software faster the way performance engineers do: measure, profile, fix the biggest thing, prove it, repeat. It covers everything from web pages to firmware, and goes down to micro-optimizations when you ask for them.

It uses the open [Agent Skills](https://agentskills.io) format, so one folder works in Claude Code, Codex, Cursor, Gemini CLI, GitHub Copilot, Cline, Windsurf, OpenCode and others.

## Install

```bash
npx skills add Manojx2005/performance-optimizer
```

Or copy `skills/performance-optimizer` into `~/.claude/skills/` (Claude Code) or `~/.agents/skills/` (most other agents).

If your agent has no skills support, keep the folder in your repo and add this to `AGENTS.md`:

> For any performance work, read and follow `skills/performance-optimizer/SKILL.md`.

## Use

Just ask: "this page is slow", "why is https://… so slow?", "optimize my API", "this loop misses its 1 ms deadline", "go exhaustive on this function".

## What is in it

| | |
|---|---|
| `SKILL.md` | The loop: define fast → baseline → find the limiting resource → profile → rank → change one thing → prove it |
| `references/` | Profiling, web, backend, databases, mobile/desktop/games, embedded, infrastructure and AI apps, languages, micro-optimizations, unfamiliar codebases, live URLs without the code (hosted platforms, other people's APIs) |
| `scripts/flame.py` | Turns profiles into text an agent can read and an interactive flame graph for people. Reads V8, Chrome traces, folded stacks, speedscope, `perf script`, Go pprof traces. Diffs two profiles |
| `scripts/bench.py` | A/B benchmark with confidence intervals. Says faster, slower, no meaningful change, or inconclusive. `probe` measures any public URL gently: request phases, redirects, compression, cache headers |

Both scripts are plain Python 3.8+ with no dependencies, and work without an agent:

```bash
node --cpu-prof --cpu-prof-name=cpu.cpuprofile app.js
python3 skills/performance-optimizer/scripts/flame.py report cpu.cpuprofile
python3 skills/performance-optimizer/scripts/bench.py ab "node old.js" "node new.js"
```

## Results so far

| Workload | Before | After |
|---|---|---|
| Orders API, Node + SQLite (p50) | 116 ms | 2.2 ms |
| Python script making 80 API calls | 4.1 s | 0.48 s |
| Search box, per keystroke, Chrome | 2,408 ms | 32 ms |
| N-body simulation in C, one thread | 3.9 s | 0.075 s |
| FIR filter, Cortex-M4F in QEMU (instructions) | ~4.9 M | ~11 k |
| `python-tabulate`, 20,000 rows | 1x | 1.22x, its 339 tests still pass |

The first five are small samples written for this repo (in `skills/performance-optimizer/evals`), with the kind of problems found in real code. The last is a real project. The author ran all of them with the skill, on one Linux machine, so treat them as examples rather than an independent benchmark. QEMU counts instructions, not real cycles.

Mobile, desktop-app, game, hosted-platform (WordPress, Shopify) and third-party API guidance has not been tested on real projects yet. Reports are welcome, especially cases where the skill gave bad advice.

With only a URL, the skill audits and explains. It cannot fix a site you have no access to, and it will not load-test one.

## Contributing

Every tip should be true, current, and worth the tokens it costs an agent to read. Please include a measurement or a primary source. Run the tests with `python3 -m unittest discover tests`.

## License

MIT
