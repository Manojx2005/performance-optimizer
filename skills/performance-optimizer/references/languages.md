# Languages and runtimes

Apply only to code the profile shows is hot. A runtime upgrade is often the cheapest win in this file, so check the version first.

Contents: [JavaScript/TypeScript](#javascript-and-typescript) · [Python](#python) · [Go](#go) · [Rust](#rust) · [C/C++](#c-and-c) · [Java/Kotlin](#java-kotlin-scala) · [C#](#c-and-net) · [Ruby](#ruby) · [PHP](#php) · [Swift](#swift)

## JavaScript and TypeScript

**Usually worth it**
- `Set`/`Map` in place of `includes`/`indexOf`/`find` inside loops. This is the most common accidental O(n²).
- `await` inside a loop → bounded `Promise.all`.
- No spread in `reduce` (`{...acc, [k]: v}` is O(n²)). Mutate a local accumulator.
- Merge `.filter().map().reduce()` chains into one loop on hot, large arrays only.
- `structuredClone` and JSON round trips are expensive. Copy what you change.
- Reuse `Intl.*` formatters, `Intl.Collator` and `RegExp` objects.

**V8 details**
- Keep object shapes stable: create all fields in the constructor in the same order, avoid `delete`, use `Map` for dynamic keys.
- Keep functions monomorphic: the same argument shapes each call.
- Avoid holey or mixed-type arrays. Typed arrays for numeric data.
- `for` loops beat `forEach`/iterators only in very hot code. Confirm with a benchmark, since engines keep closing the gap.
- `--trace-deopt` shows optimizations thrown away.

**Node**
- No `*Sync` calls while serving. Worker threads (`piscina`) for CPU work.
- Streams with `pipeline()` for large files, respecting backpressure.
- Pool upstream connections: an `undici` Agent, or `http.Agent({ keepAlive: true })`.
- Startup: `module.enableCompileCache()`, bundle the server, load rarely used modules lazily.
- `--max-old-space-size` to match the container. A larger `--max-semi-space-size` can cut GC for allocation-heavy servers.
- Bun and Deno use different engines or HTTP stacks. Re-measure rather than carry conclusions over.

## Python

- Push loops into C: built-ins, comprehensions, `sum`/`min`/`sorted(key=)`, `itertools`, `collections.Counter`/`deque`, `bisect`, `heapq`.
- `set`/`dict` membership, `''.join()`, `deque.popleft()` in place of `list.pop(0)`.
- NumPy: vectorize, avoid temporaries (`out=`), right dtype. `df.apply`/`iterrows` → vectorized expressions, or Polars/DuckDB for large frames.
- `functools.lru_cache` for pure functions, with a bound. Do not decorate methods with it, because it keeps `self` alive.
- `__slots__` for millions of small objects. Generators for streaming.
- Hot loops that will not vectorize: Numba, Cython, mypyc, or Rust through PyO3.
- Cache global/attribute lookups in locals only in the hottest loops. Since 3.11 the gain is small.
- CPU parallelism: processes, or a free-threaded build if all extensions support it. Threads are fine for I/O. Pickling can eat the gain, so send indices or shared memory rather than large objects.
- `asyncio`: no blocking calls (`to_thread`), `uvloop` for high-connection servers.
- `orjson`/`msgspec` for JSON. Pydantic: `TypeAdapter` built once, avoid revalidating trusted data.
- Startup: `-X importtime`, import heavy modules inside functions.

## Go

- Preallocate `make([]T, 0, n)` and maps with a size. `strings.Builder` with `Grow`.
- See what escapes to the heap: `go build -gcflags='-m'`. Avoid needless pointers and interface conversions (`any`) in hot loops.
- `sync.Pool` for large temporary buffers. Reset before reuse, and do not return oversized ones.
- `strconv` over `fmt.Sprintf`. `bufio` around readers and writers. Avoid repeated `[]byte`↔`string`.
- Reading an HTTP body to the end and closing it is what allows connection reuse. Raise `MaxIdleConnsPerHost` (default 2) for a busy upstream.
- `GOMEMLIMIT` in containers, plus `GOGC` tuning. `GOMAXPROCS` respects cgroup CPU limits from Go 1.25; before that set it explicitly or use `automaxprocs`.
- PGO: commit a production CPU profile as `default.pgo` in the main package.
- Goroutine leaks: check `/debug/pprof/goroutine`. `RWMutex` or sharding only if the mutex profile shows contention.

## Rust

```toml
[profile.release]
lto = "fat"          # try "thin" first
codegen-units = 1
panic = "abort"      # only if nothing relies on unwinding
```
- Hunt `.clone()`, `.collect()` into temporaries, `format!` and `to_string()` in hot loops. Borrow, use `Cow`, reuse buffers with `clear()`.
- `with_capacity`. `FxHashMap`/`ahash` for trusted keys. `SmallVec` for mostly-short lists. Box large enum variants.
- Iterators usually compile to the best loop. Slice once (`let s = &s[..n]`) to drop bounds checks, rather than reaching for `unsafe`.
- `BufReader`/`BufWriter`, and lock stdout once. `memchr`, `bstr`, `rayon` (check that the work per item justifies it).
- Async: do not block the executor (`spawn_blocking`), and do not hold a std mutex across `.await`.
- Try `mimalloc` or `tikv-jemallocator`, especially with musl.

## C and C++

- Pass views (`string_view`, `span`), `reserve`, move rather than copy, `emplace` where it avoids a temporary.
- Flat hash maps (`absl::flat_hash_map`, `boost::unordered_flat_map`, `std::flat_map`) over `std::unordered_map`/`std::map`.
- `noexcept` move constructors, so `vector` growth moves. `final`, or templates/CRTP, to devirtualize. Avoid `shared_ptr` copies (atomic traffic).
- `ios::sync_with_stdio(false)`, `std::from_chars`/`to_chars`, no `std::endl` in loops (it flushes).
- `-O3 -march=...`, ThinLTO, PGO. `-Ofast`/`-ffast-math` changes floating-point semantics.
- Check with sanitizers after every low-level change. Undefined behaviour often masquerades as a speedup.

## Java, Kotlin, Scala

- JMH for micro-benchmarks, always. Hand-written loops mislead because of JIT warm-up and dead-code removal.
- GC: G1 by default, generational ZGC for low pauses with a large heap, Parallel for batch throughput. Set the heap from the container (`-XX:MaxRAMPercentage`). Read `-Xlog:gc*` before tuning.
- Reduce allocation: primitives over boxes, primitive collections, sized collections, no streams or lambdas capturing state in the innermost loop.
- Compile `Pattern` once (`String.split`/`replaceAll` may recompile). Reuse `ObjectMapper`.
- Virtual threads for blocking I/O at high concurrency. They do not speed up CPU work.
- Startup: AppCDS, AOT cache (JDK 24+), Spring AOT/lazy init, GraalVM native image (lower peak throughput without PGO).
- Kotlin: `Sequence` for long chains on large collections, `inline` for lambda-heavy helpers, value classes.

## C# and .NET

- BenchmarkDotNet with `[MemoryDiagnoser]`. Upgrade: each .NET release is measurably faster.
- `Span<T>`, `ArrayPool<T>`, `stackalloc`, `StringBuilder`/`string.Create`, `FrozenDictionary` for read-only lookups, `SearchValues`.
- No LINQ, boxing or closures in the innermost loops. `struct` for small values with `in`/`readonly`, `sealed` classes, `CollectionsMarshal` where hot.
- Source generators for JSON, regex and logging. `ValueTask` for usually-synchronous paths. No `.Result`/`.Wait()`.
- Singleton `HttpClient`/`IHttpClientFactory`. EF: `AsNoTracking`, compiled queries, `DbContext` pooling.
- Server GC for services; NativeAOT or ReadyToRun for startup.

## Ruby

YJIT on (`RUBY_YJIT_ENABLE=1` or `--yjit`), `frozen_string_literal: true`, jemalloc or `MALLOC_ARENA_MAX=2` for memory growth, `bootsnap`. `pluck`/`find_each`/`insert_all`, `Set#include?`, `each_with_object`, `<<` over `+=`. Fragment and Russian-doll caching. Puma: workers ≈ cores with few threads, because the GVL limits CPU work.

## PHP

OPcache on, with `validate_timestamps=0` in production (reset it at deploy). JIT helps CPU-heavy code, rarely web requests. `composer install --no-dev -o`. Tune FPM (`pm = static` for dedicated servers). `isset($map[$k])` over `in_array`, generators, `array_push`/`[]` over `array_merge` in loops. Laravel: `config:cache`, `route:cache`, `view:cache`, `with()`. Persistent runtimes (Octane, FrankenPHP worker mode, Swoole) skip the bootstrap, but leak state between requests if the code uses globals.

## Swift

Release with whole-module optimization. `final`, `struct` over class for small data, `ContiguousArray`, `reserveCapacity`. Watch for `swift_retain/release` in the profile (ARC traffic), existential `any` in hot code (use generics or `some`), and copy-on-write copies from a second reference. `String` indexing is O(n), so use `utf8` views for parsing.
