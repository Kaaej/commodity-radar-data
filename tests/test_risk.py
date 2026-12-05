"""Checks of the geopolitical risk data before publication (5 Dec 2026, Arthur's choice "La retravailler d'abord":
the risk layer must update itself before it goes online). Run from the repository root:
  python -I -m unittest discover -s tests -v
Nothing is downloaded, committed or pushed (the branch test cuts the network with a dead proxy)."""
import contextlib, copy, datetime, io, json, os, shutil, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from risk_check import check  # noqa: E402
import risk_scores, risk_trend  # noqa: E402

NO_NET = {k: "http://127.0.0.1:9" for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY")}
TODAY = datetime.date(2026, 12, 5)
LEVELS = [(80, "severe"), (60, "high"), (40, "elevated"), (20, "guarded"), (0, "low")]


def lvl(s):
    return next(n for f, n in LEVELS if s >= f)


def risk(n=160, through="2026-11-30"):
    c = {f"{i:03d}": {"s": i % 101, "l": lvl(i % 101), "h": i % 101, "hl": lvl(i % 101), "d": 0, "a": 0, "k": 0, "pv": 0.1} for i in range(n)}
    return {"updated": "2026-12-05", "conflict_through": through, "conflict_from": "2025-11", "c": c,
            "cp": {"hormuz": {"n": 1, "d": 1, "ev": [["2026-09-23", "Strait of Hormuz", 1, "Sailor killed in attack on vessel"]]}},
            "w": [["643", "804", 84810, "s"], ["376", "422", 5533, "g"]]}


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

    # A3 (evaluation of 5 Dec 2026): a trend mostly "down", a wave of level changes or a malformed field is refused
    def test_trend_mostly_down_refused(self):
        d = daily(n=10)
        for i in range(6):
            d["c"][f"{i:03d}"]["t"] = "down"
        self.assertTrue(any("down" in p for p in check(risk(), d, None, None, TODAY)))
        for i in range(5, 6):
            d["c"][f"{i:03d}"]["t"] = "up"
        self.assertEqual(check(risk(), d, None, None, TODAY), [])

    def test_too_many_level_changes_refused(self):
        old = risk()
        for i in range(16):
            code = f"{i * 5 + 1:03d}"
            old["c"][code]["l"] = "severe" if old["c"][code]["l"] != "severe" else "low"
        self.assertTrue(any("level" in p for p in check(risk(), daily(), old, None, TODAY)))
        old["c"]["001"]["l"] = risk()["c"]["001"]["l"]
        self.assertEqual(check(risk(), daily(), old, None, TODAY), [])

    def test_malformed_strait_events_refused(self):
        for bad in (["2026-09-23", "Hormuz", 1], ["23/09/2026", "Hormuz", 1, "t"], ["2026-09-23", "Hormuz", "1", "t"], "x"):
            r = risk(); r["cp"]["hormuz"]["ev"] = [bad]
            self.assertTrue(any("hormuz" in p for p in check(r, daily(), None, None, TODAY)), bad)

    def test_malformed_wars_refused(self):
        for bad in (["643", "804", 84810], ["643", "804", "84810", "s"], ["643", 804, 10, "s"], ["643", "804", -1, "s"], ["643", "804", 10, "x"]):
            r = risk(); r["w"] = [bad]
            self.assertTrue(any("war" in p for p in check(r, daily(), None, None, TODAY)), bad)

    def test_malformed_conflict_from_refused(self):
        for bad in ("2025-1", "2025-13", "2025-11-01", None):
            r = risk(); r["conflict_from"] = bad
            self.assertTrue(any("conflict_from" in p for p in check(r, daily(), None, None, TODAY)), bad)


class SeaFilter(unittest.TestCase):
    """A1: the maritime word must be in the headline; the UCDP place ("near the port of Mocha") does not count."""
    def test_land_strike_near_a_port_refused(self):
        self.assertFalse(risk_scores.is_sea_incident("Yemeni Air Force strikes Houthi targets in Mocha", "near the port of Mocha"))

    def test_ship_incident_kept(self):
        self.assertTrue(risk_scores.is_sea_incident("tanker hit off Mocha", "near the port of Mocha"))


class ScoreGuards(unittest.TestCase):
    """A4: an unmatched UCDP country with 25 deaths or more, or a missing previous year early in the year, stops the build."""
    def test_unknown_country_with_deaths_fails(self):
        with self.assertRaises(ValueError) as e:
            risk_scores.check_unknown({"Kosovo": 3, "Somaliland": 25})
        self.assertIn("Somaliland", str(e.exception))
        risk_scores.check_unknown({"Kosovo": 24})

    def test_missing_previous_year_early_in_year_fails(self):
        with self.assertRaises(ValueError):
            risk_scores.check_previous_year({}, 5, "2026")
        risk_scores.check_previous_year({}, 6, "2026")
        risk_scores.check_previous_year({"004": 10.0}, 2, "2026")


def gdelt_line(root="19", geo="IZ", cols=58):
    c = [""] * cols
    c[28], c[51] = root, geo
    return "\t".join(c) + "\n"


class GdeltDay(unittest.TestCase):
    """A2: a GDELT day whose format changed, or with an abnormally low total, raises and is never cached."""
    FIPS = {"IZ": "368"}

    def test_counts_violent_events_by_country(self):
        lines = [gdelt_line(), gdelt_line(cols=57), gdelt_line(root="04")]
        self.assertEqual(risk_trend.count_events(lines, self.FIPS), {"368": 2})

    def test_column_index_is_action_geo_country(self):
        self.assertEqual(risk_trend.ACTION_GEO_COUNTRY, 51)

    def test_no_line_with_the_expected_columns_raises(self):
        with self.assertRaises(ValueError):
            risk_trend.count_events([gdelt_line(cols=61)] * 5, self.FIPS)

    def test_empty_day_raises(self):
        with self.assertRaises(ValueError):
            risk_trend.count_events([gdelt_line(root="04")] * 5, self.FIPS)

    def test_abnormal_drop_raises(self):
        with self.assertRaises(ValueError):
            risk_trend.count_events([gdelt_line()] * 10, self.FIPS, usual_total=1000)
        self.assertEqual(risk_trend.count_events([gdelt_line()] * 400, self.FIPS, usual_total=1000), {"368": 400})

    def test_empty_day_never_cached(self):
        work = tempfile.mkdtemp()
        saved = (risk_trend.WORK, risk_trend.HIST, risk_trend.OUT, risk_trend.get, risk_trend.fips_to_numeric)
        try:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("day.CSV", gdelt_line(root="04") * 3)
            risk_trend.WORK, risk_trend.HIST = work, os.path.join(work, "h.json")
            risk_trend.OUT = os.path.join(work, "out.json")
            risk_trend.get = lambda url: buf.getvalue()
            risk_trend.fips_to_numeric = lambda: self.FIPS
            with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()):  # not enough days for a trend
                risk_trend.main()
            self.assertEqual(json.load(open(risk_trend.HIST, encoding="utf-8")), {})
        finally:
            risk_trend.WORK, risk_trend.HIST, risk_trend.OUT, risk_trend.get, risk_trend.fips_to_numeric = saved
            shutil.rmtree(work, ignore_errors=True)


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
