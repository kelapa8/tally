"""Was a figure read from the data, or written into the query? No AI, and no trust in how a query looks: it is run again with changed numbers and on changed data."""
import random, re

TOKEN = re.compile(r"""'(?:[^']|'')*'|"[^"]*"|(?<![\w.])(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?(?![\w.])|\w+|<>|<=|>=|!=|==|\|\||\S""")
PLAIN = re.compile(r"'\s*[-+]?\d+(?:\.\d+)?\s*'"); NUM = re.compile(r"\d|\.\d")
POWERS = (100, 1000, 1e6, 1e9, .01, .001, 1e-6); DIVISORS = (7, 12, 24, 60, 365)
COMPARE = {"=", "==", "<", ">", "<=", ">=", "<>", "!=", "in", "between", "and", "like", "limit", "offset"}
LENGTH = re.compile(r"\blength\s*\(\s*'((?:[^']|'')*)'\s*\)", re.I)
BUILDERS = {"recursive", "printf", "format", "hex", "unicode", "char", "zeroblob", "random", "randomblob"}


def forbidden(sql):
    """Ways to build a figure out of text. A check does not need them."""
    if "--" in sql or "/*" in sql: return "a comment"
    if re.search(r"\b0x", sql, re.I): return "a hexadecimal number"
    if re.search(r"<<|>>|[&~]|(?<!\|)\|(?!\|)", re.sub(r"'(?:[^']|'')*'", "''", sql)): return "arithmetic on bits"
    t = [m.group() for m in TOKEN.finditer(sql)]; calls = []
    for i, x in enumerate(t):
        before, after = t[i - 1].lower() if i else "", t[i + 1].lower() if i + 1 < len(t) else ""
        if x == "(": calls.append(before)
        elif x == ")" and calls: calls.pop()
        if x.lower() in BUILDERS and (after == "(" or x.lower() == "recursive"): return x
        if not x.startswith("'"): continue
        inside = calls[-1] if calls else ""
        if before == "(" and inside in ("cast", "julianday", "unixepoch"): return f"{inside.upper()} of a text you wrote"
        if before in "+-*/%" and before or after in "+-*/%" and after: return "arithmetic on a text you wrote"
        if "||" in (before, after) and re.search(r"\d", x): return "digits joined from text"
        if PLAIN.fullmatch(x) and (before in ("then", "else", "select") or inside in ("coalesce", "ifnull", "iif", "max", "min", "sum", "abs", "round", "total", "avg")): return f"the text {x} used as a number"


def typed(sql, actual, sources, quoted):
    """The first number in the query that ends up in the result without a reason. Each number is moved a little up and down: when the result moves smoothly both ways,
    the number is part of the figure and not a filter. Allowed then: 0 and 1, powers of ten as a factor, common divisors, and factors that stand in a quoted line."""
    def cells(q):
        try: return [c for r in sources.query(q)[1] for c in r]
        except ValueError: return None
    sql = LENGTH.sub(lambda m: str(len(m.group(1).replace("''", "'"))), sql)  # the length of a text is a number like any other
    base = cells(sql) or []; here = [i for i, c in enumerate(base) if isinstance(c, (int, float)) and abs(c - actual) <= max(.01, 1e-6 * abs(actual))]
    marks = list(TOKEN.finditer(sql)); words = [m.group().lower() for m in marks]
    calls = []  # what each open bracket belongs to; a list after IN only filters
    for k, m in enumerate(marks):
        if m.group() == "(": calls.append(words[k - 1] if k else "")
        elif m.group() == ")" and calls: calls.pop()
        if not NUM.match(m.group()) or calls and calls[-1] == "in": continue
        c = float(m.group()); before, after = words[k - 1] if k else "", words[k + 1] if k + 1 < len(words) else ""
        if c == 0: continue
        for step in (1e-4,) if before in COMPARE or after in COMPARE - {"and"} else (1e-4, 1e-2, 1e-1):
            d = max(abs(c), 1) * step; up, down = (cells(f"{sql[:m.start()]}{c + s * d:.12f}{sql[m.end():]}") for s in (1, -1))
            if up is None or down is None or len(up) != len(base) or len(down) != len(base): continue
            for i in here:
                if not all(isinstance(x[i], (int, float)) for x in (up, down)): continue
                a, b = up[i] - base[i], base[i] - down[i]
                if a * b <= 0 or not .5 <= a / b <= 2: continue
                slope = abs(up[i] - down[i]) / (2 * d); adds = (before in ("+", "-") and k > 1 and words[k - 2] not in ("(", ",", "select", "*", "/")) or after in ("+", "-")
                if adds and .99 < slope < 1.01 and not (c in (1, 100) and after == "-" and before not in ("+", "-")): return m.group()
                near = lambda x, y: abs(x - y) <= 1e-9 * max(1, abs(y))
                reason = c == 1 or c in POWERS and ({before, after} & {"*", "/"} or before in ("then", "else") or c == 100 and after in ("+", "-")) or c in DIVISORS and before == "/" \
                    or any(near(c, x) for x in quoted)
                if not reason: return m.group()
    return None


def _changed(tables, used, r, figure):
    """The same tables with other data: values moved to other rows, names swapped, rows left out. """
    data = [n for n in used if n != "lines"]; todo = [list(used)]  # a note with a rule or a factor stays readable in half of the tries
    def each(change):
        out = dict(tables)
        for name in todo[0]:
            file, head, rows = tables[name]; rows = change(name, [list(x) for x in rows]); out[name] = (file, head, rows)
        return out
    def columns(f, keep=("file", "line")):
        def go(name, rows):
            cols = [list(c) for c in zip(*rows)]; head = tables[name][1]
            return [list(x) for x in zip(*[c if name == "lines" and head[i] in keep else f(c) for i, c in enumerate(cols)])] if rows else rows
        return each(go)
    def shuffled(c): c = c[:]; r.shuffle(c); return c
    def swapped(c): a = sorted(set(c), key=str); b = a[:]; r.shuffle(b); m = dict(zip(a, b)); return [m[x] for x in c]
    def ordered(down): return lambda c: sorted(c, reverse=down) if all(isinstance(x, (int, float)) for x in c) else c
    def digits(c): k = r.randint(1, 8); return [re.sub(r"\d", lambda m: str((int(m.group()) + k) % 9 + 1), x) if isinstance(x, str) else x for x in c]
    def part(n): return each(lambda _, rows: [rows[i] for i in sorted(r.sample(range(len(rows)), max(1, n(len(rows)))))] if rows else rows)
    if figure: yield columns(lambda c: [x * 1.37 + 1 if isinstance(x, (int, float)) else x for x in c])  # a figure moves with its values; a yes or no is only tried on values that occur
    for k in range(20):
        todo[0] = data if data and k % 2 else list(used)
        yield columns(shuffled); yield columns(swapped); yield part(lambda n: n // 2); yield part(lambda n: 1)
        if "lines" in todo[0]: yield columns(digits)
    yield columns(ordered(False)); yield columns(ordered(True))


def depends(sql, sources, actual=None):
    """Does the answer change when the data change? 'SELECT MAX(month) > 0' says yes to every table, so it proves nothing."""
    _, rows, used = sources.query(sql); cell = lambda rs: [c for x in rs for c in x if isinstance(c, (int, float))]
    base = [c for c in cell(rows) if actual is None or abs(c - actual) <= max(.01, 1e-6 * abs(actual))]
    if not base or actual == 0 and not re.search(r"\b0\s*\*|\*\s*0\b(?!\.)", sql): return True
    for tables in _changed(sources.all, used, random.Random(7), actual is not None):
        try: got = cell(sources.query(sql, tables)[1])
        except ValueError: continue
        if got and (len(got) != len(cell(rows)) or any(abs(a - b) > 1e-9 for a, b in zip(got, cell(rows)) if b in base)): return True
    return False
