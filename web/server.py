"""Local page for Tally. python web/server.py, then open http://127.0.0.1:8321. Reachable from this computer only."""
import base64, binascii, json, pathlib, re, secrets, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from tally.agent import Tally, apply
from tally.llm import Model
from tally.sources import Sources
PORT, WORK, CASES, LIMIT = 8321, ROOT / "workspace", ROOT / "evals/cases", 8_000_000
RUNS, LOCK = {}, threading.Lock()


def start(report, evidence, folder, resume=False):
    """Runs in the background; the page asks for progress."""
    key = folder.name; RUNS[key] = {"log": [], "state": "running"}
    def work():
        try:
            t = Tally(Model(), Sources(evidence), folder, memory=WORK / "definitions.json", say=RUNS[key]["log"].append); RUNS[key].update(live=t.live, report=report); t.run(report, resume); RUNS[key]["state"] = "done"
        except Exception as e: RUNS[key].update(state="failed", error=f"{type(e).__name__}: {e}"[:400])
    threading.Thread(target=work, daemon=True).start(); return key


def folder_of(key):
    if not re.fullmatch(r"[0-9a-f]{12}", str(key)) or not (WORK / key).is_dir(): raise ValueError("unknown run")
    return WORK / key


def begin(d):
    folder = WORK / secrets.token_hex(6)
    if d.get("case"):
        if d["case"] not in [p.name for p in CASES.iterdir() if p.is_dir()]: raise ValueError("unknown example")
        evidence, report = CASES / d["case"] / "evidence", (CASES / d["case"] / "report.md").read_text()
    else:
        report, files = str(d.get("report", "")), d.get("files") or []
        if not report.strip() or not files: raise ValueError("add a report and at least one source file")
        names = [str(f["name"]) for f in files]
        if any(not re.fullmatch(r"[A-Za-z0-9][\w .-]{0,80}\.(csv|xlsx|pdf|md|txt)", n) for n in names) or len(set(names)) != len(names): raise ValueError("sources must be .csv, .xlsx, .pdf, .md or .txt files with plain, different names")
        for f in files:
            if "base64" in f: base64.b64decode(f["base64"], validate=True)
        evidence = folder / "evidence"; evidence.mkdir(parents=True)
        for f in files: (evidence / f["name"]).write_bytes(base64.b64decode(f["base64"], validate=True) if "base64" in f else str(f["text"]).encode())
    folder.mkdir(parents=True, exist_ok=True); (folder / "job.json").write_text(json.dumps({"case": d.get("case") or None, "report": report})); return {"id": start(report, evidence, folder)}


def running(key): return RUNS.get(key, {}).get("state") == "running"


def resumable(key):
    """A run that stopped before its result, or whose result has claims the model did not answer for."""
    p = WORK / key; return not running(key) and (p / "job.json").exists() and (p / "checkpoint.db").exists() and (not (p / "result.json").exists() or bool(json.loads((p / "result.json").read_text()).get("unfinished")))


def resume(d):
    with LOCK:
        key = d["id"]; folder = folder_of(key)
        if not resumable(key): raise ValueError("this run is still going, is finished, or has no checkpoint")
        job = json.loads((folder / "job.json").read_text()); return {"id": start(job["report"], CASES / job["case"] / "evidence" if job["case"] else folder / "evidence", folder, True)}


def decide(d):
    with LOCK:
        p = folder_of(d["id"]) / "result.json"
        if running(d["id"]): raise ValueError("wait until the check is done")
        r = json.loads(p.read_text()); n = d["claim"]
        if type(n) is not int or not 0 <= n < len(r["claims"]) or d["action"] not in ("approve", "reject", "undo"): raise ValueError("unknown decision")
        if d["action"] == "undo": r["decisions"].pop(str(n), None)
        else: r["decisions"][str(n)] = {"action": d["action"]}
        text, done = apply(r); p.write_text(json.dumps(r, indent=1)); return {"decisions": r["decisions"], "corrected": text, "applied": done}


def learn(d):
    rule = " ".join(str(d.get("rule", "")).split())
    if not 5 <= len(rule) <= 300: raise ValueError("a definition needs 5 to 300 characters")
    WORK.mkdir(exist_ok=True); t = Tally.__new__(Tally); t.memory = WORK / "definitions.json"
    with LOCK: t.learn(rule)
    return {"ok": True}


def status(key):
    folder_of(key); p = WORK / key / "result.json"; run = RUNS.get(key, {"log": [], "state": "done" if p.exists() else "stopped"}); out = dict(run, log=run["log"][-40:], resumable=resumable(key))
    if run["state"] == "done" and p.exists(): r = json.loads(p.read_text()); out["result"] = r; out["corrected"] = apply(r)[0]
    return out


def steps(key):
    """The run's trace in the order it happened, for the page. The same spans go to Future AGI when its keys are set."""
    rows = [json.loads(x) for x in (folder_of(key) / "trace.jsonl").read_text().splitlines()]; kids = {}
    for r in rows: kids.setdefault(r["parent"], []).append(r)
    out = []
    def walk(r, depth):
        a = r["attributes"]; text = lambda k: str(a.get(k, ""))[:1200]
        out.append({"name": r["name"], "kind": a.get("gen_ai.span.kind"), "ms": r["ms"], "depth": depth, "passed": a.get("tally.passed"), "input": "" if r["name"] in ("tally", "investigate", "plan", "second reader") else text("input.value"), "output": text("output.value")})
        for k in sorted(kids.get(r["id"], []), key=lambda k: k["start"]): walk(k, depth + 1)
    for r in kids.get(None, []): walk(r, 0)
    return {"steps": out}


class Page(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, body, kind="application/json"):
        body = body if isinstance(body, bytes) else json.dumps(body).encode(); self.send_response(code)
        for k, v in (("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'")): self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)
    def local(self):
        """Another website open in the same browser must not reach this page."""
        host = f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"
        return self.headers.get("Host") in host and self.headers.get("Origin", "http://" + host[0]) in ["http://" + h for h in host]
    def do_GET(self):
        if not self.local(): return self.send(403, {"error": "local use only"})
        try:
            if self.path == "/": self.send(200, (ROOT / "web/index.html").read_bytes(), "text/html")
            elif self.path == "/api/cases": self.send(200, {"cases": {p.name: (p / "report.md").read_text() for p in sorted(CASES.iterdir()) if p.is_dir()}, "model": Model().name})
            elif self.path.startswith("/api/run/"): self.send(200, status(self.path[9:]))
            elif self.path.startswith("/api/trace/"): self.send(200, steps(self.path[11:]))
            else: self.send(404, {"error": "not found"})
        except (ValueError, OSError) as e: self.send(400, {"error": str(e)})
    def do_POST(self):
        if not self.local() or self.headers.get("Content-Type", "").split(";")[0] != "application/json": return self.send(403, {"error": "local use only"})
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not 0 < n <= LIMIT: raise ValueError("too large")
            d = json.loads(self.rfile.read(n)); do = {"/api/run": begin, "/api/resume": resume, "/api/decide": decide, "/api/learn": learn}.get(self.path)
            self.send(200, do(d)) if do else self.send(404, {"error": "not found"})
        except (ValueError, KeyError, TypeError, OSError) as e: self.send(400, {"error": str(e)})


if __name__ == "__main__":
    print(f"Tally on http://127.0.0.1:{PORT}  model {Model().name}"); ThreadingHTTPServer(("127.0.0.1", PORT), Page).serve_forever()
