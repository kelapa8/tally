import json, pathlib, sys, tempfile, unittest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1])); sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "evals"))
from tally.agent import Tally, apply, parse
from tally.sources import Sources
from run import grade
REPORT = "# R\nSales were 500 in total.\nMorale is 9 of 10.\n"
class Fake:
    name = "fake"
    def __init__(self, answers, fits=True): self.answers, self.fits, self.seen = list(answers), fits, []
    def __call__(self, p):
        self.seen.append(p); fits = self.fits
        if isinstance(fits, list) and p.startswith("You review"): fits = fits.pop(0)
        if p.startswith("You prepare"): return "```json\n" + json.dumps([{"quote": "Sales were 500 in total", "stated": "500", "needs": "sum"}, {"quote": "not in the report 7", "stated": "7", "needs": ""}]) + "\n```"
        if p.startswith("You review"): return json.dumps([{"id": 1, "fits": fits, "why": "w"}])
        return self.answers.pop(0)
Q = {"type": "query", "sql": "SELECT SUM(amount) FROM sales"}
GOOD = json.dumps({"verdict": "contradicted", "stated": "500", "actual": 400, "evidence": [Q], "correction": "Sales were 400 in total", "note": "n"})
LIE = json.dumps({"verdict": "supported", "stated": "500", "actual": 500, "evidence": [Q], "note": "n"})
class Agent(unittest.TestCase):
    def go(self, answers, **k):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); d = pathlib.Path(t.name); (d / "e").mkdir(); (d / "e/sales.csv").write_text("month,amount\n1,150\n2,250\n")
        self.model = Fake(answers, k.pop("fits", True)); self.dir = d / "run"; return Tally(self.model, Sources(d / "e"), self.dir, workers=1, **k).run(REPORT)
    def test_tool_then_answer(self):
        r = self.go(['{"tool": "query", "sql": "SELECT SUM(amount) FROM sales"}', GOOD]); c = r["claims"][0]
        self.assertEqual((c["status"], c["verdict"], c["correction"]), ("checked", "contradicted", "Sales were 400 in total")); self.assertIn("[[400]]", self.model.seen[-2])
    def test_invented_quote_never_becomes_a_claim(self): self.assertEqual(len(self.go([GOOD])["claims"]), 1)
    def test_skipped_numbers_are_listed(self): self.assertEqual([u["number"] for u in self.go([GOOD])["not_covered"]], ["9", "10"])
    def test_lie_is_caught_and_sent_back(self):
        c = self.go([LIE, GOOD])["claims"][0]; self.assertEqual((c["verdict"], c["status"], len(c["caught"])), ("contradicted", "checked", 1))
    def test_stubborn_lie_goes_to_a_person(self):
        c = self.go([LIE] * 3)["claims"][0]; self.assertEqual((c["verdict"], c["status"]), ("unverifiable", "ask"))
    def test_without_the_checker_the_lie_is_published(self): self.assertEqual(self.go([LIE], checker=False, reviewer=False)["claims"][0]["verdict"], "supported")
    def test_second_reader_doubt_goes_to_a_person(self): self.assertEqual(self.go([GOOD, GOOD], fits=False)["claims"][0]["status"], "ask")
    def test_objection_goes_back_to_the_agent_once(self):
        better = GOOD.replace("SUM(amount)", "TOTAL(amount)"); c = self.go([GOOD, better], fits=[False, True])["claims"][0]
        self.assertEqual((c["status"], c["objections"], "TOTAL" in c["evidence"][0]["sql"]), ("checked", ["w"], True)); again = [p for p in self.model.seen if p.startswith("You check")][-1]; self.assertIn("second reader objected", again); self.assertIn("SUM(amount)", again)
        self.assertEqual(sum(p.startswith("You review") for p in self.model.seen), 2)
    def test_reader_is_told_the_verdict(self): self.go([GOOD]); self.assertIn('"verdict": "contradicted"', self.model.seen[-1])
    def test_trace_has_every_step(self):
        self.go([LIE, GOOD]); spans = [json.loads(x) for x in (self.dir / "trace.jsonl").read_text().splitlines()]; names = [s["name"] for s in spans]
        self.assertEqual(names.count("repeat evidence"), 2); self.assertEqual({s["trace"] for s in spans}.__len__(), 1); root = [s for s in spans if s["name"] == "tally"][0]
        self.assertTrue(all(s["parent"] for s in spans if s is not root))
    def test_only_approved_corrections_are_applied(self):
        r = self.go([GOOD]); self.assertEqual(apply(r)[0], REPORT); r["decisions"]["0"] = {"action": "reject"}; self.assertEqual(apply(r)[0], REPORT)
        r["decisions"]["0"] = {"action": "approve"}; self.assertIn("Sales were 400 in total.", apply(r)[0])
    def test_conflicting_sources_go_to_a_person_unless_a_line_settles_it(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); d = pathlib.Path(t.name); (d / "e").mkdir()
        (d / "e/plan.txt").write_text("Sales were 500 in total.\nThe ledger replaces the plan.\n"); (d / "e/leaflet.txt").write_text("Sales came to 480.\n")
        quote = lambda f, n, x: {"type": "quote", "file": f, "line": n, "text": x}
        base = {"verdict": "supported", "stated": "500", "actual": 500, "evidence": [quote("plan.txt", 1, "Sales were 500 in total.")], "correction": None, "note": "n"}; other = [quote("leaflet.txt", 1, "Sales came to 480.")]
        def go(**k): self.model = Fake([json.dumps({**base, **k})] * 3); return Tally(self.model, Sources(d / "e"), d / "run", workers=1).run(REPORT)["claims"][0]
        self.assertEqual(go()["status"], "checked")
        c = go(other_figures=other, settled_by=None); self.assertEqual((c["status"], c["conflict"]), ("ask", True))
        c = go(other_figures=other, settled_by=quote("plan.txt", 2, "The ledger replaces the plan.")); self.assertEqual(c["status"], "checked"); self.assertIn("The ledger replaces the plan.", self.model.seen[-1])
        self.assertEqual(go(other_figures=other, settled_by=quote("plan.txt", 2, "The plan always wins."))["verdict"], "unverifiable")
        self.assertEqual(go(other_figures=[quote("leaflet.txt", 1, "Sales came to 470.")])["verdict"], "unverifiable")
        self.assertEqual(go(other_figures="none")["verdict"], "unverifiable")
        c = go(other_figures=[{"type": "quote", "file": "report", "line": 2, "text": "Sales were 500 in total."}]); self.assertIn("The report is not a source", c["problems"][0])
    def test_the_unit_after_a_number_belongs_to_it(self):
        from tally.checker import with_unit
        q = "North received 1714.6 thousand dollars, 12 months, 5 m"
        self.assertEqual([with_unit(q, x) for x in ("1714.6", "1714.6 thousand", "12", "", "14.6", "5")], ["1714.6 thousand", "1714.6 thousand", "12", "", "14.6", "5 m"])
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); d = pathlib.Path(t.name); (d / "e").mkdir(); (d / "e/a.csv").write_text("x\n1833.8\n")
        class M(Fake):
            def __call__(self, p): return json.dumps([{"quote": "North received 1714.6 thousand dollars", "stated": "1714.6", "needs": "sum"}]) if p.startswith("You prepare") else super().__call__(p)
        a = json.dumps({"verdict": "contradicted", "actual": 1833800, "evidence": [{"type": "query", "sql": "SELECT x*1000 FROM a"}], "correction": "North received 1833.8 thousand dollars", "note": "n"})
        c = Tally(M([a] * 3), Sources(d / "e"), d / "run", workers=1).run("# R\nNorth received 1714.6 thousand dollars.\n")["claims"][0]; self.assertEqual((c["verdict"], c["status"], c["stated"]), ("contradicted", "checked", "1714.6 thousand"))
    def test_two_corrections_in_one_sentence(self):
        both = {"0": {"action": "approve"}, "1": {"action": "approve"}}; q = "We had 40 men and 9 women"
        r = {"report": f"# R\n{q}.\nThe end.\n", "decisions": {}, "claims": [{"quote": q, "correction": "We had 38 men and 9 women"}, {"quote": q, "correction": "We had 40 men and 7 women"}]}
        for d in (both, dict(reversed(both.items()))): r["decisions"] = d; self.assertEqual(apply(r)[0], "# R\nWe had 38 men and 7 women.\nThe end.\n")
        r["decisions"] = {"1": {"action": "approve"}}; self.assertEqual(apply(r)[0], "# R\nWe had 40 men and 7 women.\nThe end.\n"); r["decisions"] = {}; self.assertEqual(apply(r)[0], r["report"])
        r["claims"][1]["quote"] = "40 men and 9 women"; r["claims"][1]["correction"] = "40 men and 7 women"; r["decisions"] = both; self.assertIn("We had 38 men and 7 women.", apply(r)[0])
        r["claims"][1]["correction"] = "39 men and 9 women"
        with self.assertRaisesRegex(ValueError, "same words"): apply(r)
    def test_parse(self):
        self.assertEqual(parse('Sure [1]? {"a": 1}'), [1]); self.assertEqual(parse('x {bad} {"a": [1]} y'), {"a": [1]})
        with self.assertRaises(ValueError): parse("none")
    def test_grade(self):
        r = {"claims": [{"stated": "500", "verdict": "supported", "status": "checked"}, {"stated": "9", "verdict": "supported", "status": "ask"}], "not_covered": [{"number": "10"}]}
        self.assertEqual([x[2] for x in grade([["500", "false"], ["9", "true"], ["10", "true"], ["7", "true"]], r)], ["MISSED", "asked", "not covered", "MISSING"])
    def test_grade_reads_the_figure_with_its_unit(self):
        r = {"claims": [{"stated": "5.793 million dollars", "verdict": "supported", "status": "checked"}, {"stated": "1,714.6 thousand", "verdict": "contradicted", "status": "checked"}], "not_covered": []}
        self.assertEqual([x[2] for x in grade([["5.793", "true"], ["1714.6", "false"], ["793", "true"]], r)], ["right", "right", "MISSING"])
if __name__ == "__main__": unittest.main()
