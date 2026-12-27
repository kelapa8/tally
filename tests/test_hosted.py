"""Future AGI mode against a stand-in server on this computer: nothing leaves it."""
import gzip, http.server, json, os, pathlib, subprocess, sys, tempfile, threading, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]; seen, configs = [], []
class Stand(http.server.BaseHTTPRequestHandler):
    def reply(self, body):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)); seen.append((self.path, dict(self.headers), gzip.decompress(raw) if self.headers.get("Content-Encoding") == "gzip" else raw))
        data = json.dumps(body).encode(); self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_GET(self):
        if "list_custom_eval_configs" in self.path: return self.reply({"result": configs})
        if "/tracer/eval-task/" in self.path: return self.reply({"status": "completed", "progress": {"dispatched": 2, "completed": 2, "skipped": 0, "missing": 0}, "failed_spans": []})
        if "/tracer/trace/" in self.path:  # says pass to every sentence
            from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest as Request
            spans = [x for p, _, b in seen if p.endswith("v1/traces") for r in Request.FromString(b).resource_spans for sc in r.scope_spans for x in sc.spans]
            return self.reply({"result": {"observation_spans": [{"children": [{"observation_span": {"id": x.span_id.hex()}, "eval_scores": [{"status": "completed", "result": 1, "explanation": "r"}, {"status": "errored", "result": None}]} for x in spans if x.name == "sentence"]}]}})
        self.reply({"result": [{"id": "t1", "name": "groundedness", "config": {"required_keys": ["output", "context"]}}]})
    def do_POST(self):
        if "custom-eval-config/" in self.path: return self.reply({"result": {"id": "c1"}})
        if "eval-task/" in self.path: return self.reply({"result": {"id": "k1"}})
        if "list_projects" in self.path: return self.reply({"result": {}})
        self.reply({})
    def log_message(self, *a): pass
def hosted_mapping(): sys.path.insert(0, str(ROOT / "evals")); from hosted import MAPPING; return MAPPING
class Hosted(unittest.TestCase):
    def setUp(self):
        seen.clear(); s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stand); threading.Thread(target=s.serve_forever, daemon=True).start(); self.addCleanup(s.server_close); self.addCleanup(s.shutdown); url = f"http://127.0.0.1:{s.server_port}"
        self.env = {**os.environ, "FI_API_KEY": "test-key", "FI_SECRET_KEY": "test-secret", "FI_BASE_URL": url, "FI_COLLECTOR_ENDPOINT": url}
    def python(self, code, *args):
        r = subprocess.run([sys.executable, "-c", code, *args], cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=60); self.assertEqual(r.returncode, 0, r.stderr[-1500:]); return r
    def test_spans_arrive_when_started_from_a_web_request_thread(self):
        with tempfile.TemporaryDirectory() as d:
            self.python("import sys,threading\nfrom tally.trace import Tracer\nbad=[]\ndef go():\n  try:\n    t=Tracer(sys.argv[1])\n    with t.span('tally','AGENT',**{'input.value':'the report'}) as s:\n      with t.span('claim','CHAIN',s): pass\n    t.close()\n  except Exception as e: bad.append(repr(e))\nh=threading.Thread(target=go); h.start(); h.join(); sys.exit('; '.join(bad) or None)", d)
            self.assertEqual(len((pathlib.Path(d) / "trace.jsonl").read_text().splitlines()), 2)
        sent = b"".join(b for p, _, b in seen if "eval" not in p); self.assertIn(b"the report", sent); self.assertIn(b"claim", sent)
        for private in (pathlib.Path.home().name, os.uname().nodename): self.assertNotIn(private.encode(), sent)
    def test_corrections_and_wrong_sentences_are_scored(self):
        with tempfile.TemporaryDirectory() as d:
            q = {"type": "query", "sql": "SELECT 1", "result": [[4]]}; claim = {"quote": "Sales were 5", "correction": "Sales were 4", "evidence": [q], "status": "checked", "verdict": "contradicted"}
            (pathlib.Path(d) / "result.json").write_text(json.dumps({"claims": [claim, {**claim, "status": "ask"}, {**claim, "verdict": "supported"}]}))
            r = self.python("import sys; sys.path.insert(0,'evals')\nimport hosted,json\nprint('OUT'+json.dumps(hosted.main([sys.argv[1]],'groundedness','turing_flash',24,project='p1',wait=0)))", d)
        out = json.loads(r.stdout.split("OUT")[1]); self.assertEqual([(x["sentence"], x["expected"], x["accepts"]) for x in out], [("Sales were 4", True, True), ("Sales were 5", False, True)])
        sent = b"".join(b for p, _, b in seen if p.endswith("v1/traces")); self.assertIn(b"Sales were 5", sent)
        for key in (b"expected", b"should fail", b"should pass"): self.assertNotIn(key, sent)  # the evaluator must not see the answer key
        body = lambda part: [json.loads(b) for p, _, b in seen if p.endswith(part) and b][0]; task = body("/tracer/eval-task/")
        self.assertEqual((task["evals"], task["run_type"], task["spans_limit"], task["filters"]["observation_type"]), (["c1"], "historical", 2, ["evaluator"])); self.assertEqual(body("/tracer/custom-eval-config/")["mapping"], hosted_mapping())
    def test_answers_of_a_hosted_eval(self):
        sys.path.insert(0, str(ROOT / "evals")); from hosted import accepted
        self.assertEqual([accepted(x) for x in ("Passed", ["Failed"], 0.8, 0.2, "", None, "pass", "fail")], [True, False, True, False, None, None, True, False])
if __name__ == "__main__": unittest.main()
