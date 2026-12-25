# Profiling: capture, read, compare

Contents: [Which profile](#which-profile) · [Capture by runtime](#capture-by-runtime) · [Browser](#browser) · [Any native process](#any-native-process-linux) · [Waiting time](#waiting-time-off-cpu) · [Memory](#memory) · [Reading a flame graph](#reading-a-flame-graph) · [Benchmarks](#benchmarks) · [Load tests](#load-tests) · [Production](#production)

## Which profile

| Question | Use |
|---|---|
| What burns CPU? | CPU sampling → flame graph |
| Where does elapsed time go, waiting included? | Wall-clock sampling, distributed trace |
| Who allocates, who retains? | Allocation profile, heap snapshot |
| Which thread blocks which? | Lock/mutex profile, off-CPU profile |
| Why is this CPU-bound code slow at hardware level? | `perf stat` counters (see micro.md) |
| Exactly how many times is it called? | Tracing/instrumenting profiler. Its overhead distorts timings of small functions, so use it for counts |

Sample at an odd rate such as 99 or 997 Hz, so sampling does not fall in step with periodic work. Aim for 1,000+ samples of the slow operation: loop it or drive load at it. Profiling a server that sits idle shows startup and nothing else.

## Capture by runtime

`flame.py` reads every output below unless noted.

**Node.js**
```bash
node --cpu-prof --cpu-prof-name=cpu.cpuprofile app.js      # written when the process exits normally
node --cpu-prof --cpu-prof-interval=200 app.js             # microseconds between samples, for short runs
```
A server must shut down cleanly to write the file: handle SIGINT/SIGTERM with `process.exit()`, or use `node:inspector` to start and stop around the work.

*Trap:* V8 can credit time inside native builtins (`Array.includes`, `indexOf`, `sort`, `JSON.parse`) to the caller of your function rather than to your function. If a trivial call site looks hot, suspect what it calls. `flame.py report` prints hot lines to help. To confirm, time the callee directly.

**Python**
```bash
py-spy record -f raw -o cpu.folded -- python app.py        # on-CPU. --pid PID attaches, --idle = wall-clock, --native = C frames, -r 500 for short runs, -F groups by function
python -m profiling.sampling run --collapsed -o cpu.folded app.py          # built in from 3.15, wall-clock by default
python -m profiling.sampling run --mode cpu --collapsed -o cpu.folded app.py
python -X importtime app.py                                # slow startup
```
Attaching needs root or ptrace permission on Linux, and admin on macOS and Windows. For line-level CPU + memory use `scalene`. `cProfile` gives exact counts, not stacks.

**Go**
```bash
go test -bench=. -cpuprofile cpu.pb.gz -memprofile mem.pb.gz
curl -o cpu.pb.gz 'localhost:6060/debug/pprof/profile?seconds=30'    # server importing net/http/pprof
go tool pprof -traces cpu.pb.gz > cpu.traces                          # → flame.py
go tool pprof -top cpu.pb.gz ; go tool pprof -list 'FuncName' cpu.pb.gz   # line level
```
Also `/debug/pprof/heap`, `/mutex` and `/block` (the last two must be enabled), and `go tool trace` for scheduler and GC latency.

**Java, Kotlin, Scala**
```bash
asprof -d 30 -e cpu  -o collapsed -f cpu.folded  PID        # async-profiler
asprof -d 30 -e wall -t -o collapsed -f wall.folded PID     # waiting included, per thread
asprof -d 30 -e alloc -o collapsed -f alloc.folded PID      # also: -e lock
jcmd PID JFR.start duration=60s filename=rec.jfr            # built in; convert: jfrconv rec.jfr cpu.collapsed
```

**.NET**
```bash
dotnet-counters monitor -p PID                              # look here first: GC, threadpool, exceptions
dotnet-trace collect -p PID --format speedscope             # → flame.py
```

**Rust, C, C++**: keep symbols in the optimized build (`-g`, or `[profile.release] debug = "line-tables-only"`), then `samply record ./app` (all desktop platforms), `cargo flamegraph`, or `perf` below. On macOS use Instruments (`xctrace record --template 'Time Profiler' --launch -- ./app`), on Windows WPR/WPA or Visual Studio. Never profile a debug build.

**Ruby**: `rbspy record --format collapsed --file cpu.folded --pid PID`, `vernier` (GVL- and thread-aware), `stackprof`. **PHP**: Excimer (low overhead, folded output), SPX, or Xdebug for local call counts only, since it slows everything.

## Browser

If the `chrome-devtools` MCP server is available, use `performance_start_trace` and then `performance_analyze_insight`, which summarises the trace for agents. Otherwise script it:

```bash
npx lighthouse http://localhost:3000 --output=json --output-path=lh.json --chrome-flags="--headless"
```
```js
// Playwright, Chromium only → flame.py report trace.json
await browser.startTracing(page, { path: 'trace.json',
  categories: ['devtools.timeline', 'disabled-by-default-v8.cpu_profiler', 'v8.execute'] });
await page.click('#slow-thing');        // measure the interaction, not only the load
await browser.stopTracing();
```
Electron 45+ `contentTracing` writes Perfetto protobuf, which `flame.py` does not read. Convert it first: `trace_processor convert json trace.perfetto-trace trace.json`.

`flame.py` shows the JavaScript in a trace. Layout, style and paint appear as `Layout`, `UpdateLayoutTree` and `Paint` events, so sum their `dur` separately. For React use the DevTools Profiler, "why did this render?", or `react-scan`.

Throttle to resemble real users (4x CPU, slow 4G). A developer laptop hides most problems.

## Any native process (Linux)

```bash
perf record -F 99 -g --call-graph dwarf -p PID -- sleep 30   # or: -- ./app args
perf script > out.perf                                         # → flame.py
```
Broken stacks or `[unknown]`: build with `-fno-omit-frame-pointer`, or keep `--call-graph dwarf`. Node needs `--perf-basic-prof`; Java needs a perf map or async-profiler. "Permission denied" means `kernel.perf_event_paranoid` is restrictive. Containers often block `perf` altogether, so profile on the host or use the language's own profiler.

## Waiting time (off-CPU)

If CPU time is far below wall time, look here:
- Time every external call: OpenTelemetry auto-instrumentation, ORM query logging, HTTP client hooks.
- In a trace waterfall look for a **staircase** (sequential calls that could overlap), a **comb** (many tiny identical calls = N+1), a **gap** (untraced CPU work, GC or queueing) and a **long first span** (connection setup, pool wait).
- Wall-clock modes: `asprof -e wall`, `py-spy --idle`, `profiling.sampling` default. For a whole Linux process: `offcputime-bpfcc -f -p PID 30 > off.folded`.
- `strace -c -f -p PID` counts syscalls. It slows the target a lot, so not in production.

## Memory

- **Leak**: snapshot, repeat the action N times, force GC, snapshot, compare. Growth in multiples of N names the leak. Usual suspects: listeners never removed, unbounded caches or maps, closures and timers, globals, threads or connections never closed.
- **Churn**: high GC time or a sawtooth means too many short-lived allocations. Use an allocation profile, not a heap snapshot.
- Node: use the inspector. In testing on Node 22 and 24, `--heap-prof` missed memory that was still alive, while this found it:
```js
const { Session } = require('node:inspector'); const s = new Session(); s.connect();
s.post('HeapProfiler.startSampling', { samplingInterval: 32768 }, () => {
  doWork();
  s.post('HeapProfiler.stopSampling', (err, r) =>
    require('fs').writeFileSync('heap.heapprofile', JSON.stringify(r.profile)));   // → flame.py
});
```
  For full snapshots: `v8.writeHeapSnapshot()`.
- Python: `memray run app.py`, `tracemalloc` to compare snapshots. Java: `jcmd PID GC.heap_dump f.hprof` + Eclipse MAT. .NET: `dotnet-gcdump`. Native: `heaptrack`, Valgrind `massif`.

## Reading a flame graph

- **Width is cost, and height is only call depth.** A tall thin tower is harmless. Left-to-right order is not time.
- **Wide with nothing beneath it** (high self): this function's own code is expensive. Improve the algorithm, then micro-optimize.
- **Wide with many children** (high total, low self): a coordinator. Ask why it is called so much.
- **The same function under many parents**: add up its total. `report` and `callers` do that, the eye does not.
- **Wide GC, malloc or memmove**: allocation is the problem. Go to the allocation profile.
- **Wide serialization, regex, logging, date or crypto**: often accidental. Look for repeats per item.
- **Wide framework frames**: usually your code triggers them. Find the lowest frame you own.
- **Total much shorter than the wall time you are chasing**: wrong tool, the time is off-CPU.

Compare with `flame.py diff before after`. Without `--normalize` both runs must do the same work. Self and total answer different questions: a function that fell in *share* may simply have been overtaken.

## Benchmarks

Whole program: `bench.py`, or `hyperfine`. For functions, use the harness that handles warm-up and dead-code elimination: `mitata`/`vitest bench` (JS), `pytest-benchmark`/`pyperf` (Python), `go test -bench . -count 10` + `benchstat` (Go), `criterion`/`divan` (Rust), Google Benchmark (C++), JMH (JVM), BenchmarkDotNet (.NET), `benchmark-ips` (Ruby), phpbench (PHP).

A trustworthy benchmark uses inputs of realistic size and *distribution* (sorted or constant data flatters branches and caches), consumes its result, and runs long enough to dwarf timer resolution. A micro-benchmark win that does not move the end-to-end number does not count.

Reduce noise: mains power, fixed CPU governor, nothing else running, interleaved A/B runs. Cloud VMs and CI runners are noisy, so count instructions there instead (`perf stat -e instructions`, `valgrind --tool=callgrind`).

## Load tests

`bench.py http` is a quick closed-loop check. For real capacity work use `k6`, `oha`, `wrk2`, `vegeta` or Locust with a fixed **arrival rate**. Closed-loop tools send less whenever the server stalls, which hides the worst latencies (coordinated omission).

Ramp up until p95 bends sharply. That knee is the capacity, and the resource saturated there is the bottleneck. Run the generator on a different machine if you can, and make sure the generator itself is not the limit.

## Production

Continuous profilers (Pyroscope, Parca, cloud vendor profilers, all around 1-2% overhead or less) show what users really hit, which staging rarely does. Pair them with RED metrics (rate, errors, duration) per endpoint and USE (utilization, saturation, errors) per resource. Rank endpoints by *total time = calls × latency*, not by the slowest one.
