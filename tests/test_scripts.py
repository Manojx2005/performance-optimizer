import gzip, json, os, subprocess, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

S = os.path.join(os.path.dirname(__file__), "..", "skills", "performance-optimizer", "scripts")


def run(script, *args):
    return subprocess.run([sys.executable, os.path.join(S, script), *args],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def file(self, name, text, enc="utf-8"):
        p = os.path.join(self.tmp.name, name)
        with open(p, "w", encoding=enc) as f:
            f.write(text)
        return p


class Flame(Base):
    def test_report_self_and_recursion(self):
        out = run("flame.py", "report", self.file("a", "main;f;f;g 300\nmain;h 100\n")).stdout
        self.assertRegex(out, r"75\.0%\s+300\s+4\.00x\s+g")
        self.assertRegex(out, r"75\.0%\s+0\.0%\s+f")      # recursive frame counted once

    def test_utf16_from_powershell(self):
        self.assertIn("a;b 3", run("flame.py", "fold", self.file("u", "a;b 3\n", "utf-16")).stdout)

    def test_cpuprofile(self):
        cf = lambda n: {"functionName": n, "url": "", "lineNumber": 0}
        prof = {"nodes": [{"id": 1, "callFrame": cf("(root)"), "children": [2]}, {"id": 2, "callFrame": cf("hot")}],
                "samples": [2, 2], "timeDeltas": [0, 5000]}
        self.assertIn("hot 5000", run("flame.py", "fold", self.file("c", json.dumps(prof))).stdout)

    def test_diff_ignores_moved_lines(self):
        a, b = self.file("a", "f x.js:1 100\n"), self.file("b", "f x.js:9 100\n")
        out = run("flame.py", "diff", a, b).stdout
        self.assertRegex(out, r"100\s+100\s+\+0\.0\s+f x\.js")

    def test_html_escapes_frame_names(self):
        o = os.path.join(self.tmp.name, "o.html")
        run("flame.py", "html", self.file("a", "</script><b> 5\n"), "-o", o)
        with open(o, encoding="utf-8") as f:
            self.assertEqual(f.read().count("</script>"), 1)

    def test_bad_input_fails_cleanly(self):
        r = run("flame.py", "report", self.file("g", "garbage"))
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)


class Bench(Base):
    def saved(self, name, ms):
        return self.file(name, json.dumps({"kind": "command", "label": name, "ms": ms, "cpu_ms": [], "rss_mb": []}))

    def test_verdicts(self):
        slow, fast = self.saved("s", [100, 101, 99, 100, 102, 100]), self.saved("f", [50, 51, 49, 50, 52, 50])
        r = run("bench.py", "compare", slow, fast)
        self.assertIn("FASTER", r.stdout); self.assertEqual(r.returncode, 0)
        r = run("bench.py", "compare", fast, slow)
        self.assertIn("SLOWER", r.stdout); self.assertEqual(r.returncode, 3)
        self.assertIn("NO MEANINGFUL CHANGE", run("bench.py", "compare", slow, slow, "--min-effect", "5").stdout)

    def cpu_share(self, *lines):
        """CPU time / wall time of a script whose work happens in a child process."""
        work = self.file("work.py", "\n".join(lines))
        parent = self.file("parent.py", "import subprocess, sys\nsubprocess.check_call([sys.executable, %r])" % work)
        out = os.path.join(self.tmp.name, "r.json")
        r = run("bench.py", "run", '"%s" "%s"' % (sys.executable, parent), "--runs", "1", "--warmup", "0", "--save", out)
        self.assertEqual(r.returncode, 0, r.stderr); self.assertIn("CPU time", r.stdout)
        with open(out, encoding="utf-8") as f:
            d = json.load(f)
        self.assertGreater(d["rss_mb"][0], 1)
        return d["cpu_ms"][0] / d["ms"][0]

    def test_cpu_time_tells_computing_from_waiting_in_children(self):
        self.assertLess(self.cpu_share("import time", "time.sleep(1.5)"), .5)
        self.assertGreater(self.cpu_share("import time", "while time.process_time() < 1.5: pass"), .6)

    def test_says_so_when_cpu_time_is_unavailable(self):
        self.assertIn("unavailable", run("bench.py", "compare", self.saved("a", [10] * 5), self.saved("b", [10] * 5)).stdout)

    def test_failing_command_is_an_error(self):
        script = self.file("x.py", "raise SystemExit(4)")
        r = run("bench.py", "run", '"%s" "%s"' % (sys.executable, script), "--runs", "1")
        self.assertEqual(r.returncode, 1); self.assertIn("exit 4", r.stderr)

    def test_refuses_remote_load(self):
        self.assertIn("not local", run("bench.py", "http", "https://example.com/").stderr)


class Probe(Base):
    def setUp(self):
        super().setUp()
        self.seen = seen = []

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.server.server_port, self.path, dict(self.headers)))
                code, body, extra = 200, b"x" * 5000, {"Content-Type": "text/html"}
                if self.path == "/old":
                    code, body, extra = 301, b"", {"Location": "/zip"}
                elif self.path == "/away":
                    code, body, extra = 302, b"", {"Location": "http://127.0.0.1:%d/zip" % other.server_port}
                elif self.path == "/zip" and "gzip" in self.headers.get("Accept-Encoding", ""):
                    body = gzip.compress(body); extra.update({"Content-Encoding": "gzip", "Age": "7"})
                elif self.path == "/busy":
                    code, extra = 429, {"Retry-After": "30"}
                elif self.path == "/bot":
                    code, extra = 403, {"cf-mitigated": "challenge"}
                self.send_response(code)
                for k, v in extra.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        def serve():
            s = HTTPServer(("127.0.0.1", 0), H)
            threading.Thread(target=s.serve_forever, daemon=True).start()
            self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
            return s
        main, other = serve(), serve()
        self.url = "http://127.0.0.1:%d" % main.server_port

    def probe(self, path, *args):
        return run("bench.py", "probe", self.url + path, "--pause", "0.5", *args)

    def test_reports_redirect_encoding_and_cache_headers(self):
        out = self.probe("/old", "-n", "2").stdout
        self.assertIn("redirect 301", out); self.assertIn("encoding: gzip", out); self.assertIn("age: 7", out)
        self.assertNotIn("CHECK", out)
        self.assertEqual(len(self.seen), 3)

    def test_flags_uncompressed_text(self):
        self.assertIn("text sent uncompressed", self.probe("/plain", "-n", "1").stdout)

    def test_stays_gentle(self):
        self.assertEqual(self.probe("/zip", "-n", "21").returncode, 1)
        self.assertEqual(run("bench.py", "probe", self.url, "--pause", "0").returncode, 1)
        self.assertEqual(self.seen, [])

    def test_stops_at_first_refusal(self):
        r = self.probe("/busy")
        self.assertEqual(r.returncode, 1); self.assertIn("Retry-After: 30", r.stderr)
        self.assertIn("bot challenge", self.probe("/bot").stderr)
        self.assertEqual(len(self.seen), 2)

    def test_credentials_do_not_follow_a_redirect_to_another_origin(self):
        out = self.probe("/away", "-n", "1", "-H", "Cookie: s=1").stdout
        self.assertIn("headers were dropped", out)
        self.assertEqual([("Cookie" in h) for _, _, h in self.seen], [True, False])

    def test_saved_results_compare(self):
        a = os.path.join(self.tmp.name, "a.json")
        self.assertEqual(self.probe("/old", "-n", "5", "--save", a).returncode, 0)
        with open(a, encoding="utf-8") as f:
            fixed = dict(json.load(f), redirects=[])
        r = run("bench.py", "compare", a, self.file("b.json", json.dumps(fixed)))
        self.assertEqual(r.returncode, 0, r.stderr); self.assertIn("wait", r.stdout)
        self.assertRegex(r.stdout, r"redirects 1 \(\d+ ms\) -> 0")

    def test_https_host_header_has_no_port(self):
        """A wrong Host makes real sites redirect for ever. TLS is stubbed, so no certificate is needed."""
        sys.path.insert(0, S); self.addCleanup(sys.path.remove, S)
        import bench
        from unittest import mock
        port = int(self.url.rsplit(":", 1)[1])
        connect = bench.socket.create_connection
        with mock.patch.object(bench.ssl, "create_default_context") as ctx, \
                mock.patch.object(bench.socket, "create_connection", lambda a, t: connect(("127.0.0.1", port), t)):
            ctx.return_value.wrap_socket.side_effect = lambda s, server_hostname: s
            bench.fetch("https://localhost/zip", {}, 5)
        self.assertEqual(self.seen[0][2]["Host"], "localhost")

    def test_unreachable_fails_cleanly(self):
        r = run("bench.py", "probe", "http://127.0.0.1:1/", "-n", "1", "--timeout", "3")
        self.assertEqual(r.returncode, 1); self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
