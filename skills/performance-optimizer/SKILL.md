---
name: performance-optimizer
description: Make anything on the internet or on your machine faster, lighter or cheaper by measuring, profiling and proving each fix. Works from code, a repo link, or only a URL. Covers live websites, WordPress/Shopify stores, APIs you own or merely call, backends, databases, mobile, desktop, games, embedded firmware and RTOS (組み込み), CLIs, builds, serverless, data and AI apps, in any language. Uses traces, flame graphs, query plans, benchmarks and load tests, down to micro-optimizations. Use this skill whenever the user says something is slow, laggy, janky, heavy, misses a deadline, does not fit in flash or RAM, or eats CPU, memory, battery or money, pastes a link and asks why it is slow, or mentions optimize, speed up, performance, latency, throughput, FPS, Core Web Vitals, Lighthouse, PageSpeed, bundle size, N+1, memory leak, cold start, profiling, 高速化, 最適化 or 重い, even if they never say "performance".
license: MIT
compatibility: Works in any agent that reads Agent Skills. Bundled scripts need Python 3.8+ (standard library only). Profilers are installed per platform as needed.
metadata:
  version: "1.3"
---

# Performance Optimizer

Find what is actually slow, fix the biggest thing, prove it got faster, repeat.

Intuition about performance is wrong often enough that professionals do not rely on it, and neither should you. Code that looks slow is usually irrelevant, because it runs once. The real cost is usually somewhere dull: a query in a loop, an uncompressed response, a lock. So every change here rests on a measurement before and a measurement after.

`SKILL_DIR` below means the folder containing this file. On Windows use `python` or `py` where commands say `python3`.

## Know what you were given

What the user can change decides what you can deliver, whatever the technology:

| You have | Start with |
|---|---|
| The code, running or runnable | The loop below |
| A link to a repo or package | `references/unfamiliar-codebase.md`, then the loop |
| Only a URL, a HAR or a trace: a live site, store or hosted service | `references/live-url.md` |
| Code that calls someone else's API | The loop on the calling code, plus the API section of `references/live-url.md` |

If the user can change nothing, the mode is audit, even when they said "fix it". Say so, and make the findings something the owner can act on.

## Pick the mode

- **Fix it** (default when something can be changed): run the loop until the target is met or the remaining ideas stop paying.
- **Audit only** ("review", "what's slow?"): do steps 1-4, report, change nothing.
- **Exhaustive** ("every micro-optimization", "as fast as possible"): run the loop, then the micro pass in step 7. Still measured. Exhaustive means trying every idea on the hot path, not editing every line in the repo.

## The loop

### 1. Define "fast" in one sentence

Metric + workload + target: "p95 of `GET /orders` for a user with 500 orders, under 200 ms". If the user gave no target, choose a sensible one from the reference file, say so, and carry on.

Use realistic data. An N+1 query or an O(n²) loop is invisible with 10 rows, so seed a production-like volume when the dev database is nearly empty. Use a production build, because dev modes can be many times slower in places that do not matter.

### 2. Baseline

Get it running, confirm that the tests pass, then record numbers before touching code. Without a baseline there is no way to prove anything later.

```bash
python3 SKILL_DIR/scripts/bench.py run "node job.js" --save before.json          # any command
python3 SKILL_DIR/scripts/bench.py http http://localhost:3000/api/orders --save before.json   # any endpoint
```

For a remote page use `bench.py probe URL --save before.json`, which sends a few spaced requests. `http` is a load test, so it is refused for remote hosts unless the user has said that the server is theirs and may take the load.

Capture the correct output too (a response body, file hash or row count) to compare after each fix. A "speedup" that quietly drops data is a bug. If the `behavior-lock` skill is installed, use it for this.

### 3. Find which resource is the limit

Compare CPU time with wall time (`bench.py run` prints both):

| Observation | Bottleneck | Next move |
|---|---|---|
| CPU ≈ wall, one core busy | Computation | CPU flame graph |
| CPU much lower than wall | Waiting: database, network, disk, locks | Trace, query log, wall-clock or off-CPU profile. **A CPU flame graph will not show the problem.** |
| CPU much higher than wall | Parallel work, or garbage collection | CPU profile by thread, GC log |
| Memory climbs, or pauses are regular | Allocation or a leak | Allocation or heap profile |
| Fine alone, slow under load | Contention, pool exhaustion, queueing | Load test plus pool and lock metrics |
| Server fast, user sees slow | Network, payload, rendering | Browser trace or device profiler |

Skipping this step is the most common way to waste an hour optimizing code that was never the problem.

### 4. Profile, and read the result

`references/profiling.md` has the capture command for each runtime. Then turn the profile into text you can read:

```bash
python3 SKILL_DIR/scripts/flame.py report cpu.cpuprofile         # hottest functions, max possible gain, hottest path
python3 SKILL_DIR/scripts/flame.py callers cpu.cpuprofile parse  # who calls it, where its time goes
python3 SKILL_DIR/scripts/flame.py html cpu.cpuprofile -o flame.html   # for the human
```

It reads folded stacks, V8 `.cpuprofile`/`.heapprofile`, Chrome traces, speedscope, `perf script` and `go tool pprof -traces`.

Then read the source of the hot function and its callers. The profile says *where*, and only the code says *why*. The fix often belongs in a caller that invokes it too often.

### 5. Rank by ceiling

If a part takes fraction `p` of the time, removing it entirely gives at most `1/(1-p)`. Something at 4% can never give more than 1.04x, however clever the rewrite. List candidates as **evidence → fix → ceiling → effort → risk** and start with the highest ceiling per effort.

Choose the kind of fix from the top of this ladder. Higher rungs routinely win 10-1000x, lower ones 1.05-3x:

1. **Don't do it**: dead work, unused data, duplicate requests, needless re-renders
2. **Do it once**: move it out of the loop, batch, dedupe, precompute at build time
3. **Do it with a better algorithm, index or data structure**
4. **Do it later, or where nobody waits**: lazy load, stream, background job
5. **Do several at once**: concurrent I/O, more cores
6. **Remember it**: cache. It sits this low on purpose. Caching a slow thing adds invalidation bugs and keeps the slow path for every miss
7. **Do it cheaper**: micro-optimize

### 6. Change one thing, then prove it

One fix at a time. With two at once you cannot tell which helped, and one may be hiding the other's harm.

```bash
python3 SKILL_DIR/scripts/bench.py ab "./old" "./new"            # interleaved, best when both can run
python3 SKILL_DIR/scripts/bench.py compare before.json after.json
python3 SKILL_DIR/scripts/flame.py diff before.prof after.prof -o diff.html
```

- **FASTER, tests pass, output identical**: keep it. This is the new baseline.
- **Anything else**: revert it. Complexity that bought nothing is a cost. Record the attempt so nobody repeats it.
- **Exception, enabling changes**: some steps pay only in combination. A cache-friendly layout can be neutral or slightly slower alone and then make vectorization possible. If you have a specific reason to expect that, say what it enables, test the pair as one unit against the last kept version, and revert both if the pair does not win.

Then profile again rather than working down the old list, since the bottleneck has moved. Keep a running log, in the repo only if the user wants it there:

`| # | Change | Before | After | Verdict | Kept? |`

**Stop** when the target is met, or when nothing left has a ceiling above about 5% (2% in exhaustive mode).

### 7. Micro pass

Worth it only on code the profile shows is hot, after the ladder above is exhausted. Read `references/micro.md` and the language's section in `references/languages.md`, work through every technique that applies to the hot path, and benchmark each. Expect many to do nothing, because compilers already do them. Those get reverted.

Between rounds, climb back to the top of the ladder and ask whether the hot loop can do *less* work, for example by using symmetry, skipping, or an earlier result. While testing this skill on a physics loop, "compute each pair once" gave 1.9x after unrolling, LTO, PGO and `-march=native` had each given nothing.

### 8. Keep it fast

Offer the lightest guard that would catch a regression: a query-count assertion, a bundle-size limit, a benchmark in CI (`bench.py compare` exits 3 on regression), or an alert on p95. Prefer counting work (queries, bytes, allocations) to timing it on shared CI machines, where timings are too noisy to fail a build on.

## Which reference to read

Read `profiling.md` whenever you profile, plus only what matches the stack:

| Working on | Read |
|---|---|
| Capturing or reading flame graphs, traces, heap profiles, load tests | `references/profiling.md` |
| A live URL without its code, WordPress/Shopify/site builders, third-party APIs | `references/live-url.md` |
| Websites, SPAs, React/Vue/Svelte, Core Web Vitals, bundles | `references/web.md` |
| APIs, servers, caching, concurrency, queues, GraphQL, realtime | `references/backend.md` |
| SQL, NoSQL, Redis, ORMs, indexes | `references/database.md` |
| Android, iOS, React Native, Flutter, Electron/Tauri, games, GPU rendering | `references/native-apps.md` |
| Microcontrollers, firmware, RTOS, Arduino/ESP32/STM32, embedded Linux (組み込み) | `references/embedded.md` |
| Code you did not write, a cloned repo, or a stack not listed here | `references/unfamiliar-codebase.md` |
| Containers, serverless, CDN, network, OS tuning, CI and builds, CLIs, data pipelines, LLM apps, cloud cost | `references/infra.md` |
| Language and runtime tricks: JS/TS, Python, Go, Rust, C/C++, Java/Kotlin, C#, Ruby, PHP, Swift | `references/languages.md` |
| Memory layout, branches, SIMD, allocation, locks, compiler flags | `references/micro.md` |

The references are checklists of candidates, not instructions to apply everything. Versions move on, so when a flag or API matters, check it against the installed version (`--help`, official docs).

## Traps that produce false wins

- **Benchmarking dead code.** Optimizers delete work whose result is unused. Consume the result.
- **One run each.** That difference is usually noise. Use the scripts' confidence interval.
- **Averages.** Users feel p95 and p99. A mean hides both the slow tail and the cache hits that flatter it.
- **Warm against cold.** Compare the same cache state, and report cold and warm separately when both matter.
- **Faster because it is wrong.** Dropped columns, skipped validation, swallowed errors, missing rows.
- **A cache key without the user or tenant.** This is a data leak, not an optimization. Include everything that the response depends on.
- **Moving the cost.** Less CPU but 5x the memory, or faster reads with much slower writes. Report the trade.

## Boundaries

- Never remove security, validation, accessibility, durability or error handling for speed without asking. That covers auth checks, TLS, escaping, `fsync` and transaction isolation.
- Load-test only systems the user controls, and ask before touching production: a load test, a profiler attach, or `EXPLAIN ANALYZE` on a write (it runs the write). For someone else's site, use ordinary page measurements such as Lighthouse and `bench.py probe`, and suggest fixes.
- Ask before anything hard to undo or that costs money: schema migrations, new infrastructure, major dependency swaps, API contract changes. Prepare it and show the evidence.

## If you cannot run it

Say so plainly. Read the code for the patterns in the references, label every item a **hypothesis** with the command that would confirm it, and never invent numbers. "Likely N+1 at `orders.py:42`; confirm by counting queries for one request" is useful. "This will be 80% faster" is fiction.

## Report

Lead with the result, in the user's terms:

```markdown
## Result
<metric>: <before> → <after> (<x>x), measured with <workload, runs, machine>

## What was slow
<cause, with evidence: profile %, query count, file:line>

## Changes
| Change | Before | After | Why it works |

## Tried and reverted
<what did not help, one line each>

## Trade-offs and next steps
<costs, risks, remaining bottleneck and its ceiling, how to re-run the benchmark>
```

Give numbers only for what you measured, and say when they come from a dev machine rather than production.
