#!/usr/bin/env python3
"""Decide whether a change is really faster, or just noise.

Usage:
  bench.py ab "CMD_BEFORE" "CMD_AFTER" [--runs 20] [--warmup 2]     best: runs are interleaved
  bench.py run "CMD" --save before.json [--runs 20]                 one version at a time
  bench.py http URL --save before.json [-n 500] [-c 8]              latency under load, own servers only
  bench.py probe URL [--save before.json] [-n 10]                   any public page: one slow request at a time
  bench.py compare before.json after.json

  --cwd-a DIR --cwd-b DIR   run each side in its own checkout (git worktree)
  --shell                   needed for pipes, &&, and npm/npx on Windows
  --min-effect 2            smallest % change worth calling real (default 2)

'ab' alternates the two versions, so slow drift (heat, other processes) hits both equally.
CPU time covers child processes too. Peak memory is the largest single process: resident on Linux and
macOS, committed on Windows, so do not compare it between systems.
Verdicts need the whole 95% bootstrap interval to clear the threshold.
Exit code: 0 = ok, 1 = error, 3 = compare/ab found a regression (usable in CI).
Standard library only. Python 3.8+.
"""
import argparse, json, os, random, shlex, socket, ssl, statistics as st, subprocess, sys, threading, time
import http.client
from urllib.parse import quote, urljoin, urlsplit

WIN = os.name == "nt"


def pct(xs, p):
    xs = sorted(xs)
    k = (len(xs) - 1) * p / 100.0
    i = int(k)
    return xs[i] + (xs[min(i + 1, len(xs) - 1)] - xs[i]) * (k - i)


class Job:
    """Windows: CPU time and peak memory of a process and all its children, which os.wait4 gives elsewhere."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes as w
        size, i64 = ctypes.c_size_t, ctypes.c_int64

        class Usage(ctypes.Structure):
            _fields_ = [("user", i64), ("kernel", i64), ("period", i64 * 2), ("counts", w.DWORD * 4)]

        class Limits(ctypes.Structure):
            _fields_ = [("times", i64 * 2), ("flags", w.DWORD), ("working_set", size * 2), ("active", w.DWORD),
                        ("affinity", size), ("classes", w.DWORD * 2), ("io", ctypes.c_uint64 * 6),
                        ("max_process", size), ("max_job", size), ("peak_process", size), ("peak_job", size)]
        self.ct, self.usage, self.limits = ctypes, Usage(), Limits()
        self.k, self.nt = ctypes.WinDLL("kernel32"), ctypes.WinDLL("ntdll")
        self.k.CreateJobObjectW.restype = w.HANDLE
        self.k.CreateJobObjectW.argtypes = [w.LPVOID, w.LPCWSTR]
        self.k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
        self.k.QueryInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, w.LPVOID]
        self.k.CloseHandle.argtypes = [w.HANDLE]
        self.nt.NtResumeProcess.argtypes = [w.HANDLE]
        self.h = self.k.CreateJobObjectW(None, None)

    def adopt(self, p):
        """p starts suspended, so that no child can escape the job. Always resume it, even if this fails."""
        self.ok = bool(self.h and self.k.AssignProcessToJobObject(self.h, int(p._handle)))
        if self.nt.NtResumeProcess(int(p._handle)):
            p.kill()
            sys.exit("Windows did not let the command start.")

    def read(self):
        """(cpu_ms, peak_mb), or (None, None) when Windows will not say."""
        ask = lambda kind, out: self.k.QueryInformationJobObject(self.h, kind, self.ct.byref(out), self.ct.sizeof(out), None)
        ok = self.ok and ask(1, self.usage) and ask(9, self.limits)
        if self.h:
            self.k.CloseHandle(self.h)
        if not ok:
            return None, None
        return (self.usage.user + self.usage.kernel) / 1e4, self.limits.peak_process / 1048576.0


def once(cmd, cwd, shell):
    args = cmd if (shell or WIN) else shlex.split(cmd)
    job = Job() if WIN else None
    t = time.perf_counter()
    try:
        p = subprocess.Popen(args, cwd=cwd, shell=shell, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             creationflags=4 if job else 0)       # CREATE_SUSPENDED
        if job:
            job.adopt(p)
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
        if job:
            cpu, rss = job.read()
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
                 "To measure it gently use 'probe'. If the user says it is theirs and may take the load, "
                 "add --i-own-this." % u.hostname)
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


PROBE_MAX, PROBE_MIN_PAUSE, PROBE_MAX_BYTES = 20, 0.5, 20 * 1024 * 1024
PHASES = ("dns", "tcp", "tls", "wait", "download")
SHOWN = ("server", "cache-control", "age", "x-cache", "cf-cache-status", "vary", "server-timing", "alt-svc")


def fetch(url, headers, timeout, ctx=None):
    """One GET on a new connection. Returns (status, headers, bytes on the wire, {phase: ms})."""
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        sys.exit("Need a full http(s) URL, got %r" % url)
    tls = u.scheme == "https"
    port = u.port or (443 if tls else 80)
    ctx = ctx or (ssl.create_default_context() if tls else None)     # loading CAs is not handshake time
    marks = [time.perf_counter()]
    mark = lambda: marks.append(time.perf_counter())
    # Numeric addresses, so that create_connection below does not look the name up again.
    addrs = list(dict.fromkeys(i[4][0] for i in socket.getaddrinfo(u.hostname, port, type=socket.SOCK_STREAM)))
    mark()
    for i, addr in enumerate(addrs):
        try:
            sock = socket.create_connection((addr, port), timeout)
            break
        except OSError:
            if i == len(addrs) - 1:
                raise
    try:
        mark()
        if tls:
            sock = ctx.wrap_socket(sock, server_hostname=u.hostname)
        mark()
        # HTTPSConnection only so that the Host header is right; the socket is already connected.
        c = (http.client.HTTPSConnection if tls else http.client.HTTPConnection)(u.hostname, u.port)
        c.sock = sock
        path = quote(u.path or "/", safe="/%:@!$&'()*+,;=~") + ("?" + quote(u.query, safe="/%:@!$&'()*+,;=~?") if u.query else "")
        c.request("GET", path, headers=headers)
        r = c.getresponse()
        mark()
        size = len(r.read(PROBE_MAX_BYTES))
        mark()
    finally:
        sock.close()
    return r.status, r.headers, size, {k: (b - a) * 1000 for k, a, b in zip(PHASES, marks, marks[1:])}


def probe(a):
    """What one ordinary visitor's request looks like. Slow and capped, so it is not a load test."""
    if not 1 <= a.n <= PROBE_MAX:
        sys.exit("probe sends 1 to %d requests. For load on your own server use 'http'." % PROBE_MAX)
    if a.pause < PROBE_MIN_PAUSE:
        sys.exit("probe waits at least %.1f s between requests." % PROBE_MIN_PAUSE)
    # http.client asks for "identity" by default, which would make every site look uncompressed.
    hdr = {"Accept-Encoding": "gzip, br, zstd", "Accept": "text/html,*/*;q=0.8", "User-Agent": "bench.py-probe/1.0"}
    custom = {k.strip(): v.strip() for k, v in (h.split(":", 1) for h in a.header)}
    dropped, url, hops, rows, ctx = None, a.url, [], [], ssl.create_default_context()
    try:
        while len(rows) < a.n:
            if rows or hops:
                time.sleep(a.pause)
            status, h, size, ph = fetch(url, dict(hdr, **custom), a.timeout, ctx)
            if status in (301, 302, 303, 307, 308) and h.get("Location"):
                if rows:
                    sys.exit("The URL started redirecting part-way through, so the timings are not comparable.")
                hops.append({"status": status, "url": url, "ms": sum(ph.values())})
                if len(hops) > 10:
                    sys.exit("More than 10 redirects.")
                new = urljoin(url, h["Location"])
                if urlsplit(new)[:2] != urlsplit(url)[:2]:
                    dropped = dropped or (new if custom else None)
                    custom = {}                    # never hand a cookie or token to another origin
                url = new
                continue
            if "challenge" in (h.get("cf-mitigated") or ""):
                sys.exit("HTTP %d: a bot challenge, not the page. Measure it in a real browser instead." % status)
            if status >= 400:
                sys.exit("HTTP %d from %s after %d good request(s), so stopping.%s Timing an error page means nothing."
                         % (status, url, len(rows), " Retry-After: %s." % h["Retry-After"] if h.get("Retry-After") else ""))
            rows.append((h, size, ph))
    except (OSError, http.client.HTTPException, ValueError) as e:
        hint = ("\nEither the site's certificate is bad, or this Python has no CA certificates (common with MSYS2 and "
                "python.org builds on macOS). If a browser opens the site, use another Python or point SSL_CERT_FILE "
                "at a CA bundle. Do not turn verification off." if isinstance(e, ssl.SSLCertVerificationError) else "")
        sys.exit("Cannot fetch %s: %s: %s%s" % (url, type(e).__name__, e, hint))
    h, size, _ = rows[-1]
    return {"kind": "probe", "label": url, "ms": [sum(p.values()) for _, _, p in rows],
            "phases": {k: [p[k] for _, _, p in rows] for k in PHASES}, "redirects": hops, "headers_dropped_at": dropped,
            "bytes_per_response": st.mean(s for _, s, _ in rows), "truncated": size >= PROBE_MAX_BYTES,
            "content_type": h.get("Content-Type", ""), "encoding": h.get("Content-Encoding", ""),
            "headers": {k: h[k] for k in SHOWN if h.get(k)}}


def describe_probe(r):
    m, ph = r["ms"], r["phases"]
    for x in r["redirects"]:
        print("  redirect %d from %s   %.0f ms" % (x["status"], x["url"], x["ms"]))
    if r.get("headers_dropped_at"):
        print("  CHECK: your -H headers were dropped at the redirect to %s, so this may be the logged-out page. "
              "Rerun with that URL if you trust it." % r["headers_dropped_at"])
    print("  median %.0f ms   min %.0f   max %.0f   first %.0f   n=%d, new connection each time" % (st.median(m), min(m), max(m), m[0], len(m)))
    print("  " + "   ".join("%s %.0f" % (k, st.median(ph[k])) for k in PHASES) + "   (median ms per phase)")
    size = r["bytes_per_response"]
    print("  %s%.1f KB on the wire   %s   encoding: %s" % ("over " if r["truncated"] else "", size / 1024, r["content_type"] or "no content type", r["encoding"] or "none"))
    if not r["encoding"] and size > 1024 and any(t in r["content_type"] for t in ("text", "json", "javascript", "xml")):
        print("  CHECK: text sent uncompressed.")
    for k, v in r["headers"].items():
        print("  %s: %s" % (k, v))
    print("  This is one document from this machine's location, not the page load a user sees.")


def describe(r):
    m = r["ms"]
    print("%s" % r["label"])
    if r["kind"] == "probe":
        return describe_probe(r)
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
            if WIN and c < 100:
                print("  Windows counts CPU time in ~16 ms steps, so lengthen the workload before relying on that share.")
        else:
            print("  CPU time and memory: unavailable here, so this cannot tell computing from waiting. Use a profiler for that.")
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
        sys.exit("One is '%s' and the other is '%s': not comparable." % (a["kind"], b["kind"]))
    if min(len(a["ms"]), len(b["ms"])) < 5:
        sys.exit("Fewer than 5 runs on a side: no verdict possible.")
    bad = verdict(a["ms"], b["ms"], "median", 50, min_effect)
    if a["kind"] == "http":
        if a["concurrency"] != b["concurrency"]:
            print("  WARNING: concurrency differs, so latency is not comparable.")
        bad |= verdict(a["ms"], b["ms"], "p95", 95, min_effect)
        print("  throughput %.0f -> %.0f req/s" % (a["rps"], b["rps"]))
    elif a["kind"] == "probe":
        bad |= verdict(a["phases"]["wait"], b["phases"]["wait"], "wait", 50, min_effect)
        x, y = a["redirects"], b["redirects"]
        if x or y:
            print("  redirects %d (%.0f ms) -> %d (%.0f ms), each timed once and not part of the verdicts above"
                  % (len(x), sum(i["ms"] for i in x), len(y), sum(i["ms"] for i in y)))
        if a["label"] != b["label"]:
            print("  WARNING: different final URLs, so this may compare two different pages.")
    if a["kind"] in ("http", "probe"):
        x, y = a["bytes_per_response"], b["bytes_per_response"]
        if x and abs(y - x) / x > .01:
            print("  CHECK: response size changed %.1f -> %.1f KB. Is that intended, or is data missing?" % (x / 1024, y / 1024))
        if sum(b.get("errors", {}).values()) > sum(a.get("errors", {}).values()):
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
    p = sub.add_parser("probe")
    p.add_argument("url"); p.add_argument("-n", type=int, default=10, help="requests, at most %d" % PROBE_MAX)
    p.add_argument("--pause", type=float, default=1, help="seconds between requests")
    p.add_argument("-H", "--header", action="append", default=[], help="dropped if a redirect leaves the origin")
    p.add_argument("--timeout", type=float, default=30); p.add_argument("--save")
    p = sub.add_parser("compare"); p.add_argument("before"); p.add_argument("after")
    p.add_argument("--min-effect", type=float, default=2)
    a = ap.parse_args()
    if a.cmd == "ab":
        x, y = collect([(a.a, a.cwd_a, a.shell), (a.b, a.cwd_b, a.shell)], a.runs, a.warmup)
        sys.exit(3 if compare(x, y, a.min_effect) else 0)
    if a.cmd == "run":
        r = collect([(a.a, a.cwd_a, a.shell)], a.runs, a.warmup)[0]
        describe(r); save(r, a.save)
    elif a.cmd in ("http", "probe"):
        r = http_load(a) if a.cmd == "http" else probe(a)
        describe(r); save(r, a.save)
    else:
        try:
            x, y = (json.load(open(f, encoding="utf-8")) for f in (a.before, a.after))
        except (OSError, ValueError) as e:
            sys.exit("Cannot read results: %s" % e)
        sys.exit(3 if compare(x, y, a.min_effect) else 0)


if __name__ == "__main__":
    main()
