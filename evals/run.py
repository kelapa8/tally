"""Score Tally on reports with known errors. python evals/run.py [--case asean] [--plain] [--workers 4]
--plain switches off the evidence checker and the second reader, to show what the model alone would have published."""
import argparse, json, os, pathlib, sys, time, warnings
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from tally.agent import Tally, parse
from tally.checker import NUMBER, numbers
from tally.llm import Model
from tally.sources import Sources

def grade(truth, result):
    """One row per labelled number: right, asked (a person decides), alarm (true claim called false), MISSED or MISSING."""
    rows = []; digits = lambda text: NUMBER.search(text or "") and NUMBER.search(text).group().replace(",", "")  # "5.793 million" is the figure 5.793
    for stated, label, *_ in truth:
        want = digits(stated) if numbers(stated) else None
        hit = [c for c in result["claims"] if (digits(c.get("stated")) == want if want else not c.get("stated") and stated in c["quote"])]
        if not hit: rows.append((stated, label, "not covered" if want and any(digits(u["number"]) == want for u in result["not_covered"]) else "MISSING")); continue
        c = hit[0]; v = c["verdict"] if c["status"] == "checked" else "ask"
        rows.append((stated, label, "asked" if v == "ask" and label != "unknown" else "right" if (label, v) in (("true", "supported"), ("false", "contradicted"), ("unknown", "ask")) else "alarm" if label == "true" else "MISSED"))
    return rows

ONESHOT = """Fact check this report against the files. For every sentence that states a number or a ranking say whether the files support it.
Reply with JSON only: [{{"quote": "the sentence, copied exactly", "stated": "the number, copied exactly, or empty for a ranking", "verdict": "supported" | "contradicted" | "unverifiable"}}]
<files>
{files}
</files>
<report>
{report}
</report>"""

def oneshot(model, folder, report):
    """What people do today: paste everything into a chat and ask."""
    src = Sources(folder); row = lambda r: ",".join("" if c is None else str(c) for c in r)  # Excel and PDF as text, complete
    files = "\n".join([f"--- {file}\n" + "\n".join(map(row, [head, *rows])) for file, head, rows in src.tables.values()] + [f"--- {file}\n" + "\n".join(lines) for file, lines in src.texts.items()]); rows = parse(model(ONESHOT.format(files=files, report=report)))
    return {"claims": [{**r, "status": "ask" if r["verdict"] == "unverifiable" else "checked", "evidence": [], "caught": []} for r in rows], "not_covered": []}

def words(answer): return " ".join(e["text"] if e["type"] == "quote" else f"{e.get('sql') or e.get('expr')} = {e.get('result')}" for e in answer["evidence"])

def faithfulness(result):
    """Future AGI's ai-evaluation metric on every published sentence, against its repeated evidence."""
    warnings.filterwarnings("ignore"); from fi.evals import evaluate
    out = []
    for c in result["claims"]:
        if c["status"] != "checked": continue
        ctx = words(c); r = evaluate("faithfulness", output=c.get("correction") or c["quote"], context=ctx)
        out.append({"claim": c["quote"], "score": r.score, "passed": r.passed})
    return out

if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("--case"); p.add_argument("--tag", default="now", help="a name for this version of the code"); p.add_argument("--plain", action="store_true"); p.add_argument("--oneshot", action="store_true"); p.add_argument("--workers", type=int, default=4); a = p.parse_args(); all_rows = []; mode = "oneshot" if a.oneshot else "plain" if a.plain else "full"
    for case in [a.case] if a.case else sorted(d.name for d in (ROOT / "evals/cases").iterdir() if d.is_dir()):
        d = ROOT / "evals/cases" / case; t = time.time(); out = ROOT / "runs" / f"eval-{case}-{Model().name}-{mode}-{a.tag}-{time.strftime('%m%d%H%M%S')}-{os.getpid()}"
        if a.oneshot: out.mkdir(parents=True); r = oneshot(Model(), d / "evidence", (d / "report.md").read_text()); (out / "result.json").write_text(json.dumps(r, indent=1))
        else: r = Tally(Model(), Sources(d / "evidence"), out, checker=not a.plain, reviewer=not a.plain, workers=a.workers).run((d / "report.md").read_text())
        rows = grade(json.loads((d / "truth.json").read_text()), r); all_rows += rows; score = {k: sum(x[2] == k for x in rows) for k in ("right", "asked", "alarm", "MISSED", "not covered", "MISSING")}
        (out / "eval.json").write_text(json.dumps({"case": case, "tag": a.tag, "mode": mode, "seconds": round(time.time() - t), "model": Model().name, "score": score, "rows": rows, "future_agi_faithfulness": [] if a.oneshot else faithfulness(r)}, indent=1))
        print(case, mode, score, f"{time.time() - t:.0f}s", out.name)
        for x in rows:
            if x[2] != "right": print("   ", *x)
