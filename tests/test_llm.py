import os, pathlib, stat, sys, tempfile, unittest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tally.llm import Model
class CommandLine(unittest.TestCase):
    def test_runs_in_an_empty_folder(self):
        """The command line lists the files around it. In the shared temporary folder that was slow and showed it other programs' files."""
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "claude"; p.write_text("#!/bin/sh\ncat >/dev/null; ls -A | wc -l\n"); p.chmod(p.stat().st_mode | stat.S_IXUSR); old = os.environ["PATH"]; self.addCleanup(os.environ.__setitem__, "PATH", old); os.environ["PATH"] = f"{d}:{old}"
            self.assertEqual(Model("claude-cli", "x")("hello").strip(), "0")
if __name__ == "__main__": unittest.main()
