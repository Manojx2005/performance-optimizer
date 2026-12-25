<p align="center">
  <img src="assets/banner.svg" alt="performance-optimizer: an orders API request drawn as flame graphs to scale, 116 ms before and 2.2 ms after" width="100%">
</p>

<p align="center">
  <a href="https://github.com/Manojx2005/performance-optimizer/actions/workflows/test.yml"><img src="https://github.com/Manojx2005/performance-optimizer/actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  <a href="https://agentskills.io"><img src="https://img.shields.io/badge/format-Agent_Skills-ff8c42" alt="Agent Skills format"></a>
  <img src="https://img.shields.io/badge/python-3.8%2B-3776ab?logo=python&logoColor=white" alt="Python 3.8+">
  <img src="https://img.shields.io/badge/dependencies-none-2ea043" alt="No dependencies">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-8b949e" alt="MIT license"></a>
</p>

<h1 align="center">Make it fast. Then prove it.</h1>

<p align="center">
  A skill that teaches AI coding agents to speed up software the way performance engineers do.<br>
  From a bare URL to firmware, down to micro-optimizations when you ask for them.
</p>

<p align="center"><a href="#install">Install</a> · <a href="#use">Use</a> · <a href="#how-it-works">How it works</a> · <a href="#results-so-far">Results</a> · <a href="README.ja.md">日本語</a></p>

---

```bash
npx skills add Manojx2005/performance-optimizer --skill performance-optimizer
```

It uses the open [Agent Skills](https://agentskills.io) format, so one folder works in Claude Code, Codex, Cursor, Gemini CLI, GitHub Copilot, Cline, Windsurf, OpenCode and others.

## Install

Run the command above, use `--skill '*'` for this skill and its [companions](#companion-skills), or copy `skills/performance-optimizer` into `~/.claude/skills/` (Claude Code) or `~/.agents/skills/` (most other agents).

If your agent has no skills support, keep the folder in your repo and add this to `AGENTS.md`:

> For any performance work, read and follow `skills/performance-optimizer/SKILL.md`.

## Use

Just ask, in your own words:

| You have | You say |
|---|---|
| 🌐 Only a link | "why is https://… so slow?" |
| 🖥️ A web page | "this page is slow" |
| 🔌 An API | "optimize my API" |
| 📟 Firmware | "this loop misses its 1 ms deadline" |
| 🔬 One hot function | "go exhaustive on this function" |

## How it works

<p align="center">
  <img src="assets/loop.svg" alt="Define fast, baseline, find the limit, profile, rank by ceiling, change one thing. If it is really faster, keep it and profile again. If not, revert it and try the next idea." width="100%">
</p>

It stops when the target is met, or when nothing left is worth doing. Every change needs a measurement before and after, and the output must stay the same.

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

## Companion skills

Speed is one part of a good app. These three cover what usually goes wrong around it. Each works alone, and they use each other when installed.

| Skill | Ask it | What it does |
|---|---|---|
| 🩺 `app-checkup` | "what should I improve in my app?" | Runs the app, ranks at most five problems with evidence, and passes each to the right skill |
| 🔒 `behavior-lock` | "refactor this, but don't break anything" | Records real output before a change and shows every difference after it. `scripts/lock.py` |
| 🛡️ `reliability-hardener` | "it freezes when the API is down" | Runs the app against a fake API that hangs, fails, limits or loses replies, and counts repeated writes. `scripts/faultserver.py` |

They work best in this order: check up → lock → harden → optimize. They are new: the two scripts are tested on small samples, but no agent has been evaluated using these skills yet.

## Results so far

| Workload | Before | After | Speedup |
|---|--:|--:|--:|
| Orders API, Node + SQLite (p50) | 116 ms | 2.2 ms | **53x** |
| Python script making 80 API calls | 4.1 s | 0.48 s | **8.5x** |
| Search box, per keystroke, Chrome | 2,408 ms | 32 ms | **75x** |
| N-body simulation in C, one thread | 3.9 s | 0.075 s | **52x** |
| FIR filter, Cortex-M4F in QEMU (instructions) | ~4.9 M | ~11 k | **~445x** |
| `python-tabulate`, 20,000 rows, its 339 tests still pass | 1x | 1.22x | **1.22x** |

> [!NOTE]
> The first five are small samples written for this repo (in `skills/performance-optimizer/evals`), with the kind of problems found in real code. The last is a real project. The author ran all of them with the skill, on one Linux machine, so treat them as examples rather than an independent benchmark. QEMU counts instructions, not real cycles.

Mobile, desktop-app, game, hosted-platform (WordPress, Shopify) and third-party API guidance has not been tested on real projects yet. Reports are welcome, especially cases where the skill gave bad advice.

With only a URL, the skill audits and explains. It cannot fix a site you have no access to, and it will not load-test one.

## Contributing

Every tip should be true, current, and worth the tokens it costs an agent to read. Please include a measurement or a primary source. Run the tests with `python3 -m unittest discover tests`.

## License

MIT
