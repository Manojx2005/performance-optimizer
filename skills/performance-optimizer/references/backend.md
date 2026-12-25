# Backend and APIs

Contents: [Where time goes](#where-time-goes) · [Handlers](#request-handlers) · [Concurrency](#concurrency) · [Pools and timeouts](#pools-timeouts-overload) · [Caching](#caching) · [Payload](#payload-and-protocol) · [Queues](#background-work) · [GraphQL, gRPC, realtime](#graphql-grpc-realtime) · [Runtime setup](#runtime-setup) · [Under load](#slow-only-under-load)

## Where time goes

Per endpoint, first collect: total time, **query count**, time in the database, time in outbound calls, CPU time, response size. Those six numbers name the problem in most cases:

| Pattern | Likely cause |
|---|---|
| Query count grows with result size | N+1 → database.md |
| Few queries, one slow | Missing index or bad plan → database.md |
| Outbound time ≈ total | Sequential or slow dependency |
| CPU ≈ total | Serialization, template, crypto, algorithm → flame graph |
| None of these add up | Pool wait, lock, GC, event-loop block |
| Large body | Over-fetching, no pagination, no compression |

Rank endpoints by calls × latency. Starting targets if none are given: p95 under 200 ms for reads, under 500 ms for writes.

## Request handlers

- Combine queries and calls; fetch related data in one go. Never query inside a loop.
- Return only the needed fields. Select them in the database rather than trimming in code.
- Paginate everything unbounded, with a hard maximum page size. Keyset cursors for deep or changing lists.
- Stream large responses and exports instead of building them in memory.
- Do not serialize twice (object → JSON → object → JSON), and do not validate the same large body in several layers.
- Middleware runs on every request: check body parsing, session lookup, logging and permission checks. Mount them only where needed.
- Password hashing (bcrypt, argon2) is slow by design. Keep it off the event loop and rate-limit it. Do not lower the cost factor for speed.
- Log asynchronously, sample high-volume logs, never log whole payloads on hot paths.
- Reuse clients (HTTP, DB, SDK) as process-wide singletons. Creating one per request repeats DNS, TCP and TLS.

## Concurrency

- Run independent I/O together (`Promise.all`, `asyncio.gather`/`TaskGroup`, `errgroup`, `CompletableFuture`/structured concurrency), **with a limit** (`p-limit`, semaphore). Unlimited fan-out just moves the overload downstream.
- Make sure concurrent calls really are independent and need no shared transaction. One DB transaction uses one connection, so `Promise.all` inside it gains nothing.
- Event-loop runtimes (Node, asyncio): never block. Look for sync file/crypto/zlib calls, large `JSON.parse`, heavy regex, `requests` or a sync ORM inside `async def`. Measure loop delay (`perf_hooks.monitorEventLoopDelay`, `asyncio` debug mode). Move CPU work to worker threads or processes.
- Thread-pool runtimes: watch for starvation from sync-over-async (`.Result`, `.block()`).
- Collapse duplicate in-flight work (single-flight), so 100 simultaneous misses cause 1 query.
- CPU-bound service: processes or instances ≈ cores. I/O-bound: async, or more threads.

## Pools, timeouts, overload

- **Connection pools**: bigger is usually not faster. Start near `(2 × DB cores)` *across all app instances* and tune by load test. Pool wait time is the metric. Never hold a connection during an outbound API call.
- Serverless or many instances: put a pooler in front (PgBouncer, RDS Proxy, provider pooler). In transaction mode, session features (session `SET`, advisory locks, `LISTEN`) break, and prepared statements need support from both sides.
- Every outbound call has a timeout shorter than the caller's. Retry only idempotent calls, with exponential backoff + jitter and a budget: at most 3 attempts, and retries under 10% of requests. Retry at one layer only, and check what the SDK already does, because layers multiply. Add a circuit breaker for flaky dependencies.
- Keep-alive to upstreams, with the client's idle timeout shorter than the server's.
- Shed load early: bounded queues, 429/503, concurrency limits. An unbounded queue turns a spike into an outage. By Little's law, concurrency = throughput × latency.
- Hedged requests for tail latency only on idempotent reads and at a small percentage. On a metered API each hedge spends quota and may be billed.

## Caching

Fix the slow path first, then cache. Choose the layer nearest the user that can be correct: browser → CDN → reverse proxy → in-process → Redis → materialized view.

Before adding a cache, write down:
1. **Key**: everything that changes the answer, including user, tenant, permissions, locale, version. Missing one leaks data between users.
2. **Invalidation**: TTL, event, or versioned key. State the staleness you accept, and get the user's agreement if it is visible.
3. **Bound**: max entries or bytes with eviction. An unbounded map is a memory leak.
4. **Stampede**: single-flight, jittered TTLs, stale-while-revalidate, early refresh.
5. **Failure**: the app must survive an empty or dead cache.

Also cache negative results briefly. Track the hit ratio: under roughly 50% it may cost more than it saves. HTTP `ETag`/304 saves bandwidth, but not server work unless the validator is cheap to compute. In-process caches differ per instance.

## Payload and protocol

- Compress text responses above ~1 KB. Do not compress images or already-compressed data. Offload it to the proxy/CDN if CPU matters. Avoid compressing secrets together with attacker-controlled input on the same response (BREACH).
- HTTP/2+ to clients, keep-alive everywhere, TLS 1.3, session resumption.
- JSON hot spots: schema-compiled serializers (fast-json-stringify, orjson, simdjson, System.Text.Json source generation), pre-serialized cached bytes. Binary formats only between services you control.
- Batch endpoints for chatty clients. Avoid CORS preflights with `Access-Control-Max-Age` or same-origin.
- Unexplained ~40 ms per response: Nagle + delayed ACK. Set `TCP_NODELAY`, or write headers and body together.
- Uploads and downloads go directly to object storage by presigned URL.

## Background work

Respond first and do the rest in a queue: email, thumbnails, webhooks, reports, AI jobs, analytics. Jobs must be idempotent, retry with backoff, have a dead-letter queue, and expose queue *age*, which matters more than length. Enqueue after the transaction commits (or use an outbox). Batch jobs that hit the same resource. Tell the user in the UI that work is pending.

## GraphQL, gRPC, realtime

- GraphQL: DataLoader per request for every relation resolver, limits on depth and complexity, persisted queries, look-ahead to select only the requested columns.
- gRPC: reuse channels, deadlines everywhere, streaming for large sets, client-side or L7 load balancing (L4 pins all traffic to one backend).
- WebSocket/SSE: batch and coalesce messages, send deltas, drop or conflate for slow consumers, serialize once per broadcast rather than once per client, fan out via pub/sub.

## Runtime setup

- Production flags: `NODE_ENV=production`, Django `DEBUG=False` (debug mode also keeps every query in memory), `APP_ENV=production` with config/route caches in Laravel, OPcache for PHP, YJIT for Ruby, `ASPNETCORE_ENVIRONMENT=Production`.
- Workers: Node cluster or several containers; gunicorn/uvicorn workers ≈ cores; PHP-FPM `pm.max_children` = usable memory / per-process memory.
- Template and view caching on. Warm up before taking traffic. Keep app and database in the same region and ideally the same zone.

## Slow only under load

Raise concurrency step by step and watch which saturates first: CPU, pool wait, DB locks, event-loop delay, GC, thread pool, file descriptors, ephemeral ports, upstream rate limit. Latency climbs steeply above about 70-80% utilization of any resource, so plan headroom rather than 100%.
