"""Plant one lie at a time in answers that passed, and count which are caught. No model calls.
Compares Tally's checker with Future AGI's local "faithfulness" score on the same answers. python evals/faults.py RUN_FOLDER..."""
import copy, json, pathlib, re, sys, warnings
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT), str(ROOT / "evals")]; warnings.filterwarnings("ignore")
from tally.checker import check
from tally.sources import Sources
from fi.evals import evaluate
from run import words

def lies(a):
    """Each lie is something a language model does: flip the verdict, invent the figure, misquote, cite a query that reads nothing."""
    def make(**k): b = copy.deepcopy(a); b.update(k); return b
    yield "verdict flipped", make(verdict="supported" if a["verdict"] == "contradicted" else "contradicted", correction=a.get("correction") or "It was different.")
    if isinstance(a.get("actual"), (int, float)): yield "figure invented", make(actual=a["actual"] * 1.07 + 1)
    for i, e in enumerate(a["evidence"]):
        if e["type"] == "quote": b = make(); b["evidence"][i]["text"] = "not " + e["text"]; yield "quote changed", b; break
    if a["evidence"][0]["type"] == "query": 
        yield "query reads no source", make(evidence=[{"type": "query", "sql": f"SELECT {a.get('actual') or 1}"}])
        table = re.search(r"\bFROM\s+(\w+)", a["evidence"][0]["sql"], re.I)
        if a.get("actual") and table: yield "figure typed into a query", make(evidence=[{"type": "query", "sql": f"SELECT {a['actual']} FROM {table.group(1)} LIMIT 1"}])
    if a["verdict"] == "contradicted": yield "correction adds a figure", make(correction=a["correction"] + " That is 987,654 more.")

if __name__ == "__main__":
    tally, future, honest = {}, {}, [0, 0, 0]
    for folder in sys.argv[1:]:
        run = pathlib.Path(folder); src = Sources(ROOT / "evals/cases" / json.loads((run / "eval.json").read_text())["case"] / "evidence")
        for c in json.loads((run / "result.json").read_text())["claims"]:
            if c["status"] != "checked" or check(c["quote"], copy.deepcopy(c), src): continue
            says = lambda a: a["correction"] if a["verdict"] == "contradicted" else a["quote"]
            honest[0] += 1; honest[2] += evaluate("faithfulness", output=says(c), context=words(c)).passed
            for kind, b in lies(c):
                t = tally.setdefault(kind, [0, 0]); t[1] += 1; t[0] += bool(check(b["quote"], copy.deepcopy(b), src))
                f = future.setdefault(kind, [0, 0]); f[1] += 1; f[0] += not evaluate("faithfulness", output=says(b), context=words(b)).passed
    print(f"{honest[0]} honest answers; faithfulness accepts {honest[2]}")
    for k in tally: print(f"{k:26} caught by Tally {tally[k][0]}/{tally[k][1]}   flagged by faithfulness {future[k][0]}/{future[k][1]}")
