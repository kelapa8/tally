"""A report full of limits ("no more than 40", "at least 12") and sentences with two figures. Written before any model saw it. python evals/make_bounds.py"""
import csv, json, pathlib, random
R = random.Random(41); D = pathlib.Path(__file__).parent / "cases/workshop"; (D / "evidence").mkdir(parents=True, exist_ok=True); rows = []
for i in range(1, 181):
    group = R.choices(["wood", "metal", "clay"], [5, 3, 2])[0]
    rows.append([f"W{i:03}", f"2025-{R.randint(1, 12):02}-{R.randint(1, 28):02}", group, R.randint(4, 19), R.choice([90, 120, 150, 180]), R.choices(["held", "cancelled"], [9, 1])[0]])
with (D / "evidence/sessions.csv").open("w", newline="") as f: csv.writer(f).writerows([["session", "date", "workshop", "people", "minutes", "state"], *rows])
(D / "evidence/notes.md").write_text("# Notes on the session list\nA cancelled session did not take place. Its people and minutes are what was planned and never count.\nThe room holds 18 people.\n")
held = [r for r in rows if r[5] == "held"]; n = len(held); of = lambda g: [r for r in held if r[2] == g]; wood, metal, clay = map(of, ("wood", "metal", "clay")); people = sum(r[3] for r in held); top = max(r[3] for r in held); least = min(r[3] for r in clay)
gone = len(rows) - n; hours = sum(r[4] for r in held) / 60; full = sum(r[3] > 18 for r in held); long = sum(r[4] == 180 for r in held); june = sum(r[1][5:7] == "06" for r in held)
down = lambda x, k: x // k * k; up = lambda x, k: -(-x // k) * k
claims = [(f"We held no fewer than {down(n, 10)} sessions.", str(down(n, 10)), "true"), (f"No more than {down(gone, 5) - 1 if gone % 5 == 0 else down(gone, 5)} sessions were cancelled.", None, "false"),
    (f"Up to {top} people came to a session.", str(top), "true"), (f"We had {len(wood) + 3} sessions in wood and {len(metal) + 4} in metal.", (str(len(wood) + 3), str(len(metal) + 4)), "false"), (f"Clay had at least {len(clay)} sessions.", str(len(clay)), "true"),
    (f"In all, {down(people, 100):,} or more people took part.", f"{down(people, 100):,}", "true"), (f"Not less than {up(int(hours) + 20, 10)} hours of teaching were given.", str(up(int(hours) + 20, 10)), "false"),
    (f"No more than {full} sessions had more people than the room holds.", str(full), "true"), (f"Fewer than {long} sessions lasted 180 minutes.", str(long), "false"), (f"June had no more than {june - 1} sessions.", str(june - 1), "false")]
truth = []
for text, stated, label in claims:
    for s in (stated if isinstance(stated, tuple) else (stated or text.split("than ")[1].split()[0],)): truth.append([s, label])
(D / "report.md").write_text("# Community workshop 2025\n" + "\n".join(c[0] for c in claims) + "\nPeople told us they left happier than they came.\n"); (D / "truth.json").write_text(json.dumps(truth, indent=1))
print((D / "report.md").read_text(), truth, dict(held=n, gone=gone, top=top, wood=len(wood), metal=len(metal), clay=len(clay), people=people, hours=hours, full=full, long=long, june=june))
