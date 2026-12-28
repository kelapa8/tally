"""Stop, damage and change a run at every point. No model is called: the answers come from a small program."""
import collections, json, pathlib, re, signal, sqlite3, subprocess, sys, tempfile, threading, time, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from tally.agent import Tally
from tally.checkpoint import Refused
from tally.sources import Sources
UNITS = {"North": 10, "South": 20, "East": 30, "West": 40, "Mid": 50}; WRONG = {"East": 33}  # the report has one wrong figure
REPORT = "# Sales\n" + "\n".join(f"{k} sold {WRONG.get(k, v)} units." for k, v in UNITS.items()) + "\nMorale was 9.\n"
class Stop(BaseException): "The process ends here. Not an Exception, so that nothing in the program can treat it as an ordinary failure."
class Desk:
    """Answers from the prompt alone, like a model at temperature 0. stop: end the process at that call. down: these calls always fail. object_to: the second reader objects to this claim once."""
    name = "desk"
    def __init__(self, stop=None, down=lambda kind, who: False, object_to=None): self.stop, self.down, self.object_to, self.calls, self.lock = stop, down, object_to, [], threading.Lock()
    def __call__(self, p):
        kind = "plan" if p.startswith("You prepare") else "second" if p.startswith("You review") else "claim"
        who = re.search(r"^Claim: (\w+)", p, re.M).group(1) if kind == "claim" else ""
        with self.lock:
            if self.stop is not None and len(self.calls) >= self.stop: raise Stop
            self.calls.append((kind, who, p))
        if self.down(kind, who): raise RuntimeError("no answer")
        if kind == "plan": return json.dumps([{"quote": f"{k} sold {WRONG.get(k, v)} units", "stated": str(WRONG.get(k, v)), "needs": "units"} for k, v in UNITS.items()])
        if kind == "second":
            items = [json.loads(x) for x in p.split("<items>\n")[1].split("\n</items>")[0].splitlines()]
            return json.dumps([{"id": i["id"], "fits": not (self.object_to and i["claim"].startswith(self.object_to) and "TOTAL" not in i["evidence"][0]["sql"]), "why": "w"} for i in items])
        if "You called" not in p and "objected" not in p: return json.dumps({"tool": "query", "sql": f"SELECT units FROM sales WHERE region='{who}'"})
        f = "TOTAL" if "objected" in p else "SUM"; bad = who in WRONG
        return json.dumps({"verdict": "contradicted" if bad else "supported", "actual": UNITS[who], "evidence": [{"type": "query", "sql": f"SELECT {f}(units) FROM sales WHERE region='{who}'"}], "correction": f"{who} sold {UNITS[who]} units" if bad else None, "note": "n"})
def plain(r): return {k: v for k, v in r.items() if k not in ("at", "calls", "run")}
class Resume(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.d = pathlib.Path(t.name); (self.d / "e").mkdir(); self.csv = self.d / "e/sales.csv"; self.csv.write_text("region,units\n" + "".join(f"{k},{v}\n" for k, v in UNITS.items()))
    def go(self, model, resume=False, folder="run", report=REPORT, **k): return Tally(model, Sources(self.d / "e"), self.d / folder, workers=k.pop("workers", 1), **k).run(report, resume=resume)
    def stopped(self, n, folder="run", **k):
        m = Desk(stop=n, **k)
        with self.assertRaises(Stop): self.go(m, folder=folder)
        return m
    def damage(self, sql, *a):
        db = sqlite3.connect(self.d / "run/checkpoint.db"); db.execute(sql, a); db.commit(); db.close()

    def test_stop_at_every_call(self):
        """Whatever the moment, the resumed run asks only what was not answered, and ends with the same result."""
        for k in ({}, {"object_to": "West"}):
            whole = Desk(**k); want = self.go(whole, folder="whole"); self.assertEqual([c["status"] for c in want["claims"]], ["checked"] * 5); total = [p for *_, p in whole.calls]
            for n in range(len(total)):
                f = f"r{n}{bool(k)}"; first = self.stopped(n, folder=f, **k); self.assertFalse((self.d / f / "result.json").exists())
                m = Desk(**k); got = self.go(m, resume=n > 0 or (self.d / f / "checkpoint.db").exists(), folder=f); self.assertEqual(plain(got), plain(want), n)
                self.assertEqual(collections.Counter(p for *_, p in first.calls + m.calls), collections.Counter(total), n); self.assertEqual(got["calls"], {"new": len(m.calls), "from_checkpoint": n})
    def test_killed_process(self):
        """A real SIGKILL with four workers. Only calls that were under way may be asked again."""
        code = f"""import sys,time; sys.dont_write_bytecode=True; sys.path[:0]={[str(ROOT), str(ROOT / 'tests')]!r}
from test_resume import *
class Slow(Desk):
    def __call__(self,p):
        r=super().__call__(p); time.sleep(.25); print('answered',flush=True); return r
Tally(Slow(),Sources({str(self.d / 'e')!r}),{str(self.d / 'run')!r},workers=4).run(REPORT)"""
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
        for _ in range(5): p.stdout.readline()
        p.send_signal(signal.SIGKILL); p.wait(); p.stdout.close(); self.assertFalse((self.d / "run/result.json").exists())
        whole = Desk(); want = self.go(whole, folder="whole", workers=4); m = Desk(); got = self.go(m, resume=True, workers=4); self.assertEqual(plain(got), plain(want)); self.assertGreaterEqual(got["calls"]["from_checkpoint"], 1); self.assertEqual(len(m.calls) + got["calls"]["from_checkpoint"], len(whole.calls))
    def test_one_failed_call_does_not_lose_the_run(self):
        r = self.go(Desk(down=lambda kind, who: who == "South")); c = {x["quote"].split()[0]: x for x in r["claims"]}
        self.assertEqual((len(c), c["South"]["status"], c["South"]["verdict"], r["unfinished"]), (5, "ask", "unverifiable", [1])); self.assertEqual([c[k]["status"] for k in ("North", "East", "West", "Mid")], ["checked"] * 4)
        m = Desk(); r = self.go(m, resume=True); self.assertEqual((r["unfinished"], [x["status"] for x in r["claims"]]), ([], ["checked"] * 5)); self.assertEqual({w for k, w, _ in m.calls if k == "claim"}, {"South"})
        seconds = [p for k, _, p in m.calls if k == "second"]; self.assertEqual(len(seconds), 1); self.assertNotIn("North sold", seconds[0].split("<items>")[1])  # the others are not read twice
    def test_empty_answer_is_a_failure_not_a_reply(self):
        class Mute(Desk):
            def __call__(self, p): r = super().__call__(p); return "  \n" if "Claim: South" in p else r
        self.assertEqual(self.go(Mute())["unfinished"], [1]); self.assertEqual(self.go(Desk(), resume=True)["unfinished"], [])
    def test_any_kind_of_model_error(self):
        for e in (subprocess.TimeoutExpired("claude", 300), KeyError("choices"), OSError("gone"), ValueError("bad JSON from the server")):
            class Odd(Desk):
                def __call__(self, p):
                    if "Claim: South" in p: raise e
                    return super().__call__(p)
            self.assertEqual(self.go(Odd(), folder=type(e).__name__)["unfinished"], [1], e)
    def test_plan_that_fails_can_be_resumed(self):
        with self.assertRaisesRegex(RuntimeError, "no answer"): self.go(Desk(down=lambda kind, who: kind == "plan"))
        self.assertEqual(len(self.go(Desk(), resume=True)["claims"]), 5)
    def test_second_reader_that_fails(self):
        """Without the second reader nothing counts as checked, and nothing goes back to the agent as if it had objected."""
        m = Desk(down=lambda kind, who: kind == "second"); r = self.go(m); self.assertEqual(([c["status"] for c in r["claims"]], r["unfinished"]), (["ask"] * 5, [0, 1, 2, 3, 4])); self.assertFalse(any("objected" in p for *_, p in m.calls))
        m = Desk(); r = self.go(m, resume=True); self.assertEqual(([c["status"] for c in r["claims"]], [k for k, *_ in m.calls]), (["checked"] * 5, ["second"]))
    def test_failure_while_an_objection_is_handled(self):
        r = self.go(Desk(object_to="West", down=lambda kind, who: False)); self.assertIn("TOTAL", r["claims"][3]["evidence"][0]["sql"])
        class Drop(Desk):
            def __call__(self, p):
                if "objected" in p.split("Claim:")[-1]: raise RuntimeError("gone")
                return super().__call__(p)
        r = self.go(Drop(object_to="West"), folder="b"); self.assertEqual((r["claims"][3]["status"], r["unfinished"]), ("ask", [3])); m = Desk(object_to="West"); r = self.go(m, resume=True, folder="b"); self.assertEqual((r["claims"][3]["status"], r["claims"][3]["objections"], [k for k, *_ in m.calls]), ("checked", ["w"], ["claim", "second"]))
    def test_changed_source_is_refused(self):
        self.stopped(4); old = self.csv.read_text(); self.csv.write_text(old.replace("Mid,50", "Mid,51"))
        with self.assertRaisesRegex(Refused, "source"): self.go(Desk(), resume=True)
        self.csv.write_text(old); (self.d / "e/new.txt").write_text("Mid sold 60 units.\n")
        with self.assertRaisesRegex(Refused, "source"): self.go(Desk(), resume=True)
        (self.d / "e/new.txt").unlink(); self.assertEqual(len(self.go(Desk(), resume=True)["claims"]), 5)  # refusing did not harm the checkpoint
    def test_changed_settings_are_refused(self):
        self.stopped(4); other = Desk(); other.name = "another"; (self.d / "m.json").write_text('[{"rule": "Units include returns"}]')
        for word, model, k in (("report", Desk(), {"report": REPORT + "More.\n"}), ("model", other, {}), ("checker", Desk(), {"checker": False}), ("second reader", Desk(), {"reviewer": False}), ("steps", Desk(), {"max_steps": 3}), ("definitions", Desk(), {"memory": self.d / "m.json"})):
            with self.assertRaisesRegex(Refused, word): self.go(model, resume=True, **k)
            self.assertEqual(model.calls, [])
    def test_changed_program_is_refused(self):
        import tally.checkpoint as cp
        self.stopped(4); old = cp.program; self.addCleanup(setattr, cp, "program", old); cp.program = lambda: "another"
        with self.assertRaisesRegex(Refused, "program"): self.go(Desk(), resume=True)
    def test_damaged_checkpoint_is_refused(self):
        f = self.d / "run/checkpoint.db"; self.stopped(6); good = f.read_bytes()
        for sql in ("UPDATE steps SET body=replace(body,'10','11') WHERE n=2", "DELETE FROM steps WHERE n=2", "UPDATE steps SET name='x' WHERE n=3", "UPDATE steps SET n=n+100 WHERE n=4", "UPDATE steps SET sum='0' WHERE n=5", "DELETE FROM steps", "DROP TABLE steps"):
            f.write_bytes(good); self.damage(sql); m = Desk()
            with self.assertRaises(Refused, msg=sql): self.go(m, resume=True)
            self.assertEqual(m.calls, [])
        for b in (b"", b"garbage" * 99, good[:len(good) // 2], good[:4096] + b"\0" * (len(good) - 4096)):
            f.write_bytes(b)
            with self.assertRaises(Refused): self.go(Desk(), resume=True)
        f.unlink()
        with self.assertRaisesRegex(Refused, "no checkpoint"): self.go(Desk(), resume=True)
        self.assertFalse(f.exists())
    def test_a_stored_answer_still_has_to_prove_itself(self):
        """Even a checkpoint with right checksums cannot make a claim checked: the evidence is repeated on resume."""
        from tally.checkpoint import link
        self.stopped(6); db = sqlite3.connect(self.d / "run/checkpoint.db"); rows = db.execute("SELECT n,name,body,sum FROM steps ORDER BY n").fetchall(); prev = ""; hit = 0
        for n, name, body, _ in rows:
            if '\\"verdict\\"' in body and "33" not in body and not hit: body = body.replace('\\"actual\\": 10', '\\"actual\\": 77'); hit = 1
            prev = link(prev, n, name, body); db.execute("UPDATE steps SET body=?,sum=? WHERE n=?", (body, prev, n))
        db.commit(); db.close(); self.assertTrue(hit); r = self.go(Desk(), resume=True); self.assertTrue(r["claims"][0]["caught"]); self.assertNotEqual(r["claims"][0]["actual"], 77)
    def test_two_programs_cannot_continue_the_same_run(self):
        self.stopped(4); gate, inside = threading.Event(), threading.Event()
        class Wait(Desk):
            def __call__(self, p): inside.set(); gate.wait(10); return super().__call__(p)
        t = threading.Thread(target=lambda: self.go(Wait(), resume=True)); t.start(); inside.wait(10)
        try:
            for resume in (True, False):
                with self.assertRaisesRegex(Refused, "in use"): self.go(Desk(), resume=resume)
        finally: gate.set(); t.join()
        self.assertEqual(len(json.loads((self.d / "run/result.json").read_text())["claims"]), 5)
    def test_finished_run_costs_nothing(self): want = self.go(Desk()); m = Desk(); self.assertEqual(plain(self.go(m, resume=True)), plain(want)); self.assertEqual(m.calls, [])
    def test_a_new_run_does_not_use_old_answers(self): a, b = Desk(), Desk(); self.go(a); self.go(b); self.assertEqual(len(b.calls), len(a.calls))
    def test_decisions_survive_only_for_the_same_finding(self):
        self.go(Desk(down=lambda kind, who: who == "South")); p = self.d / "run/result.json"; r = json.loads(p.read_text()); r["decisions"] = {"2": {"action": "approve"}, "1": {"action": "reject"}}; p.write_text(json.dumps(r))
        self.assertEqual(self.go(Desk(), resume=True)["decisions"], {"2": {"action": "approve"}})
    def test_definition_learned_during_a_run_waits_for_the_next(self):
        mem = self.d / "m.json"
        class Learn(Desk):
            def __call__(self, p): mem.write_text('[{"rule": "Units include returns"}]'); return super().__call__(p)
        m = Learn(); self.go(m, memory=mem); self.assertFalse(any("Units include returns" in p for *_, p in m.calls))
    def test_definition_learned_before_the_run_is_used(self):
        m = Desk(); t = Tally(m, Sources(self.d / "e"), self.d / "run", memory=self.d / "m.json", workers=1); t.learn("Units include returns"); t.run(REPORT); self.assertTrue(all("Units include returns" in p for k, _, p in m.calls if k != "plan"))
    def test_unusable_list_is_asked_again_and_never_kept(self):
        """A reply without a usable list, for the plan or the second reader: once more within the run, and again on resume."""
        for kind in ("plan", "second"):
            for junk in ("Sorry, no.", '{"a": 1}', "See [1]."):
                class Junk(Desk):
                    left = 1
                    def __call__(self, p):
                        r = super().__call__(p)
                        if self.calls[-1][0] == kind and self.left: self.left -= 1; return junk
                        return r
                f = f"{kind}{len(junk)}"; m = Junk(); r = self.go(m, folder=f); self.assertEqual(([c["status"] for c in r["claims"]], r["unfinished"]), (["checked"] * 5, [])); again = [p for k, _, p in m.calls if k == kind]
                self.assertEqual((len(again), "could not be used" in again[1], r["calls"]["new"]), ({"plan": 3, "second": 2}[kind], True, len(m.calls))); m = Desk(); self.go(m, folder=f, resume=True); self.assertEqual(m.calls, [])  # the plan takes two passes here anyway
                bad = Junk(); bad.left = 99
                if kind == "plan":
                    with self.assertRaisesRegex(RuntimeError, "could not be used"): self.go(bad, folder=f + "b")
                else: self.assertEqual(self.go(bad, folder=f + "b")["unfinished"], [0, 1, 2, 3, 4])
                self.assertEqual([c["status"] for c in self.go(Desk(), folder=f + "b", resume=True)["claims"]], ["checked"] * 5)
    def test_one_odd_item_does_not_cost_the_list(self):
        """The same odd item twice: it is left out and the others count. For the second reader the claim without an opinion goes to a person."""
        for kind in ("plan", "second"):
            for odd in ("a word", {"note": "no quote, no id"}, None):
                class Odd(Desk):
                    def __call__(self, p):
                        r = super().__call__(p)
                        return json.dumps([odd, *json.loads(r)[1:]]) if self.calls[-1][0] == kind else r
                f = f"{kind}{type(odd).__name__}"; r = self.go(Odd(), folder=f); self.assertEqual((len(r["claims"]), r["unfinished"]), ({"plan": 4, "second": 5}[kind], {"plan": [], "second": [0]}[kind]))  # the objection round has one claim only, so nothing usable is left there
                if kind == "plan": self.assertEqual({c["status"] for c in r["claims"]}, {"checked"}); self.assertIn("10", [u["number"] for u in r["not_covered"]])
                else: self.assertEqual([c["status"] for c in r["claims"]].count("checked"), 4)
                m = Desk(); again = self.go(m, folder=f, resume=True); self.assertEqual({c["status"] for c in again["claims"]}, {"checked"}); self.assertEqual([k for k, *_ in m.calls], {"plan": [], "second": ["second"]}[kind])
    def test_approval_does_not_enter_another_run_in_the_same_folder(self):
        self.go(Desk()); p = self.d / "run/result.json"; r = json.loads(p.read_text()); r["decisions"] = {"2": {"action": "approve"}}; p.write_text(json.dumps(r)); old = p.read_text(); (self.d / "e/more.txt").write_text("A new source.\n")
        self.stopped(4); self.assertFalse(p.exists()); self.assertEqual((self.d / "run/result-before.json").read_text(), old)
        p.write_text(old); self.assertEqual(self.go(Desk(), resume=True)["decisions"], {})  # not even when the old file is put back
    def test_model_reply_is_saved_before_it_is_used(self):
        self.stopped(1); db = sqlite3.connect(self.d / "run/checkpoint.db"); self.assertEqual([n.split(" ")[0] for n, in db.execute("SELECT name FROM steps ORDER BY n")], ["run", "plan"]); db.close()
if __name__ == "__main__": unittest.main()
