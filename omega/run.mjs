// The order of work of Tally as an Omega workflow. Omega decides what runs next, how many claims run side by side,
// whether an objection goes back to the agent, and where a stopped run goes on. The steps themselves run in Python:
// each one is a line on stdout, {"id", "step", "n"}, answered by a line on stdin, {"id", "value"}.
import { readFileSync, renameSync, writeFileSync } from "node:fs";
import { createInterface } from "node:readline";
import { AgentWorkflowRunner, OmegaRuntime, ToolRegistry, defineWorkflow, inputStep, mapStep, outputStep, tool, toolStep, workflowEdge } from "@future-agi/omega-core";

const waiting = new Map(), started = [];
let begin, next = 0;
const first = new Promise((resolve) => (begin = resolve));
const say = (line) => process.stdout.write(JSON.stringify(line) + "\n");
const lines = createInterface({ input: process.stdin });
lines.on("line", (text) => {
  const d = JSON.parse(text);
  if (d.start) return begin(d.start);
  waiting.get(d.id)(d.value); waiting.delete(d.id);
});
lines.on("close", () => process.exit(3)); // Tally is gone, so nobody is left to do the work

const python = (step, n) => new Promise((resolve) => { started.push(step); waiting.set(++next, resolve); say({ id: next, step, n }); });
const tools = new ToolRegistry();
const step = (name, description, inputSchema = {}) =>
  tools.register(tool({ name, description, inputSchema, annotations: { readOnly: true }, execute: ({ n }) => python(name, n) }));
step("plan", "List every checkable claim of the report");
step("claim", "Investigate one claim and have its evidence repeated", { n: "number" });
step("second", "A second reader looks at all evidence");
step("again", "Investigate one claim again after an objection", { n: "number" });
step("third", "The second reader looks at the new answers");
step("finish", "Repeat what is missing and write the result");

const each = (name) => defineWorkflow({ id: `one-${name}`, name: `One ${name}`, steps: [inputStep(), toolStep(name, name, { arguments: { n: "{{input.n}}" } })] });
const graph = (workers) => defineWorkflow({
  id: "tally", name: "Tally",
  steps: [
    inputStep(), toolStep("plan", "plan"),
    mapStep("claims", each("claim"), { inputFrom: "nodes.plan.content.claims", maxConcurrency: workers }),
    toolStep("second", "second"),
    mapStep("objections", each("again"), { inputFrom: "nodes.second.content.doubt", maxConcurrency: workers }),
    toolStep("third", "third"), toolStep("finish", "finish"), outputStep("done")
  ],
  edges: [
    workflowEdge("input", "plan"), workflowEdge("plan", "claims"), workflowEdge("claims", "second"),
    workflowEdge("second", "objections", { condition: { path: "output.content.objected", equals: true } }),
    workflowEdge("second", "finish", { fallback: true }),
    workflowEdge("objections", "third"), workflowEdge("third", "finish"), workflowEdge("finish", "done")
  ]
}).workflow;

const { run, place, workers, resume } = await first;
const workflow = graph(workers), input = {};
const onEvent = (e) => {
  if (e.kind !== "workflow.checkpointed") return;
  writeFileSync(place + ".new", JSON.stringify({ run, checkpoint: e.checkpoint })); renameSync(place + ".new", place);
};
const runner = () => new AgentWorkflowRunner({ runtime: new OmegaRuntime({ tools }), onEvent });

/** The place where this run stopped, or nothing. Without it Omega starts at the top; the saved answers make that free. */
function stopped() {
  if (!resume) return;
  try {
    const d = JSON.parse(readFileSync(place, "utf8"));
    if (d.run === run && d.checkpoint.phase !== "finished" && d.checkpoint.nextNodeIds.length) return d.checkpoint;
  } catch { /* missing or damaged */ }
}

let out; const checkpoint = stopped();
if (checkpoint) {
  try { out = await runner().resume(workflow, { input }, { checkpoint }); } catch { /* not a checkpoint of this workflow */ }
  if (out?.status !== "succeeded" && !started.length) out = undefined;
}
out ??= await runner().run(workflow, { input });
say({ status: out.status, error: out.status === "succeeded" ? null : JSON.stringify(out.error ?? out.steps?.at(-1)?.error ?? null) });
process.stdout.write("", () => process.exit(0));
