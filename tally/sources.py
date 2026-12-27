"""Read-only access to the evidence folder. CSV and Excel files become SQL tables; text and PDF files stay as numbered lines, also as the SQL table "lines"."""
import csv, hashlib, io, pathlib, re, sqlite3

READ_ONLY = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
MAX_ROWS = 50


def _value(text):
    text = text.strip()
    if text == "": return None
    if re.fullmatch(r"-?(0|[1-9]\d*)", text): return int(text)
    if re.fullmatch(r"-?\d+\.\d+([eE][-+]?\d+)?", text): return float(text)
    return text


def _name(text): return re.sub(r"\W+", "_", str(text).strip().lower()).strip("_")


def _pdf(raw, name):
    """{'report.pdf page 3': lines}, so that a quote names its page. A scan has no text and is refused rather than read as empty."""
    import pypdf
    pages = {f"{name} page {i}": [x.strip() for x in (p.extract_text() or "").splitlines() if x.strip()] for i, p in enumerate(pypdf.PdfReader(io.BytesIO(raw)).pages, 1)}
    if not any(pages.values()): raise ValueError(f"{name}: no text found. It may be a scan, which Tally cannot read")
    return pages


def _excel(raw):
    """[(sheet, rows)] with the calculated values, not the formulas. Empty sheets are left out."""
    import openpyxl
    book = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True); out = []
    for sheet in book:
        rows = [list(r) for r in sheet.iter_rows(values_only=True) if any(c is not None for c in r)]
        if rows: out.append((sheet.title, rows))
    return out


class Sources:
    KINDS = (".csv", ".xlsx", ".pdf", ".md", ".txt")

    def __init__(self, folder):
        self.folder = pathlib.Path(folder); self.tables, self.texts, self.hashes = {}, {}, {}
        for path in sorted(p for p in self.folder.iterdir() if p.suffix.lower() in self.KINDS and not p.is_symlink()):
            raw = path.read_bytes(); self.hashes[path.name] = hashlib.sha256(raw).hexdigest(); kind = path.suffix.lower()
            if kind == ".csv": self._table(path.name, path.stem, [[_value(c) for c in r] for r in csv.reader(io.StringIO(raw.decode("utf-8-sig"))) if r])
            elif kind == ".xlsx":
                for sheet, rows in _excel(raw): self._table(f"{path.name}, sheet {sheet}", f"{path.stem} {sheet}", rows)
            elif kind == ".pdf": self.texts.update(_pdf(raw, path.name))
            else: self.texts[path.name] = raw.decode("utf-8-sig").splitlines()
        if not self.hashes: raise ValueError("No source files. Tally reads " + ", ".join(self.KINDS))
        if "lines" in self.tables: raise ValueError("Rename the file 'lines'; Tally uses that name for the text files")
        self.all = {**self.tables, "lines": ("the text files", ["file", "line", "text"], [[f, i, t] for f, x in self.texts.items() for i, t in enumerate(x, 1)])}

    def _table(self, file, name, rows):
        if not rows: raise ValueError(f"{file}: no rows")
        head = [_name("" if h is None else h) or f"col{i}" for i, h in enumerate(rows[0])]; name = _name(name)
        if any(len(r) != len(head) for r in rows[1:]): raise ValueError(f"{file}: rows have different lengths")
        if len(set(head)) != len(head): raise ValueError(f"{file}: two columns have the same name")
        if name in self.tables: raise ValueError(f"{file}: another source has the same name")
        self.tables[name] = (file, head, [[c if c is None or isinstance(c, (int, float, str)) else c.isoformat()[:10] if hasattr(c, "isoformat") else str(c) for c in r] for r in rows[1:]])

    def query(self, sql, tables=None):
        """Run one SELECT. Returns (columns, rows, tables read). Anything that is not a read of these tables is refused. tables: other data to run it on."""
        db = sqlite3.connect(":memory:"); used, touched, counts = set(), set(), []; steps = [0]
        for name, (_, head, rows) in (tables or self.all).items():
            db.execute(f'CREATE TABLE "{name}" ({", ".join(chr(34) + h + chr(34) for h in head)})')
            db.executemany(f'INSERT INTO "{name}" VALUES ({", ".join("?" * len(head))})', rows)
        db.commit()

        def allow(action, a, b, *_):
            if action not in READ_ONLY or (action == sqlite3.SQLITE_FUNCTION and b == "load_extension"): return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_FUNCTION and str(b).lower() == "count": counts.append(1)
            if action == sqlite3.SQLITE_READ and a in self.all: (used if b else touched).add(a)  # no column: only COUNT(*) then says anything about the table
            return sqlite3.SQLITE_OK

        def tick():
            steps[0] += 1; return steps[0] > 2000
        db.set_authorizer(allow); db.set_progress_handler(tick, 10_000)
        try:
            cur = db.execute(sql); rows = cur.fetchmany(MAX_ROWS + 1)
            if len(rows) > MAX_ROWS: raise ValueError(f"More than {MAX_ROWS} rows; aggregate or filter")
            return [d[0] for d in cur.description], [list(r) for r in rows], sorted(used | touched if counts else used)
        except sqlite3.Error as e: raise ValueError(str(e)) from None
        finally: db.close()

    def names(self):
        """Short texts that stand in table cells, such as regions, products and people."""
        return {" ".join(c.split()).lower() for _, _, rows in self.tables.values() for r in rows for c in r if isinstance(c, str) and 2 <= len(c.strip()) <= 40 and re.search("[A-Za-z]", c)}

    def search(self, words):
        words = [w for w in re.findall(r"\w+", words.lower()) if len(w) > 2]
        hits = [(sum(w in line.lower() for w in words), f, i, line) for f, lines in self.texts.items() for i, line in enumerate(lines, 1)]
        return [{"file": f, "line": i, "text": line} for n, f, i, line in sorted(hits, key=lambda h: (-h[0], h[1], h[2]))[:8] if n]

    def overview(self, max_lines=60):
        out = []
        for name, (file, head, rows) in self.tables.items():
            out.append(f'TABLE {name} (from {file}, {len(rows)} rows): {", ".join(head)}\n  first rows: ' + "; ".join(str(r) for r in rows[:4]))
        for file, lines in self.texts.items():
            out.append(f"TEXT {file} ({len(lines)} lines)\n" + "\n".join(f"  {i}: {t}" for i, t in enumerate(lines[:max_lines], 1)) + ("\n  ... use search for the rest" if len(lines) > max_lines else ""))
        if self.texts: out.append("TABLE lines (every line of the text files): file, line, text")
        return "\n\n".join(out)
