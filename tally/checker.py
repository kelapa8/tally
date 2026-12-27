"""The part that is not an AI. It repeats every piece of evidence and decides whether a verdict may be shown as checked."""
import ast, re

NUMBER = re.compile(r"(?<![\w.])-?\d+(?:,\d{3})+(?:\.\d+)?(?!\d)|(?<![\w.])-?\d+(?:\.\d+)?(?!\d)")
WORDS = {"million": 1e6, "billion": 1e9, "thousand": 1e3, "trillion": 1e12, "m": 1e6, "k": 1e3, "bn": 1e9}
VERDICTS = ("supported", "contradicted", "unverifiable")


def numbers(text):
    """[(value, half of the last stated digit, exact text)]. '4.2 million' is 4,200,000 give or take 50,000."""
    out = []
    for m in NUMBER.finditer(text):
        raw = m.group().replace(",", ""); unit = 10.0 ** -len(raw.split(".")[1]) if "." in raw else 1.0
        tail = re.match(r"\s?(million|billion|thousand|trillion|bn|[mk])\b", text[m.end():], re.I)
        scale = WORDS[tail.group(1).lower()] if tail else 1.0
        out.append((float(raw) * scale, unit * scale / 2, m.group() + (tail.group() if tail else "")))
    return out


def with_unit(quote, stated):
    """'1714.6' copied from '1714.6 thousand dollars' means 1,714,600: put the unit back that a model left off."""
    return next((raw for _, _, raw in numbers(quote) if stated and raw != stated and NUMBER.match(raw).group() == stated), stated)


def agrees(claim, stated, actual):
    """Does the measured value fit the wording? 'over 40' needs more than 40; 'about 40' allows 5%; plain '40' allows rounding."""
    (value, half, _), = numbers(stated)[:1]; before = claim[:claim.find(stated)].lower()[-24:]; eps = 1e-9 * max(1, abs(value))
    if re.search(r"(more than|over|above|exceed\w*|at least)\s*\W?$", before): return actual >= value - eps if "at least" in before else actual > value + eps
    if re.search(r"(less than|under|below|fewer than|at most|up to)\s*\W?$", before): return actual <= value + eps if re.search("at most|up to", before) else actual < value - eps
    if re.search(r"(about|around|roughly|approximately|nearly|almost|some)\s*\W?$", before): return abs(actual - value) <= max(half, .05 * abs(value)) + eps
    return abs(actual - value) <= half + eps


def squash(s): return " ".join(str(s).split()).lower()


LITERAL = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![\w.])"); SHIFT = 1000.5
COUNTED = {w: float(i) for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}


def typed_in(sql, rows, actual, sources):
    """Is the figure written in the query rather than read from the data? Raise each number in the query by 1000.5: a result that rises just as much was typed."""
    for m in LITERAL.finditer(sql):
        value = float(m.group())
        if value in (0, 1) and value != actual: continue
        try: other = sources.query(sql[:m.start()] + repr(value + SHIFT) + sql[m.end():])[1]
        except ValueError: continue
        for a, b in zip((c for r in rows for c in r), (c for r in other for c in r)):
            if all(isinstance(x, (int, float)) for x in (a, b)) and abs(a - actual) < .01 and SHIFT - .51 <= b - a <= SHIFT + .01: return m.group()


def calculate(text, allowed):
    """+ - * / on numbers that stand in the quotes. Anything else is refused."""
    def go(n):
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            if n.value != 100 and not any(abs(n.value - a) < 1e-9 for a in allowed): raise ValueError(f"{n.value} is not in a quote")
            return float(n.value)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub): return -go(n.operand)
        if isinstance(n, ast.BinOp) and type(n.op) in (ast.Add, ast.Sub, ast.Mult, ast.Div):
            a, b = go(n.left), go(n.right); return a + b if isinstance(n.op, ast.Add) else a - b if isinstance(n.op, ast.Sub) else a * b if isinstance(n.op, ast.Mult) else a / b
        raise ValueError("use only numbers and + - * /")
    try: return go(ast.parse(text.strip(), mode="eval").body)
    except (SyntaxError, ZeroDivisionError, RecursionError, OverflowError) as e: raise ValueError(str(e)) from None


def conflict(answer, sources):
    """Two sources, two figures: only a line that says which one holds settles that. Without it the claim goes to a person, whatever the verdict."""
    others, rule = answer.get("other_figures") or [], answer.get("settled_by")
    if not isinstance(others, list): return ["other_figures must be a list of quotes"]
    bad = []
    for name, e in [("other_figures", e) for e in others] + ([("settled_by", rule)] if rule else []):
        lines, n = sources.texts.get(e.get("file")) if isinstance(e, dict) else None, e.get("line") if isinstance(e, dict) else None
        if lines is None or type(n) is not int or not 1 <= n <= len(lines) or len(squash(e.get("text", ""))) < 4 or squash(e["text"]) not in squash(lines[n - 1]): bad.append(f"{name}: the quote is not on that line of a source text file. The report is not a source: a claim that differs from the sources is contradicted, not a disagreement between sources. Use [] when the sources agree")
    if others and not rule: answer["needs_person"] = answer["conflict"] = True
    return bad


def check(claim, answer, sources):
    """Returns the list of problems. An empty list means the evidence was repeated and fits the verdict."""
    bad, found = [], []; verdict = answer.get("verdict")
    if verdict not in VERDICTS: return [f"verdict must be one of {VERDICTS}"]
    evidence = answer.get("evidence") or []
    if not isinstance(evidence, list) or any(not isinstance(e, dict) for e in evidence): return ["evidence must be a list of objects"]
    quoted = []
    for i, e in sorted(enumerate(evidence, 1), key=lambda x: x[1].get("type") == "calc"):  # quotes first: a calculation may only use their numbers
        if e.get("type") == "quote":
            lines, n = sources.texts.get(e.get("file")), e.get("line")
            if lines is None or type(n) is not int or not 1 <= n <= len(lines): bad.append(f"evidence {i}: no such file or line"); continue
            if len(squash(e.get("text", ""))) < 4 or squash(e["text"]) not in squash(lines[n - 1]): bad.append(f"evidence {i}: the quote is not on {e['file']} line {n}"); continue
            found += [(v, h) for v, h, _ in numbers(e["text"])]; quoted += [v for v, *_ in numbers(e["text"])] + [COUNTED[w] for w in re.findall(r"[a-z]+", e["text"].lower()) if w in COUNTED]
        elif e.get("type") == "calc":
            try: e["result"] = calculate(str(e.get("expr", "")), quoted); found.append((e["result"], 0.0))
            except ValueError as x: bad.append(f"evidence {i}: calculation refused: {x}")
        elif e.get("type") == "query":
            try: _, rows, used = sources.query(str(e.get("sql", "")))
            except ValueError as x: bad.append(f"evidence {i}: query failed: {x}"); continue
            if not used: bad.append(f"evidence {i}: the query reads no source table"); continue
            if not rows: bad.append(f"evidence {i}: the query returns nothing"); continue
            e["result"] = rows; found += [(float(c), 0.0) for r in rows for c in r if isinstance(c, (int, float))]
        else: bad.append(f"evidence {i}: type must be quote, query or calc")
    bad += conflict(answer, sources)
    if verdict == "unverifiable": return bad
    if not evidence: bad.append("a verdict needs evidence")
    stated = str(answer.get("stated") or "")
    if not stated:
        # A trend, ranking or comparison. A query can settle it only by answering yes or no itself: one cell, 1 or 0.
        tests = [e["result"] for e in evidence if e.get("type") == "query" and "result" in e]; yes_no = [r[0][0] for r in tests if len(r) == 1 and len(r[0]) == 1 and r[0][0] in (0, 1)]
        if yes_no:
            if any(bool(v) != (verdict == "supported") for v in yes_no): bad.append(f"the yes/no query returns {yes_no}, which does not fit the verdict {verdict}")
        elif tests: bad.append("without a stated number, add a query that returns one cell: 1 if the claim's wording is true, 0 if not")
        else: answer["needs_person"] = True  # a quote is real, but a program cannot tell what it implies
    if stated:
        if stated not in claim or not numbers(stated): return bad + ["stated must be a number copied exactly from the claim"]
        actual = answer.get("actual")
        if isinstance(actual, bool) or not isinstance(actual, (int, float)): return bad + ["actual must be the measured number"]
        near = lambda v, h: abs(v - actual) <= max(h, 1e-6 * max(1, abs(v)), .005 if h == 0 and actual == round(actual, 2) else 0)
        value, half, text = numbers(stated)[0]; scale = value / float(NUMBER.search(text).group().replace(",", "") or 1) if value else 1
        if scale > 1 and (abs(actual) < abs(value) / scale ** .5 or any(abs(v * scale - actual) <= 1e-6 * abs(actual) for v, _ in found)):
            return bad + [f"the claim counts in units of {scale:.0f}: let the query return the number written out in full (multiply by {scale:.0f} in the SQL if the column is in that unit) and give the same full number as actual"]
        if not any(near(v, h) for v, h in found): bad.append(f"actual {actual} does not appear in any repeated evidence")
        for e in evidence:
            typed = e.get("type") == "query" and e.get("result") and typed_in(e["sql"], e["result"], actual, sources)
            if typed: bad.append(f"the query contains {typed} itself instead of reading it from the sources; read it from a column, or quote the lines and use calc")
        fits = agrees(claim, stated, actual)
        if fits != (verdict == "supported"): bad.append(f"the claim states {stated}, the evidence gives {actual}: this does not fit the verdict {verdict}")
    if verdict == "contradicted":
        fix = str(answer.get("correction") or "")
        if not fix.strip() or squash(fix) == squash(claim): bad.append("a contradicted claim needs a corrected sentence")
        shown = squash(" ".join(str(e.get(k, "")) for e in evidence for k in ("sql", "text", "result")))
        for name in sources.names():
            if re.search(rf"\b{re.escape(name)}\b", squash(fix)) and name not in squash(claim) and not re.search(rf"\b{re.escape(name)}\b", shown): bad.append(f"the correction names {re.search(re.escape(name), ' '.join(fix.split()), re.I).group()}, which is not in the evidence: add a query that returns it")
        old = [v for v, _, _ in numbers(claim)]; wrong = numbers(stated)[0][0] if stated else None
        for v, h, raw in numbers(fix):
            if stated and v == wrong and old.count(v) < 2: bad.append(f"the correction still says {raw}")
            elif v not in old and h < .0049: bad.append(f"round {raw} in the correction the way the claim rounds, or to two decimals at most")
            elif v not in old and not any(abs(v - f) <= h + 1e-9 for f, _ in found): bad.append(f"the correction adds {raw}, which is not in the evidence")
    return bad


def uncovered(report, claims):
    """Numbers in the report that no claim covers, so nothing is skipped in silence. Headings and list markers are ignored."""
    out = []
    for i, line in enumerate(report.splitlines(), 1):
        if line.lstrip().startswith("#"): continue
        body = re.sub(r"^\s*\d+[.)]\s", "", line); covered = [str(c.get("stated") or "") for c in claims if squash(c["quote"]) in squash(line)]
        years = {y for c in claims if squash(c["quote"]) in squash(line) for y in re.findall(r"\b(?:19|20)\d\d\b", c["quote"])}  # a year inside a checked sentence says when
        left = list(covered)
        for _, _, raw in numbers(body):
            if raw in left: left.remove(raw)
            elif raw not in years and not any(raw in c for c in covered): out.append({"line": i, "number": raw, "text": line.strip()})
    return out
