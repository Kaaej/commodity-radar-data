"""Checks of the geopolitical risk data before publication (5 Dec 2026, Arthur's choice "La retravailler d'abord":
the risk layer must update itself before it goes online). Run from the repository root:
  python -I -m unittest discover -s tests -v
Nothing is downloaded, committed or pushed (the branch test cuts the network with a dead proxy)."""
import copy, datetime, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from risk_check import check  # noqa: E402

NO_NET = {k: "http://127.0.0.1:9" for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY")}
TODAY = datetime.date(2026, 12, 5)
LEVELS = [(80, "severe"), (60, "high"), (40, "elevated"), (20, "guarded"), (0, "low")]


def lvl(s):
    return next(n for f, n in LEVELS if s >= f)


def risk(n=160, through="2026-11-30"):
    c = {f"{i:03d}": {"s": i % 101, "l": lvl(i % 101), "h": i % 101, "hl": lvl(i % 101), "d": 0, "a": 0, "k": 0, "pv": 0.1} for i in range(n)}
    return {"updated": "2026-12-05", "conflict_through": through, "c": c, "cp": {"hormuz": {"n": 1, "d": 0, "ev": []}}, "w": []}


def daily(n=50, date="2026-12-04"):
    return {"date": date, "c": {f"{i:03d}": {"t": "up"} for i in range(n)}}


class Check(unittest.TestCase):
    def test_good_data_passes(self):
        self.assertEqual(check(risk(), daily(), None, None, TODAY), [])
        self.assertEqual(check(risk(), daily(), risk(), daily(), TODAY), [])

    def test_too_few_countries(self):
        self.assertTrue(any("countries" in p for p in check(risk(n=100), daily(), None, None, TODAY)))

    def test_level_not_matching_score(self):
        r = risk(); r["c"]["050"]["l"] = "severe"
        self.assertTrue(any("050" in p for p in check(r, daily(), None, None, TODAY)))
        r = risk(); r["c"]["050"]["hl"] = "low"
        self.assertTrue(any("050" in p for p in check(r, daily(), None, None, TODAY)))

    def test_score_out_of_range(self):
        r = risk(); r["c"]["010"]["s"] = 130
        self.assertTrue(check(r, daily(), None, None, TODAY))

    def test_stale_conflict_data(self):
        self.assertTrue(any("conflict" in p for p in check(risk(through="2026-08-31"), daily(), None, None, TODAY)))

    def test_not_built_today(self):
        r = risk(); r["updated"] = "2026-12-01"
        self.assertTrue(check(r, daily(), None, None, TODAY))

    def test_big_drop_against_the_published_file(self):
        self.assertTrue(any("fewer" in p for p in check(risk(n=150), daily(), risk(n=190), None, TODAY)))

    def test_unknown_strait(self):
        r = risk(); r["cp"]["atlantis"] = {"n": 1, "d": 0, "ev": []}
        self.assertTrue(any("atlantis" in p for p in check(r, daily(), None, None, TODAY)))

    def test_stale_or_empty_trend(self):
        self.assertTrue(check(risk(), daily(date="2026-11-25"), None, None, TODAY))
        self.assertTrue(check(risk(), daily(n=0), None, daily(), TODAY))

    def test_inputs_left_untouched(self):
        r, d = risk(), daily(); r0, d0 = copy.deepcopy(r), copy.deepcopy(d)
        check(r, d, None, None, TODAY)
        self.assertEqual((r, d), (r0, d0))


class Branch(unittest.TestCase):
    def run_on(self, branch, *args):
        d = tempfile.mkdtemp()
        try:
            subprocess.run(["git", "init", "-q", "-b", branch, d], check=True)
            for f in ("risk.py", "risk_check.py", "risk_scores.py", "risk_trend.py", "online.py", "straits.json"):
                shutil.copy(ROOT / f, d)
            os.makedirs(os.path.join(d, "live"))
            return subprocess.run([sys.executable, "-I", "risk.py", *args], cwd=d, capture_output=True, text=True,
                                  timeout=60, env=dict(os.environ, **NO_NET, RISK_CACHE=os.path.join(d, "cache")))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_push_refused_on_another_branch(self):
        r = self.run_on("civilization", "--push")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not on main", r.stdout.splitlines()[-1])

    def test_without_push_allowed_and_fails_cleanly_offline(self):
        r = self.run_on("civilization")
        self.assertNotIn("not on main", r.stdout)
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stdout.splitlines()[-1].startswith("FAILED"))


if __name__ == "__main__":
    unittest.main()
