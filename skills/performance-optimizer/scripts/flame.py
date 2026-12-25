#!/usr/bin/env python3
"""Turn a profile into text an agent can read, and a flame graph a person can open.

Usage:
  flame.py report PROFILE [-n 20] [--match REGEX]      hottest functions as text
  flame.py callers PROFILE REGEX [-n 10]               who calls a hot function, and what it calls
  flame.py html PROFILE -o flame.html [--title T]      self-contained interactive flame graph
  flame.py diff BEFORE AFTER [-o diff.html] [--normalize]
  flame.py fold PROFILE [-o out.folded]                convert to folded stacks

Reads (auto-detected, .gz accepted):
  folded/collapsed stacks   py-spy -f raw, async-profiler -o collapsed, rbspy, stackcollapse-*, inferno
  .cpuprofile/.heapprofile  node --cpu-prof / --heap-prof, bun, Chrome DevTools
  Chrome trace JSON         DevTools Performance panel export, Lighthouse/Puppeteer traces
  speedscope JSON           dotnet-trace, py-spy, rbspy, stackprof exports
  perf script text          perf record -g ... && perf script > out.perf
  pprof traces text         go tool pprof -traces cpu.pb.gz > out.traces

Standard library only. Python 3.8+.
"""
import argparse, gzip, html, json, re, sys
from collections import defaultdict

IDLE = {"(idle)"}


def read(path):
    if path == "-":
        return sys.stdin.read()
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):      # PowerShell 5 '>' writes UTF-16
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig", "replace")


def short(url):
    """Keep the useful tail of a path or URL."""
    url = re.sub(r"[?#].*", "", url or "").replace("\\", "/")
    if "/node_modules/" in url:
        return url.rsplit("/node_modules/", 1)[1]
    parts = [p for p in url.split("/") if p]
    return "/".join(parts[-2:])


def v8_name(cf):
    name = cf.get("functionName") or "(anonymous)"
    if cf.get("url"):
        name += " " + short(cf["url"]) + ":" + str(cf.get("lineNumber", -1) + 1)
    return name.replace(";", ":")


def v8_stacks(nodes, samples, deltas):
    """nodes: {id: (parent, name)}. A sample lasts until the next one."""
    memo = {}

    def stack(i):
        if i not in memo:
            out, cur = [], i
            while cur in nodes:
                parent, name = nodes[cur]
                if name != "(root)":
                    out.append(name)
                cur = parent
            memo[i] = tuple(reversed(out))
        return memo[i]

    out = defaultdict(float)
    for k, s in enumerate(samples):
        dt = deltas[k + 1] if k + 1 < len(deltas) else 0
        if dt > 0:
            out[stack(s)] += dt / 1000.0
    return out


LINES = defaultdict(float)      # "file:line" -> ticks, when the profile records them (V8 only)
RENDER = {}                    # browser rendering event -> [ms, count], Chrome traces only
RENDER_EVENTS = {"Layout", "UpdateLayoutTree", "Paint", "PrePaint", "Layerize", "Commit", "ParseHTML", "Decode Image"}


def parse(path):
    """-> (stacks: {tuple(frames root->leaf): weight}, unit)"""
    text = read(path)
    head = text.lstrip()[:1]
    if head in "{[" and head:
        try:
            d = json.loads(text)
        except ValueError:
            # Chrome may leave a trace array unterminated if recording was cut short.
            try:
                d = json.loads(text.rstrip().rstrip(",") + "]")
            except ValueError as e:
                sys.exit("%s looks like JSON but does not parse: %s" % (path, e))
        return parse_json(d, path)
    if re.search(r"^-{5,}\+-{5,}", text, re.M):
        return parse_pprof(text)
    if re.search(r"^\S.*\s\d+(\.\d+)?:\s+(\d+\s+)?\S*:\S*\s*$", text, re.M) and re.search(
            r"^\s+[0-9a-f]{4,}\s", text, re.M):
        return parse_perf(text)
    return parse_folded(text), "samples"


def parse_json(d, path):
    if isinstance(d, dict) and "nodes" in d and "samples" in d:            # .cpuprofile
        nodes, parent = {}, {}
        for n in d["nodes"]:
            for c in n.get("children", []):
                parent[c] = n["id"]
            if "parent" in n:
                parent[n["id"]] = n["parent"]
        for n in d["nodes"]:
            nodes[n["id"]] = (parent.get(n["id"]), v8_name(n["callFrame"]))
            for t in n.get("positionTicks", []):
                if n["callFrame"].get("url"):
                    LINES[short(n["callFrame"]["url"]) + ":" + str(t["line"])] += t["ticks"]
        deltas = d.get("timeDeltas") or [1000] * len(d["samples"])
        return v8_stacks(nodes, d["samples"], deltas), "ms"
    if isinstance(d, dict) and "head" in d:                                # .heapprofile
        out, todo = defaultdict(float), [(d["head"], ())]
        while todo:
            n, st = todo.pop()
            nm = v8_name(n["callFrame"])
            st = st if nm == "(root)" else st + (nm,)
            if n.get("selfSize"):
                out[st or ("(root)",)] += n["selfSize"] / 1024.0
            todo += [(c, st) for c in n.get("children", [])]
        return out, "KB"
    if isinstance(d, dict) and "profiles" in d and "shared" in d:          # speedscope
        return parse_speedscope(d)
    ev = d.get("traceEvents") if isinstance(d, dict) else d
    if isinstance(ev, list):
        return parse_chrome_trace(ev, path)
    sys.exit("Unrecognised JSON profile: %s" % path)


def parse_speedscope(d):
    frames = []
    for f in d["shared"]["frames"]:
        loc = " %s:%s" % (short(f["file"]), f.get("line", "?")) if f.get("file") else ""
        frames.append((f["name"] + loc).replace(";", ":"))
    scale = {"nanoseconds": 1e-6, "microseconds": 1e-3, "milliseconds": 1, "seconds": 1e3}
    out, unit = defaultdict(float), "samples"
    for p in d["profiles"]:
        k = scale.get(p.get("unit"), 1)
        unit = "ms" if p.get("unit") in scale else ("KB" if p.get("unit") == "bytes" else unit)
        if p.get("unit") == "bytes":
            k = 1 / 1024.0
        if p["type"] == "sampled":
            for s, w in zip(p["samples"], p.get("weights") or [1] * len(p["samples"])):
                if s and w:
                    out[tuple(frames[i] for i in s)] += w * k
        else:
            stack, last = [], None
            for e in p["events"]:
                if stack and last is not None and e["at"] > last:
                    out[tuple(stack)] += (e["at"] - last) * k
                last = e["at"]
                if e["type"] == "O":
                    stack.append(frames[e["frame"]])
                elif stack:
                    stack.pop()
    return out, unit


def parse_chrome_trace(ev, path):
    """V8 samples arrive in chunks keyed by (pid, profile id)."""
    prof = {}
    for e in ev:
        if e.get("ph") == "X" and e.get("name") in RENDER_EVENTS:
            r = RENDER.setdefault(e["name"], [0.0, 0])
            r[0] += e.get("dur", 0) / 1000.0
            r[1] += 1
        if e.get("name") not in ("Profile", "ProfileChunk"):
            continue
        p = prof.setdefault((e.get("pid"), e.get("id")), {"nodes": {}, "s": [], "d": []})
        data = e.get("args", {}).get("data", {})
        cp = data.get("cpuProfile", {})
        for n in cp.get("nodes", []):
            p["nodes"][n["id"]] = (n.get("parent"), v8_name(n["callFrame"]))
        p["s"] += cp.get("samples", [])
        p["d"] += data.get("timeDeltas", []) or cp.get("timeDeltas", [])
    out = defaultdict(float)
    for p in prof.values():
        for st, w in v8_stacks(p["nodes"], p["s"], p["d"]).items():
            out[st] += w
    if not out:
        sys.exit("%s: a Chrome trace with no JavaScript samples. Record it with the "
                 "'disabled-by-default-v8.cpu_profiler' category enabled." % path)
    return out, "ms"


def parse_perf(text):
    out = defaultdict(float)
    for block in re.split(r"\n\s*\n", text):
        lines = [l for l in block.splitlines() if l.strip() and not l.startswith("#")]
        if len(lines) < 2:
            continue
        comm = re.sub(r"\s+\d+(/\d+)?\s.*$", "", lines[0].strip())
        fr = []
        for l in lines[1:]:
            m = re.match(r"\s+[0-9a-f]+\s+(.+?)(?:\+0x[0-9a-f]+)?\s+\((.*)\)\s*$", l)
            if m:
                fr.append((m.group(1) if m.group(1) != "[unknown]" else
                           "[unknown] " + short(m.group(2))).replace(";", ":"))
        if fr:
            out[(comm,) + tuple(reversed(fr))] += 1
    return out, "samples"


def parse_pprof(text):
    unit_ms = {"ns": 1e-6, "us": 1e-3, "\u00b5s": 1e-3, "ms": 1.0, "s": 1e3, "mins": 6e4, "hrs": 3.6e6}
    unit_kb = {"B": 1 / 1024.0, "kB": 1.0, "MB": 1024.0, "GB": 1048576.0}
    out, unit = defaultdict(float), "samples"
    for block in re.split(r"^-{5,}\+-{5,}.*$", text, flags=re.M)[1:]:
        w, fr = None, []
        for l in block.splitlines():
            if not l.strip():
                continue
            m = re.match(r"\s*([\d.]+)([a-zA-Z\u00b5]*)\s{2,}(\S.*)$", l) if w is None else None
            if m:
                u = m.group(2)
                k, unit = ((unit_ms[u], "ms") if u in unit_ms else
                           (unit_kb[u], "KB") if u in unit_kb else (1, unit))
                w = float(m.group(1)) * k
                fr.append(m.group(3).strip())
            elif w is not None:
                fr.append(l.strip())
        if w and fr:
            out[tuple(f.replace(" (inline)", "").replace(";", ":") for f in reversed(fr))] += w
    return out, unit


def parse_folded(text):
    out = defaultdict(float)
    for l in text.splitlines():
        m = re.match(r"^(.*\S)\s+(\d+(?:\.\d+)?)\s*$", l)
        if m:
            out[tuple(m.group(1).split(";"))] += float(m.group(2))
    return out


def load(path):
    stacks, unit = parse(path)
    stacks = {k: v for k, v in stacks.items() if k and v > 0}
    if not stacks:
        sys.exit("No samples in %s. Either the workload was too short to be sampled, or the format is not "
                 "supported (see flame.py --help). A heap profile only holds memory still alive at the end." % path)
    idle = sum(v for k, v in stacks.items() if k[-1] in IDLE)
    busy = {k: v for k, v in stacks.items() if k[-1] not in IDLE}
    return busy, unit, idle


def totals(stacks):
    self_, incl = defaultdict(float), defaultdict(float)
    for st, w in stacks.items():
        self_[st[-1]] += w
        for f in set(st):                      # a recursive frame counts once per stack
            incl[f] += w
    return self_, incl


def fmt(v):
    return "%.0f" % v if v >= 100 else "%.1f" % v


def report(a):
    stacks, unit, idle = load(a.profile)
    if a.match:
        rx = re.compile(a.match)
        stacks = {k: v for k, v in stacks.items() if any(rx.search(f) for f in k)}
    total = sum(stacks.values())
    if not total:
        sys.exit("Nothing but idle time%s. The process is waiting, not computing: look at I/O, "
                 "locks and downstream calls instead of code." % (" matched" if a.match else ""))
    print("Busy: %s %s%s" % (fmt(total), unit, "   Idle (excluded): %s %s" % (fmt(idle), unit) if idle else ""))
    if unit == "samples" and total < 200:
        print("WARNING: under 200 samples. Small percentages here are noise; profile for longer.")
    if idle > 3 * total:
        print("NOTE: mostly idle. If this window was slow for users, the time is off-CPU "
              "(I/O, locks, downstream calls) and this profile cannot show it.")
    self_, incl = totals(stacks)
    print("\nSELF - where time is spent. 'max speedup' = whole-program gain if this cost were zero.")
    print("%7s %10s %12s  %s" % ("self%", unit, "max speedup", "function"))
    for f, v in sorted(self_.items(), key=lambda x: -x[1])[:a.n]:
        p = v / total
        print("%6.1f%% %10s %12s  %s" % (100 * p, fmt(v), "%.2fx" % (1 / (1 - p)) if p < .995 else "-", f))
    if LINES and not a.match:
        ticks = sum(LINES.values())
        print("\nHOT LINES - check these against SELF. V8 can credit time in a native builtin (Array.includes, sort,\nJSON.parse...) to the line that called your function, so a hot call site may mean a slow callee.")
        for f, v in sorted(LINES.items(), key=lambda x: -x[1])[:min(a.n, 8)]:
            print("%6.1f%%  %s" % (100 * v / ticks, f))
    if RENDER and not a.match:
        print("\nBROWSER RENDERING - when forced by JavaScript, this time is also inside SELF above.")
        for f, (ms, n) in sorted(RENDER.items(), key=lambda x: -x[1][0])[:6]:
            print("%10s ms  %6d x  %s" % (fmt(ms), n, f))
        if RENDER.get("Layout", [0, 0])[1] > 200:
            print("Hundreds of layouts: look for reads such as offsetHeight or getBoundingClientRect after DOM writes in a loop.")
    print("\nTOTAL - including callees. Look for the lowest frame you own.")
    print("%7s %7s  %s" % ("total%", "self%", "function"))
    for f, v in sorted(incl.items(), key=lambda x: -x[1])[:a.n]:
        print("%6.1f%% %6.1f%%  %s" % (100 * v / total, 100 * self_.get(f, 0) / total, f))
    print("\nHOTTEST PATH (following the heaviest child)")
    node = tree(stacks)
    depth = 0
    while node["c"] and depth < 60:
        name, node = max(node["c"].items(), key=lambda x: x[1]["v"])
        if node["v"] < .05 * total:
            break
        print("%s%5.1f%%  %s" % ("  " * min(depth, 20), 100 * node["v"] / total, name))
        depth += 1


def callers(a):
    stacks, unit, _ = load(a.profile)
    rx, total = re.compile(a.regex), sum(stacks.values())
    up, down, hit = defaultdict(float), defaultdict(float), 0.0
    for st, w in stacks.items():
        idx = [i for i, f in enumerate(st) if rx.search(f)]
        if not idx:
            continue
        hit += w
        up[st[idx[0] - 1] if idx[0] else "(top level)"] += w
        down[st[idx[-1] + 1] if idx[-1] + 1 < len(st) else "(self)"] += w
    if not hit:
        sys.exit("No frame matches %r" % a.regex)
    print("%r is on the stack for %.1f%% of busy time (%s %s)" % (a.regex, 100 * hit / total, fmt(hit), unit))
    for title, m in (("Called from", up), ("Spends its time in", down)):
        print("\n" + title)
        for f, v in sorted(m.items(), key=lambda x: -x[1])[:a.n]:
            print("%6.1f%%  %s" % (100 * v / hit, f))


def tree(stacks, other=None):
    root = {"v": 0.0, "b": 0.0, "c": {}}
    for src, key in ((stacks, "v"), (other or {}, "b")):
        for st, w in src.items():
            n = root
            n[key] += w
            for f in st:
                n = n["c"].setdefault(f, {"v": 0.0, "b": 0.0, "c": {}})
                n[key] += w
    return root


def pack(node, name, floor):
    """Compact JSON tree, iteratively so deep recursion in the profile is safe."""
    top = [name, node["v"], node["b"], []]
    todo = [(node, top)]
    while todo:
        n, out = todo.pop()
        for k, c in sorted(n["c"].items(), key=lambda x: -max(x[1]["v"], x[1]["b"])):
            if max(c["v"], c["b"]) >= floor:
                o = [k, c["v"], c["b"], []]
                out[3].append(o)
                todo.append((c, o))
    return top


PAGE = r"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>__TITLE__</title><style>
body{font:13px system-ui,sans-serif;margin:16px;background:#fff;color:#1d1d1f}
h1{font-size:16px;margin:0 0 4px}p{margin:0 0 10px;color:#555}
input,button{font:inherit;padding:4px 8px;margin-right:6px}
#g{position:relative;overflow:hidden}
#g div{position:absolute;height:17px;line-height:17px;font-size:11px;overflow:hidden;white-space:nowrap;
padding-left:3px;box-sizing:border-box;border-right:1px solid #fff;cursor:pointer;color:#1d1d1f;border-radius:2px}
#g div:hover{outline:1.5px solid #111;z-index:2}
#d{min-height:36px;margin:8px 0;font-family:ui-monospace,monospace;font-size:12px;word-break:break-all}
</style><h1>__TITLE__</h1><p>__NOTE__</p>
<input id="q" placeholder="Search (regex)" aria-label="Search frames"><button id="r">Reset zoom</button><span id="m"></span>
<div id="d">Hover a frame for details. Click to zoom.</div><div id="g"></div><script>
const DATA=__DATA__,UNIT="__UNIT__",DIFF=__DIFF__,H=18,g=document.getElementById('g'),d=document.getElementById('d');
let root=DATA,q=null;const size=n=>DIFF?Math.max(n[1],n[2]):n[1];
const f=x=>x.toLocaleString(undefined,{maximumFractionDigits:1});
function color(n){if(q&&q.test(n[0]))return'#c77dff';
 if(DIFF){const r=(n[1]-n[2])/Math.max(DATA[1],DATA[2]),a=Math.min(1,Math.abs(r)*8);
  if(Math.abs(r)<.002)return'#ececf0';return r>0?`rgba(235,70,50,${.2+.7*a})`:`rgba(50,120,235,${.2+.7*a})`}
 let h=0;for(const c of n[0])h=(h*31+c.charCodeAt(0))|0;h=Math.abs(h);return`hsl(${20+h%32} 88% ${66+h%14}%)`}
function text(n){const p=x=>(100*x).toFixed(1)+'%';
 if(DIFF)return`${n[0]} | before ${f(n[2])} ${UNIT}, after ${f(n[1])} ${UNIT}, change ${n[1]>=n[2]?'+':''}${f(n[1]-n[2])} ${UNIT}`;
 const s=n[1]-n[3].reduce((a,c)=>a+c[1],0);
 return`${n[0]} | total ${f(n[1])} ${UNIT} (${p(n[1]/DATA[1])}) | self ~${f(Math.max(0,s))} ${UNIT} (${p(Math.max(0,s)/DATA[1])})`}
function draw(){g.textContent='';const W=g.clientWidth;let deep=0;const todo=[[root,0,W,0]];const frag=document.createDocumentFragment();
 while(todo.length){const[n,x,w,y]=todo.pop();if(w<1)continue;deep=Math.max(deep,y);
  const e=document.createElement('div');e.style.cssText=`left:${x}px;top:${y*H}px;width:${w}px`;e.style.background=color(n);
  if(w>30)e.textContent=n[0];e.onmouseenter=()=>d.textContent=text(n);e.onclick=()=>{root=n;draw()};frag.append(e);
  const kids=n[3].reduce((a,c)=>a+size(c),0),k=w/Math.max(size(n),kids);let cx=x;
  for(const c of n[3]){const cw=size(c)*k;todo.push([c,cx,cw,y+1]);cx+=cw}}
 g.append(frag);g.style.height=(deep+1)*H+'px'}
document.getElementById('r').onclick=()=>{root=DATA;draw()};
document.getElementById('q').oninput=e=>{try{q=e.target.value?new RegExp(e.target.value,'i'):null}catch{return}
 let hit=0;if(q){const t=[DATA];while(t.length){const n=t.pop();if(q.test(n[0]))hit+=n[1];else t.push(...n[3])}}
 document.getElementById('m').textContent=q?`matches ${(100*hit/DATA[1]).toFixed(1)}%`:'';draw()};
onresize=draw;draw();</script></html>"""


def write_page(path, title, note, data, unit, diff):
    js = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    page = PAGE
    for k, v in (("__TITLE__", html.escape(title)), ("__NOTE__", html.escape(note)),
                 ("__UNIT__", unit), ("__DIFF__", "true" if diff else "false"), ("__DATA__", js)):
        page = page.replace(k, v)
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    print("Wrote " + path)


def rounded(n):
    todo = [n]
    while todo:
        x = todo.pop()
        x[1], x[2] = round(x[1], 3), round(x[2], 3)
        todo += x[3]
    return n


def make_html(a):
    stacks, unit, _ = load(a.profile)
    if not stacks:
        sys.exit("Only idle time in this profile.")
    t = tree(stacks)
    write_page(a.output, a.title or "Flame graph", "Width = share of %s. Each row is called by the row above it. "
               "Left-to-right order is not time." % unit, rounded(pack(t, "all", t["v"] / 5000)), unit, False)


def no_lines(stacks):
    """Edits shift line numbers; without this an untouched function looks removed and re-added."""
    out = defaultdict(float)
    for st, w in stacks.items():
        out[tuple(re.sub(r":\d+(\)?)$", r"\1", f) for f in st)] += w
    return out


def diff(a):
    A, ua, _ = load(a.before)
    B, ub, _ = load(a.after)
    A, B = no_lines(A), no_lines(B)
    if ua != ub:
        sys.exit("Units differ (%s vs %s): not comparable." % (ua, ub))
    ta, tb = sum(A.values()), sum(B.values())
    if not ta or not tb:
        sys.exit("One of the profiles has only idle time.")
    print("Busy before: %s %s   after: %s %s   (%+.1f%%)" % (fmt(ta), ua, fmt(tb), ub, 100 * (tb - ta) / ta))
    if a.normalize:
        B = {k: v * ta / tb for k, v in B.items()}
        print("Normalised: totals set equal, so rows show changes in share, not in absolute cost.")
    else:
        print("Absolute comparison: only valid if both runs did the same amount of work. "
              "Otherwise use --normalize.")
    sa, _ = totals(A)
    sb, _ = totals(B)
    print("\n%10s %10s %10s  function (self %s)" % ("before", "after", "change", ua))
    keys = sorted(set(sa) | set(sb), key=lambda f: -abs(sb.get(f, 0) - sa.get(f, 0)))
    for f in keys[:a.n]:
        x, y = sa.get(f, 0), sb.get(f, 0)
        print("%10s %10s %10s  %s" % (fmt(x), fmt(y), "%+.1f" % (y - x), f))
    if a.output:
        t = tree(B, A)
        write_page(a.output, "Differential flame graph", "Red = costs more after the change. Blue = costs less. "
                   "Width = the larger of the two.", rounded(pack(t, "all", max(t["v"], t["b"]) / 5000)), ua, True)


def fold(a):
    stacks, unit, _ = load(a.profile)
    out = open(a.output, "w", encoding="utf-8") if a.output else sys.stdout
    k = 1000 if unit == "ms" else 1           # folded weights are integers: ms -> us
    for st, w in sorted(stacks.items()):
        out.write("%s %d\n" % (";".join(st), max(1, round(w * k))))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("report"); p.add_argument("profile"); p.add_argument("-n", type=int, default=20)
    p.add_argument("--match"); p.set_defaults(fn=report)
    p = sub.add_parser("callers"); p.add_argument("profile"); p.add_argument("regex")
    p.add_argument("-n", type=int, default=10); p.set_defaults(fn=callers)
    p = sub.add_parser("html"); p.add_argument("profile"); p.add_argument("-o", "--output", default="flame.html")
    p.add_argument("--title"); p.set_defaults(fn=make_html)
    p = sub.add_parser("diff"); p.add_argument("before"); p.add_argument("after"); p.add_argument("-o", "--output")
    p.add_argument("-n", type=int, default=20); p.add_argument("--normalize", action="store_true"); p.set_defaults(fn=diff)
    p = sub.add_parser("fold"); p.add_argument("profile"); p.add_argument("-o", "--output"); p.set_defaults(fn=fold)
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")   # Windows consoles default to a legacy code page
    a = ap.parse_args()
    try:
        a.fn(a)
    except FileNotFoundError as e:
        sys.exit("File not found: %s" % e.filename)
    except BrokenPipeError:
        sys.stderr.close()


if __name__ == "__main__":
    main()
