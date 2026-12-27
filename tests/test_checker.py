import pathlib, sys, tempfile, unittest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tally.checker import agrees, check, numbers, uncovered
from tally.sources import Sources

class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); d = pathlib.Path(t.name)
        (d / "sales.csv").write_text("month,amount,region\n1,100,N\n2,250,N\n3,50,S\n"); (d / "notes.md").write_text("# Notes\nThe office has 12 staff.\nTwo more join and 7 leave.\n"); self.s = Sources(d)
    def ans(self, **k):
        return dict({"verdict": "supported", "stated": "400", "actual": 400, "evidence": [{"type": "query", "sql": "SELECT SUM(amount) FROM sales"}]}, **k)

class Checker(Base):
    def test_true_claim_passes_and_result_is_recorded(self):
        a = self.ans(); self.assertEqual(check("Sales were 400.", a, self.s), []); self.assertEqual(a["evidence"][0]["result"], [[400]])
    def test_false_claim_cannot_be_called_supported(self): self.assertTrue(check("Sales were 500.", self.ans(stated="500", actual=400), self.s))
    def test_invented_actual_is_caught(self): self.assertTrue(check("Sales were 500.", self.ans(stated="500", actual=500), self.s))
    def test_invented_quote_is_caught(self):
        q = lambda **k: [dict({"type": "quote", "file": "notes.md", "line": 2, "text": "The office has 12 staff"}, **k)]
        self.assertEqual(check("There are 12 staff.", self.ans(stated="12", actual=12, evidence=q()), self.s), [])
        for k in ({"text": "The office has 15 staff"}, {"line": 1}, {"line": 99}, {"file": "x.md"}, {"text": ""}):
            self.assertTrue(check("There are 12 staff.", self.ans(stated="12", actual=12, evidence=q(**k)), self.s), k)
    def test_query_must_read_a_source(self): self.assertTrue(check("Sales were 400.", self.ans(evidence=[{"type": "query", "sql": "SELECT 400"}]), self.s))
    def test_constant_dressed_as_a_query_is_caught(self):
        for sql in ("SELECT 500 FROM sales LIMIT 1", "SELECT 500 + 0 * SUM(amount) FROM sales", "SELECT MAX(500) FROM sales", "SELECT CAST('500' AS INT) FROM sales WHERE month = 1", "SELECT 5e2 FROM sales WHERE month = 1"):
            self.assertTrue(check("Sales were 500.", self.ans(stated="500", actual=500, evidence=[{"type": "query", "sql": sql}]), self.s), sql)
        self.assertEqual(check("There are 3 months.", self.ans(stated="3", actual=3, evidence=[{"type": "query", "sql": "SELECT COUNT(*) FROM sales"}]), self.s), [])
        yes = {"verdict": "supported", "stated": "", "evidence": [{"type": "query", "sql": "SELECT 1 FROM sales LIMIT 1"}]}; self.assertTrue(check("Month 1 was the best.", yes, self.s))
    def test_calculation_uses_only_quoted_numbers(self):
        quote = {"type": "quote", "file": "notes.md", "line": 2, "text": "The office has 12 staff"}; more = {"type": "quote", "file": "notes.md", "line": 3, "text": "Two more join and 7 leave"}
        a = lambda x, n, ev=(quote, more): self.ans(stated=str(n), actual=n, evidence=[*ev, {"type": "calc", "expr": x}])
        for x, n in (("12 - 7", 5), ("12 + 2", 14), ("100 * 7 / 12", 58.33)): self.assertEqual(check(f"It is {n}.", a(x, n), self.s), [], x)
        for x, n in (("12 + 9", 21), ("12", 13), ("12 ** 7", 35831808), ("__import__('os')", 1), ("12 / 0", 1), ("12 +", 12)): self.assertTrue(check(f"It is {n}.", a(x, n), self.s), x)
        self.assertTrue(check("It is 14.", a("12 + 2", 14, ()), self.s))
    def test_text_lines_can_be_queried(self):
        sql = "SELECT COUNT(*) FROM lines WHERE text LIKE '%staff%'"; self.assertEqual(self.s.query(sql)[1], [[1]]); self.assertEqual(self.s.query(sql)[2], ["lines"])
    def test_correction(self):
        a = lambda fix: self.ans(verdict="contradicted", stated="500", actual=400, correction=fix)
        self.assertEqual(check("Sales were 500.", a("Sales were 400."), self.s), [])
        for fix in (None, "", "Sales were 500.", "Sales were 450.", "Sales were 400, up 9%."): self.assertTrue(check("Sales were 500.", a(fix), self.s), fix)
    def test_correction_is_rounded_for_a_reader(self):
        q = [{"type": "query", "sql": "SELECT AVG(amount) FROM sales"}]; a = lambda fix: self.ans(verdict="contradicted", stated="130", actual=400 / 3, correction=fix, evidence=q)
        self.assertEqual(check("The average is 130.", a("The average is 133.3."), self.s), []); self.assertTrue(any("round" in x for x in check("The average is 130.", a("The average is 133.33333333333334."), self.s)))
    def test_unit_words_get_a_useful_message(self):
        short, full = "SELECT SUM(amount) FROM sales", "SELECT SUM(amount) * 1000 FROM sales"; a = lambda actual, sql: self.ans(verdict="contradicted", stated="350 thousand", actual=actual, correction="Sales were 400 thousand.", evidence=[{"type": "query", "sql": sql}])
        for actual in (400, 400000): self.assertTrue(any("written out in full" in x and "1000" in x for x in check("Sales were 350 thousand.", a(actual, short), self.s)), actual)
        self.assertEqual(check("Sales were 350 thousand.", a(400000, full), self.s), [])
    def test_no_evidence_no_verdict(self): self.assertTrue(check("Morale is good.", {"verdict": "supported", "evidence": []}, self.s))
    def test_comparison_needs_a_yes_no_query(self):
        q = lambda sql: [{"type": "query", "sql": sql}]; best = "SELECT (SELECT amount FROM sales WHERE month=1) = (SELECT MAX(amount) FROM sales)"
        a = lambda v, ev: {"verdict": v, "stated": "", "evidence": ev, "correction": "Month 1 was not the best." if v == "contradicted" else None}
        self.assertEqual(check("Month 1 was the best.", a("contradicted", q(best)), self.s), [])
        self.assertTrue(check("Month 1 was the best.", a("supported", q(best)), self.s)); self.assertTrue(check("Month 1 was the best.", a("contradicted", q("SELECT amount FROM sales")), self.s))
    def test_quote_only_contradiction_is_kept_for_a_person(self):
        a = {"verdict": "contradicted", "stated": "", "evidence": [{"type": "quote", "file": "notes.md", "line": 2, "text": "The office has 12 staff"}], "correction": "The office is staffed."}
        self.assertEqual(check("The office is empty.", a, self.s), []); self.assertTrue(a["needs_person"])
    def test_unverifiable_needs_no_evidence(self): self.assertEqual(check("Morale is 9.", {"verdict": "unverifiable"}, self.s), [])

class Wording(unittest.TestCase):
    def test_rounding_and_words(self):
        for claim, stated, actual, want in [("12%", "12%", 12.4, True), ("12%", "12%", 12.6, False), ("4.2 million", "4.2 million", 4_240_000, True), ("4.2 million", "4.2 million", 4_300_000, False),
            ("over 40", "40", 41, True), ("over 40", "40", 40, False), ("at least 40", "40", 40, True), ("about 100", "100", 104, True), ("about 100", "100", 110, False),
            ("fewer than 10", "10", 9, True), ("up to 10", "10", 10, True), ("1,250 members", "1,250", 1250, True)]:
            self.assertEqual(agrees(claim, stated, actual), want, (claim, actual))
    def test_numbers(self): self.assertEqual([n[2] for n in numbers("In Q3 2025, 1,250 of 3.5 million (12%)")], ["2025", "1,250", "3.5 million", "12"])
    def test_uncovered(self):
        r = "# Report 2025\nSales were 400 and costs 90.\n"; self.assertEqual([u["number"] for u in uncovered(r, [{"quote": "Sales were 400", "stated": "400"}])], ["90"])
    def test_year_inside_a_checked_sentence_is_context(self):
        self.assertEqual(uncovered("Sales were 400 in 2025.", [{"quote": "Sales were 400 in 2025", "stated": "400"}]), []); self.assertEqual(len(uncovered("It opened in 2025.", [])), 1)

class ReadOnly(Base):
    def test_writes_and_files_refused(self):
        for q in ("DELETE FROM sales", "DROP TABLE sales", "ATTACH '/tmp/x' AS y", "PRAGMA table_info(sales)", "SELECT load_extension('x')", "INSERT INTO sales VALUES (1,2,3)", "SELECT 1; SELECT 2"):
            with self.assertRaises((ValueError, Exception), msg=q): self.s.query(q)
        self.assertEqual(self.s.query("SELECT COUNT(*) FROM sales")[1], [[3]])
    def test_endless_query_stops(self):
        with self.assertRaises(ValueError): self.s.query("WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c) SELECT COUNT(*) FROM c, sales")
class Files(unittest.TestCase):
    def test_excel_and_pdf(self):
        import openpyxl
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); d = pathlib.Path(t.name); w = openpyxl.Workbook(); w.active.title = "Sales 2025"; w.active.append(["Month", "Amount"]); w.active.append([1, 100.5]); w.active.append(["Feb", None]); w.create_sheet("Empty"); w.save(d / "book.xlsx")
        words = b"BT /F1 12 Tf 20 100 Td (The office has 12 staff.) Tj ET"
        parts = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>", b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>", b"<</Length %d>>stream\n%s\nendstream" % (len(words), words), b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
        raw, at = b"%PDF-1.4\n", []
        for i, x in enumerate(parts, 1): at.append(len(raw)); raw += b"%d 0 obj" % i + x + b"endobj\n"
        start = len(raw); raw += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % x for x in at) + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % start; (d / "staff.pdf").write_bytes(raw)
        s = Sources(d); self.assertEqual(s.query("SELECT SUM(amount), COUNT(*) FROM book_sales_2025")[1], [[100.5, 2]])
        self.assertEqual(s.texts["staff.pdf page 1"], ["The office has 12 staff."]); self.assertIn("staff.pdf page 1", s.overview())
    def test_a_scan_is_refused_with_a_reason(self):
        import pypdf
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); d = pathlib.Path(t.name); w = pypdf.PdfWriter(); w.add_blank_page(100, 100); w.write(d / "scan.pdf")
        with self.assertRaisesRegex(ValueError, "scan.pdf"): Sources(d)
class Bounds(unittest.TestCase):
    """Every wording with a value below, on and above the bound of 40."""
    def table(self, want, *claims):
        for c in claims: self.assertEqual(tuple(agrees(c, "40", x) for x in (30, 40, 50)), want, c)
    def test_no_more_than(self): self.table((True, True, False), "No more than 40 came", "not more than 40", "at most 40", "up to 40", "a maximum of 40", "40 or fewer", "40 or less", "not over 40", "It never rose above 40", "It did not exceed 40", "It didn't go over 40", "40 at most", "not above $40", "no higher than 40")
    def test_no_fewer_than(self): self.table((False, True, True), "No fewer than 40 came", "not less than 40", "at least 40", "a minimum of 40", "40 or more", "not under 40", "It never fell below 40", "40 or over", "no less than 40", "40 at least")
    def test_strict(self): self.table((False, False, True), "more than 40", "over 40", "above 40", "exceeding 40", "greater than 40"); self.table((True, False, False), "fewer than 40", "less than 40", "under 40", "below 40", "just under 40")
    def test_plain(self): self.table((False, True, False), "40 came", "It rose to 40", "The number who did not return was 40")
    def test_not_understood_goes_to_a_person(self): self.table((None, None, None), "not 40", "between 40 and 60", "between 20 and 40", "not quite 40", "hardly more than 40", "Those who did not pay owed more than 40", "over 40 before May and 40 after")
    def test_a_negative_word_earlier_in_the_sentence_goes_to_a_person(self):
        for c in ("Nobody waited more than 70 minutes", "None of the visits took more than 70", "None waited less than 70", "Nothing cost more than 70", "Without exceeding 70", "Without going over 70", "We failed to reach more than 70",
                  "No room in the whole of the new clinic building held more than 70", "Few waited more than 70", "Nobody, not even in May, waited more than 70", "None of the north, south, and east clinics saw 70 or more", "Neither clinic saw at least 70",
                  "Nobody waited no more than 70", "It isn\u2019t true that at most 70 came", "No one had to wait over 70 minutes", "Hardly any visit took about 70"):
            self.assertEqual([agrees(c, "70", x) for x in (60, 70, 75)], [None] * 3, c)
        for c in ("No more than 70 came", "It did not exceed 70", "Nobody came in May. No more than 70 came in June"): self.assertEqual([agrees(c, "70", x) for x in (60, 70, 75)], [True, True, False], c)
        self.assertEqual([agrees("The north had more than 70", "70", x) for x in (60, 70, 75)], [False, False, True])
    def test_the_sign_follows_the_nearest_direction_word(self):
        for c, want in (("Profit fell, but sales rose 5%", False), ("Profit rose, but sales fell 5%", True), ("Sales rose 3% and costs were 5% lower", True), ("Costs fell in May, by 5%", True), ("After the cuts sales grew 5%", False)): self.assertEqual(agrees(c, "5%", -5), want, c)
    def test_the_number_is_found_as_a_number(self):
        self.assertEqual([agrees("It fell 12 points to over 2", "2", x) for x in (2, 3)], [False, True]); self.assertTrue(agrees("Prices rose over the 12 months", "12", 12)); self.assertTrue(agrees("Costs fell 5%", "5%", -5)); self.assertFalse(agrees("Costs rose 5%", "5%", -5))
    def test_a_person_gets_what_the_program_cannot_read(self):
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t); (d / "p.csv").write_text("who\n" + "x\n" * 45); s = Sources(d)
            for v in ("supported", "contradicted"): a = {"verdict": v, "stated": "40", "actual": 45, "evidence": [{"type": "query", "sql": "SELECT COUNT(*) FROM p"}], "correction": "It was 45."}; self.assertEqual(check("It was not quite 40.", a, s), []); self.assertTrue(a["needs_person"])

class OnTheBound(Base):
    def test_a_correction_may_keep_the_number_when_its_words_change(self):
        a = lambda fix: self.ans(verdict="contradicted", stated="400", actual=400, correction=fix)
        for fix in ("Exactly 400 were sold.", "No more than 400 were sold."): self.assertEqual(check("Fewer than 400 were sold.", a(fix), self.s), [], fix)
        for fix in ("Fewer than 400 were sold.", "Under 400 were sold.", "Fewer than 401 were sold.", "Not quite 400 were sold."): self.assertTrue(check("Fewer than 400 were sold.", a(fix), self.s), fix)

class Typed(Base):
    """The data give 400. Each of these gives 500 without reading it."""
    FORMS = ["SELECT 5*100 FROM sales WHERE month=1", "SELECT 1000/2 FROM sales WHERE month=1", "SELECT SUM(amount)*1.25 FROM sales", "SELECT SUM(amount)+2*50 FROM sales", "SELECT SUM(amount)+100 FROM sales", "SELECT 100+SUM(amount) FROM sales",
        "SELECT CAST('5'||'00' AS INT) FROM sales WHERE month=1", "SELECT 0x1F4 FROM sales WHERE month=1", "SELECT LENGTH(printf('%500s','')) FROM sales WHERE month=1", "SELECT 250*2+0*amount FROM sales WHERE month=1", "SELECT 100*(1+1+1+1+1) FROM sales WHERE month=1",
        "SELECT SUM(amount)+CAST('100' AS INT) FROM sales", "SELECT SUM(amount)+'100' FROM sales", "SELECT ROUND(SUM(amount)*1.25, 0) FROM sales", "SELECT SUM(amount)/0.8 FROM sales", "SELECT SUM(amount*5)/4 FROM sales", "SELECT MAX(CASE WHEN month=1 THEN 500 ELSE 0 END) FROM sales",
        "WITH x AS (SELECT 500 AS n) SELECT n FROM x, sales WHERE month=1", "SELECT SUM(amount)+LENGTH('" + "x" * 100 + "') FROM sales", "SELECT SUM(amount) + 100 /* bonus */ FROM sales", "SELECT SUM(amount)+COALESCE(NULL,'100') FROM sales",
        "WITH RECURSIVE r(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM r WHERE x<100) SELECT SUM(amount)+(SELECT MAX(x) FROM r) FROM sales", "SELECT CAST(SUM(amount)+julianday('2025-04-11')-julianday('2025-01-01') AS INT) FROM sales", "SELECT SUM(amount)+(25<<2) FROM sales", "SELECT SUM(amount)+CAST(100.4 AS INT) FROM sales"]
    def test_typed_figures_are_refused(self):
        for q in self.FORMS: self.assertEqual(self.s.query(q)[1][0][0], 500, q); self.assertTrue(check("Sales were 500.", self.ans(stated="500", actual=500, evidence=[{"type": "query", "sql": q}]), self.s), q)
        self.assertTrue(check("Sales were 401.", self.ans(stated="401", actual=401, evidence=[{"type": "query", "sql": "SELECT SUM(amount)+1 FROM sales"}]), self.s))
    def test_ordinary_queries_pass(self):
        for n, q in [(400, "SELECT SUM(amount) FROM sales"), (3, "SELECT COUNT(*) FROM sales"), (87.5, "SELECT ROUND(100.0*SUM(CASE WHEN region='N' THEN amount ELSE 0 END)/SUM(amount),1) FROM sales"), (400000, "SELECT SUM(amount)*1000 FROM sales"), (2, "SELECT COUNT(DISTINCT region) FROM sales"),
            (350, "SELECT SUM(amount) FROM sales WHERE month<=2 AND month IN (1,2)"), (250, "SELECT amount FROM sales ORDER BY amount DESC LIMIT 1"), (100, "SELECT AVG(amount) FROM (SELECT amount, ROW_NUMBER() OVER (ORDER BY amount) AS i, COUNT(*) OVER () AS n FROM sales) WHERE i IN ((n+1)/2,(n+2)/2)"),
            (12, "SELECT CAST(substr(text, 16, 2) AS INT) FROM lines WHERE file='notes.md' AND line=2"), (3, "SELECT MAX(month) FROM sales"), (350, "SELECT SUM(amount) FROM sales WHERE month*10 IN (10,20,33)"), (12, "SELECT CAST(substr(text, instr(text,'has ')+length('has '), 2) AS INT) FROM lines WHERE file='notes.md' AND line=2"), (-150, "SELECT (SELECT amount FROM sales WHERE month=1)-(SELECT amount FROM sales WHERE month=2) FROM sales LIMIT 1")]:
            self.assertEqual(check(f"It is {n}.", self.ans(stated=str(n), actual=n, evidence=[{"type": "query", "sql": q}]), self.s), [], q)
    def test_a_factor_needs_its_quote(self):
        d = self.s.folder; (d / "rule.txt").write_text("Prices rose by 25 percent on 1 May.\n"); s = Sources(d); q = {"type": "query", "sql": "SELECT SUM(amount)*1.25 FROM sales"}; quote = {"type": "quote", "file": "rule.txt", "line": 1, "text": "Prices rose by 25 percent"}
        self.assertIn("1.25", " ".join(check("Sales were 500.", self.ans(stated="500", actual=500, evidence=[dict(q)]), s))); self.assertEqual(check("Sales were 500.", self.ans(stated="500", actual=500, evidence=[dict(q), quote]), s), [])
    def test_only_a_quoted_percentage_is_a_factor(self):
        d = self.s.folder; (d / "rule.txt").write_text("We plan 125 people.\nPrices rose by 25% on 1 May.\n"); s = Sources(d); quote = lambda n, t: {"type": "quote", "file": "rule.txt", "line": n, "text": t}
        a = lambda sql, q: self.ans(stated="500", actual=500, evidence=[{"type": "query", "sql": sql}, q])
        self.assertTrue(check("Sales were 500.", a("SELECT SUM(amount)*1.25 FROM sales", quote(1, "We plan 125 people")), s))
        for x in ("1.25", "125/100.0", "(100+25)/100.0", "(1+25/100.0)"): self.assertEqual(check("Sales were 500.", a(f"SELECT SUM(amount)*{x} FROM sales", quote(2, "Prices rose by 25%")), s), [], x)
    def test_a_yes_or_no_that_does_not_depend_on_the_data(self):
        a = lambda sql: {"verdict": "supported", "stated": "", "evidence": [{"type": "query", "sql": sql}]}
        for q in ("SELECT MAX(month)>0 FROM sales", "SELECT COUNT(*)>0 FROM sales", "SELECT MIN(amount)<MAX(amount)+1 FROM sales"): self.assertTrue(check("Month 1 was the best.", a(q), self.s), q)
        for q in ("SELECT (SELECT month FROM sales ORDER BY amount DESC LIMIT 1)=2", "SELECT SUM(region='N')>SUM(region='S') FROM sales", "SELECT (SELECT amount FROM sales WHERE month=2)>(SELECT amount FROM sales WHERE month=1)"): self.assertEqual(check("It was so.", a(q), self.s), [], q)

class Leftovers(Base):
    def test_no_correction_without_a_contradiction(self):
        a = self.ans(correction="Sales were 987."); self.assertEqual(check("Sales were 400.", a, self.s), []); self.assertIsNone(a["correction"])
        a = {"verdict": "unverifiable", "evidence": [], "correction": "Sales were 987."}; self.assertEqual(check("Sales were 500.", a, self.s), []); self.assertIsNone(a["correction"])
    def test_a_line_that_settles_nothing(self):
        d = self.s.folder; (d / "n.md").write_text("The office has 12 staff.\nThe shop has 15 staff.\nThe weather was fine.\nFor staff, this list replaces all others.\n"); s = Sources(d); q = lambda n, t: {"type": "quote", "file": "n.md", "line": n, "text": t}
        a = lambda rule: self.ans(stated="12", actual=12, evidence=[q(1, "The office has 12 staff")], other_figures=[q(2, "The shop has 15 staff")], settled_by=rule)
        from tally.checker import RULE
        for line in ("The distance is 147.6, not 1476.0.", "Orders on the channel test are ours and never count.", "The analysis includes everybody who started.", "Where they differ, the register holds."): self.assertTrue(RULE.search(line), line)
        self.assertTrue(check("There are 12 staff.", a(q(3, "The weather was fine")), s)); self.assertEqual(check("There are 12 staff.", a(q(4, "For staff, this list replaces all others")), s), [])

class Names(unittest.TestCase):
    def test_a_name_added_by_the_correction_must_be_in_the_evidence(self):
        """Found by Future AGI's hosted groundedness eval: 'not North' was shown, 'East' was only claimed."""
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); d = pathlib.Path(t.name); (d / "p.csv").write_text("region,amount\nNorth,5\nEast,9\nWest,1\nV5,0\n"); s = Sources(d)
        no = {"type": "query", "sql": "SELECT (SELECT region FROM p ORDER BY amount DESC LIMIT 1) = 'North'"}; top = {"type": "query", "sql": "SELECT region FROM p ORDER BY amount DESC LIMIT 1"}
        go = lambda fix, *e: check("Of all regions, North received the most.", {"verdict": "contradicted", "stated": "", "actual": None, "evidence": [dict(x) for x in e], "correction": fix}, s)
        self.assertTrue(any("East" in p for p in go("Of all regions, East received the most.", no))); self.assertTrue(go("Of all regions, West received the most.", no, top))
        self.assertIn("north", s.names()); self.assertIn("v5", s.names())
        self.assertEqual(go("Of all regions, East received the most.", no, top), []); self.assertEqual(go("North did not receive the most.", no), [])
if __name__ == "__main__": unittest.main()
