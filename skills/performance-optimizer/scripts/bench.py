#!/usr/bin/env python3
"""Decide whether a change is really faster, or just noise.

Usage:
  bench.py ab "CMD_BEFORE" "CMD_AFTER" [--runs 20] [--warmup 2]     best: runs are interleaved
  bench.py run "CMD" --save before.json [--runs 20]                 one version at a time
  bench.py http URL --save before.json [-n 500] [-c 8]              latency under load, own servers only
  bench.py compare before.json after.json

  --cwd-a DIR --cwd-b DIR   run each side in its own checkout (git worktree)
  --shell                   needed for pipes, &&, and npm/npx on Windows
  --min-effect 2            smallest % change worth calling real (default 2)

'ab' alternates the two versions, so slow drift (heat, other processes) hits both equally.
Verdicts need the whole 95% bootstrap interval to clear the threshold.
Exit code: 0 = ok, 1 = error, 3 = compare/ab found a regression (usable in CI).
Standard library only. Python 3.8+.
"""
import argparse, json, os, random, shlex, statistics as st, subprocess, sys, threading, time
import http.client
from urllib.parse import urlsplit

WIN = os.name == "nt"


def pct(xs, p):
    xs = sorted(xs)
    k = (len(xs) - 1) * p / 100.0
    i = int(k)
    return xs[i] + (xs[min(i + 1, len(xs) - 1)] - xs[i]) * (k - i)


def once(cmd, cwd, shell):
    args = cmd if (shell or WIN) else shlex.split(cmd)
    t = time.perf_counter()
    try:
        p = subprocess.Popen(args, cwd=cwd, shell=shell, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except OSError as e:
        sys.exit("Cannot start %r: %s%s" % (cmd, e, "" if shell else " (shell syntax or a .cmd file needs --shell)"))
    tail = []
    reader = threading.Thread(target=lambda: tail.append(p.stderr.read()[-2000:]))
    reader.start()
    cpu = rss = None
    if hasattr(os, "wait4"):
        _, status, ru = os.wait4(p.pid, 0)
        dt = time.perf_counter() - t
        p.returncode = os.waitstatus_to_exitcode(status) if hasattr(os, "waitstatus_to_exitcode") else (status >> 8 or status)
        cpu = (ru.ru_utime + ru.ru_stime) * 1000
        rss = ru.ru_maxrss / (1048576.0 if sys.platform == "darwin" else 1024.0)
    else:
        p.wait()
        dt = time.perf_counter() - t
    reader.join()
    if p.returncode:
        sys.exit("Command failed (exit %s), so its timing means nothing: %s\n%s"
                 % (p.returncode, cmd, b"".join(tail).decode("utf-8", "replace")))
    return dt * 1000, cpu, rss


def collect(sides, runs, warmup):
    """sides: [(cmd, cwd, shell)], interleaved, order shuffled each round."""
    res = [{"kind": "command", "label": s[0], "ms": [], "cpu_ms": [], "rss_mb": []} for s in sides]
    for r in range(-warmup, runs):
        order = list(range(len(sides)))
        random.shuffle(order)
        for i in order:
            ms, cpu, rss = once(*sides[i])
            if r >= 0:
                res[i]["ms"].append(ms)
                if cpu is not None:
                    res[i]["cpu_ms"].append(cpu)
                    res[i]["rss_mb"].append(rss)
    return res


def http_load(a):
    u = urlsplit(a.url)
    if u.scheme not in ("http", "https") or not u.hostname:
        sys.exit("Need a full http(s) URL")
    if u.hostname not in ("localhost", "127.0.0.1", "::1") and not a.i_own_this:
        sys.exit("%s is not local. Load-testing a server you do not control can be an attack. "
                 "If it is yours and may take the load, add --i-own-this." % u.hostname)
    path = (u.path or "/") + ("?" + u.query if u.query else "")
    hdr = dict(h.split(":", 1) for h in a.header)
    hdr = {k.strip(): v.strip() for k, v in hdr.items()}
    body = a.data.encode() if a.data else None
    lock, lat, bad, size, left = threading.Lock(), [], {}, [0], [a.n + a.warmup * a.c]

    def work():
        mk = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        c = mk(u.hostname, u.port, timeout=a.timeout)
        skip = a.warmup
        while True:
            with lock:
                if left[0] <= 0:
                    break
                left[0] -= 1
            t = time.perf_counter()
            try:
                c.request(a.method, path, body, hdr)
                r = c.getresponse()
                b = len(r.read())
                code = r.status
            except (OSError, http.client.HTTPException) as e:
                c.close()
                b, code = 0, type(e).__name__
            ms = (time.perf_counter() - t) * 1000
            with lock:
                if skip > 0:
                    skip -= 1
                    if skip == 0 and start[0] is None:
                        start[0] = time.perf_counter()
                    continue
                if isinstance(code, int) and code < 400:
                    lat.append(ms)
                    size[0] += b
                else:
                    bad[str(code)] = bad.get(str(code), 0) + 1
        c.close()

    start = [None if a.warmup else time.perf_counter()]
    ts = [threading.Thread(target=work) for _ in range(a.c)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    dur = time.perf_counter() - (start[0] or time.perf_counter())
    if not lat:
        sys.exit("Every request failed: %s" % bad)
    return {"kind": "http", "label": a.url, "ms": lat, "errors": bad, "rps": len(lat) / dur if dur else 0,
            "concurrency": a.c, "bytes_per_response": size[0] / len(lat)}


def describe(r):
    m = r["ms"]
    print("%s" % r["label"])
    if r["kind"] == "http":
        print("  p50 %.1f   p95 %.1f   p99 %.1f   max %.1f ms   n=%d" % (pct(m, 50), pct(m, 95), pct(m, 99), max(m), len(m)))
        print("  %.0f req/s at concurrency %d   %.1f KB/response" % (r["rps"], r["concurrency"], r["bytes_per_response"] / 1024))
        if r["errors"]:
            print("  ERRORS: %s (failed requests are not in the latency figures)" % r["errors"])
        if len(m) < 1000:
            print("  p99 rests on ~%d requests; raise -n before trusting it." % max(1, len(m) // 100))
    else:
        cv = 100 * st.pstdev(m) / st.mean(m)
        print("  median %.1f ms   min %.1f   p95 %.1f   spread %.1f%%   n=%d" % (st.median(m), min(m), pct(m, 95), cv, len(m)))
        if r["cpu_ms"]:
            c = st.median(r["cpu_ms"])
            print("  CPU time %.1f ms (%.0f%% of wall)   peak memory %.0f MB" % (c, 100 * c / st.median(m), max(r["rss_mb"])))
        if cv > 10:
            print("  NOISY: close other programs, or lengthen the workload, before trusting small differences.")


def verdict(a, b, name, p, min_effect):
    """Bootstrap the ratio of percentiles. Returns True on regression."""
    rng = random.Random(0)
    base = pct(b, p) / pct(a, p)
    a, b = (rng.sample(x, 4000) if len(x) > 4000 else x for x in (a, b))
    rs = sorted(pct(rng.choices(b, k=len(b)), p) / pct(rng.choices(a, k=len(a)), p) for _ in range(1000))
    lo, hi = rs[25], rs[974]
    e = min_effect / 100.0
    if hi < 1 - e:
        v = "FASTER"
    elif lo > 1 + e:
        v = "SLOWER"
    elif lo > 1 - e and hi < 1 + e:
        v = "NO MEANINGFUL CHANGE"
    else:
        v = "INCONCLUSIVE (more runs or less noise needed)"
    print("  %-7s %s  %+.1f%% time (95%% CI %+.1f%% to %+.1f%%), %.2fx speed"
          % (name, v, 100 * (base - 1), 100 * (lo - 1), 100 * (hi - 1), 1 / base))
    return v == "SLOWER"


def compare(a, b, min_effect):
    print("BEFORE", end=" "); describe(a)
    print("AFTER ", end=" "); describe(b)
    print("\nVERDICT")
    if a["kind"] != b["kind"]:
        sys.exit("One is a command and the other is HTTP: not comparable.")
    if min(len(a["ms"]), len(b["ms"])) < 5:
        sys.exit("Fewer than 5 runs on a side: no verdict possible.")
    bad = verdict(a["ms"], b["ms"], "median", 50, min_effect)
    if a["kind"] == "http":
        if a["concurrency"] != b["concurrency"]:
            print("  WARNING: concurrency differs, so latency is not comparable.")
        bad |= verdict(a["ms"], b["ms"], "p95", 95, min_effect)
        print("  throughput %.0f -> %.0f req/s" % (a["rps"], b["rps"]))
        x, y = a["bytes_per_response"], b["bytes_per_response"]
        if x and abs(y - x) / x > .01:
            print("  CHECK: response size changed %.1f -> %.1f KB. Is that intended, or is data missing?" % (x / 1024, y / 1024))
        if sum(b["errors"].values()) > sum(a["errors"].values()):
            print("  CHECK: more errors after the change. A fast failure is not a speedup.")
            bad = True
    elif a["cpu_ms"] and b["cpu_ms"]:
        print("  peak memory %.0f -> %.0f MB" % (max(a["rss_mb"]), max(b["rss_mb"])))
    return bad


def save(r, path):
    if path:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(r, f)
        print("Saved " + path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("ab", "run"):
        p = sub.add_parser(name)
        p.add_argument("a")
        if name == "ab":
            p.add_argument("b"); p.add_argument("--cwd-a"); p.add_argument("--cwd-b")
            p.add_argument("--min-effect", type=float, default=2)
        else:
            p.add_argument("--cwd-a", "--cwd", dest="cwd_a"); p.add_argument("--save")
        p.add_argument("--runs", type=int, default=20); p.add_argument("--warmup", type=int, default=2)
        p.add_argument("--shell", action="store_true")
    p = sub.add_parser("http")
    p.add_argument("url"); p.add_argument("-n", type=int, default=500); p.add_argument("-c", type=int, default=8)
    p.add_argument("--warmup", type=int, default=5, help="requests per connection to discard")
    p.add_argument("-X", "--method", default="GET"); p.add_argument("-H", "--header", action="append", default=[])
    p.add_argument("-d", "--data"); p.add_argument("--timeout", type=float, default=30); p.add_argument("--save")
    p.add_argument("--i-own-this", action="store_true")
    p = sub.add_parser("compare"); p.add_argument("before"); p.add_argument("after")
    p.add_argument("--min-effect", type=float, default=2)
    a = ap.parse_args()
    if a.cmd == "ab":
        x, y = collect([(a.a, a.cwd_a, a.shell), (a.b, a.cwd_b, a.shell)], a.runs, a.warmup)
        sys.exit(3 if compare(x, y, a.min_effect) else 0)
    if a.cmd == "run":
        r = collect([(a.a, a.cwd_a, a.shell)], a.runs, a.warmup)[0]
        describe(r); save(r, a.save)
    elif a.cmd == "http":
        r = http_load(a)
        describe(r); save(r, a.save)
    else:
        try:
            x, y = (json.load(open(f, encoding="utf-8")) for f in (a.before, a.after))
        except (OSError, ValueError) as e:
            sys.exit("Cannot read results: %s" % e)
        sys.exit(3 if compare(x, y, a.min_effect) else 0)


if __name__ == "__main__":
    main()
