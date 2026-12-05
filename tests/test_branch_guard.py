"""add_live.py and market.py --push publish only from main (5 Dec 2026, after the site's macro update went to the
"civilization" branch). Run from the repository root:  python -I -m unittest discover -s tests -v
Each script is copied into a throwaway git repository; the network is cut by a dead proxy.
Nothing is downloaded, committed or pushed. market.py needs openpyxl: run with ~/venvs/donnees/bin/python, else skipped."""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NO_NET = {k: "http://127.0.0.1:9" for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY")}
VENV = Path.home() / "venvs" / "donnees" / "bin" / "python"


def run_on_branch(branch, script, *args, python=sys.executable):
    d = tempfile.mkdtemp()
    try:
        subprocess.run(["git", "init", "-q", "-b", branch, d], check=True)
        shutil.copy(ROOT / script, d)
        shutil.copy(ROOT / "online.py", d)  # imported by add_live.py since 5 Dec 2026
        os.makedirs(os.path.join(d, "live"))
        Path(d, "in.json").write_text(json.dumps({"events": []}), encoding="utf-8")
        return subprocess.run([str(python), "-I", script, *args], cwd=d, capture_output=True, text=True,
                              timeout=60, env=dict(os.environ, **NO_NET))
    finally:
        shutil.rmtree(d, ignore_errors=True)


class AddLive(unittest.TestCase):
    def test_refuses_another_branch(self):
        r = run_on_branch("civilization", "add_live.py", "in.json")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not on main", r.stdout.splitlines()[-1])

    def test_main_and_dry_run_allowed(self):
        self.assertNotIn("not on main", run_on_branch("main", "add_live.py", "in.json").stdout)
        self.assertNotIn("not on main", run_on_branch("civilization", "add_live.py", "in.json", "--dry-run").stdout)


@unittest.skipUnless(VENV.exists(), "~/venvs/donnees (openpyxl) missing")
class Market(unittest.TestCase):
    def test_push_refused_on_another_branch(self):
        r = run_on_branch("civilization", "market.py", "--push", python=VENV)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not on main", r.stdout.splitlines()[-1])

    def test_without_push_allowed(self):
        self.assertNotIn("not on main", run_on_branch("civilization", "market.py", python=VENV).stdout)
        self.assertNotIn("not on main", run_on_branch("main", "market.py", "--push", python=VENV).stdout)


if __name__ == "__main__":
    unittest.main()
