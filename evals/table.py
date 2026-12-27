"""One table over saved runs, graded again from their answers. python evals/table.py runs/eval-*"""
import collections, json, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT), str(ROOT / "evals")]
from run import grade
KEYS = ("right", "asked", "alarm", "MISSED", "not covered", "MISSING")
if __name__ == "__main__":
    total = collections.defaultdict(collections.Counter); wrong = collections.Counter()
    for f in sys.argv[1:]:
        d = pathlib.Path(f)
        if not (d / "eval.json").exists() or not (d / "result.json").exists(): continue
        e = json.loads((d / "eval.json").read_text()); r = json.loads((d / "result.json").read_text())
        rows = grade(json.loads((ROOT / "evals/cases" / e["case"] / "truth.json").read_text()), r); key = (e.get("tag", "first"), e["model"], e.get("mode") or ("plain" if e.get("plain") else "full"), e["case"])
        total[key].update(x[2] for x in rows); total[key]["runs"] += 1; total[key]["seconds"] += e.get("seconds", 0); total[key]["rejected"] += sum(len(c.get("caught", [])) for c in r["claims"])
        for x in rows:
            if x[2] != "right": wrong[(*key, x[0], x[1], x[2])] += 1
    for k, c in sorted(total.items()): print(*(f"{x:8}" for x in k), f"runs {c['runs']}", *(f"{n} {c[n]}" for n in KEYS), f"rejected {c['rejected']}", f"{c['seconds'] / c['runs']:.0f}s")
    for k, n in sorted(wrong.items()): print("   ", n, "x", *k)
