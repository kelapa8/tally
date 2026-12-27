"""Future AGI mode against a stand-in server on this computer: nothing leaves it."""
import gzip, http.server, json, os, pathlib, subprocess, sys, tempfile, threading, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]; seen = []
class Stand(http.server.BaseHTTPRequestHandler):
    def reply(self, body):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)); seen.append((self.path, dict(self.headers), gzip.decompress(raw) if self.headers.get("Content-Encoding") == "gzip" else raw))
        data = json.dumps(body).encode(); self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_GET(self): self.reply({"result": [{"name": "groundedness", "config": {"required_keys": ["output", "context"]}}]})
    def do_POST(self):
        self.reply({"result": [{"evaluations": [{"name": "groundedness", "output": "Passed", "reason": "r", "runtime": 1, "output_type": "Pass/Fail", "eval_id": "47"}]}]})
    def log_message(self, *a): pass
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
            r = self.python("import sys; sys.path.insert(0,'evals')\nimport hosted,json\nprint('OUT'+json.dumps(hosted.main([sys.argv[1]],'groundedness','turing_flash',24)))", d)
        out = json.loads(r.stdout.split("OUT")[1]); self.assertEqual([(x["sentence"], x["expected"], x["accepts"]) for x in out], [("Sales were 4", True, True), ("Sales were 5", False, True)])
        sent = b"".join(b for p, _, b in seen if "eval" not in p); self.assertIn(b"should fail: passed", sent); self.assertIn(b"agrees with the answer on 1 of 2", sent)
        asked = [json.loads(b) for p, _, b in seen if p.endswith("new-eval/")]; self.assertEqual(asked[0]["inputs"], {"output": "Sales were 4", "context": "SELECT 1 = [[4]]"}); self.assertTrue(asked[0]["trace_eval"] and asked[0]["span_id"])
    def test_answers_of_a_hosted_eval(self):
        sys.path.insert(0, str(ROOT / "evals")); from hosted import accepted
        self.assertEqual([accepted(x) for x in ("Passed", ["Failed"], 0.8, 0.2, "", None)], [True, False, True, False, None, None])
if __name__ == "__main__": unittest.main()
