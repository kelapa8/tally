"""One text-in, text-out call. Any OpenAI-compatible server, Anthropic, or the Claude Code command line."""
import json, os, subprocess, tempfile, time, urllib.error, urllib.request


class Model:
    def __init__(self, provider=None, name=None):
        self.provider = provider or os.environ.get("TALLY_PROVIDER") or ("anthropic" if os.environ.get("ANTHROPIC_API_KEY") else "openai" if os.environ.get("OPENAI_API_KEY") else "claude-cli")
        self.name = name or os.environ.get("TALLY_MODEL") or {"anthropic": "claude-sonnet-5-6", "openai": "gpt-5-mini", "claude-cli": "sonnet"}[self.provider]

    def __call__(self, prompt):
        for wait in (2, 8, None):
            try: return getattr(self, "_" + self.provider.replace("-", "_"))(prompt)
            except (urllib.error.URLError, TimeoutError, RuntimeError) as e:
                if wait is None or (isinstance(e, urllib.error.HTTPError) and e.code not in (408, 429, 500, 502, 503, 529)): raise RuntimeError(f"{self.provider} call failed: {e}") from None
                time.sleep(wait)

    def _post(self, url, headers, body):
        r = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **headers})
        with urllib.request.urlopen(r, timeout=180) as f: return json.load(f)

    def _openai(self, prompt):
        base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        d = self._post(base + "/chat/completions", {"Authorization": "Bearer " + os.environ.get("OPENAI_API_KEY", "none")}, {"model": self.name, "messages": [{"role": "user", "content": prompt}]})
        return d["choices"][0]["message"]["content"]

    def _anthropic(self, prompt):
        d = self._post("https://api.anthropic.com/v1/messages", {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"}, {"model": self.name, "max_tokens": 8000, "messages": [{"role": "user", "content": prompt}]})
        return "".join(b.get("text", "") for b in d["content"])

    def _claude_cli(self, prompt):
        with tempfile.TemporaryDirectory(prefix="tally-") as empty:  # it lists the files around it, so give it none
            r = subprocess.run(["claude", "-p", "--safe-mode", "--tools", "", "--no-session-persistence", "--model", self.name], input=prompt, capture_output=True, text=True, timeout=300, cwd=empty)
        if r.returncode: raise RuntimeError((r.stderr or r.stdout)[-200:])
        return r.stdout
