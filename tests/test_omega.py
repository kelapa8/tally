"""The same stops and failures with Omega in charge of the order. No model is called. Skipped when Omega is not installed (npm ci --prefix omega)."""
import json, os, pathlib, signal, subprocess, sys, time, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import test_agent, test_resume
from test_resume import Desk, REPORT, plain
from tally import conductor
from tally.agent import Tally
from tally.sources import Sources


def use(case, engine):
    old = os.environ.get("TALLY_ENGINE"); os.environ["TALLY_ENGINE"] = engine
    case.addCleanup(lambda: os.environ.pop("TALLY_ENGINE", None) if old is None else os.environ.__setitem__("TALLY_ENGINE", old))


@unittest.skipUnless(conductor.installed(), "Omega is not installed")
class Agent(test_agent.Agent):
    """Every test of the agent again, now through Omega."""
    def setUp(self): use(self, "omega")


@unittest.skipUnless(conductor.installed(), "Omega is not installed")
class Omega(test_resume.Resume):
    """Every test of stopping and going on again, now through Omega, and what only Omega can do."""
    def setUp(self): use(self, "omega"); super().setUp()
    def place(self, folder="run"): return self.d / folder / "omega.json"
    def run_slow(self, wait=.25, workers=2):
        code = f"""import sys,time; sys.dont_write_bytecode=True; sys.path[:0]={[str(ROOT), str(ROOT / 'tests')]!r}
from test_resume import *
class Slow(Desk):
    def __call__(self,p):
        r=super().__call__(p); time.sleep({wait}); print('answered',flush=True); return r
Tally(Slow(),Sources({str(self.d / 'e')!r}),{str(self.d / 'run')!r},workers={workers}).run(REPORT)"""
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True); self.addCleanup(p.stdout.close); self.addCleanup(p.stderr.close); return p
    def child(self, p):
        """Omega's process, not the short `node --version` before it."""
        for _ in range(100):
            out = subprocess.run(["pgrep", "-P", str(p.pid), "-f", "run.mjs"], capture_output=True, text=True).stdout.split()
            if out: return int(out[0])
            time.sleep(.05)
        self.fail("no Omega process")
    def alive(self, pid):
        try: os.kill(pid, 0); return True
        except ProcessLookupError: return False

    def test_same_result_as_the_built_in_order(self):
        for k in ({}, {"object_to": "West"}):
            a = self.go(Desk(**k), folder="o"); os.environ["TALLY_ENGINE"] = "builtin"; b = self.go(Desk(**k), folder="b"); os.environ["TALLY_ENGINE"] = "omega"
            self.assertEqual((a.pop("engine"), b.pop("engine")), ("omega " + conductor.version(), "builtin")); self.assertEqual(plain(a), plain(b))
    def test_omega_goes_on_after_the_steps_it_finished(self):
        """The order comes from Omega's own checkpoint: finished steps are not started again."""
        self.stopped(8); seen = json.loads(self.place().read_text())["checkpoint"]; self.assertIn("plan", seen["completedNodeIds"])
        log = []; t = Tally(Desk(), Sources(self.d / "e"), self.d / "run", workers=1, say=log.append); t.run(REPORT, resume=True)
        self.assertNotIn("plan", t.started); self.assertNotIn("claim 0", t.started); self.assertIn("claim 4", t.started); self.assertEqual(t.started[-1], "finish"); self.assertTrue(any("Omega goes on" in x for x in log), log)
    def order(self, model, **k): t = Tally(model, Sources(self.d / "e"), self.d / "run", workers=1); r = t.run(REPORT, **k); return t.started, r
    def test_omega_sends_objections_back(self):
        """With an objection there is one more round, for that claim only; without one Omega goes straight to the end."""
        five = ["plan"] + [f"claim {n}" for n in range(5)] + ["second"]
        self.assertEqual(self.order(Desk(object_to="West"))[0], five + ["again 3", "third", "finish"]); self.assertEqual(self.order(Desk())[0], five + ["finish"])
    def test_finished_claims_show_at_once_after_a_stop(self):
        """The page counts them before the first new question, not at the very end."""
        self.stopped(8); seen = []
        class Look(Desk):
            def __call__(self, p): seen.append([c["status"] for c in t.live]); return super().__call__(p)
        t = Tally(Look(), Sources(self.d / "e"), self.d / "run", workers=1); t.run(REPORT, resume=True); k = int(t.started[0].split()[1]); self.assertGreater(k, 0); self.assertEqual(seen[0], ["checked"] * k + ["running"] * (5 - k))
    def test_omega_file_holds_no_verdict(self):
        self.go(Desk(object_to="West")); text = self.place().read_text(); [self.assertNotIn(w, text) for w in ("checked", "supported", "contradicted", "unverifiable", '"ask"', "sold")]
    def test_stop_between_objections_and_second_look(self):
        """Omega's file says the objections were answered, but their answers were not used yet: the second look builds on the new answers."""
        want = self.go(Desk(object_to="West"), folder="whole"); total = want["calls"]["new"]; self.stopped(total - 1, object_to="West"); self.assertEqual(json.loads(self.place().read_text())["checkpoint"]["nextNodeIds"], ["third"])
        m = Desk(object_to="West"); started, got = self.order(m, resume=True); self.assertEqual((started, len(m.calls)), (["third", "finish"], 1)); self.assertEqual(plain(got), plain(want)); self.assertIn("TOTAL", m.calls[0][2].split("<items>")[1])
    def test_third_waits_for_every_objection(self):
        from tally.agent import Job
        class Stub:
            reviewer, live, seen = True, [], []; say = staticmethod(lambda *a: None)
            def plan(self, *a): return [{"quote": "q"}], []
            def investigate(self, c, *a, before=None): return {"quote": "q", "status": "checked", "verdict": "new" if before else "old"}
            def review(self, rows, root, turn): self.seen.append((turn, [r["verdict"] for r in rows.values()])); [r.update(second_reader={"fits": turn == 2, "why": "w"}) for r in rows.values()]
        t = Stub(); Job(t, "", None).third(); self.assertEqual(t.seen, [(1, ["old"]), (2, ["new"])])
    def test_claims_finished_out_of_order_show_too(self):
        """South was slow and still open at the stop, while East and West were done. Omega starts South and Mid; East and West must show before Mid is asked."""
        import threading
        from test_resume import Stop
        late = threading.Event()
        class Slow(Desk):
            def __call__(self, p):
                if "Claim: South" in p: late.wait(10); raise Stop
                if "Claim: Mid" in p: late.set(); time.sleep(.3); raise Stop
                return super().__call__(p)
        with self.assertRaises(Stop): self.go(Slow(), workers=2)
        seen = {}
        class Look(Desk):
            def __call__(self, p):
                if "Claim: Mid" in p: seen.setdefault("mid", [c["status"] for c in t.live])
                if "Claim: South" in p: time.sleep(.3)
                return super().__call__(p)
        t = Tally(Look(), Sources(self.d / "e"), self.d / "run", workers=2); r = t.run(REPORT, resume=True); self.assertEqual(sorted(t.started[:2]), ["claim 1", "claim 4"]); self.assertEqual([seen["mid"][n] for n in (0, 2, 3)], ["checked"] * 3); self.assertEqual([c["status"] for c in r["claims"]], ["checked"] * 5)
    def test_the_order_of_another_run_is_not_used(self):
        self.stopped(8); d = json.loads(self.place().read_text()); d["run"] = "another"; self.place().write_text(json.dumps(d)); self.assertEqual(self.order(Desk(), resume=True)[0][0], "plan")
    def test_a_checkpoint_omega_cannot_use(self):
        """Omega gives up before any step: it starts at the top instead of ending the run."""
        self.stopped(8); good = json.loads(self.place().read_text()); save = (self.d / "run/checkpoint.db").read_bytes()
        for change in ({"state": {}}, {"state": {"nodeOutputs": {}}}, {"superstep": 999}, {"graphFingerprint": "x"}, {"nextNodeIds": ["claims", "claims"]}):
            (self.d / "run/checkpoint.db").write_bytes(save); self.place().write_text(json.dumps({**good, "checkpoint": {**good["checkpoint"], **change}}))
            started, r = self.order(Desk(), resume=True); self.assertEqual([c["status"] for c in r["claims"]], ["checked"] * 5, change)
    def test_a_damaged_omega_file_costs_nothing(self):
        """It only holds the order. Without it Omega starts at the top and the saved answers are played back."""
        want = self.go(Desk(), folder="whole"); total = want["calls"]["new"]
        self.stopped(8); good = self.place().read_text(); d = json.loads(good); other = {**d, "run": "another"}; skip = json.loads(good); skip["checkpoint"]["completedNodeIds"].append("nothing"); skip["checkpoint"]["nextNodeIds"] = ["nothing"]; save = (self.d / "run/checkpoint.db").read_bytes()
        for text in ("", "{", good[:len(good) // 2], json.dumps(other), json.dumps(skip), json.dumps({"run": d["run"], "checkpoint": None}), json.dumps({"run": d["run"], "checkpoint": {}}), None):
            (self.d / "run/checkpoint.db").write_bytes(save); self.place().write_text(text) if text is not None else self.place().unlink()
            m = Desk(); got = self.go(m, resume=True); self.assertEqual(plain(got), plain(want), text); self.assertEqual(len(m.calls), total - 8, text)
    def test_omega_file_cannot_make_a_claim_checked(self):
        """Someone writes "everything done" into Omega's file: the claims are still asked and their evidence repeated."""
        self.go(Desk(), folder="whole"); done = json.loads(self.place("whole").read_text()); self.stopped(4); mine = json.loads(self.place().read_text()); done["run"] = mine["run"]; done["checkpoint"]["phase"] = "after_superstep"; done["checkpoint"]["nextNodeIds"] = ["finish"]; self.place().write_text(json.dumps(done))
        m = Desk(); got = self.go(m, resume=True); self.assertEqual([c["status"] for c in got["claims"]], ["checked"] * 5); self.assertGreater(len(m.calls), 0); self.assertTrue(all(c["evidence"] for c in got["claims"]))
    def test_omega_process_killed(self):
        """Only Omega dies: the run stops with a clear message, and goes on later."""
        p = self.run_slow(); node = self.child(p); [p.stdout.readline() for _ in range(5)]; os.kill(node, signal.SIGKILL); err = p.stderr.read(); self.assertNotEqual(p.wait(20), 0); self.assertIn("Omega stopped", err); self.assertFalse((self.d / "run/result.json").exists())
        self.assertEqual([c["status"] for c in self.go(Desk(), resume=True)["claims"]], ["checked"] * 5)
    def test_no_process_is_left_behind(self):
        p = self.run_slow(); node = self.child(p); [p.stdout.readline() for _ in range(3)]; p.send_signal(signal.SIGKILL); p.wait()
        for _ in range(60):
            if not self.alive(node): break
            time.sleep(.05)
        self.assertFalse(self.alive(node)); self.assertEqual([c["status"] for c in self.go(Desk(), resume=True)["claims"]], ["checked"] * 5)
    def test_keys_are_not_given_to_omega(self): self.assertFalse([k for k in conductor.surroundings({"PATH": "p", "HOME": "h", "FI_API_KEY": "x", "OPENAI_API_KEY": "y", "ANTHROPIC_API_KEY": "z"}) if "KEY" in k])
    def test_report_without_claims(self):
        class Nothing(Desk):
            def __call__(self, p): super().__call__(p); return "[]"
        r = self.go(Nothing(), report="# Title\nNothing to count.\n"); self.assertEqual((r["claims"], r["unfinished"]), ([], []))
    def test_claims_run_side_by_side_up_to_the_limit(self):
        import threading
        now, most, lock = [0], [0], threading.Lock()
        class Count(Desk):
            def __call__(self, p):
                with lock: now[0] += 1; most[0] = max(most[0], now[0])
                time.sleep(.05); r = super().__call__(p)
                with lock: now[0] -= 1
                return r
        self.go(Count(), workers=3); self.assertEqual(most[0], 3)


class Choice(unittest.TestCase):
    def test_node_that_is_too_old(self):
        for text, good in (("v22.18.0", True), ("v26.15.0", True), ("v22.17.9", False), ("v18.20.1", False), ("", False), ("what", False)): self.assertEqual(conductor.new_enough(text), good, text)
    def test_a_line_that_is_not_for_us(self):
        for text in ("Warning: something\n", "\n", "[1]\n", "7\n", '{"other": 1}\n'): self.assertIsNone(conductor.message(text), text)
        self.assertEqual(conductor.message('{"id": 1, "step": "plan"}'), {"id": 1, "step": "plan"})
    def test_asked_for_but_not_installed(self):
        old = conductor.installed; self.addCleanup(setattr, conductor, "installed", old); conductor.installed = lambda: False
        with self.assertRaisesRegex(ValueError, "npm ci --prefix omega"): conductor.choose("omega")
        self.assertEqual((conductor.choose(None), conductor.choose("builtin")), ("builtin", "builtin"))
        with self.assertRaisesRegex(ValueError, "omega or builtin"): conductor.choose("other")


if __name__ == "__main__": unittest.main()
