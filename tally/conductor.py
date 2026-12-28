"""Who decides what runs next: Omega, in a Node process of its own, or a few lines of Python when Omega is not installed.
Omega's file holds the order of work and which claims met an objection, by number. It holds no verdicts, and none are read from it."""
import concurrent.futures as cf, functools, json, os, pathlib, re, subprocess, threading

HERE = pathlib.Path(__file__).resolve().parents[1] / "omega"; CORE = HERE / "node_modules/@future-agi/omega-core/package.json"


def new_enough(text):
    """Omega needs Node 22.18."""
    m = re.match(r"v(\d+)\.(\d+)\.", text); return bool(m) and (int(m[1]), int(m[2])) >= (22, 18)


@functools.cache
def node():
    try: return subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.TimeoutExpired): return ""


def installed(): return CORE.exists() and new_enough(node())


def message(line):
    """What Omega's process says to us, or None for anything else that ends up on its output."""
    try: d = json.loads(line)
    except ValueError: return None
    return d if isinstance(d, dict) and ("status" in d or "step" in d) else None


def version(): return json.loads(CORE.read_text())["version"]


def choose(engine=None):
    engine = engine or os.environ.get("TALLY_ENGINE") or ("omega" if installed() else "builtin")
    if engine not in ("omega", "builtin"): raise ValueError("the engine is omega or builtin")
    if engine == "omega" and not installed(): raise ValueError(f"Omega cannot be used. It needs Node 22.18 or newer (found: {node() or 'none'}); then run: npm ci --prefix omega")
    return engine


def surroundings(env):
    """Omega never calls a model here, so it gets no keys."""
    return {**{k: v for k, v in env.items() if k in ("PATH", "HOME", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR")}, "NODE_NO_WARNINGS": "1"}


def builtin(job, workers):
    """The same order without Omega."""
    with cf.ThreadPoolExecutor(workers) as ex:
        list(ex.map(lambda c: job.claim(c["n"]), job.plan()["claims"])); second = job.second()
        if second["objected"]: list(ex.map(lambda c: job.again(c["n"]), second["doubt"])); job.third()
    return job.finish()


def omega(job, workers, run, place, resume, note):
    """Omega asks for steps, Python does them. Any failure of a step ends Omega's process; its last checkpoint stays."""
    p = subprocess.Popen(["node", str(HERE / "run.mjs")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", env=surroundings(os.environ))
    lock, failed, end, err = threading.Lock(), [], {}, []; reader = threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True); reader.start()
    def send(d):
        with lock:
            try: p.stdin.write(json.dumps(d) + "\n"); p.stdin.flush()
            except (OSError, ValueError): pass  # Omega is gone; the loop below notices
    def step(name, n=None): return getattr(job, name)(*([] if n is None else [n]))
    def do(d):
        if failed: return
        try:
            value = step(d["step"], d.get("n"))
            if "id" in d: send({"id": d["id"], "value": {"claims": len(value[0])} if d["step"] == "finish" else value})
        except BaseException as e: failed.append(e); p.kill()
    try:
        send({"start": {"run": run, "place": str(place), "workers": workers, "resume": resume}})
        with cf.ThreadPoolExecutor(workers) as ex:
            coming = 0
            for line in p.stdout:
                d = message(line)
                if d is None: continue
                if "status" in d: end = d
                elif d["step"] in ("plan", "claim", "second", "again", "third", "finish"):
                    note(d["step"] + (f" {d['n']}" if d.get("n") is not None else ""))
                    if d["step"] == "claim":  # claims start in order, so one that is passed over was finished before the stop: show it now
                        for n in range(coming, d["n"]): ex.submit(do, {"step": "claim", "n": n})
                        coming = d["n"] + 1
                    ex.submit(do, d)
    finally:
        if p.poll() is None and not end: p.kill()
        p.wait(); reader.join(5)
        for f in (p.stdin, p.stdout, p.stderr):
            try: f.close()
            except OSError: pass
    if failed: raise failed[0]
    if end.get("status") != "succeeded": raise RuntimeError(f"Omega stopped before the check was done. Continue the run. {end.get('error') or ''.join(err)[-300:]}".strip())
    return job.finish()
