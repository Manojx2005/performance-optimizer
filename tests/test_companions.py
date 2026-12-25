import http.client, json, os, re, subprocess, sys, tempfile, time, unittest
import urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor

SK = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "skills"))
LOCK = os.path.join(SK, "behavior-lock", "scripts", "lock.py")
FAULT = os.path.join(SK, "reliability-hardener", "scripts", "faultserver.py")


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name

    def write(self, name, text):
        with open(os.path.join(self.dir, name), "w", encoding="utf-8") as f:
            f.write(text)
        return os.path.join(self.dir, name)


class Lock(Base):
    def lock(self, *args, **env):
        return subprocess.run([sys.executable, LOCK, *args], cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8", **env))

    def program(self, text):
        self.write("app.py", text)
        return '"%s" app.py' % sys.executable

    def test_finds_a_dropped_field_and_never_rewrites_the_lock(self):
        cmd = self.program('print(\'[{"id": 1, "name": "a"}, {"id": 2, "name": "b"}]\')')
        self.assertEqual(self.lock("record", "x", "--cmd", cmd).returncode, 0)
        self.program('print(\'[{"name": "a", "id": 1}, {"id": 2, "name": "b"}]\')')         # key order only
        self.assertEqual(self.lock("check").returncode, 0)
        self.program('print(\'[{"id": 1, "name": "a"}, {"id": 2}]\')')
        for _ in range(2):
            r = self.lock("check")
            self.assertEqual(r.returncode, 3); self.assertIn("$[1].name", r.stdout)
        self.assertEqual(self.lock("accept", "x").returncode, 0)
        self.assertEqual(self.lock("check").returncode, 0)

    def test_order_types_and_text_matter(self):
        for old, new in (("[1, 2]", "[2, 1]"), ("[1]", "[true]"), ("[1]", '["1"]'), ("a b", "a  b"), ("[1]", "[1, 1]"), ("12.50", "12.5")):
            with self.subTest(old=old, new=new):
                name = "t%d" % abs(hash((old, new)))
                self.lock("record", name, "--cmd", self.program("print(%r)" % old))
                self.program("print(%r)" % new)
                self.assertEqual(self.lock("check", name).returncode, 3)

    def test_unstable_output_must_be_named(self):
        cmd = self.program('import json, time\nprint(json.dumps({"at": time.time_ns(), "n": 1}))')
        r = self.lock("record", "x", "--cmd", cmd)
        self.assertEqual(r.returncode, 1); self.assertIn("$.at", r.stdout)
        self.assertEqual(self.lock("record", "x", "--cmd", cmd, "--ignore", "$.at").returncode, 0)
        self.assertIn("ignoring $.at", self.lock("check").stdout)
        self.program('print(\'{"n": 1}\')')                       # an ignored field must still exist
        self.assertEqual(self.lock("check").returncode, 3)

    def test_stale_output_file_is_not_a_pass(self):
        cmd = self.program("open('o.txt', 'w').write('hi')")
        self.assertEqual(self.lock("record", "x", "--cmd", cmd, "--file", "o.txt").returncode, 0)
        self.program("pass")
        r = self.lock("check")
        self.assertEqual(r.returncode, 1); self.assertIn("not written", r.stderr)

    def test_mistyped_output_file_is_refused(self):
        cmd = self.program("open('o.txt', 'w').write('hi')")
        r = self.lock("record", "x", "--cmd", cmd, "--file", "typo.txt")
        self.assertEqual(r.returncode, 1); self.assertIn("typo.txt", r.stderr)
        self.assertEqual(self.lock("check").returncode, 1)

    def test_failure_is_not_a_baseline_by_accident(self):
        cmd = self.program("raise SystemExit(2)")
        self.assertEqual(self.lock("record", "x", "--cmd", cmd).returncode, 1)
        self.assertEqual(self.lock("record", "x", "--cmd", cmd, "--expect-error").returncode, 0)

    def test_check_without_locks_is_an_error(self):
        self.assertEqual(self.lock("check").returncode, 1)

    def test_secrets_are_not_saved(self):
        r = self.lock("record", "x", "--url", "http://127.0.0.1:1/", "-H", "Authorization: Bearer abc")
        self.assertEqual(r.returncode, 1); self.assertIn("env:", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.dir, ".behavior-lock")))


ROUTES = {"GET /r/{id}": {"json": {"id": "{id}", "t": "r {id}"}}, "POST /charges": {"status": 201, "json": {"ok": True}},
          "GET /items": {"query": "cursor", "cases": {"": {"json": {"results": [1, 2], "next": "p2"}}, "p2": {"json": {"results": [3], "next": None}}}}}


class Fault(Base):
    def serve(self, *args):
        p = subprocess.Popen([sys.executable, FAULT, self.write("routes.json", json.dumps(ROUTES)), "--port", "0", *args],
                             stdout=subprocess.PIPE, encoding="utf-8")
        self.addCleanup(p.stdout.close); self.addCleanup(p.wait); self.addCleanup(p.kill)
        self.url = re.search(r"http://[\d.:]+", p.stdout.readline()).group()

    def call(self, path, data=None, headers={}, timeout=5):
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url + path, data, headers), timeout=timeout) as r:
                return r.status, json.loads(r.read()), r.headers
        except urllib.error.HTTPError as e:
            with e:
                return e.code, None, e.headers
        except (OSError, http.client.HTTPException) as e:
            return type(e).__name__, None, {}

    def report(self):
        return self.call("/__report")[1]

    def test_start_does_no_name_lookup(self):
        code = ("import socket, sys; sys.path.insert(0, sys.argv[1]); import faultserver as f\n"
                "def no(*a): raise SystemExit('name lookup')\n"
                "socket.getfqdn = no; f.Server(('127.0.0.1', 0), f.Handler).server_close()")
        r = subprocess.run([sys.executable, "-B", "-c", code, os.path.dirname(FAULT)], stderr=subprocess.PIPE, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_routes_and_pages(self):
        self.serve()
        self.assertEqual(self.call("/r/7")[1], {"id": 7, "t": "r 7"})
        self.assertEqual(self.call("/items")[1]["next"], "p2"); self.assertEqual(self.call("/items?cursor=p2")[1]["results"], [3])
        self.assertEqual(self.call("/nope")[0], 404); self.assertEqual(self.report()["unknown_routes"], 1)

    def test_lost_answer_shows_a_double_charge_unless_a_key_is_sent(self):
        self.serve("--fault", "lost")
        for _ in range(2):
            self.call("/charges", b"a=1")
        self.assertEqual(list(self.report()["writes_applied_more_than_once"].values()), [2])
        self.call("/__reset")
        got = [self.call("/charges", b"a=1", {"Idempotency-Key": "k"})[0] for _ in range(2)]
        self.assertEqual(got[1], 201)
        self.assertEqual(self.report()["writes_applied"], 1)

    def test_rate_limit_and_early_retry(self):
        self.serve("--rate", "2", "--burst", "2")
        got = [self.call("/r/1") for _ in range(4)]
        self.assertEqual([g[0] for g in got], [200, 200, 429, 429]); self.assertEqual(got[2][2]["Retry-After"], "1")
        self.assertEqual(self.report()["retried_before_retry_after"], 1)

    def test_peak_concurrency_and_limit(self):
        self.serve("--delay", "300", "--max-concurrent", "3")
        with ThreadPoolExecutor(6) as ex:
            codes = sorted(c[0] for c in ex.map(lambda i: self.call("/r/%d" % i), range(6)))
        self.assertEqual(codes, [200] * 3 + [429] * 3); self.assertGreaterEqual(self.report()["peak_concurrency"], 4)

    def test_client_exactly_at_the_limit_is_not_refused(self):
        self.serve("--delay", "5", "--max-concurrent", "8")
        with ThreadPoolExecutor(8) as ex:
            codes = {c[0] for c in ex.map(lambda i: self.call("/r/%d" % i), range(300))}
        self.assertEqual(codes, {200}); self.assertLessEqual(self.report()["peak_concurrency"], 8)

    def test_faults_reach_the_client(self):
        for kind, want in (("500", 500), ("429", 429), ("drop", "RemoteDisconnected"), ("truncate", "IncompleteRead")):
            with self.subTest(kind=kind):
                self.serve("--fault", kind)
                self.assertEqual(self.call("/r/1")[0], want); self.assertEqual(self.call("/r/1")[0], 200)

    def test_hang_is_felt_as_a_timeout(self):
        self.serve("--fault", "hang", "--hang", "3")
        t = time.time()
        self.assertIn(self.call("/r/1", timeout=.5)[0], ("timeout", "TimeoutError", "URLError")); self.assertLess(time.time() - t, 2)

    def test_random_share_repeats(self):
        runs = []
        for _ in range(2):
            self.serve("--fault", "500", "--share", "0.5", "--seed", "3")
            runs.append([self.call("/r/%d" % i)[0] for i in range(20)])
        self.assertEqual(runs[0], runs[1]); self.assertEqual(set(runs[0]), {200, 500})


if __name__ == "__main__":
    unittest.main()
