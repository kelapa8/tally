import http.client, json, pathlib, sys, tempfile, threading, time, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT), str(ROOT / "web"), str(ROOT / "tests")]
import server
from test_agent import Fake, GOOD, REPORT
class Web(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); server.WORK = pathlib.Path(t.name); server.Model = lambda: Fake([GOOD])
        self.s = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Page); self.addCleanup(self.s.server_close); self.addCleanup(self.s.shutdown); threading.Thread(target=self.s.serve_forever, daemon=True).start()
    def call(self, path, body=None, **h):
        c = http.client.HTTPConnection("127.0.0.1", self.s.server_port, timeout=10); c.request("POST" if body is not None else "GET", path, json.dumps(body) if body is not None else None, {**({"Content-Type": "application/json"} if body is not None else {}), **h})
        r = c.getresponse(); b = r.read(); c.close(); return r.status, (json.loads(b) if "json" in r.getheader("Content-Type") else b)
    FILES = [{"name": "sales.csv", "text": "month,amount\n1,150\n2,250\n"}]
    def finished(self):
        code, d = self.call("/api/run", {"report": REPORT, "files": self.FILES}); self.assertEqual(code, 200, d)
        for _ in range(100):
            s = self.call("/api/run/" + d["id"])[1]
            if s["state"] != "running": return d["id"], s
            time.sleep(.05)
    def test_whole_journey(self):
        key, s = self.finished(); self.assertEqual(s["state"], "done", s); self.assertIn("were 500", s["corrected"])
        code, d = self.call("/api/decide", {"id": key, "claim": 0, "action": "approve"}); self.assertEqual(code, 200); self.assertIn("Sales were 400 in total", d["corrected"])
        self.assertIn("were 500", self.call("/api/decide", {"id": key, "claim": 0, "action": "undo"})[1]["corrected"])
    def test_other_sites_are_refused(self):
        for h in ({"Host": "evil.example"}, {"Origin": "https://evil.example"}, {"Content-Type": "text/plain"}): self.assertEqual(self.call("/api/learn", {"rule": "active means active"}, **h)[0], 403)
        self.assertEqual(self.call("/", **{"Host": "evil.example"})[0], 403)
    def test_bad_input(self):
        for f in ("../x.csv", "/etc/x.csv", "a.py", ".csv"): self.assertEqual(self.call("/api/run", {"report": "R 1", "files": [{"name": f, "text": "a"}]})[0], 400, f)
        for p in ("/api/run/..", "/api/run/" + "0" * 12): self.assertEqual(self.call(p)[0], 400)
        self.assertEqual(self.call("/api/run", {"case": "../../etc"})[0], 400); key, _ = self.finished()
        for n, a in ((-1, "approve"), (9, "approve"), (True, "approve"), (0, "x")): self.assertEqual(self.call("/api/decide", {"id": key, "claim": n, "action": a})[0], 400)
    def test_definition_reaches_the_next_run(self):
        self.assertEqual(self.call("/api/learn", {"rule": "Sales include returns"})[0], 200); m = Fake([GOOD]); server.Model = lambda: m; self.finished(); self.assertTrue(any("Sales include returns" in p for p in m.seen))
    def test_excel_upload(self):
        import base64, io, openpyxl
        w = openpyxl.Workbook(); w.active.title = "S"; w.active.append(["month", "amount"]); w.active.append([1, 150]); w.active.append([2, 250]); b = io.BytesIO(); w.save(b); m = Fake([GOOD.replace("sales", "sales_s")]); server.Model = lambda: m
        self.FILES = [{"name": "sales.xlsx", "base64": base64.b64encode(b.getvalue()).decode()}]; s = self.finished()[1]; self.assertEqual((s["state"], s["result"]["claims"][0]["status"]), ("done", "checked"), s)
        self.assertEqual(self.call("/api/run", {"report": "R 1", "files": [{"name": "a.xlsx", "base64": "%%%"}]})[0], 400)
    def test_claims_show_while_the_check_runs(self):
        gate = threading.Event(); m = Fake([GOOD]); slow = lambda p: (gate.wait(5) if p.startswith("You check") else None, m(p))[1]; slow.name = "slow"; server.Model = lambda: slow
        key = self.call("/api/run", {"report": REPORT, "files": self.FILES})[1]["id"]
        for _ in range(100):
            s = self.call("/api/run/" + key)[1]
            if s.get("live"): break
            time.sleep(.02)
        gate.set(); self.assertEqual((s["state"], [c["status"] for c in s["live"]], s["report"]), ("running", ["running"], REPORT))
    def test_steps(self):
        key, _ = self.finished(); code, d = self.call("/api/trace/" + key); self.assertEqual(code, 200); names = [x["name"] for x in d["steps"]]
        self.assertEqual((names[0], names.count("repeat evidence")), ("tally", 1)); self.assertEqual(d["steps"][0]["depth"], 0); self.assertTrue(all(x["depth"] for x in d["steps"][1:])); self.assertEqual(self.call("/api/trace/zz")[0], 400)
    def test_page(self): code, b = self.call("/"); self.assertEqual(code, 200); self.assertNotIn(b"innerHTML", b)
if __name__ == "__main__": unittest.main()
