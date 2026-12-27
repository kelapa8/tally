"""Future AGI's hosted evals on finished runs, next to their traces in the project "tally".
Every wrong claim Tally corrected gives two sentences with the same repeated evidence: the correction, which should pass, and the report's own sentence, which should not.
Sends those sentences and their evidence to Future AGI. python evals/hosted.py runs/eval-relief-... [--metric groundedness] [--model turing_flash] [--max 24]"""
import argparse, json, os, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT), str(ROOT / "evals")]
from run import words

def pairs(result):
    """[(what was measured, sentence, evidence, should it pass)]"""
    rows = [c for c in result["claims"] if c["status"] == "checked" and c["verdict"] == "contradicted"]
    return [(c.get("needs") or c["quote"], text, words(c), good) for c in rows for text, good in ((c["correction"], True), (c["quote"], False))]

def accepted(output):
    """A hosted eval answers with a word, a list with one word, or a score from 0 to 1. None when it gives no answer."""
    if isinstance(output, (list, tuple)) and len(output) == 1: output = output[0]
    if isinstance(output, bool): return output
    if isinstance(output, (int, float)): return output >= .5
    return {"pass": True, "passed": True, "fail": False, "failed": False}.get(str(output).strip().lower())

def main(folders, metric, model, limit):
    from fi.evals import Evaluator
    from fi_instrumentation import register
    from fi_instrumentation.fi_types import ProjectType
    items = [(pathlib.Path(f).name, *p) for f in folders for p in pairs(json.loads((pathlib.Path(f) / "result.json").read_text()))][:limit]
    provider = register(project_name="tally", project_type=ProjectType.OBSERVE, set_global_tracer_provider=True, verbose=False); tracer = provider.get_tracer("tally evals"); ev = Evaluator(); out = []
    with tracer.start_as_current_span("eval set") as root:
        root.set_attribute("gen_ai.span.kind", "CHAIN")
        for run, needs, text, context, good in items:
            with tracer.start_as_current_span("should pass" if good else "should fail") as s:
                for k, v in {"gen_ai.span.kind": "EVALUATOR", "input.value": context, "output.value": text}.items(): s.set_attribute(k, v)
                got = ev.evaluate(eval_templates=metric, inputs={"output": text, "context": context, "input": needs}, model_name=model, custom_eval_name=metric, trace_eval=True).eval_results
                r = got[0] if got else None; says = accepted(r.output) if r else None; s.set_attribute("tally.expected", good); s.set_attribute("tally.eval_accepts", str(says)); s.update_name(f"{'should pass' if good else 'should fail'}: {'no answer' if says is None else 'passed' if says else 'failed'}")
            out.append({"run": run, "sentence": text, "evidence": context, "expected": good, "accepts": says, "output": r and r.output, "reason": r and r.reason}); print("agrees   " if says == good else "no answer" if says is None else "DIFFERS  ", "should pass" if good else "should fail", "|", text, "|", "" if says == good or not r else r.reason)
        root.set_attribute("input.value", f"{metric} on {len(out)} sentences, each with its repeated evidence"); root.set_attribute("output.value", f"{metric} agrees with the answer on {sum(x['accepts'] == x['expected'] for x in out)} of {len(out)}")
    provider.force_flush(); provider.shutdown(); return out

if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("runs", nargs="+"); p.add_argument("--metric", default="groundedness"); p.add_argument("--model", default="turing_flash"); p.add_argument("--max", type=int, default=24); a = p.parse_args()
    if not (os.environ.get("FI_API_KEY") and os.environ.get("FI_SECRET_KEY")): sys.exit("Set FI_API_KEY and FI_SECRET_KEY first")
    out = main(a.runs, a.metric, a.model, a.max); (ROOT / "runs" / f"hosted-{a.metric}.json").write_text(json.dumps(out, indent=1))
    print(f"{a.metric} on {a.model}: agrees on {sum(x['accepts'] == x['expected'] for x in out)} of {len(out)}, no answer on {sum(x['accepts'] is None for x in out)}")
