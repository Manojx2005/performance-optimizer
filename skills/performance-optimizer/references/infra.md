# Infrastructure, delivery, builds, data and AI

Contents: [Network and CDN](#network-and-cdn) · [Containers and Kubernetes](#containers-and-kubernetes) · [Serverless](#serverless-and-cold-starts) · [Linux](#linux-host) · [Web servers](#web-servers-and-proxies) · [Builds and CI](#builds-and-ci) · [Tests](#test-suites) · [CLIs](#cli-startup) · [Data pipelines](#data-pipelines) · [LLM apps](#llm-and-ai-apps) · [Cost](#cost)

Infrastructure changes cost money and affect others. Propose them with evidence, and apply them only once approved.

## Network and CDN

- See each phase: `curl -o /dev/null -s -w 'dns %{time_namelookup} tcp %{time_connect} tls %{time_appconnect} ttfb %{time_starttransfer} total %{time_total}\n' URL`. The values are cumulative.
- Distance sets the floor: each round trip costs the physical RTT, and a new HTTPS connection takes 2+ of them. Terminate near users (CDN/edge), and reduce round trips before bytes.
- CDN: check the hit ratio and `Age`/`X-Cache` header. Normalize the cache key (drop tracking params, avoid `Vary: Cookie`/`User-Agent`), use tiered caching or origin shield, `stale-while-revalidate`.
- HTTP/3 helps on lossy mobile networks. BBR congestion control can help long, lossy paths.
- Service-to-service: same zone, keep-alive, avoid hairpinning through a public load balancer.
- Many small files: concurrency. One large file: range or multipart in parallel.

## Containers and Kubernetes

- **CPU limits throttle.** Check `nr_throttled` in `cpu.stat` or `container_cpu_cfs_throttled_periods_total`. Periodic latency spikes with low average CPU are the signature. Raise or remove the limit while keeping requests.
- Runtimes must see the container's limits, not the host's: heap size, thread counts, `GOMAXPROCS`, worker counts.
- Autoscale on the signal that saturates first (concurrency, queue age), not always CPU. Keep headroom, because scaling takes minutes.
- Images: multi-stage, slim/distroless, dependency layer before source, `.dockerignore`, zstd layers. Faster pulls mean faster scaling.
- `ndots:5` makes external lookups try several search domains first. Use a trailing dot, a lower `ndots`, or NodeLocal DNSCache.
- Musl (Alpine) has a slow allocator for multithreaded programs. Test glibc-slim or another allocator.

## Serverless and cold starts

- Shrink the package: bundle, tree-shake, import single SDK clients. Initialize clients **outside** the handler and heavy ones lazily.
- More memory also buys CPU on several platforms, and is often faster *and* cheaper. Sweep the sizes (for example with AWS Lambda Power Tuning).
- Provisioned/minimum instances or snapshot restore (SnapStart) for latency-critical paths. Avoid pinging hacks.
- Use a connection pooler or HTTP database driver. Place functions beside the database: an edge function making 5 queries to a distant region is slower than a regional one.
- V8-isolate platforms (Workers and similar) start fast, but limit CPU time and Node APIs.

## Linux host

- 60-second triage: `uptime`, `dmesg -T | tail`, `vmstat 1`, `mpstat -P ALL 1`, `pidstat 1`, `iostat -xz 1`, `free -m`, `sar -n DEV,TCP,ETCP 1`, `top`. Apply USE: utilization, saturation, errors for each resource. PSI (`/proc/pressure/*`) shows saturation directly.
- Tune only what a metric points to: `ulimit -n`, `net.core.somaxconn` (plus the app's backlog), ephemeral port range, `vm.swappiness`, I/O scheduler `none` for NVMe, `noatime`, CPU governor `performance`.
- Any `sysctl` list copied from the internet without a matching symptom is cargo cult.
- Cloud: check burst credits (CPU, disk IOPS, network), as "randomly slow every afternoon" is often credit exhaustion. Also steal time.

## Web servers and proxies

nginx: `sendfile`, `keepalive` to upstreams with HTTP/1.1 and an empty `Connection` header, `gzip_static`/`brotli_static`, `open_file_cache`, `proxy_cache` with `proxy_cache_lock` (single-flight) and `proxy_cache_use_stale`, buffered access logs. Serve static files from the proxy or CDN, never from the app.

## Builds and CI

1. Time it by step before changing anything. Typically the install, the type check or one plugin dominates.
2. **Cache by the right key**: lockfile for dependencies, content hash for outputs (Turborepo, Nx, Gradle build cache, Bazel, sccache/ccache, Docker BuildKit cache mounts).
3. Do less: affected packages only, path filters, cancel superseded runs, shallow clone.
4. Parallelize jobs and shard tests by recorded timing.
5. Faster tools: esbuild/SWC/Rspack/Rolldown-based Vite in place of Babel/webpack, native TypeScript compiler where compatible, Biome/Oxlint, uv, pnpm/Bun install, `mold`/`lld` linker.
6. TypeScript: `incremental`, project references, `skipLibCheck`, `--generateTrace`, `isolatedDeclarations`; simplify the deep conditional types it reveals. Rust: `cargo build --timings`, `cargo check`, fewer proc-macro/monomorphization-heavy crates. C++: `-ftime-trace`, forward declarations, precompiled headers/modules. Gradle: `--profile`/build scan, configuration cache, parallel.

## Test suites

List the slowest (`pytest --durations=20`, `vitest --reporter=verbose`, `go test -json`). Replace sleeps with condition waits, use a transaction rollback rather than recreating the database, share expensive fixtures, lower password-hash cost *in tests only*, fake the clock, run in parallel with isolated data.

## CLI startup

Humans notice above ~100 ms, and startup is usually imports and config discovery: lazy-load subcommands, bundle to one file, avoid spawning (`git` ×10), do update checks in the background, cache discovery by mtime. Measure with `bench.py run "tool --version"`. Shell too slow: `zsh/zprof`, lazy-load nvm and completions. In shell scripts, forks inside loops are the cost, so use built-ins or one `awk`.

## Data pipelines

- Columnar formats (Parquet with zstd) + column and predicate pushdown. Read less first.
- DuckDB or Polars handle surprisingly large data on one machine. Reach for a cluster only after that.
- Spark: skew (salting, AQE), broadcast small joins, avoid Python UDFs, sensible partition sizes (~128 MB), avoid small files, cache only what is reused.
- Process incrementally (watermarks, partitions) instead of recomputing everything.
- Warehouses: partition/cluster by the filter column, never `SELECT *`, check bytes scanned.
- Training loops: confirm the GPU is not waiting for data (utilization dips) before touching the model. Fix the loader (workers, pinned memory, prefetch, pre-decoded data), then use mixed precision and the framework's compile mode, then the framework's profiler. For accelerator-level work consult the vendor's current docs.

## LLM and AI apps

- Measure separately: time to first token, tokens per second, total time, number of calls, input/output tokens, cache-hit rate.
- **Output tokens dominate latency**: ask for shorter output, structured fields only, stop early.
- Stream to the user. It is the biggest perceived gain and usually a small change.
- Prompt caching: keep the stable prefix (system prompt, tools, documents) byte-identical and first, variable content last. A timestamp at the top defeats it.
- Run independent calls and tool executions in parallel. Merge sequential calls. Replace a model call with code where the rule is deterministic.
- Route simple requests to a smaller model, and **check quality with an evaluation set**. Faster but worse is not an optimization.
- RAG: retrieve fewer, better chunks, batch and cache embeddings, tune the ANN index for recall and latency together.
- Bulk offline work: batch APIs. Cache exact repeats; semantic caches can return wrong answers, so set a strict threshold.
- Self-hosted: continuous batching, prefix caching, quantization, speculative decoding. Follow the serving engine's current benchmark guide.
- Local/in-browser: quantized model, WebGPU with fallback, run in a worker, cache weights, warm up once.

## Cost

Speed and cost usually fall together, but check. Rank the bill by line, then look for idle or oversized instances (p95 utilization), unattached disks, cross-zone and egress traffic, log and metric volume, storage without lifecycle rules, NAT gateway traffic, chatty paid APIs. Rightsize first, commit to discounts afterwards. ARM instances are often cheaper for the same work, so benchmark. Report cost per request or per user, not only the total.
