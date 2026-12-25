# Databases

Contents: [Find](#find-the-expensive-queries) · [Read a plan](#read-the-plan) · [N+1](#n1-queries) · [Indexes](#indexes) · [Query rewrites](#query-rewrites) · [Writes and locks](#writes-locks-transactions) · [Schema](#schema-and-scale) · [PostgreSQL](#postgresql) · [MySQL](#mysql) · [SQLite](#sqlite) · [MongoDB](#mongodb-and-document-stores) · [Redis](#redis) · [Search and vector](#search-and-vector) · [ORM quick fixes](#orm-quick-fixes)

## Find the expensive queries

Sort by **total** time (calls × mean), not by the slowest single run.

- PostgreSQL: `SELECT calls, round(total_exec_time) total_ms, round(mean_exec_time,2) mean_ms, rows, query FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 20;`
- MySQL: `sys.statement_analysis`, or the slow log with `pt-query-digest`. SQL Server: Query Store. MongoDB: profiler level 1 / `$queryStats`. SQLite: trace in the driver.
- From the app: log queries for **one request** and count them. Repeats differing only in a parameter are N+1.

## Read the plan

`EXPLAIN (ANALYZE, BUFFERS)` in PostgreSQL (`BUFFERS` is on by default with ANALYZE from 18), `EXPLAIN ANALYZE` in MySQL 8.0.18+, `EXPLAIN QUERY PLAN` in SQLite.

**`EXPLAIN ANALYZE` executes the statement.** For writes wrap it: `BEGIN; EXPLAIN ANALYZE UPDATE ...; ROLLBACK;`, and still avoid production.

Look for, in this order:
1. **Estimated vs actual rows** off by 10x or more: stale statistics or correlated columns → `ANALYZE`, extended statistics. Bad estimates cause most bad plans.
2. A scan with a large "Rows Removed by Filter": missing or unusable index.
3. Nested loop with a huge `loops`: multiply the per-loop time by loops. That is the real cost.
4. Sort or hash spilling to disk: more `work_mem` for that query, or an index that already provides the order.
5. Many heap fetches or buffers for few rows: covering index, vacuum, bloat.

A sequential scan is correct when the table is small or a large share of rows is needed. Test with production-like volume and distribution, since the planner chooses differently on tiny tables.

## N+1 queries

One query for the list, then one per item. Fix with a JOIN, or a second query `WHERE id IN (...)`/`= ANY($1)`, or the ORM's eager loading. Watch for the opposite too: joining two one-to-many relations multiplies rows (cartesian blow-up), so load them as separate batched queries.

Add a test asserting the query count stays constant as rows grow. It prevents the bug from returning.

## Indexes

- Composite order: **equality columns first, then the sort column, then range**. `(tenant_id, status, created_at)` serves `WHERE tenant_id=? AND status=? ORDER BY created_at DESC LIMIT 20` without sorting.
- An index on `(a, b)` already covers `(a)`. Index foreign keys used for joins and for cascading deletes (PostgreSQL does not do it automatically).
- Covering index (`INCLUDE`) for hot reads. Partial index for a small, frequently queried subset (`WHERE status = 'pending'`).
- What disables an index: a function on the column (`lower(email)`, `date(created_at)` → expression index or a range), implicit casts, a leading wildcard `LIKE '%x'`, `OR` across columns (→ `UNION ALL`), `NOT IN`.
- Text contains-search: trigram (`pg_trgm` GIN) or full-text. JSONB: GIN, or an expression index on the one key that you query.
- Each index slows writes and takes cache. Remove unused ones after checking a full business cycle and all replicas.
- Build without blocking: PostgreSQL `CREATE INDEX CONCURRENTLY` (not inside a transaction; check for an invalid index afterwards), MySQL `ALGORITHM=INPLACE, LOCK=NONE`.

## Query rewrites

- Select needed columns, especially skipping wide text/JSON/blob ones.
- Keyset pagination instead of deep `OFFSET`: `WHERE (created_at, id) < ($1, $2) ORDER BY created_at DESC, id DESC LIMIT 20`.
- `EXISTS` rather than `COUNT(*) > 0` or `JOIN ... DISTINCT`. `UNION ALL` when duplicates are impossible.
- Exact totals over large tables are expensive: show "more", an estimate, or a maintained counter.
- Aggregate in the database instead of pulling rows into the app. Filter before joining or aggregating.
- Top-N per group: `LATERAL ... LIMIT n` with an index, or a window function.
- `DISTINCT` hiding duplicates usually means that a join is wrong.
- Heavy repeated aggregates: materialized view or summary table with a stated refresh.

## Writes, locks, transactions

- Batch: multi-row `INSERT` (hundreds to thousands per statement), `COPY`/`LOAD DATA` for bulk. One commit per row is the classic slow import.
- Bulk load: drop or defer secondary indexes, load, rebuild, `ANALYZE`.
- Keep transactions short, no network calls inside. Always lock rows in the same order to avoid deadlocks. Update/delete large sets in chunks.
- Job queues: `FOR UPDATE SKIP LOCKED`.
- Hot counters: sharded rows, or accumulate in Redis and flush.
- Random UUIDv4 primary keys scatter inserts. UUIDv7 or a bigint keeps them local, which matters most for clustered tables such as InnoDB.
- Relaxing durability (`synchronous_commit=off`, `innodb_flush_log_at_trx_commit=2`) can lose recent commits on a crash. Only with explicit consent.

## Schema and scale

Smallest correct types. Hot narrow table + cold wide table. Partition by time when old data is dropped or rarely read, not as a cure for a missing index. Read replicas for tolerant reads (mind the lag, read your own writes from the primary). Archive. Columnar store (ClickHouse, DuckDB, BigQuery) for analytics. Shard last.

## PostgreSQL

- `shared_buffers` ~25% RAM, `effective_cache_size` ~50-75%, `random_page_cost` ~1.1 on SSD, `work_mem` per sort *per connection* (raise it for one session rather than globally), adequate `max_wal_size`.
- Autovacuum must keep up: check `n_dead_tup`, and lower the scale factor on large hot tables. Long-open or `idle in transaction` sessions block cleanup.
- HOT updates: do not index frequently updated columns, and lower `fillfactor` on update-heavy tables.
- BRIN for huge append-only tables ordered by time.
- Version 18 adds asynchronous reads (`io_method`) and B-tree skip scan, which lets a composite index help even when its first column is not filtered.
- `auto_explain` logs plans of slow queries in place. Prepared statements that choose a bad generic plan: `plan_cache_mode = force_custom_plan`.

## MySQL

InnoDB is clustered on the primary key and each secondary index stores that key, so keep it small and ordered. `innodb_buffer_pool_size` ~60-75% RAM on a dedicated server. Make an index invisible to test removing it safely. Deep offsets: deferred join on an index-only subquery. Watch gap locks at REPEATABLE READ.

## SQLite

`PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA busy_timeout=5000;` a negative `cache_size` (KiB), `PRAGMA optimize` periodically. Wrap bulk writes in one transaction (often 100x+). Reuse prepared statements. One writer at a time. `WITHOUT ROWID` only for small rows with a non-integer key. In WAL mode `synchronous=NORMAL` stays consistent, but the last commits may be lost on power failure, so mention that.

## MongoDB and document stores

`explain("executionStats")`: `totalDocsExamined` should be near `nReturned`. Index by **ESR**: Equality, Sort, Range. Project fields. `$match` and `$limit` early, `$lookup` on indexed keys only. Avoid unbounded arrays in documents. Bulk writes. DynamoDB: design keys from access patterns, `Query` never `Scan`, spread hot partitions, batch gets.

## Redis

Pipeline or `MGET` instead of loops, since round trips dominate. Never `KEYS` in production, use `SCAN`. `UNLINK` big keys. Check `SLOWLOG GET`, `INFO commandstats`, `--bigkeys`, `LATENCY DOCTOR`. Set `maxmemory` + an eviction policy + TTLs. Hashes for objects updated by field. Lua or functions for atomic multi-step work, kept short because one thread executes commands. Client-side cache for very hot keys.

## Search and vector

- Elasticsearch/OpenSearch: `filter` context for non-scoring clauses, sensible shard sizes (tens of GB), `search_after` rather than deep paging, bulk indexing with a longer `refresh_interval`, no leading wildcards.
- Vector: an ANN index (HNSW) trades recall for speed, so measure recall along with latency. Lower dimensions or quantization shrink memory. Filtered search needs a filter-aware index or enough over-fetch.

## ORM quick fixes

| ORM | Eager load | Narrow the select | See the queries |
|---|---|---|---|
| Django | `select_related` (to-one), `prefetch_related` (to-many) | `.only()`, `.values()` | `connection.queries`, debug toolbar, `assertNumQueries` |
| SQLAlchemy | `selectinload` (to-many), `joinedload` (to-one) | `load_only`, column select | `echo=True`; `raiseload('*')` exposes N+1 |
| Rails | `includes`/`preload` | `.select`, `.pluck` | log, `bullet`, `strict_loading` |
| Prisma | `include`/`select`, `relationLoadStrategy` | `select` | `log: ['query']` |
| Drizzle / TypeORM | relational `with` / `relations`, join | column list | `logger: true` / `logging: true` |
| Hibernate/JPA | `JOIN FETCH`, `@EntityGraph`, `@BatchSize` | DTO projection | `hibernate.generate_statistics` |
| EF Core | `Include` + `AsSplitQuery` | `.Select`, `AsNoTracking` | `LogTo`, `ToQueryString()` |
| Eloquent | `with()` | `select` | `DB::listen`, `Model::preventLazyLoading()` |
| GORM | `Preload`, `Joins` | `Select` | `Debug()` |

Bulk: `bulk_create`, `insert_all`, `createMany`, `ExecuteUpdate`, `saveAll` with JDBC batching. Check whether hooks, validations or signals are skipped, and tell the user.
