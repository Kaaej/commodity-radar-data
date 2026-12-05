"""Checks of the geopolitical risk data before publication (5 Dec 2026, Arthur's choice "La retravailler d'abord":
the risk layer must update itself before it goes online). Run from the repository root:
  python -I -m unittest discover -s tests -v
Nothing is downloaded, committed or pushed (the branch test cuts the network with a dead proxy)."""
import contextlib, copy, datetime, io, json, os, shutil, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from risk_check import check, check_risk, check_daily  # noqa: E402
import risk_scores, risk_trend  # noqa: E402

NO_NET = {k: "http://127.0.0.1:9" for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY")}
TODAY = datetime.date(2026, 12, 5)
LEVELS = [(80, "severe"), (60, "high"), (40, "elevated"), (20, "guarded"), (0, "low")]


def lvl(s):
    return next(n for f, n in LEVELS if s >= f)


def risk(n=160, through="2026-11-30"):
    c = {f"{i:03d}": {"s": i % 101, "l": lvl(i % 101), "h": i % 101, "hl": lvl(i % 101), "d": 0, "a": 0, "k": 0, "pv": 0.1} for i in range(n)}
    return {"updated": "2026-12-05", "conflict_through": through, "conflict_from": "2025-11", "stability_year": "2025", "c": c,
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

    # A4 (2nd evaluation of 5 Dec 2026): a new World Bank year, or --accept-level-changes, lets a wave of level changes through
    def wave(self):
        old = risk()
        for i in range(16):
            code = f"{i * 5 + 1:03d}"
            old["c"][code]["l"] = "severe" if old["c"][code]["l"] != "severe" else "low"
        return old

    def test_level_changes_pass_with_a_new_stability_year(self):
        new = risk(); new["stability_year"] = "2026"
        self.assertEqual(check(new, daily(), self.wave(), None, TODAY), [])

    def test_level_changes_pass_when_accepted_by_hand(self):
        self.assertTrue(check(risk(), daily(), self.wave(), None, TODAY))
        self.assertEqual(check(risk(), daily(), self.wave(), None, TODAY, accept_level_changes=True), [])

    def test_malformed_strait_events_refused(self):
        for bad in (["2026-09-23", "Hormuz", 1], ["23/09/2026", "Hormuz", 1, "t"], ["2026-09-23", "Hormuz", "1", "t"], "x"):
            r = risk(); r["cp"]["hormuz"]["ev"] = [bad]
            self.assertTrue(any("hormuz" in p for p in check(r, daily(), None, None, TODAY)), bad)

    def test_malformed_wars_refused(self):
        for bad in (["643", "804", 84810], ["643", "804", "84810", "s"], ["643", 804, 10, "s"], ["643", "804", -1, "s"], ["643", "804", 10, "x"]):
            r = risk(); r["w"] = [bad]
            self.assertTrue(any("war" in p for p in check(r, daily(), None, None, TODAY)), bad)

    # A5 (2nd evaluation of 5 Dec 2026): the wars table may not be empty nor lose more than half of the published one
    def test_empty_wars_refused(self):
        r = risk(); r["w"] = []
        self.assertTrue(any("war" in p for p in check(r, daily(), None, None, TODAY)))

    def test_wars_halved_against_the_published_file_refused(self):
        old = risk(); old["w"] = old["w"] * 3
        self.assertTrue(any("war" in p for p in check(risk(), daily(), old, None, TODAY)))
        old["w"] = old["w"][:4]
        self.assertEqual(check(risk(), daily(), old, None, TODAY), [])

    def test_malformed_conflict_from_refused(self):
        for bad in ("2025-1", "2025-13", "2025-11-01", None):
            r = risk(); r["conflict_from"] = bad
            self.assertTrue(any("conflict_from" in p for p in check(r, daily(), None, None, TODAY)), bad)


class CheckPerFile(unittest.TestCase):
    """A3 (2nd evaluation of 5 Dec 2026): each file is checked on its own, so a GDELT outage no longer blocks risk.json."""
    def test_stale_trend_does_not_touch_the_risk_checks(self):
        self.assertEqual(check_risk(risk(), None, TODAY), [])
        self.assertTrue(check_daily(daily(date="2026-11-25"), None, TODAY))
        self.assertEqual(check_daily(daily(), daily(), TODAY), [])

    def test_check_still_returns_both(self):
        self.assertEqual(len(check(risk(n=100), daily(date="2026-11-25"), None, None, TODAY)), 2)


FAKE_SCORES = """import datetime, json, os, sys
WORK = os.environ["RISK_CACHE"]
OUT = None
def main():
    if os.environ.get("FAKE_SCORES") == "fail":
        sys.exit("simulated UCDP outage")
    t = datetime.date.today()
    c = {"%03d" % i: {"s": 10, "l": "low", "h": 10, "hl": "low", "d": 0, "a": 0, "k": 0, "pv": 0.1} for i in range(160)}
    json.dump({"updated": t.isoformat(), "conflict_through": (t - datetime.timedelta(days=30)).isoformat(),
               "conflict_from": "2025-11", "stability_year": "2025", "c": c, "cp": {}, "w": [["643", "804", 100, "s"]]},
              open(OUT, "w"))
"""
FAKE_TREND = """import datetime, json, os
WORK = os.environ["RISK_CACHE"]
OUT = None
def main():
    age = 6 if os.environ.get("FAKE_TREND") == "stale" else 1  # a GDELT outage of 5 days leaves a 6-day-old trend
    d = datetime.date.today() - datetime.timedelta(days=age)
    json.dump({"date": d.isoformat(), "c": {"%03d" % i: {"t": "up"} for i in range(50)}}, open(OUT, "w"))
"""


class PerFilePublication(unittest.TestCase):
    """A3: risk.py replaces each file in live/ as soon as it passes its own checks, and still ends FAILED (code 1)
    when the other one fails. The two builders are replaced by fakes, so nothing is downloaded."""
    def run_risk(self, *args, scores="ok", trend="ok", old_levels="low"):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        subprocess.run(["git", "init", "-q", "-b", "main", d], check=True)
        for f in ("risk.py", "risk_check.py", "online.py", "straits.json"):
            shutil.copy(ROOT / f, d)
        Path(d, "risk_scores.py").write_text(FAKE_SCORES, encoding="utf-8")
        Path(d, "risk_trend.py").write_text(FAKE_TREND, encoding="utf-8")
        live = Path(d, "live"); live.mkdir()
        old = {"risk": risk(), "risk_daily": daily(n=60, date="2026-12-01")}  # differs from what the fakes write
        old["risk"]["stability_year"] = "2025"
        for v in old["risk"]["c"].values():
            v["l"] = old_levels
        for n, v in old.items():
            (live / f"{n}.json").write_text(json.dumps(v), encoding="utf-8")
        before = {n: (live / f"{n}.json").read_text(encoding="utf-8") for n in old}
        r = subprocess.run([sys.executable, "-I", "risk.py", *args], cwd=d, capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, **NO_NET, RISK_CACHE=os.path.join(d, "cache"), FAKE_SCORES=scores, FAKE_TREND=trend))
        changed = {n for n in old if (live / f"{n}.json").read_text(encoding="utf-8") != before[n]}
        return r, changed

    def test_gdelt_outage_still_publishes_risk_json(self):
        r, changed = self.run_risk(trend="stale")
        self.assertEqual(changed, {"risk"})
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        last = r.stdout.splitlines()[-1]
        self.assertTrue(last.startswith("FAILED"), last)
        self.assertIn("risk_daily.json", last)

    def test_ucdp_outage_still_publishes_the_trend(self):
        r, changed = self.run_risk(scores="fail")
        self.assertEqual(changed, {"risk_daily"})
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertTrue(r.stdout.splitlines()[-1].startswith("FAILED"))

    def test_dry_run_ok_leaves_live_untouched(self):
        r, changed = self.run_risk("--dry-run")
        self.assertEqual((changed, r.returncode), (set(), 0), r.stdout + r.stderr)
        self.assertTrue(r.stdout.splitlines()[-1].startswith("OK"))

    def test_dry_run_failure_leaves_live_untouched(self):
        r, changed = self.run_risk("--dry-run", trend="stale")
        self.assertEqual((changed, r.returncode), (set(), 1))
        self.assertTrue(r.stdout.splitlines()[-1].startswith("FAILED"))

    def test_accept_level_changes_option(self):
        r, changed = self.run_risk(old_levels="severe")
        self.assertEqual((changed, r.returncode), ({"risk_daily"}, 1))
        r, changed = self.run_risk("--accept-level-changes", old_levels="severe")
        self.assertEqual((changed, r.returncode), ({"risk", "risk_daily"}, 0), r.stdout + r.stderr)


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


WB_ERROR = b'[{"message":[{"id":"120","key":"Invalid value","value":"The provided parameter value is not valid"}]}]'
WB_GOOD = b'[{"page":1},[{"countryiso3code":"FRA","date":"2025","value":0.3}]]'
UCDP_HEADER = b"id,relid,year,best,country,date_start,latitude,longitude\n1,a,2026,3,France,2026-01-02,1,2\n"


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


class FetchCache(unittest.TestCase):
    """A2 (2nd evaluation of 5 Dec 2026): an error answer is never cached; a cached invalid file is downloaded again."""
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.calls = []
        saved = risk_scores.urllib.request.urlopen
        self.addCleanup(setattr, risk_scores.urllib.request, "urlopen", saved)
        risk_scores.urllib.request.urlopen = lambda req, timeout=None: (self.calls.append(req.full_url), FakeResponse(self.body))[1]

    def test_world_bank_error_not_cached(self):
        path = os.path.join(self.dir, "wgi_pv.json")
        self.body = WB_ERROR
        with self.assertRaises(ValueError):
            risk_scores.fetch(risk_scores.WB_URL, path, max_days=30, valid=risk_scores.valid_world_bank)
        self.assertFalse(os.path.exists(path))
        self.body = WB_GOOD
        risk_scores.fetch(risk_scores.WB_URL, path, max_days=30, valid=risk_scores.valid_world_bank)
        self.assertEqual(open(path, "rb").read(), WB_GOOD)

    def test_cached_error_downloaded_again(self):
        path = os.path.join(self.dir, "wgi_pv.json")
        open(path, "wb").write(WB_ERROR)  # left by a run before this fix
        self.body = WB_GOOD
        risk_scores.fetch(risk_scores.WB_URL, path, max_days=30, valid=risk_scores.valid_world_bank)
        self.assertEqual((open(path, "rb").read(), len(self.calls)), (WB_GOOD, 1))

    def test_valid_cache_not_downloaded_again(self):
        path = os.path.join(self.dir, "wgi_pv.json")
        open(path, "wb").write(WB_GOOD)
        risk_scores.fetch(risk_scores.WB_URL, path, max_days=30, valid=risk_scores.valid_world_bank)
        self.assertEqual(self.calls, [])

    def test_ucdp_page_instead_of_csv_not_cached(self):
        path = os.path.join(self.dir, "GEDEvent_v26_0_10.csv")
        self.body = b"<html><body>Service unavailable</body></html>"
        with self.assertRaises(ValueError):
            risk_scores.fetch("https://ucdp.uu.se/downloads/candidateged/GEDEvent_v26_0_10.csv", path, valid=risk_scores.valid_ucdp_csv)
        self.assertFalse(os.path.exists(path))
        self.body = UCDP_HEADER
        risk_scores.fetch("https://ucdp.uu.se/downloads/candidateged/GEDEvent_v26_0_10.csv", path, valid=risk_scores.valid_ucdp_csv)
        self.assertTrue(os.path.exists(path))

    def test_validators(self):
        self.assertFalse(risk_scores.valid_world_bank(b'[{"page":1},[]]'))
        self.assertFalse(risk_scores.valid_world_bank(b"not json"))
        self.assertTrue(risk_scores.valid_world_bank(WB_GOOD))
        self.assertFalse(risk_scores.valid_ucdp_csv(b"id,year\n"))


UCDP = "https://ucdp.uu.se/downloads/candidateged/"
EVENT_COLUMNS = ["id", "country", "best", "adm_1", "where_description", "where_coordinates", "type_of_violence",
                 "side_a", "side_b", "date_start", "latitude", "longitude", "source_headline"]


def events_csv(events):
    """events: [(id, month YYYY-MM, deaths)], one-sided violence in France, without coordinates."""
    rows = [",".join(EVENT_COLUMNS)] + [f"{i},France,{d},,,,3,Gov,Civilians,{m}-10,,,x" for i, m, d in events]
    return ("\n".join(rows) + "\n").encode()


def country_year_zip(year):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("ov.csv", "country,year,sb_total_deaths_best,os_total_deaths_best,ns_total_deaths_best\n"
                             f"France,{year},0,500,0\n")
    return buf.getvalue()


class NewUcdpVersion(unittest.TestCase):
    """A1 (2nd evaluation of 5 Dec 2026): in February, UCDP lists v27 (January) while the country-year file of the
    year just ended comes out around June. The missing months come from the previous version's candidate files."""
    def test_files_of_the_last_two_versions(self):
        page = (f'<a href="{UCDP}GEDEvent_v27_0_1.csv"> <a href="{UCDP}GEDEvent_v26_01_26_09.csv"> '
                f'<a href="{UCDP}GEDEvent_v26_0_10.csv"> <a href="{UCDP}GEDEvent_v25_0_12.csv">')
        cur, prev = risk_scores.candidate_files(page)
        self.assertEqual(cur, [UCDP + "GEDEvent_v27_0_1.csv"])
        self.assertEqual(prev, [UCDP + "GEDEvent_v26_01_26_09.csv", UCDP + "GEDEvent_v26_0_10.csv"])
        self.assertEqual(risk_scores.candidate_files(f'<a href="{UCDP}GEDEvent_v27_0_1.csv">'), ([UCDP + "GEDEvent_v27_0_1.csv"], []))

    def test_months_to_complete(self):
        self.assertEqual(risk_scores.months_to_complete({"2027-01"}), [f"2026-{m:02d}" for m in range(2, 13)])
        self.assertEqual(risk_scores.months_to_complete({f"2026-{m:02d}" for m in range(1, 13)}), [])

    def build(self, v26_months):
        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, True)
        v26 = [(i, f"2026-{m:02d}", 1000 if m == 1 else 10) for i, m in enumerate(v26_months, start=1)]
        net = {
            risk_scores.UCDP_PAGE: (f'<a href="{UCDP}GEDEvent_v27_0_1.csv"> <a href="{UCDP}GEDEvent_v26_0_12.csv"> '
                                    '<a href="https://ucdp.uu.se/downloads/organizedviolencecy/organizedviolencecy-261-csv.zip">').encode(),
            UCDP + "GEDEvent_v27_0_1.csv": events_csv([(100, "2027-01", 10)]),
            UCDP + "GEDEvent_v26_0_12.csv": events_csv(v26),
            "https://ucdp.uu.se/downloads/organizedviolencecy/organizedviolencecy-261-csv.zip": country_year_zip(2025),
            risk_scores.ISO_URL: b"name,alpha-3,country-code\nFrance,FRA,250\nIsrael,ISR,376\nPalestine,PSE,275\n",
            risk_scores.WB_URL: b'[{"page":1},[{"countryiso3code":"FRA","date":"2025","value":0.5}]]',
        }
        saved = (risk_scores.WORK, risk_scores.OUT, risk_scores.urllib.request.urlopen)
        try:
            risk_scores.WORK, risk_scores.OUT = work, os.path.join(work, "risk.json")
            risk_scores.urllib.request.urlopen = lambda req, timeout=None: FakeResponse(net[req.full_url])
            with contextlib.redirect_stdout(io.StringIO()):
                risk_scores.main()
            return json.load(open(risk_scores.OUT, encoding="utf-8"))
        finally:
            risk_scores.WORK, risk_scores.OUT, risk_scores.urllib.request.urlopen = saved

    def test_january_completed_with_the_previous_version(self):
        r = self.build(range(1, 13))
        self.assertEqual((r["conflict_months"], r["conflict_from"], r["conflict_through"]), (12, "2026-02", "2027-01-31"))
        self.assertEqual(r["c"]["250"]["d"], 10 + 11 * 10)  # January 2026 (1000 deaths) is outside the 12 months

    def test_fails_when_no_source_covers_the_missing_months(self):
        with self.assertRaises(ValueError):
            self.build([1])


class StraitEvents(unittest.TestCase):
    """A6 (2nd evaluation of 5 Dec 2026): up to 10 events per strait, so the sheet can list as many incidents as its count."""
    def row(self, i):
        return {"date_start": f"2026-10-{i + 1:02d} 00:00:00.000", "where_coordinates": "Mocha town", "best": "1",
                "source_headline": f"Tanker {i} hit; second headline"}

    def test_keeps_ten_latest_events(self):
        cp = risk_scores.strait_summary([self.row(i) for i in range(12)])
        self.assertEqual((cp["n"], cp["d"], len(cp["ev"])), (12, 12, 10))
        self.assertEqual(cp["ev"][0], ["2026-10-12", "Mocha", 1, "Tanker 11 hit"])
        self.assertEqual(cp["ev"][-1][0], "2026-10-03")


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


class StraitHeadline(unittest.TestCase):
    """The sheet shows the headline that passed the sea filter, not the event's first headline (3rd round, 5 Dec 2026:
    "Houthi attack on al-Makha kills at least four" was shown for an event kept for another headline)."""
    def test_sea_headline_preferred(self):
        import risk_scores
        self.assertEqual(risk_scores.headline("Houthi attack on al-Makha kills four; Tanker hit off Mocha"), "Tanker hit off Mocha")

    def test_first_headline_when_none_is_maritime(self):
        import risk_scores
        self.assertEqual(risk_scores.headline("Clashes in Taiz; Strikes on Hodeidah"), "Clashes in Taiz")


if __name__ == "__main__":
    unittest.main()
