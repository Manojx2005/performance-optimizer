#!/usr/bin/env python3
"""Record what a program does now, then prove that a change did not alter it.

Usage:
  lock.py record NAME --cmd "CMD" [--file OUT ...] [--cwd DIR] [--shell]    stdout, exit code, files written
  lock.py record NAME --url URL [-H "Name: value"]                          status, type and body of one GET
  lock.py check [NAME ...]                                                  all locks when no name is given
  lock.py accept NAME                                                       the new behaviour is intended
  lock.py list

  --ignore '$[*].created_at'   a JSON value that may change (it must still exist)
  --ignore-re 'took \\d+ ms'    text that may change
  --expect-error               the behaviour to keep is a failure (non-zero exit, HTTP 4xx/5xx)
  -H "Authorization: env:TOKEN" reads a secret from the environment, so that it is never saved

'record' runs everything twice, and refuses when the two runs differ. 'check' never changes a lock.
JSON objects and arrays are compared by value: key order is ignored, array order and types are not. Anything else is compared
byte by byte. NOT covered: stderr, timing, database writes, and any input you did not lock.
Locks are saved in .behavior-lock/ and may hold real data, so git ignores them by default.
Exit code: 0 = identical, 1 = error, 3 = behaviour changed. Standard library only. Python 3.8+.
"""
import argparse, base64, glob, json, os, re, shlex, subprocess, sys
import urllib.error, urllib.request

DIR = ".behavior-lock"
SECRET = re.compile(r"auth|cookie|token|secret|key|session", re.I)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None            # a redirect is behaviour too, and headers must not leak to another host


def pack(b):
    try:
        return {"text": b.decode("utf-8")}
    except UnicodeDecodeError:
        return {"base64": base64.b64encode(b).decode()}


def observe(c):
    """Run one case. Returns {part name: value}."""
    if c.get("url"):
        hdr = {}
        for h in c["headers"]:
            k, v = (x.strip() for x in h.split(":", 1))
            if v.startswith("env:"):
                if v[4:] not in os.environ:
                    sys.exit("Set the environment variable %s first (header %s)." % (v[4:], k))
                v = os.environ[v[4:]]
            hdr[k] = v
        try:
            r = urllib.request.build_opener(NoRedirect).open(urllib.request.Request(c["url"], headers=hdr), timeout=c["timeout"])
        except urllib.error.HTTPError as e:
            r = e
        except (OSError, ValueError) as e:
            sys.exit("Cannot fetch %s: %s" % (c["url"], e))
        with r:
            out = {"status": r.status if hasattr(r, "status") else r.code, "type": r.headers.get("Content-Type") or "",
                   "location": r.headers.get("Location") or "", "body": pack(r.read())}
        return out
    stamp = lambda f: os.stat(f).st_mtime_ns if os.path.exists(f) else None
    files = [os.path.join(c["cwd"], f) for f in c["files"]]
    before = [stamp(f) for f in files]
    try:
        p = subprocess.run(c["cmd"] if c["shell"] or os.name == "nt" else shlex.split(c["cmd"]), cwd=c["cwd"], shell=c["shell"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=c["timeout"])
    except subprocess.TimeoutExpired:
        sys.exit("Still running after %s s: %s" % (c["timeout"], c["cmd"]))
    except OSError as e:
        sys.exit("Cannot start %r: %s (shell syntax or a .cmd file needs --shell)" % (c["cmd"], e))
    out = {"exit code": p.returncode, "stdout": pack(p.stdout)}
    if p.returncode:
        sys.stderr.write(p.stderr[-1500:].decode("utf-8", "replace"))
    for name, f, old in zip(c["files"], files, before):
        if stamp(f) is None:
            out["file " + name] = None
        elif stamp(f) == old:
            sys.exit("%s was not written by this run, so comparing it would prove nothing." % name)
        else:
            with open(f, "rb") as fh:
                out["file " + name] = pack(fh.read())
    return out


def walk(old, new, path="$"):
    """Yield (path, old, new) for every difference between two JSON values."""
    if isinstance(old, dict) and isinstance(new, dict):
        for k in list(old) + [k for k in new if k not in old]:
            if k not in new:
                yield path + "." + k, old[k], "(missing)"
            elif k not in old:
                yield path + "." + k, "(missing)", new[k]
            else:
                yield from walk(old[k], new[k], path + "." + k)
    elif isinstance(old, list) and isinstance(new, list):
        if len(old) != len(new):
            yield path + ".length", len(old), len(new)
        for i, (a, b) in enumerate(zip(old, new)):
            yield from walk(a, b, "%s[%d]" % (path, i))
    elif type(old) is not type(new) or repr(old) != repr(new):      # 1, 1.0 and true are three different answers
        yield path, old, new


def differences(a, b, c):
    allowed = [re.compile(re.escape(p).replace(r"\[\*\]", r"\[\d+\]") + r"\Z") for p in c["ignore"]]
    for part in list(a) + [k for k in b if k not in a]:
        x, y = a.get(part), b.get(part)
        if not (isinstance(x, dict) and isinstance(y, dict) and "text" in x and "text" in y):
            if x != y:
                yield part, "", x, y
            continue
        x, y = x["text"], y["text"]
        for r in c["ignore_re"]:
            x, y = re.sub(r, "<ignored>", x), re.sub(r, "<ignored>", y)
        if x == y:
            continue
        try:
            p, q = json.loads(x), json.loads(y)
            if not (isinstance(p, (dict, list)) and isinstance(q, (dict, list))):
                raise ValueError("plain text that happens to be a number: 12.50 and 12.5 differ")
            found = list(walk(p, q))
        except ValueError:
            p, q = x.splitlines(), y.splitlines()
            n = next((i for i, (s, t) in enumerate(zip(p, q)) if s != t), min(len(p), len(q)))
            at = lambda z: z[n] if n < len(z) else "(end)"
            same = at(p) == at(q)
            yield part, "line %d" % (n + 1), "(line endings differ)" if same else at(p), "" if same else at(q)
            continue
        for path, old, new in found:
            if "(missing)" in (old, new) or not any(r.match(path) for r in allowed):
                yield part, path, old, new


def show(diffs, limit=10):
    short = lambda v: (lambda s: s if len(s) <= 90 else s[:87] + "...")(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
    for part, path, old, new in diffs[:limit]:
        print("  %s %s\n    was  %s\n    now  %s" % (part, path, short(old), short(new)))
    if len(diffs) > limit:
        print("  ... and %d more" % (len(diffs) - limit))


def where(name):
    if not re.match(r"[\w.-]+\Z", name):
        sys.exit("Use only letters, digits, dot, dash and underscore in a name.")
    return os.path.join(DIR, name + ".json")


def load(name):
    try:
        with open(where(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        sys.exit("Cannot read lock %r: %s" % (name, e))


def save(name, case, seen):
    os.makedirs(DIR, exist_ok=True)
    ignore = os.path.join(DIR, ".gitignore")
    if not os.path.exists(ignore):
        with open(ignore, "w") as f:
            f.write("*\n")
    with open(where(name), "w", encoding="utf-8") as f:
        json.dump({"case": case, "seen": seen}, f, ensure_ascii=False, indent=1)


def twice(name, case):
    a, b = observe(case), observe(case)
    d = list(differences(a, b, case))
    if d:
        print("%s: NOT STABLE. Two runs of the same code differ, so nothing was saved:" % name)
        show(d)
        sys.exit("Fix the clock, seed or order if you can. Otherwise name what may change with --ignore or --ignore-re.")
    for part in a:
        if a[part] is None:
            sys.exit("%s: the command did not write %s. Check the name: a missing file would always look identical." % (name, part[5:]))
    code = a.get("status", a.get("exit code"))
    if (code >= 400 if "status" in a else code != 0) and not case["expect_error"]:
        sys.exit("%s: this is a failure (%s). To lock a failure on purpose, add --expect-error." % (name, code))
    return a


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="do", required=True)
    p = sub.add_parser("record"); p.add_argument("name")
    g = p.add_mutually_exclusive_group(required=True); g.add_argument("--cmd"); g.add_argument("--url")
    p.add_argument("--file", action="append", default=[]); p.add_argument("--cwd", default="."); p.add_argument("--shell", action="store_true")
    p.add_argument("-H", "--header", action="append", default=[]); p.add_argument("--timeout", type=float, default=120)
    p.add_argument("--ignore", action="append", default=[]); p.add_argument("--ignore-re", action="append", default=[])
    p.add_argument("--expect-error", action="store_true")
    p = sub.add_parser("check"); p.add_argument("names", nargs="*")
    p = sub.add_parser("accept"); p.add_argument("name")
    sub.add_parser("list")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if a.do == "record":
        if os.path.exists(where(a.name)):
            sys.exit("%s is already locked. Use 'accept' if its new behaviour is intended." % a.name)
        for h in a.header:
            if ":" not in h:
                sys.exit("A header looks like 'Name: value'.")
            if SECRET.search(h.split(":")[0]) and not h.split(":", 1)[1].strip().startswith("env:"):
                sys.exit("%s looks secret and would be saved. Put it in a variable and pass 'env:VARIABLE'." % h.split(":")[0])
        case = {"cmd": a.cmd, "url": a.url, "files": a.file, "cwd": a.cwd, "shell": a.shell, "headers": a.header, "timeout": a.timeout,
                "ignore": a.ignore, "ignore_re": a.ignore_re, "expect_error": a.expect_error}
        seen = twice(a.name, case)
        save(a.name, case, seen)
        print("%s: locked (%s)" % (a.name, ", ".join(seen)))
        return
    if a.do == "accept":
        old = load(a.name)
        seen = twice(a.name, old["case"])
        d = list(differences(old["seen"], seen, old["case"]))
        save(a.name, old["case"], seen)
        print("%s: %d difference(s) accepted" % (a.name, len(d))); show(d)
        return
    names = getattr(a, "names", None) or sorted(os.path.basename(f)[:-5] for f in glob.glob(os.path.join(DIR, "*.json")))
    if not names:
        sys.exit("Nothing is locked here, so there is nothing to compare with. Run 'record' BEFORE the change.")
    changed = 0
    for n in names:
        lock = load(n)
        c = lock["case"]
        if a.do == "list":
            print("%s: %s" % (n, c["url"] or c["cmd"]))
            continue
        d = list(differences(lock["seen"], observe(c), c))
        changed += bool(d)
        skipped = c["ignore"] + c["ignore_re"]
        print("%s: %s%s" % (n, "CHANGED" if d else "identical", "   (ignoring %s)" % ", ".join(skipped) if skipped else ""))
        show(d)
    if a.do == "check":
        print("%d of %d identical" % (len(names) - changed, len(names)))
        sys.exit(3 if changed else 0)


if __name__ == "__main__":
    main()
