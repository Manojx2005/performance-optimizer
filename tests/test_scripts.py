import json, os, subprocess, sys, tempfile, unittest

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

    def test_failing_command_is_an_error(self):
        script = self.file("x.py", "raise SystemExit(4)")
        r = run("bench.py", "run", '"%s" "%s"' % (sys.executable, script), "--runs", "1")
        self.assertEqual(r.returncode, 1); self.assertIn("exit 4", r.stderr)

    def test_refuses_remote_load(self):
        self.assertIn("not local", run("bench.py", "http", "https://example.com/").stderr)


if __name__ == "__main__":
    unittest.main()
