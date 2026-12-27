"""The part that is not an AI. It repeats every piece of evidence and decides whether a verdict may be shown as checked."""
import ast, re
from .provenance import depends, forbidden, typed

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


MORE = r"(?:more|greater|higher|larger|longer) than|over|above|exceed\w*|beyond|upwards of"; LESS = r"(?:less|fewer|lower|smaller|shorter) than|under|below"
NOT = r"(?:no|not|never|nor|\w+n[\u2019']t)(?:\s+(?:any|even|be|been|go|went|come|came|rise|rose|get|got|climb\w*|grow|grew|fall|fell|drop\w*|sink|sank))?\s+"
BEFORE = [("<=", rf"{NOT}(?:{MORE})|at most|up to|(?:a )?maximum of|as many as|capped at"), (">=", rf"{NOT}(?:{LESS})|at least|(?:a )?minimum of"),
          ("?", rf"\b(?:not|never|no|nor|hardly|barely|scarcely|neither|rather|other than|except|\w+n[\u2019']t)\b(?:\s+\w+){{0,5}}\s+(?:{MORE}|{LESS})|(?:not|never|hardly|barely|scarcely)(?:\s+(?:quite|even|exactly|just))?|between|between\s+\S+\s+and"),
          (">", MORE), ("<", LESS), ("~", r"about|around|roughly|approximately|nearly|almost|some")]
AFTER = [(">=", r"(?:%|percent)?\s*(?:or|and) (?:more|higher|over|above|greater)\b|\s*\+|\s+at (?:the )?least\b"), ("<=", r"(?:%|percent)?\s*(?:or|and) (?:less|fewer|under|below|lower)\b|\s+at (?:the )?most\b"), ("~", r"\s+or so\b")]
FELL = re.compile(r"\b(?:fell|fall|down|decreas\w*|dropp\w*|drop|declin\w*|lower|lost|loss|shrank|cut|reduc\w*|minus)\b", re.I)

ROSE = re.compile(r"\b(?:rose|risen|rise|rises|grew|grow\w*|gain\w*|up|increas\w*|higher|climb\w*|jump\w*|plus)\b", re.I)
NEGATIVE = re.compile(r"\b(?:no|not|nobody|none|nothing|nowhere|never|neither|nor|without|few|little|hardly|barely|scarcely|rarely|seldom|cannot|fail\w*|refus\w*|unable|avoid\w*|prevent\w*|short of|\w+n[\u2019']t)\b", re.I)


def fell(claim, m):
    """Is this number a decrease? '5% lower' says so itself; otherwise the nearest direction word before the number, then any word after it."""
    if re.match(r"\s*(?:%|per ?cent)?\s*(?:lower|less|down|decrease|drop|decline|loss)\b", claim[m.end():], re.I): return True
    words = [(x.start(), way) for way, r in ((True, FELL), (False, ROSE)) for x in r.finditer(claim[:m.start()])]
    return max(words)[1] if words else bool(FELL.search(claim[m.end():]))


def bound(claim, m):
    """How the words around a number limit it: '<=', '>=', '<', '>', '~' (about), '=' or '?' when a program should not decide."""
    before = re.split(r"[;:!?]|\.(?=\s)", claim[:m.start()].lower())[-1].rstrip(" $\u20ac\u00a3")  # the sentence so far: a negative word in it can turn the limit around ("nobody waited more than 70")
    left = re.split(r",(?=\s)", before)[-1]; right = claim[m.end():].lower()
    for kind, words in AFTER:
        if re.match(words, right): return "?" if re.search(rf"(?:{MORE}|{LESS})$", left) or NEGATIVE.search(before) else kind
    for kind, words in BEFORE:
        if x := re.search(rf"(?<!\w)(?:{words})(?:\s+(?:a|an|just|only))?$", left): return "?" if NEGATIVE.search(before[:len(before) - len(left) + x.start()]) else kind
    return "="


def agrees(claim, stated, actual):
    """Does the measured value fit the wording? 'over 40' needs more than 40; 'no more than 40' allows 40; 'about 40' allows 5%; plain '40' allows rounding.
    None: the words are not understood, so a person decides."""
    (value, half, _), = numbers(stated)[:1]; raw = NUMBER.search(stated).group(); eps = 1e-9 * max(1, abs(value))
    places = [m for m in NUMBER.finditer(claim) if m.group() == raw]; kinds = {bound(claim, m) for m in places}
    if len(kinds) != 1 or "?" in kinds: return None
    if actual < 0 < value and any(fell(claim, m) for m in places): actual = -actual
    kind = kinds.pop()
    return {">": actual > value + eps, "<": actual < value - eps, ">=": actual >= value - eps, "<=": actual <= value + eps, "~": abs(actual - value) <= max(half, .05 * abs(value)) + eps, "=": abs(actual - value) <= half + eps}[kind]


def squash(s): return " ".join(str(s).split()).lower()


COUNTED = {w: float(i) for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}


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


RULE = re.compile(r"\b(?:replac|correct|supersed|instead|hold|appl(?:y|ies)|valid|prevail|overrid|overrul|amend|revis|updat|decid|wherever|whatever|right|rather|final|official|no longer|from now|takes? (?:precedence|priority)|ignore|wrong|mistake|error|use the|not|never|only|exclud|includ|count(?:s|ed)?\b)", re.I)


def conflict(answer, sources):
    """Two sources, two figures: only a line that says which one holds settles that. Without it the claim goes to a person, whatever the verdict."""
    others, rule = answer.get("other_figures") or [], answer.get("settled_by")
    if not isinstance(others, list): return ["other_figures must be a list of quotes"]
    bad = []
    for name, e in [("other_figures", e) for e in others] + ([("settled_by", rule)] if rule else []):
        lines, n = sources.texts.get(e.get("file")) if isinstance(e, dict) else None, e.get("line") if isinstance(e, dict) else None
        if lines is None or type(n) is not int or not 1 <= n <= len(lines) or len(squash(e.get("text", ""))) < 4 or squash(e["text"]) not in squash(lines[n - 1]): bad.append(f"{name}: the quote is not on that line of a source text file. The report is not a source: a claim that differs from the sources is contradicted, not a disagreement between sources. Use [] when the sources agree")
    if rule and not bad and not RULE.search(str(rule["text"])): bad.append("settled_by: that line does not say which figure holds. Quote a line that replaces, corrects or decides, or give null")
    if others and not rule: answer["needs_person"] = answer["conflict"] = True
    return bad


def check(claim, answer, sources):
    """Returns the list of problems. An empty list means the evidence was repeated and fits the verdict."""
    bad, found = [], []; verdict = answer.get("verdict")
    if verdict not in VERDICTS: return [f"verdict must be one of {VERDICTS}"]
    if verdict != "contradicted": answer["correction"] = None  # nothing to correct, and nothing would check it
    evidence = answer.get("evidence") or []
    if not isinstance(evidence, list) or any(not isinstance(e, dict) for e in evidence): return ["evidence must be a list of objects"]
    quoted, factors = [], []  # factors: what a quoted percentage may do to a value
    for i, e in sorted(enumerate(evidence, 1), key=lambda x: x[1].get("type") == "calc"):  # quotes first: a calculation may only use their numbers
        if e.get("type") == "quote":
            lines, n = sources.texts.get(e.get("file")), e.get("line")
            if lines is None or type(n) is not int or not 1 <= n <= len(lines): bad.append(f"evidence {i}: no such file or line"); continue
            if len(squash(e.get("text", ""))) < 4 or squash(e["text"]) not in squash(lines[n - 1]): bad.append(f"evidence {i}: the quote is not on {e['file']} line {n}"); continue
            found += [(v, h) for v, h, _ in numbers(e["text"])]; quoted += [v for v, *_ in numbers(e["text"])] + [COUNTED[w] for w in re.findall(r"[a-z]+", e["text"].lower()) if w in COUNTED]
            factors += [x for m in NUMBER.finditer(e["text"]) if re.match(r"\s*(?:%|per ?cent\b)", e["text"][m.end():]) or m.group().endswith("%") for p in [numbers(m.group())[0][0]] for x in (p / 100, 1 + p / 100, 1 - p / 100, 100 + p, 100 - p)]
        elif e.get("type") == "calc":
            try: e["result"] = calculate(str(e.get("expr", "")), quoted); found.append((e["result"], 0.0))
            except ValueError as x: bad.append(f"evidence {i}: calculation refused: {x}")
        elif e.get("type") == "query":
            if trick := forbidden(str(e.get("sql", ""))): bad.append(f"evidence {i}: the query uses {trick}, which is not allowed. Read figures from columns"); continue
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
            if not any(depends(e["sql"], sources) for e in evidence if e.get("type") == "query" and len(e.get("result", [])) == 1 and len(e["result"][0]) == 1 and e["result"][0][0] in (0, 1)): bad.append("the yes/no query gives the same answer whatever the data say, so it proves nothing. Compare the values that the claim compares")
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
            if e.get("type") != "query" or not e.get("result"): continue
            if n := typed(e["sql"], actual, sources, quoted + factors): bad.append(f"the number {n} in the query is part of the figure instead of being read from the sources. Read it from a column, or quote the line that gives it as evidence")
            elif not depends(e["sql"], sources, actual): bad.append("the query gives this figure whatever the data say, so it was not read from them")
        fits = agrees(claim, stated, actual)
        if fits is None: answer["needs_person"] = True  # wording such as "not quite 40" or "between"
        elif fits != (verdict == "supported"): bad.append(f"the claim states {stated}, the evidence gives {actual}: this does not fit the verdict {verdict}")
    if verdict == "contradicted":
        fix = str(answer.get("correction") or "")
        if not fix.strip() or squash(fix) == squash(claim): bad.append("a contradicted claim needs a corrected sentence")
        shown = squash(" ".join(str(e.get(k, "")) for e in evidence for k in ("sql", "text", "result")))
        for name in sources.names():
            if re.search(rf"\b{re.escape(name)}\b", squash(fix)) and name not in squash(claim) and not re.search(rf"\b{re.escape(name)}\b", shown): bad.append(f"the correction names {re.search(re.escape(name), ' '.join(fix.split()), re.I).group()}, which is not in the evidence: add a query that returns it")
        old = [v for v, _, _ in numbers(claim)]; wrong = numbers(stated)[0][0] if stated else None
        for v, h, raw in numbers(fix):
            if stated and v == wrong and old.count(v) < 2 and not (isinstance(actual, (int, float)) and agrees(fix, raw, actual)): bad.append(f"the correction still says {raw}, and its words do not fit the measured value. On the limit itself write for example 'exactly {raw}'")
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
