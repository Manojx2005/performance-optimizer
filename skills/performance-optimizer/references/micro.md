# Micro-optimizations

Only for code a profile has shown to be hot. Measure each one alone and revert what does not help. Compilers and JITs already do many of these, and "clever" versions often block their optimizations.

Contents: [Diagnose](#diagnose-first) · [Work](#do-less-work) · [Allocation](#allocation) · [Memory layout](#memory-layout-and-cache) · [Branches](#branches) · [SIMD](#simd-and-data-parallelism) · [Concurrency](#concurrency-and-locks) · [I/O](#io-and-syscalls) · [Compiler](#compiler-and-binary) · [Strings and numbers](#strings-parsing-and-numbers)

## Diagnose first

```bash
perf stat -d ./app                 # IPC, cache misses, branch misses
perf stat -M TopdownL1 ./app       # where pipeline slots go, on CPUs that support it
perf annotate                      # instruction-level hot spots
```

| Signal | Meaning | Section |
|---|---|---|
| High backend/memory bound, many LLC misses, low IPC | Waiting for memory | Memory layout |
| High bad speculation, branch misses above a few % | Unpredictable branches | Branches |
| High frontend bound | Code too large or scattered | Compiler (PGO, less inlining) |
| Mostly retiring, high IPC | CPU is efficiently busy | Do less work, SIMD |
| malloc/free/GC on top | Allocation | Allocation |
| Slower with more threads | Contention, false sharing | Concurrency |

Rough costs on current hardware: L1 about 1 ns, L2 a few ns, L3 10-20+ ns, main memory about 100 ns, branch miss a few ns, uncontended atomic several ns, syscall 100+ ns, thread switch microseconds, SSD read tens of µs, same-datacenter round trip hundreds of µs, cross-continent 100+ ms. One avoided network call pays for about a million cached operations, which is why this file comes last.

## Do less work

- Hoist invariant work out of loops: compiled regexes, formatters, prepared statements, length or property lookups the compiler cannot prove constant.
- Exit early. Order checks cheapest and most-selective first.
- Replace repeated linear search with a hash set/map, a sorted array + binary search, or direct array indexing for small dense keys. For under about 10-30 items a linear scan of contiguous memory often beats hashing.
- Process incrementally: update a running aggregate, maintain a heap for top-K rather than sorting everything (or use `nth_element`/quickselect).
- Precompute small lookup tables if they stay in cache. A table that causes misses is slower than arithmetic.
- Fast-path the common case, slow-path in a separate non-inlined function.
- Batch virtual calls, FFI/JNI/WASM crossings and lock acquisitions. Cross the boundary once with an array.
- Lazy logging and formatting: do not build a string for a disabled level.

## Allocation

- Pre-size collections when the final size is known or bounded.
- Reuse buffers inside the loop. Pool only large or expensive objects, since pools of small ones often lose to a modern allocator or generational GC.
- Avoid hidden allocations: boxing, closures and iterators in inner loops, `+=` on strings, copies where a view/slice/span would do, varargs, defensive copies.
- Arena/bump allocation when many objects die together (per request, per frame).
- Keep small arrays on the stack or inline (`SmallVec`, `std::array`, `stackalloc`).
- Try a different allocator (mimalloc, jemalloc, tcmalloc). It is a one-line experiment for allocation-heavy or multithreaded native code.
- A small slice of a huge buffer keeps the whole buffer alive. Copy it out if it lives long.

## Memory layout and cache

- Go sequentially. Iterate row-major arrays row by row; loop interchange alone can be several times faster on large matrices.
- Contiguous beats pointer-chasing: arrays over linked lists, flat hash maps over node-based ones, indices over pointers.
- **Structure of arrays** if the loop touches few fields of many records. **Array of structures** if it uses most fields of each.
- Hot/cold split: move rarely used fields out of the hot struct. Order fields large to small to cut padding (Rust reorders by itself).
- Use the smallest sufficient type: `u32` index, `f32`, bitset instead of bool array.
- Block/tile loops so that the working set fits in L1/L2.
- Software prefetch only for irregular but predictable access, and only with proof.
- Huge pages for multi-GB, randomly accessed heaps with heavy TLB misses.
- NUMA: keep threads and their memory on the same node.

## Branches

- Predictable branches are nearly free. Only unpredictable ones matter, so check branch-miss counts first.
- Make data predictable: sort or partition by the condition, or process one type at a time.
- Branchless forms (min/max, conditional move, masks, `count += (x > t)`) help on random data and hurt on predictable data.
- Move a loop-invariant condition outside, giving two specialised loops.
- Replace megamorphic/virtual dispatch in the inner loop with static dispatch, an enum/switch, or batches grouped by type.
- `[[likely]]`, `__builtin_expect`, `#[cold]`: PGO does it better and without guessing.

## SIMD and data parallelism

- First help auto-vectorization: simple counted loops, no aliasing (`restrict`, Rust slices), no early exits or calls, bounds checks hoisted by slicing once. Check the compiler report (`-Rpass-missed=loop-vectorize`, `-fopt-info-vec-missed`).
- Floating-point sums do not vectorize without permission to reorder. Use several accumulators, or `-ffast-math`/`-fassociative-math` **only** if changed rounding and NaN handling are acceptable. Tell the user.
- Prefer a library that already did it: simdjson, memchr, BLAS, NumPy, Highway, `std::simd`-style wrappers, `System.Numerics`/`Vector<T>`, Java Vector API, WASM SIMD.
- Intrinsics last. Use runtime CPU detection, keep a scalar fallback, test the unaligned head and the tail.
- Unroll by hand only to break dependency chains (for example 4 independent accumulators).
- GPU only when the data is large and parallel enough to repay the transfer. For kernel-level tuning, follow the vendor's current guide and profiler, not remembered tricks.

## Concurrency and locks

- Amdahl again: 10% serial code caps speedup at 10x on any number of cores.
- Shorten critical sections: compute outside, publish inside. Never do I/O holding a lock.
- Better than a finer lock is no sharing: per-thread state merged at the end, sharding by key, message passing, immutable snapshots.
- **False sharing**: separate per-thread counters that share a cache line fight each other. Pad to 64 bytes (128 on Apple silicon, and a safe choice against adjacent-line prefetch).
- Read-mostly data: RCU, copy-on-write or an atomic pointer swap. RW locks often lose to a plain mutex when critical sections are short.
- Use the weakest *correct* atomic ordering, only if you can argue its correctness. A fast race is a bug.
- Chunk parallel work so that each task is well above scheduling cost (tens of µs or more). Threads ≈ cores for CPU work.
- Lock-free structures only from proven libraries.

## I/O and syscalls

- Buffer small reads and writes. Unbuffered per-line I/O can cost 10-100x.
- Vectored I/O (`writev`), `sendfile`/`splice`/`copy_file_range` for zero-copy, `io_uring` or IOCP for many concurrent operations.
- `mmap` suits random reads of files that fit in the page cache. For sequential scans plain reads with a large buffer are often as good and handle errors better.
- Advise the kernel on access patterns (`posix_fadvise`, `madvise`).
- Group `fsync`s (group commit). Never remove one without the owner accepting possible data loss.
- `TCP_NODELAY` for request/response protocols. An unexplained ~40 ms stall is typically Nagle's algorithm meeting delayed ACK, triggered by writing headers and body separately.

## Compiler and binary

In rough order of value per effort:
1. Really build optimized: `-O2`/`-O3`, `--release`, `NODE_ENV=production`, no sanitizers or debug asserts.
2. Newer compiler or runtime version. Frequently the cheapest win available.
3. **PGO** from a representative workload: often worth a few percent up to about 20%, most on branchy code. Go picks up `default.pgo` in the main package automatically.
4. LTO (`-flto=thin`; Rust `lto = "thin"`/`"fat"`, `codegen-units = 1`).
5. Target the real CPU: `-march=x86-64-v3` or `-C target-cpu=native`. The binary will crash on older CPUs, so confirm the fleet first.
6. Post-link layout (BOLT) for large binaries that are frontend-bound.
7. Inlining control: inline tiny hot functions across module boundaries, keep cold paths out of line. Too much inlining harms the instruction cache.

Read the assembly (Compiler Explorer, `cargo asm`, `perf annotate`) instead of guessing what the compiler did.

## Strings, parsing and numbers

- Work on bytes when text is ASCII/UTF-8 and no Unicode logic is needed. Avoid encoding round trips.
- Use a builder, join or pre-sized buffer. Intern repeated strings, compare hashes or lengths first.
- Regex: compile once, anchor it, avoid nested quantifiers (catastrophic backtracking is also a denial-of-service risk). A literal prefix check or `indexOf` before the regex often removes most of the cost.
- Parse only the fields you need, or stream. Binary formats (Protobuf, FlatBuffers, Arrow) help when parsing dominates, but cost debuggability.
- Dates, locale-aware compare and number formatting are surprisingly slow. Reuse formatter/collator objects.
- Integer division and modulo are slow relative to add/shift. Compilers handle constant divisors, so only runtime ones matter: power-of-two sizes with a mask, or precomputed reciprocals.
- Fast non-cryptographic hashes (xxHash, wyhash, FxHash) for internal tables with trusted keys. Keep a seeded hash for attacker-controlled keys.
