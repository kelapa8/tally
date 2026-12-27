"""Future AGI's hosted evals on finished runs, as an eval task of the project "tally": the scores stand in the Evals tab of each trace.
Every wrong claim Tally corrected gives two sentences with the same repeated evidence: the correction, which should pass, and the report's own sentence, which should not.
Which is which stays on this computer; the evaluator never sees it. Sends the sentences and their evidence to Future AGI.
python evals/hosted.py runs/eval-relief-... [--metric groundedness] [--model turing_flash] [--max 24]"""
import argparse, datetime as dt, json, os, pathlib, sys, time, uuid
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT), str(ROOT / "evals")]
from run import words
MAPPING = {"output": "output.value", "context": "input.value", "input": "tally.needs"}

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

def api(method, path, **k):
    import requests
    r = requests.request(method, os.environ.get("FI_BASE_URL", "https://api.futureagi.com").rstrip("/") + path, headers={"X-Api-Key": os.environ["FI_API_KEY"], "X-Secret-Key": os.environ["FI_SECRET_KEY"]}, timeout=60, **k)
    if not r.ok: raise RuntimeError(f"Future AGI refused {path}: {r.status_code} {r.text[:300]}")
    d = r.json(); return d.get("result", d) if isinstance(d, dict) else d  # some answers come without the wrapper

def config(project, metric, model):
    """The project's eval config for this metric; made once, then used again."""
    name = f"tally {metric} {model}"
    for c in api("GET", "/tracer/custom-eval-config/list_custom_eval_configs/", params={"project_id": project}):
        if c.get("name") == name and c.get("mapping") == MAPPING: return c["id"]
    template = next(t["id"] for t in api("GET", "/sdk/api/v1/get-evals/") if t["name"] == metric)
    return api("POST", "/tracer/custom-eval-config/", json={"eval_template": template, "name": name, "project": project, "mapping": MAPPING, "model": model})["id"]

def scores(trace):
    """{span: its newest completed score}. An eval that the service could not complete is left out and counts as no answer."""
    return {c["observation_span"]["id"]: x for c in api("GET", f"/tracer/trace/{trace}/")["observation_spans"][0]["children"] for x in c["eval_scores"] if x["status"] == "completed"}

def main(folders, metric, model, limit, project=None, wait=10):
    from fi_instrumentation import register
    from fi_instrumentation.fi_types import ProjectType
    items = [(pathlib.Path(f).name, *p) for f in folders for p in pairs(json.loads((pathlib.Path(f) / "result.json").read_text()))][:limit]
    provider = register(project_name="tally", project_type=ProjectType.OBSERVE, set_global_tracer_provider=True, verbose=False); tracer = provider.get_tracer("tally evals"); ids = []; now = lambda s: (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=s)).strftime("%Y-%m-%dT%H:%M:%SZ"); start = now(-2)
    with tracer.start_as_current_span("eval set") as root:
        trace = str(uuid.UUID(int=root.get_span_context().trace_id))
        for k, v in {"gen_ai.span.kind": "CHAIN", "input.value": f"{len(items)} sentences, each with its repeated evidence", "output.value": f"{metric} scores each sentence: see Evals"}.items(): root.set_attribute(k, v)
        for run, needs, text, context, _ in items:
            with tracer.start_as_current_span("sentence") as s:
                for k, v in {"gen_ai.span.kind": "EVALUATOR", "input.value": context, "output.value": text, "tally.needs": needs}.items(): s.set_attribute(k, v)
                ids.append(format(s.get_span_context().span_id, "016x"))
    provider.force_flush(); provider.shutdown(); time.sleep(wait)
    project = project or next(p["id"] for p in api("GET", "/tracer/project/list_projects/", params={"project_type": "observe"})["table"] if p["name"] == "tally")
    task = api("POST", "/tracer/eval-task/", json={"project": project, "name": f"{metric} {start}", "evals": [config(project, metric, model)], "sampling_rate": 100, "run_type": "historical", "row_type": "spans", "spans_limit": len(items),
                                                  "filters": {"project_id": project, "observation_type": ["evaluator"], "date_range": [start, now(1)]}})["id"]
    for _ in range(60):
        state = api("GET", f"/tracer/eval-task/{task}/")
        if state["status"] in ("completed", "failed"): break
        time.sleep(min(wait, 5))
    print(f"eval task {task}: {state['status']}, {state.get('progress')}; trace {trace}"); time.sleep(min(wait, 3))
    rows = scores(trace); out = []
    for span, (run, needs, text, context, good) in zip(ids, items):
        r = rows.get(span, {}); says = accepted(r.get("result")); out.append({"run": run, "trace": trace, "span": span, "sentence": text, "evidence": context, "expected": good, "accepts": says, "reason": r.get("explanation")})
        print("agrees   " if says == good else "no answer" if says is None else "DIFFERS  ", "should pass" if good else "should fail", "|", text, "|", "" if says == good else r.get("explanation"))
    return out

if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("runs", nargs="+"); p.add_argument("--metric", default="groundedness"); p.add_argument("--model", default="turing_flash"); p.add_argument("--max", type=int, default=24); a = p.parse_args()
    if not (os.environ.get("FI_API_KEY") and os.environ.get("FI_SECRET_KEY")): sys.exit("Set FI_API_KEY and FI_SECRET_KEY first")
    out = main(a.runs, a.metric, a.model, a.max); (ROOT / "runs" / f"hosted-{a.metric}.json").write_text(json.dumps(out, indent=1))
    n = lambda good, says: sum(x["expected"] is good and x["accepts"] is says for x in out); print(f"right sentence accepted {n(True, True)}, refused {n(True, False)}; wrong sentence refused {n(False, False)}, accepted {n(False, True)}")
    print(f"{a.metric} on {a.model}: agrees on {sum(x['accepts'] == x['expected'] for x in out)} of {len(out)}, no answer on {sum(x['accepts'] is None for x in out)}")
