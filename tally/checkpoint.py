"""Every answer of the model, saved before it is used, so that a stopped run can go on.
A claim is never saved as "done". On resume the saved answers are played back and the program repeats all evidence again."""
import hashlib, json, os, pathlib, secrets, sqlite3, threading


class Refused(ValueError):
    """The run cannot be continued. Nothing was asked and nothing was changed."""


def sha(x): return hashlib.sha256((x if isinstance(x, str) else json.dumps(x, sort_keys=True, default=str)).encode()).hexdigest()


def link(before, n, name, body):
    """Checksum of one step and all steps before it: a changed, removed or moved step breaks the chain."""
    return sha([before, n, name, body])


def program(): return sha([(pathlib.Path(__file__).parent / f).read_text() for f in ("agent.py", "checker.py", "sources.py", "checkpoint.py", "conductor.py", "../omega/run.mjs")])


def identity(report, sources, model, checker, reviewer, max_steps, definitions):
    """What a saved answer belongs to. The sources count twice: the files, and what was read from them."""
    server = sha(os.environ.get("OPENAI_BASE_URL", "")) if getattr(model, "provider", "") == "openai" else ""
    return {"the report": sha(report), "the source files": sha([sources.hashes, sources.tables, sources.texts]), "the model": [getattr(model, "provider", ""), model.name, server], "the evidence checker": checker, "the second reader": reviewer,
            "the number of steps": max_steps, "the definitions": sha(definitions), "the program": program()}


class Checkpoint:
    def __init__(self, path, who, resume):
        self.lock, self.saved, self.n, self.sum, self.new, self.old = threading.Lock(), {}, 0, "", 0, 0; path = pathlib.Path(path).resolve()
        if resume and not path.exists(): raise Refused("There is no checkpoint to continue from. Start a new check.")
        try: self._open(path, resume)
        except sqlite3.DatabaseError as e:
            if hasattr(self, "db"): self.db.close()
            if "locked" in str(e): raise Refused("This run is in use by another program.") from None
            if resume: raise Refused(f"The checkpoint is damaged ({e}). Start a new check.") from None
            path.unlink(); self._open(path, resume)  # a new run does not need the old file
        try:
            if resume: self._load(who)
            else: self.put("run", {**who, "id": secrets.token_hex(8)})
            self.id = self.get("run")["id"]
        except BaseException: self.db.close(); raise

    def _open(self, path, resume):
        self.db = sqlite3.connect(f"{path.as_uri()}?mode={'rw' if resume else 'rwc'}", uri=True, timeout=0, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA locking_mode=EXCLUSIVE"); self.db.execute("PRAGMA synchronous=FULL"); self.db.execute("BEGIN EXCLUSIVE")  # held until close; the system lets go of it when the process dies
        if not resume: self.db.execute("DROP TABLE IF EXISTS steps"); self.db.execute("CREATE TABLE steps (n INTEGER PRIMARY KEY, name TEXT, body TEXT, sum TEXT)")
        self.db.execute("COMMIT")

    def _load(self, who):
        try:
            state = self.db.execute("PRAGMA integrity_check").fetchone()[0]
            if state != "ok": raise ValueError(state)
            for n, name, body, total in self.db.execute("SELECT n, name, body, sum FROM steps ORDER BY n"):
                if n != self.n + 1 or total != link(self.sum, n, name, body): raise ValueError(f"step {self.n + 1} does not fit its checksum")
                self.n, self.sum = n, total; self.saved[name] = json.loads(body)
            was = self.saved["run"]
        except (sqlite3.DatabaseError, ValueError, KeyError, TypeError) as e: raise Refused(f"The checkpoint is damaged ({str(e)[:120]}). Start a new check.") from None
        changed = [k for k in who if was.get(k) != who[k]] if isinstance(was, dict) else list(who)
        if changed: raise Refused(f"This run cannot be continued, because this changed since it stopped: {', '.join(changed)}. Start a new check.")

    def get(self, name): return self.saved.get(name)

    def put(self, name, body):
        """Returns only when the step is on the disk."""
        with self.lock:
            text = json.dumps(body); total = link(self.sum, self.n + 1, name, text); self.db.execute("INSERT INTO steps VALUES (?, ?, ?, ?)", (self.n + 1, name, text, total)); self.n += 1; self.sum = total; self.saved[name] = body

    def count(self):
        with self.lock: self.new += 1

    def answer(self, step, prompt, ask):
        """(reply, was it saved before). A call that fails is not saved, so it is asked again on resume."""
        name = f"{step} {sha(prompt)}"; reply = self.get(name)
        if reply is not None:
            with self.lock: self.old += 1
            return reply, True
        reply = ask(prompt); self.put(name, reply); return reply, False

    def groups(self, turn, ids):
        """Which claims the second reader sees together. Groups from before the stop stay as they were, so their answers still fit; new claims form one more."""
        kept = []
        while group := self.get(f"group {turn}.{len(kept)}"): kept.append(group)
        rest = [i for i in ids if not any(i in g for g in kept)]
        if rest: self.put(f"group {turn}.{len(kept)}", rest); kept.append(rest)
        return kept

    def close(self): self.db.close()
