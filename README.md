# Tally

Tally checks every number in a report against the files it was written from. Each claim gets its evidence, a verdict and, when it is wrong, a correction that you approve or reject.

**Future AGI Hacks, problem 05: Research and knowledge work. Track 1: Best agent for a real job.** Annual reports, grant reports and board papers carry numbers that few people check again, because tracing each one back takes hours. The mistakes are ordinary: a duplicate row, a cancelled order, the calendar year in place of the fiscal year. Asking a chatbot is quick, but you get a verdict you cannot check.

[Watch the demo, under three minutes](https://kelapa8.github.io/tally/)

![A report with its claims marked, and the evidence for one wrong figure](screenshot.png)

## How it avoids hallucinating

The model proposes and a program without AI decides (`tally/checker.py`). Before you see a verdict, that program repeats the evidence:

- it runs the model's SQL again on your files, read only, and the figure must come out of it
- each number in the query is changed and the query is run again: a number that turns out to be part of the result was typed, not read, and the answer goes back. This is meant for mistakes, not for a determined forger (see Limits). Allowed are 0, 1, factors of 100, 1,000 or a million, common divisors such as 12 months, and a factor whose line is quoted (`tally/provenance.py`)
- the query is run on shuffled data too: an answer that never changes proves nothing
- a quote must stand on the exact line of the exact file or PDF page, and a sum may use only quoted numbers
- the verdict must follow from the figure, including rounding and words such as "over", "no more than", "at least" and "about"; wording the program does not understand ("between", "not quite") goes to you
- a comparison ("the most", "fell") needs a query that itself answers yes or no
- a correction may not contain a figure, or a name from the data, that is not in the evidence
- once the model reports that a source gives another figure, it must quote the line that says which one holds; without such a line the claim goes to you, whatever the verdict. The program does not look for a second figure by itself; the model and the second reader do

A refused answer goes back to the model with the reason, at most three times. A second reader, another model call that does not see the first one's reasoning, then asks whether the evidence measures the right thing. Its objections go back to the agent once. Whatever is still open goes to you, marked as open. Numbers that no claim covers are listed, so nothing is skipped in silence.

## What the agent does

1. **Plans**: splits the report into claims, one number each.
2. **Uses tools**: SQL over CSV and Excel, search over text and PDF, several steps per claim, claims in parallel.
3. **Gets checked**: by the program and the second reader, as above.
4. **Asks**: you approve or reject each correction. Nothing in the report changes without you.
5. **Remembers**: a definition you confirm ("active members are those with status active") applies to later reports.
6. **Survives a stop**: [Omega](https://github.com/future-agi/omega) runs the order of work, so a check that is killed halfway goes on where it was.

## How Omega runs the work

`omega/run.mjs` is an Omega workflow with these steps:

```text
plan -> claims (one child run per claim, side by side) -> second reader -> finish
                                                              |              ^
                                                              +-> objections -> second reader
```

Omega decides which step comes next, how many claims run at once, whether objections go back to the agent, and where a stopped run goes on. The steps run in Python (`tally/conductor.py` passes them over), so SQL, quotes and the checker are the same program as before. Two files belong to a run:

- `omega.json` is Omega's checkpoint, written after every claim. It holds the order of work and the numbers of the claims that met an objection, and no verdicts.
- `checkpoint.db` holds the model's answers. When Omega skips a step that was finished before the stop, Tally builds its result again from these answers and repeats the evidence. Writing "everything done" into Omega's file does not make a claim checked.

Omega runs as a process of its own, gets no keys and calls no model. If that process dies, the check stops and can be continued. If its file is lost or damaged, Omega starts at the top and the saved answers make that free. Without Omega, or with an older Node, the same steps run in the same order in Python; `result.json` says which of the two was used. `TALLY_ENGINE` (`omega`, `builtin`) chooses.

## Try it

You need Python 3.12 or later, Node 22.18 or later for Omega, and one model: the Claude Code command line (used when no key is set), `ANTHROPIC_API_KEY`, or `OPENAI_API_KEY` with an optional `OPENAI_BASE_URL` for any compatible server.

```sh
python3 -m venv env && env/bin/pip install -r requirements.txt
npm ci --prefix omega             # Omega, about 60 MB
env/bin/python web/server.py      # open http://127.0.0.1:8321
```

Pick an example, or paste a report and add its files (.csv, .xlsx, .pdf, .md, .txt). A check takes two to four minutes. The page is reachable from your own computer only; the model you choose does receive the report and the parts of the files it reads.

`TALLY_PROVIDER` (`claude-cli`, `anthropic`, `openai`) and `TALLY_MODEL` choose the model.

## When a check stops halfway

Every answer of the model is saved in `checkpoint.db` before it is used. If the program is killed, or the model does not answer for one claim, the page offers "Continue this check". In code: `Tally(...).run(report, resume=True)` with the same folder.

- **Nothing is marked as done.** The saved answers are played back and the program repeats every piece of evidence, so a claim is checked again by the program but not by the model. Only a call that was under way when the program died is asked again.
- **A model that does not answer costs one claim, not the run.** That claim says "Not checked" and goes to a person until you continue. A list of claims or a second opinion that cannot be read is asked for once more, and never kept.
- **It refuses to continue** when the report, a source file, the model, a setting, a confirmed definition or the program itself changed, when the checkpoint is damaged, or when another program is using the run.
- A new run in a folder that was used before keeps the earlier result as `result-before.json`. Its approvals do not count for the new run.
- The checkpoint holds the model's answers as plain text on your disk. Its checksums find damage. They do not stop somebody who rewrites the file on purpose; such an answer still has to pass the evidence check, but the second reader's opinion could be forged that way.

## Tracing and evals with Future AGI

Every run writes an OpenTelemetry trace with Future AGI's span kinds: the agent, each claim, each model call, each tool call, and each repeat of the evidence as a guardrail. The page shows it under "Every step the agent took". Set `FI_API_KEY` and `FI_SECRET_KEY` to send it to Future AGI as well; the trace contains your report and what was read from the files.

```sh
env/bin/python evals/run.py --case relief     # one report with known errors
env/bin/python evals/run.py --case relief --oneshot   # the same report pasted into a chat
env/bin/python evals/table.py runs/eval-*     # one table over all runs
env/bin/python evals/faults.py runs/eval-*    # plant lies in good answers, no model calls
env/bin/python evals/hosted.py runs/eval-relief-*   # an eval task in Future AGI, needs the two keys
```

## Results

Measured on 27 December 2026 on three reports made for this test (`shop`, `trial`, `fleet`: 37 claims, sources in Excel, PDF, CSV and text). They were committed before any model saw them; the agent got two small changes after that commit and before the first run, and none until these runs were done, and the wrong figures are the ones a hurried reader would get. "Pasted into a chat" gives the same model the report and the complete files in one prompt.

| | Model | Claims, all runs | Right | Sent to a person | True claim called wrong | Wrong or open claim passed |
|---|---|---|---|---|---|---|
| Tally | Haiku | 74 | 70 | 4 | 0 | 0 |
| Tally | Sonnet | 37 | 35 | 1 | 0 | 1 |
| Pasted into a chat | Haiku | 111 | 82 | 22 | 4 | 3 |
| Pasted into a chat | Sonnet | 74 | 70 | 2 | 0 | 2 |
| Tally without checker and second reader | Haiku | 37 | 37 | 0 | 0 | 0 |

- **The one that got through:** two documents give a different length for the same scale, 40 and 48 points. Sonnet chose the protocol, mentioned the other figure in its note, and marked the claim as matching. It should have gone to a person. This is fixed, see the next section.
- **On accuracy alone the checker did not show a gain here.** The agent's tools do most of that work: without the checker and the second reader, one run per report was right 37 times out of 37. What the checker adds is that you do not have to take the model's word for it.
- **Planted lies are caught.** We flipped verdicts, invented figures, changed quotes and typed figures into queries in 96 good answers from these runs. The checker refused 444 of 444, but every typed figure in that test had the same simple form. A review later found other forms that passed; see the next section.
- **Word overlap is not enough.** Future AGI's local `faithfulness` metric, without a language model behind it, accepted 10 of the same 96 good answers, because a number from a query shares few words with the sentence.

### After the test: sources that disagree

The claim that got through led to the rule about disagreeing sources. A new report about it (`harbour`, 9 claims, three open conflicts, frozen before any run) gave 9 of 9 right with Haiku and with Sonnet. The version from before the rule also got 9 of 9 there, so this is not a measured gain: once the model names a disagreement, it can no longer settle it by preference. We also ran the three reports above again with the version of that moment, once with each model: of 74 claims, 72 right, 2 sent to a person, none wrong, and Sonnet now hands over the 40 or 48 points. Planted lies: 403 of 403 refused. Those reports were no longer unseen by then, so the table above keeps the first results.

### After a review: typed figures and limits

An independent review of the published version, by another Claude session with its own scripts, found two serious errors:

- **"No more than 40" was read as "more than 40".** With 45 people the right answer was refused and the wrong one shown as checked. The words around a number are now read as limits, tested below, on and above the limit. A second review found that "nobody waited more than 70 minutes" was still read as "more than 70". Now any negative word earlier in the sentence, outside a phrase the program knows, sends the claim to a person.
- **A figure could still be typed**, as `5*100`, `1000/2` or `SUM(amount)*1.25`. The program now changes each number in the query and also runs the query on shuffled data. The planted lies have 16 kinds instead of 6, ten of them figures typed in another way or a yes/no query that is always the same: 806 of 806 refused in 63 good answers, 313 of 313 for the first six kinds.

A new report full of limits (`workshop`, 11 claims, frozen before any run) gave 30 of 33 right in three runs, 3 to a person, none wrong. Two of those three were our fault: when exactly 45 were measured, "exactly 45" was refused as a correction of "fewer than 45". After that repair: 21 of 22, 1 to a person. The three first reports, run again with both models: 71 of 74 right, 3 to a person, none wrong. `harbour` with Haiku: 8 of 9, 1 to a person. `relief`: 13 of 14 with 1 to a person in the first round, 14 of 14 in the next.

### Future AGI's hosted eval

`evals/hosted.py` sends two sentences for every figure Tally corrected: the correction, which should pass, and the report's own sentence, which should not. Both come with the same repeated evidence. An eval task of the Observe project scores them with `groundedness` on `turing_flash`, so every score and its reason stands in the Evals tab of the trace. Which sentence should pass stays on your computer; the evaluator never sees it.

| Reports | Sentences | Agrees with the answer key | Right sentence refused | Wrong sentence accepted | No answer from the service |
|---|---|---|---|---|---|
| `relief`, the example | 12 | 11 | 0 | 1 | 0 |
| `workshop`, `shop`, `trial`, `fleet`, new to the evaluator | 40 | 36 | 1 | 1 | 2 |

- **It found a gap.** In its first run it refused "Of all regions, East received the most net". It was right: the evidence showed only that North was not first. The answer was correct, the proof was missing, and 14 of 18 corrected rankings in our earlier runs had the same gap. Now a name that a correction adds must be in the evidence too.
- **The three disagreements are the evaluator's, and the answer key stays as it is.** It accepts 36.0 for a measured 35.914, in 6 of 6 repeats and also when the evidence is that one number; it refuses 38,755 for a measured 38,755.22; and it accepts the old plan of 115 people although the quoted line says that 125 replaces it. That is why the last word here is a program that calculates, and not a second opinion from a model.
- Before this we called the eval from inside a span. That writes the score as an attribute only, and the Evals tab stays empty; a screenshot showed us that.

![The trace of one full run of the example in Future AGI](docs/future-agi-trace.png)

![The Evals tab with the hosted scores of the example: 7 of 12 sentences accepted, the 6 corrections and one wrong sentence](docs/future-agi-evals.png)

### What evals and traces changed

- **Found in a Future AGI trace:** three wrong figures went to a person although the agent had measured them. The trace showed the check refusing the right correction again and again. The planning step had copied "1714.6" from "1714.6 thousand dollars" and lost the unit. The program now puts it back, and that report (`relief`) went from 11 to 14 of 14.
- Repeating the development reports showed a side effect of the rule about disagreeing sources: the agent counted the report itself as a second source and sent plain errors to a person. The report is no longer a source.
- An invented figure typed into a query (`SELECT 5.1 FROM payments`) passed as evidence in 16 of 16 planted cases. Now each number in a query is changed and the query is run again: a result that moves along was typed, not read. Planted figures of that form are all refused now, 54 of 54.
- A trace showed the second reader refusing good evidence because it differed from the claim, which is the point of a contradiction. In the same run it had caught two real mistakes with units. It now knows the verdict, and its objections go back to the agent instead of straight to a person. On the three reports used for development, right answers with Haiku went from 25 to 35 of 39, one run each.
- An early version passed "41 people joined, more than in any other year": 41 was right and the ranking was not. Comparisons are now claims of their own.

## Limits

Scanned PDFs are refused, not read. If a source is itself wrong, Tally cannot tell. The program proves that a figure comes from the data, not that the query asks the right question; that is the second reader's job, and it is a model and can be wrong. These things rest on that reader, and then on you:

- a typed factor that the program allows but that does not belong there, such as a needless `* 1000`, or a factor that stands in a quoted line about something else
- a figure that is typed in disguise, for example built from pieces of text or from a sum of ones. A reviewer got 11 of 31 such forms accepted. We have not seen a model write one by accident
- a yes/no query that depends on the data but compares the wrong things
- a second figure in the sources that nobody mentions, and a quoted line that sounds like a rule but settles nothing
- added words in a correction that are neither a figure nor a name from the data

 A name in a correction is compared with the text in your tables, so "February" for a date like 2025-02 is not compared.

Some right answers are refused, and a person decides instead: limits in words the program reads as a plain number ("40 people or fewer", "stayed within 40", "topped 40"), sentences with a negative word before a limit, and averages per quarter or per week that divide by a typed 4 or 52.

## History of this repository

Tally was built from 27 December 2026 on; nothing in it is older. Omega runs the order of work since 29 December 2026. The results above were measured before that; the prompts, the checker and the evidence rules did not change. The first commit here is a clean export of a local repository, so the early steps are not visible as commits; later changes are.

## Data

`asean` uses World Bank World Development Indicators (CC BY 4.0). All other cases are fictional and built by the `evals/make_*.py` scripts or written by hand.

## Tests

```sh
for t in tests/test_*.py; do env/bin/python $t; done
```

## Licence

The code is under the MIT licence. The World Bank data in `evals/cases/asean` keeps its own licence, CC BY 4.0.
