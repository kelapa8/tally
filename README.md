# Tally

Tally checks every number in a report against the files it was written from. Each claim gets its evidence, a verdict and, when it is wrong, a correction that you approve or reject.

**Future AGI Hacks, problem 05: Research and knowledge work.** Annual reports, grant reports and board papers carry numbers that few people check again, because tracing each one back takes hours. The mistakes are ordinary: a duplicate row, a cancelled order, the calendar year in place of the fiscal year. Asking a chatbot is quick, but you get a verdict you cannot check.

[Watch the demo, under three minutes](https://kelapa8.github.io/tally/)

![A report with its claims marked, and the evidence for one wrong figure](screenshot.png)

## How it avoids hallucinating

The model proposes and a program without AI decides (`tally/checker.py`). Before you see a verdict, that program repeats the evidence:

- it runs the model's SQL again on your files, read only, and the figure must come out of it
- a figure typed into the query instead of read from the data is refused
- a quote must stand on the exact line of the exact file or PDF page, and a sum may use only quoted numbers
- the verdict must follow from the figure, including rounding and words such as "over" and "about"
- a comparison ("the most", "fell") needs a query that itself answers yes or no
- a correction may not contain a figure, or a name from the data, that is not in the evidence
- when sources disagree, the model must quote the other figure and the line that says which one holds; without such a line the claim goes to you, whatever the verdict

A refused answer goes back to the model with the reason, at most three times. A second reader, another model call that does not see the first one's reasoning, then asks whether the evidence measures the right thing. Its objections go back to the agent once. Whatever is still open goes to you, marked as open. Numbers that no claim covers are listed, so nothing is skipped in silence.

## What the agent does

1. **Plans**: splits the report into claims, one number each.
2. **Uses tools**: SQL over CSV and Excel, search over text and PDF, several steps per claim, claims in parallel.
3. **Gets checked**: by the program and the second reader, as above.
4. **Asks**: you approve or reject each correction. Nothing in the report changes without you.
5. **Remembers**: a definition you confirm ("active members are those with status active") applies to later reports.

## Try it

You need Python 3.12 or later and one model: the Claude Code command line (used when no key is set), `ANTHROPIC_API_KEY`, or `OPENAI_API_KEY` with an optional `OPENAI_BASE_URL` for any compatible server.

```sh
python3 -m venv env && env/bin/pip install -r requirements.txt
env/bin/python web/server.py      # open http://127.0.0.1:8321
```

Pick an example, or paste a report and add its files (.csv, .xlsx, .pdf, .md, .txt). A check takes two to four minutes. The page is reachable from your own computer only; the model you choose does receive the report and the parts of the files it reads.

`TALLY_PROVIDER` (`claude-cli`, `anthropic`, `openai`) and `TALLY_MODEL` choose the model.

## Tracing and evals with Future AGI

Every run writes an OpenTelemetry trace with Future AGI's span kinds: the agent, each claim, each model call, each tool call, and each repeat of the evidence as a guardrail. The page shows it under "Every step the agent took". Set `FI_API_KEY` and `FI_SECRET_KEY` to send it to Future AGI as well; the trace contains your report and what was read from the files.

```sh
env/bin/python evals/run.py --case relief     # one report with known errors
env/bin/python evals/run.py --case relief --oneshot   # the same report pasted into a chat
env/bin/python evals/table.py runs/eval-*     # one table over all runs
env/bin/python evals/faults.py runs/eval-*    # plant lies in good answers, no model calls
env/bin/python evals/hosted.py runs/eval-relief-*   # Future AGI's hosted evals, needs the two keys
```

## Results

Measured on 27 December 2026 on three reports made for this test (`shop`, `trial`, `fleet`: 37 claims, sources in Excel, PDF, CSV and text). They were committed before any model saw them, the agent was not changed before these runs were done, and the wrong figures are the ones a hurried reader would get. "Pasted into a chat" gives the same model the report and the complete files in one prompt.

| | Model | Claims, all runs | Right | Sent to a person | True claim called wrong | Wrong or open claim passed |
|---|---|---|---|---|---|---|
| Tally | Haiku | 74 | 70 | 4 | 0 | 0 |
| Tally | Sonnet | 37 | 35 | 1 | 0 | 1 |
| Pasted into a chat | Haiku | 111 | 82 | 22 | 4 | 3 |
| Pasted into a chat | Sonnet | 74 | 70 | 2 | 0 | 2 |
| Tally without checker and second reader | Haiku | 37 | 37 | 0 | 0 | 0 |

- **The one that got through:** two documents give a different length for the same scale, 40 and 48 points. Sonnet chose the protocol, mentioned the other figure in its note, and marked the claim as matching. It should have gone to a person. This is fixed, see the next section.
- **On accuracy alone the checker did not show a gain here.** The agent's tools do most of that work: without the checker and the second reader, one run per report was right 37 times out of 37. What the checker adds is that you do not have to take the model's word for it.
- **Planted lies are caught.** We flipped verdicts, invented figures, changed quotes and typed figures into queries in 96 good answers from these runs. The checker refused 444 of 444. These are the kinds of lie it was written for.
- **Word overlap is not enough.** Future AGI's local `faithfulness` metric, without a language model behind it, accepted 10 of the same 96 good answers, because a number from a query shares few words with the sentence.

### After the test: sources that disagree

The claim that got through led to the rule about disagreeing sources. A new report about it (`harbour`, 9 claims, three open conflicts, frozen before any run) gave 9 of 9 right with Haiku and with Sonnet. The version from before the rule also got 9 of 9 there, so this is a guarantee, not a measured gain: once a disagreement is named, the model can no longer settle it by preference. We also ran the three reports above again with the finished version, once with each model: of 74 claims, 72 right, 2 sent to a person, none wrong, and Sonnet now hands over the 40 or 48 points. Planted lies: 403 of 403 refused. Those reports were no longer unseen by then, so the table above keeps the first results.

### Future AGI's hosted eval

`evals/hosted.py` sends two sentences for every figure Tally corrected: the correction, which should pass, and the report's own sentence, which should not. Both come with the same repeated evidence. On the example `relief`, `groundedness` on `turing_flash` agrees with the answer key on 10 of 12 sentences.

- **It found a gap.** At first it also refused "Of all regions, East received the most net". It was right: the evidence showed only that North was not first. The answer was correct, the proof was missing, and 14 of 18 corrected rankings in our earlier runs had the same gap. Now a name that a correction adds must be in the evidence too.
- **On the other two the eval is wrong.** It accepts 36.0 for a measured 35.914, and it refuses "25.77 thousand" for 25,773. That is why the last word here is a program that calculates, and not a second opinion from a model.

Each score and its reason is a step in the project's trace, next to the traces of the runs.

### What evals and traces changed

- **Found in a Future AGI trace:** three wrong figures went to a person although the agent had measured them. The trace showed the check refusing the right correction again and again. The planning step had copied "1714.6" from "1714.6 thousand dollars" and lost the unit. The program now puts it back, and that report (`relief`) went from 11 to 14 of 14.
- Repeating the development reports showed a side effect of the rule about disagreeing sources: the agent counted the report itself as a second source and sent plain errors to a person. The report is no longer a source.
- An invented figure typed into a query (`SELECT 5.1 FROM payments`) passed as evidence in 16 of 16 planted cases. Now each number in a query is changed and the query is run again: a result that moves along was typed, not read. All are refused.
- A trace showed the second reader refusing good evidence because it differed from the claim, which is the point of a contradiction. In the same run it had caught two real mistakes with units. It now knows the verdict, and its objections go back to the agent instead of straight to a person. On the three reports used for development, right answers with Haiku went from 25 to 35 of 39, one run each.
- An early version passed "41 people joined, more than in any other year": 41 was right and the ranking was not. Comparisons are now claims of their own.

## Limits

Scanned PDFs are refused, not read. If a source is itself wrong, Tally cannot tell. The program proves that a figure comes from the data, not that the query asks the right question; that is the second reader's job, and it is a model and can be wrong. A name in a correction is compared with the text in your tables, so "February" for a date like 2025-02 is not compared.

## Data

`asean` uses World Bank World Development Indicators (CC BY 4.0). All other cases are fictional and built by the `evals/make_*.py` scripts or written by hand.

## Tests

```sh
for t in tests/test_*.py; do env/bin/python $t; done
```

## Licence

The code is under the MIT licence. The World Bank data in `evals/cases/asean` keeps its own licence, CC BY 4.0.
