#!/usr/bin/env python3
"""A fake API that misbehaves on purpose, and counts how the client copes.

Usage:
  faultserver.py routes.json --port 8099 [faults]
  curl http://127.0.0.1:8099/__report        what the client did      /__reset  start counting again

routes.json, one entry per "METHOD /path". {name} matches one path segment and can be used in the answer:
  {"GET /users/{id}":  {"json": {"id": "{id}", "name": "User {id}"}},
   "GET /items":       {"query": "cursor", "cases": {"": {"json": {"results": [1, 2], "next": "p2"}},
                                                     "p2": {"json": {"results": [3], "next": null}}}},
   "POST /charges":    {"status": 201, "json": {"ok": true}}}

Faults (combine freely):
  --delay 200              every answer takes this many ms, as a real network would
  --rate 10 --burst 10     requests per second, then 429 with Retry-After
  --max-concurrent 5       more at once get 429
  (an attempt counts per method, path and body, so a body that changes on every try is always a "first" attempt)
  --fault KIND             500, 503, 429, drop, hang, truncate, or lost (the write happens, the answer does not arrive)
    --first 1              hit the first N attempts of each distinct request (the default)
    --share 0.2 --seed 1   or hit this share of attempts, the same ones on every run

Listens on 127.0.0.1 only and never forwards anything. Standard library only. Python 3.8+.
"""
import argparse, hashlib, json, math, os, random, re, socketserver, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

KINDS = ("500", "503", "429", "drop", "hang", "truncate", "lost")


def fill(v, names):
    if isinstance(v, dict):
        return {k: fill(x, names) for k, x in v.items()}
    if isinstance(v, list):
        return [fill(x, names) for x in v]
    if isinstance(v, str):
        for k, x in names.items():
            if v == "{%s}" % k:
                return int(x) if re.match(r"(0|[1-9]\d*)\Z", x) else x
            v = v.replace("{%s}" % k, x)
    return v


class State:
    def __init__(self, a):
        self.a, self.lock, self.busy = a, threading.Lock(), 0
        self.reset()

    def reset(self):
        self.t0 = None
        self.tokens, self.last = float(self.a.burst), time.monotonic()
        self.tries, self.effects, self.keys, self.wait = {}, {}, set(), {}
        self.sent, self.peak, self.early, self.unknown = {}, self.busy, 0, 0

    def report(self):
        tries = self.tries.values()
        doubled = {k: n for k, n in self.effects.items() if n > 1}
        return {"requests": sum(tries), "distinct_requests": len(self.tries), "most_attempts_for_one_request": max(tries, default=0),
                "peak_concurrency": self.peak, "answers": self.sent, "retried_before_retry_after": self.early,
                "writes_applied": sum(self.effects.values()), "writes_applied_more_than_once": doubled,
                "unknown_routes": self.unknown, "seconds": round(time.monotonic() - self.t0, 2) if self.t0 else 0}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    wbufsize = -1

    held = False

    def release(self):
        """Free the slot before the answer leaves, or a client exactly at the limit would get a false 429."""
        if self.held:
            self.held = False
            with self.server.state.lock:
                self.server.state.busy -= 1

    def answer(self, code, body, extra=(), cut=False):
        self.release()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if cut:
            body = body[:len(body) // 2]
            self.close_connection = True
        if self.command != "HEAD":
            self.wfile.write(body)

    def handle_any(self):
        s, a = self.server.state, self.server.state.a
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            return self.answer(411, b'{"error": "send Content-Length"}')
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        u = urlsplit(self.path)
        if u.path in ("/__report", "/__reset"):
            with s.lock:
                out = s.report()
                if u.path == "/__reset":
                    s.reset()
            return self.answer(200, json.dumps(out, indent=1).encode())
        key = "%s %s %s" % (self.command, self.path, hashlib.sha256(body).hexdigest()[:8] if body else "")
        with s.lock:
            now = time.monotonic()
            s.t0 = s.t0 or now
            s.busy += 1
            self.held = True
            s.peak = max(s.peak, s.busy)
            n = s.tries[key] = s.tries.get(key, 0) + 1
            s.early += now < s.wait.get(key, 0)
            s.tokens = min(a.burst, s.tokens + (now - s.last) * a.rate) if a.rate else 1
            s.last = now
            limited = s.tokens < 1 or (a.max_concurrent and s.busy > a.max_concurrent)
            after = max(1, math.ceil((1 - s.tokens) / a.rate)) if a.rate else 1
            if not limited:
                s.tokens -= 1
        try:
            code = self.respond(s, a, u, body, key, n, limited, after)
        finally:
            self.release()
        with s.lock:
            s.sent[str(code)] = s.sent.get(str(code), 0) + 1

    def respond(self, s, a, u, body, key, n, limited, after):
        def refuse():
            with s.lock:
                s.wait[key] = time.monotonic() + after - .05
            self.answer(429, b'{"error": "rate limited"}', [("Retry-After", str(after))])
            return 429
        if limited:
            return refuse()
        time.sleep(a.delay / 1000)
        for method, rx, names, spec in self.server.routes:
            m = rx.match(u.path)
            if m and method == self.command:
                break
        else:
            with s.lock:
                s.unknown += 1
            self.answer(404, b'{"error": "no such route in routes.json"}')
            return 404
        # Decided from the request itself, not from arrival order, so that a run can be repeated.
        hit = a.fault and (random.Random("%s|%s|%d" % (a.seed, key, n)).random() < a.share if a.share is not None else n <= a.first)
        fault = a.fault if hit else None
        if fault == "429":
            return refuse()
        if fault in ("500", "503"):
            self.answer(int(fault), b'{"error": "injected"}')
            return int(fault)
        if fault in ("drop", "hang"):
            time.sleep(a.hang if fault == "hang" else 0)
            self.close_connection = True
            return fault
        if "cases" in spec:
            q = parse_qs(u.query).get(spec["query"], [""])[0]
            if q not in spec["cases"]:
                self.answer(400, b'{"error": "unknown value for the paging parameter"}')
                return 400
            spec = spec["cases"][q]
        if self.command in ("POST", "PUT", "PATCH", "DELETE"):
            idem = self.headers.get("Idempotency-Key")
            with s.lock:
                if not idem or (key, idem) not in s.keys:
                    s.effects[key] = s.effects.get(key, 0) + 1
                s.keys.add((key, idem))
        if fault == "lost":
            self.close_connection = True
            return "lost"
        out = json.dumps(fill(spec.get("json"), dict(zip(names, m.groups())))).encode()
        self.answer(spec.get("status", 200), out, cut=fault == "truncate")
        return "truncate" if fault else spec.get("status", 200)

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any

    def log_message(self, *a):
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 256
    allow_reuse_address = os.name != "nt"       # on Windows this would let two servers share one port

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)       # HTTPServer also looks up its own name, which can stall for many seconds on macOS
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, address):
        if not isinstance(sys.exc_info()[1], OSError):       # a client that gave up is normal here
            super().handle_error(request, address)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("routes"); ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--delay", type=float, default=0); ap.add_argument("--rate", type=float, default=0)
    ap.add_argument("--burst", type=int, default=0); ap.add_argument("--max-concurrent", type=int, default=0)
    ap.add_argument("--fault", choices=KINDS); ap.add_argument("--first", type=int, default=1)
    ap.add_argument("--share", type=float); ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--hang", type=float, default=60, help="seconds that a hang lasts")
    a = ap.parse_args()
    a.burst = a.burst or max(1, int(a.rate))
    try:
        with open(a.routes, encoding="utf-8") as f:
            spec = json.load(f)
        routes = []
        for k, v in spec.items():
            method, path = k.split(" ", 1)
            names = re.findall(r"{(\w+)}", path)
            rx = "".join("([^/]+)" if i % 2 else re.escape(x) for i, x in enumerate(re.split(r"{(\w+)}", path)))
            routes.append((method, re.compile(rx + r"\Z"), names, v))
        srv = Server(("127.0.0.1", a.port), Handler)
    except (OSError, ValueError) as e:
        sys.exit("Cannot start: %s" % e)
    srv.routes, srv.state = routes, State(a)
    print("Fake API on http://127.0.0.1:%d   counts at /__report" % srv.server_port, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print(json.dumps(srv.state.report(), indent=1))


if __name__ == "__main__":
    main()
