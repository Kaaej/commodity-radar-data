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


def months12(through):
    import risk_scores
    return sorted(risk_scores.last_months(through[:7], 12))


def risk(n=160, through="2026-11-30"):
    c = {f"{i:03d}": {"s": i % 101, "l": lvl(i % 101), "h": i % 101, "hl": lvl(i % 101), "d": 0, "a": 0, "k": 0, "pv": 0.1} for i in range(n)}
    return {"updated": "2026-12-05", "conflict_through": through, "conflict_from": "2025-11", "stability_year": "2025", "c": c,
            "cp": {"hormuz": {"n": 1, "d": 1, "ev": [["2026-09-23", "Strait of Hormuz", 1, "Sailor killed in attack on vessel"]]}},
            "w": [["643", ["804"], 84810, "s", 20000], ["422", ["376"], 5533, "g", 300]], "w_from": "2025-11",
            "m": {m: 13000 for m in months12(through)}, "me": {m: 2000 for m in months12(through)}}


def daily(n=50, date="2026-12-04"):
    start = (datetime.date.fromisoformat(date) - datetime.timedelta(days=6)).isoformat()
    return {"date": date, "from": start, "c": {f"{i:03d}": {"t": "up"} for i in range(n)}}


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
        for bad in (["643", "804", 84810, "s"], ["643", ["804"], 84810, "s"], ["643", ["804"], "84810", "s", 1],
                    ["643", [804], 10, "s", 1], ["643", [], 10, "s", 1], ["643", ["804"], -1, "s", 1], ["643", ["804"], 10, "x", 1],
                    ["643", ["804"], 10, "s", -1], ["643", ["804"], 10, "s", 1, "x"], ["643", ["804"], 10, "s", 11]):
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

    def test_coalition_and_allies_accepted(self):
        r = risk(); r["w"] = [["364", ["376", "840"], 3862, "s", 26], ["364", ["376"], 30, "s", 0, ["368"]]]
        self.assertEqual(check(r, daily(), None, None, TODAY), [])

    def test_malformed_w_from_refused(self):
        for bad in ("2025-13", None, "2025-11-01"):
            r = risk(); r["w_from"] = bad
            self.assertTrue(any("w_from" in p for p in check(r, daily(), None, None, TODAY)), bad)

    def test_malformed_conflict_from_refused(self):
        for bad in ("2025-1", "2025-13", "2025-11-01", None):
            r = risk(); r["conflict_from"] = bad
            self.assertTrue(any("conflict_from" in p for p in check(r, daily(), None, None, TODAY)), bad)


class MonthlyTotals(unittest.TestCase):
    """A1 (5th evaluation of 5 Dec 2026): a new UCDP monthly file cut to 15 lines, or with every death at 0, passed as
    OK (Russia-Ukraine over 3 months fell from 18,704 to 12,468). risk.json carries the world's deaths (m) and events (me)
    by month; the latest month may not fall under 30% of the median of the 11 months before."""
    def last(self, deaths, events):
        r = risk(); r["m"]["2026-11"], r["me"]["2026-11"] = deaths, events
        return check_risk(r, None, TODAY)

    def test_normal_month_passes(self):
        self.assertEqual(self.last(9000, 1500), [])

    def test_truncated_file_refused(self):
        p = self.last(210, 14)
        self.assertTrue(any("2026-11" in x and "deaths" in x for x in p), p)
        self.assertTrue(any("2026-11" in x and "events" in x for x in p), p)

    def test_deaths_at_zero_refused(self):
        p = self.last(0, 2000)
        self.assertTrue(any("2026-11" in x and "deaths" in x for x in p), p)
        self.assertFalse(any("events" in x for x in p), p)

    def test_threshold_is_30_percent_of_the_median(self):
        self.assertEqual(self.last(3900, 600), [])
        self.assertTrue(self.last(3899, 600))
        self.assertTrue(self.last(3900, 599))

    def test_missing_or_malformed_totals_refused(self):
        for k, bad in (("m", None), ("me", None), ("m", {"2026-11": "x"}), ("m", {})):
            r = risk(); r[k] = bad
            self.assertTrue(any(k in x for x in check_risk(r, None, TODAY)), (k, bad))


class WarGrouping(unittest.TestCase):
    """A1 (3rd evaluation of 5 Dec 2026): a coalition keeps one entry with its whole toll, distinct campaigns stay apart,
    and each entry carries the deaths of the last 3 months. Events: (kind, links, deaths, month); links are
    (side A, side B) for "s" and (soil, government) for "g"."""
    LAST3 = {"2026-08", "2026-09", "2026-10"}

    def test_coalition_is_one_entry_with_its_whole_toll(self):
        ev = [("s", [("364", "376"), ("364", "840")], 100, "2026-03-01"), ("s", [("364", "376")], 3, "2026-09-01"),
              ("s", [("840", "364"), ("376", "364")], 10, "2026-10-01")]
        self.assertEqual(risk_scores.group_wars(ev, self.LAST3), [["364", ["376", "840"], 113, "s", 13]])

    def test_distinct_campaigns_stay_apart(self):
        ev = [("s", [("364", "376"), ("364", "840")], 100, "2026-03-01"), ("s", [("368", "376"), ("368", "840")], 40, "2026-03-01"),
              ("s", [("364", "368")], 30, "2026-02-01")]
        self.assertEqual(risk_scores.group_wars(ev, self.LAST3),
                         [["364", ["376", "840"], 100, "s", 0], ["368", ["376", "840"], 40, "s", 0], ["364", ["368"], 30, "s", 0]])

    def test_two_single_states_in_code_order(self):
        self.assertEqual(risk_scores.group_wars([("s", [("804", "643")], 50, "2026-10-01")], self.LAST3), [["643", ["804"], 50, "s", 50]])

    def test_foreign_coalition_on_a_soil(self):
        ev = [("g", [("887", "840"), ("887", "826")], 20, "2026-01-02"), ("g", [("887", "840"), ("887", "826")], 10, "2026-01-03"),
              ("g", [("422", "376")], 30, "2026-09-01"), ("g", [("422", "376")], 30, "2026-09-02")]
        self.assertEqual(risk_scores.group_wars(ev, self.LAST3), [["422", ["376"], 60, "g", 60], ["887", ["826", "840"], 30, "g", 0]])

    def test_under_25_deaths_left_out(self):
        self.assertEqual(risk_scores.group_wars([("s", [("643", "804")], 24, "2026-10-01")], self.LAST3), [])

    def test_several_governments_on_both_sides(self):
        ev = [("s", [("100", "300"), ("100", "400"), ("200", "300"), ("200", "400"), ("200", "500")], 30, "2026-10-01")]
        self.assertEqual(risk_scores.group_wars(ev, self.LAST3), [["100", ["300", "400", "500"], 30, "s", 30, ["200"]]])

    # A2 (5th evaluation of 5 Dec 2026): "Houthi forces fight in Iraq, about 27 deaths" was 3 events of one day (29 July
    # 2026, Mosul and Diyala), a UCDP coding error; a war on a foreign soil needs events on 2 distinct days at least
    HOUTHIS_IN_IRAQ = [("g", [("368", "887")], 9, "2026-07-29"), ("g", [("368", "887")], 9, "2026-07-29"),
                       ("g", [("368", "887")], 9, "2026-07-29")]

    def test_foreign_soil_war_of_a_single_day_set_aside_and_listed(self):
        dropped = []
        self.assertEqual(risk_scores.group_wars(self.HOUTHIS_IN_IRAQ, self.LAST3, dropped=dropped), [])
        self.assertEqual(dropped, [["368", ["887"], 27, "g", 0]])

    def test_foreign_soil_war_on_two_days_kept(self):
        ev = self.HOUTHIS_IN_IRAQ[:2] + [("g", [("368", "887")], 9, "2026-07-30")]
        dropped = []
        self.assertEqual(risk_scores.group_wars(ev, self.LAST3, dropped=dropped), [["368", ["887"], 27, "g", 0]])
        self.assertEqual(dropped, [])

    def test_war_between_states_of_a_single_day_kept(self):
        ev = [("s", [("116", "764")], 30, "2026-07-24")]
        self.assertEqual(risk_scores.group_wars(ev, self.LAST3), [["116", ["764"], 30, "s", 0]])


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
    through = t - datetime.timedelta(days=30)
    months = ["%d-%02d" % (through.year - (through.month <= k), (through.month - 1 - k) % 12 + 1) for k in range(12)]
    json.dump({"updated": t.isoformat(), "conflict_through": through.isoformat(),
               "conflict_from": "2025-11", "stability_year": "2025", "c": c, "cp": {}, "w": [["643", ["804"], 100, "s", 30]],
               "w_from": "2025-11", "m": {m: 13000 for m in months}, "me": {m: 2000 for m in months}},
              open(OUT, "w"))
"""
FAKE_TREND = """import datetime, json, os
WORK = os.environ["RISK_CACHE"]
OUT = None
def main():
    age = 6 if os.environ.get("FAKE_TREND") == "stale" else 1  # a GDELT outage of 5 days leaves a 6-day-old trend
    d = datetime.date.today() - datetime.timedelta(days=age)
    json.dump({"date": d.isoformat(), "from": (d - datetime.timedelta(days=6)).isoformat(),
               "c": {"%03d" % i: {"t": "up"} for i in range(50)}}, open(OUT, "w"))
"""


class PerFilePublication(unittest.TestCase):
    """A3: risk.py replaces each file in live/ as soon as it passes its own checks, and still ends FAILED (code 1)
    when the other one fails. The two builders are replaced by fakes, so nothing is downloaded."""
    def run_risk(self, *args, scores="ok", trend="ok", old_levels="low", in_live=True, last=None):
        """in_live: the old files are in live/; last: {name: file} already in the cache's last/ folder."""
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
            if in_live:
                (live / f"{n}.json").write_text(json.dumps(v), encoding="utf-8")
        self.last = Path(d, "cache", "last")
        for n, v in (last or {}).items():
            self.last.mkdir(parents=True, exist_ok=True)
            (self.last / f"{n}.json").write_text(json.dumps(v), encoding="utf-8")
        read = lambda n: (live / f"{n}.json").read_text(encoding="utf-8") if (live / f"{n}.json").exists() else None
        before = {n: read(n) for n in old}
        r = subprocess.run([sys.executable, "-I", "risk.py", *args], cwd=d, capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, **NO_NET, RISK_CACHE=os.path.join(d, "cache"), FAKE_SCORES=scores, FAKE_TREND=trend))
        changed = {n for n in old if read(n) != before[n]}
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
        last = r.stdout.splitlines()[-1]
        self.assertTrue(last.startswith("FAILED: risk.json blocked by the cap of level changes"), last)
        self.assertIn("rerun with --accept-level-changes", last)
        r, changed = self.run_risk("--accept-level-changes", old_levels="severe")
        self.assertEqual((changed, r.returncode), ({"risk", "risk_daily"}, 0), r.stdout + r.stderr)

    # A4 (4th evaluation of 5 Dec 2026): with live/ empty, the comparison checks ran against nothing; the last output
    # that passed is kept in the cache (last/) and used as the reference when live/ has no copy
    def test_dry_run_keeps_its_output_in_the_cache(self):
        r, _ = self.run_risk("--dry-run", in_live=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for n in ("risk", "risk_daily"):
            self.assertTrue((self.last / f"{n}.json").exists(), n)
        self.assertEqual(json.loads((self.last / "risk.json").read_text())["c"]["000"]["l"], "low")

    def test_empty_live_compared_with_the_last_output(self):
        old = risk()
        for v in old["c"].values():
            v["l"] = "severe"
        r, _ = self.run_risk("--dry-run", in_live=False, last={"risk": old})
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        last = r.stdout.splitlines()[-1]
        self.assertIn("level-change cap", last)
        self.assertIn("last", last)  # says which reference was used

    def test_failed_output_does_not_replace_the_last_one(self):
        old = risk()
        for v in old["c"].values():
            v["l"] = "severe"
        self.run_risk("--dry-run", in_live=False, last={"risk": old})
        self.assertEqual(json.loads((self.last / "risk.json").read_text())["c"]["000"]["l"], "severe")

    def test_live_copy_preferred_to_the_last_output(self):
        old = risk()
        for v in old["c"].values():
            v["l"] = "severe"
        r, _ = self.run_risk("--dry-run", last={"risk": old})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class SeaFilter(unittest.TestCase):
    """A1: the maritime word must be in the headline; the UCDP place ("near the port of Mocha") does not count."""
    def test_land_strike_near_a_port_refused(self):
        self.assertFalse(risk_scores.is_sea_incident("Yemeni Air Force strikes Houthi targets in Mocha", "near the port of Mocha"))

    def test_ship_incident_kept(self):
        self.assertTrue(risk_scores.is_sea_incident("tanker hit off Mocha", "near the port of Mocha"))

    # A2 (4th evaluation of 5 Dec 2026): "port city" / "port town" names a town on land, not a ship or a harbour
    def test_port_city_and_port_town_refused(self):
        self.assertFalse(risk_scores.is_sea_incident("Houthi attack on the port city of Al Mukha kills four", ""))
        self.assertFalse(risk_scores.is_sea_incident("Shelling of the port town of Mocha", ""))
        self.assertFalse(risk_scores.is_sea_incident("US, Israeli strikes hit Iran port city near Hormuz strait", ""))

    def test_port_itself_still_kept(self):
        self.assertTrue(risk_scores.is_sea_incident("Drone strike on Hodeidah port", ""))
        self.assertTrue(risk_scores.is_sea_incident("Missile hits port city; tanker set ablaze", ""))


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


def war_csv(events):
    """events: [(id, date YYYY-MM-DD, deaths, country of the event, side_a, side_b)], state-based violence; with
    "Civilians" as side_b, one-sided violence (fills the months, as real files have events every month)."""
    rows = [",".join(EVENT_COLUMNS)] + [f'{i},{c},{d},,,,{3 if b == "Civilians" else 1},"{a}","{b}",{day},,,x' for i, day, d, c, a, b in events]
    return ("\n".join(rows) + "\n").encode()


def zipped(name, data):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, data)
    return buf.getvalue()


IR, IL_US = "Government of Iran", "Government of Israel, Government of United States of America"
OV = "https://ucdp.uu.se/downloads/organizedviolencecy/organizedviolencecy-261-csv.zip"
GED = "https://ucdp.uu.se/downloads/ged/ged261-csv.zip"


class WarWindow(unittest.TestCase):
    """A1 (3rd evaluation of 5 Dec 2026): wars are counted over the same 12 months as d (conflict_from to
    conflict_through), the missing months of last year taken event by event from the yearly GED file, never x12/n."""
    THIS_YEAR = ([(1, "2026-02-10", 200, "Iran", IR, IL_US), (2, "2026-09-03", 20, "Iran", IR, IL_US)]
                 + [(50 + m, f"2026-{m:02d}-05", 0, "Lebanon", "Government of Lebanon", "Civilians") for m in range(1, 11)]
                 + [(3, "2026-10-01", 5, "Lebanon", IR, "Government of Israel")])
    LAST_YEAR = [(9, "2025-06-15", 900, "Iran", IR, IL_US), (10, "2025-12-02", 30, "Iran", IR, IL_US)]

    WB = b'[{"page":1},[{"countryiso3code":"IRN","date":"2025","value":-1.5}]]'

    def build(self, ged=True, page_down=False, work=None, wb=None, wb_down=False, last_file=None):
        """wb: World Bank answer; wb_down: the World Bank API raises; last_file: bytes of the latest candidate file."""
        work = work or tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, True)
        page = f'<a href="{UCDP}GEDEvent_v26_01_26_09.csv"> <a href="{UCDP}GEDEvent_v26_0_10.csv"> <a href="{OV}">'
        net = {
            risk_scores.UCDP_PAGE: (page + (f' <a href="{GED}">' if ged else "")).encode(),
            UCDP + "GEDEvent_v26_01_26_09.csv": war_csv(self.THIS_YEAR[:-2]),
            UCDP + "GEDEvent_v26_0_10.csv": last_file or war_csv(self.THIS_YEAR[-2:]),
            OV: zipped("ov.csv", "country,year,sb_total_deaths_best,os_total_deaths_best,ns_total_deaths_best\nIran,2025,1200,0,0\n"),
            GED: zipped("GEDEvent_v26_1.csv", war_csv(self.LAST_YEAR).decode()),
            risk_scores.ISO_URL: (b"name,alpha-3,country-code\nIran,IRN,364\nIsrael,ISR,376\nLebanon,LBN,422\n"
                                  b"United States,USA,840\nPalestine,PSE,275\n\"Taiwan, Province of China\",TWN,158\n"),
            risk_scores.WB_URL: wb or self.WB,
        }
        out = io.StringIO()

        def urlopen(req, timeout=None):
            if page_down and req.full_url == risk_scores.UCDP_PAGE:
                raise risk_scores.urllib.error.URLError("timed out")
            if wb_down and req.full_url == risk_scores.WB_URL:
                raise risk_scores.urllib.error.URLError("simulated World Bank outage")
            return FakeResponse(net[req.full_url])
        saved = (risk_scores.WORK, risk_scores.OUT, risk_scores.urllib.request.urlopen)
        try:
            risk_scores.WORK, risk_scores.OUT = work, os.path.join(work, "risk.json")
            risk_scores.urllib.request.urlopen = urlopen
            with contextlib.redirect_stdout(out):
                risk_scores.main()
            return json.load(open(risk_scores.OUT, encoding="utf-8")), out.getvalue()
        finally:
            risk_scores.WORK, risk_scores.OUT, risk_scores.urllib.request.urlopen = saved

    def test_same_twelve_months_as_d_without_annualising(self):
        r, _ = self.build()
        self.assertEqual((r["conflict_from"], r["w_from"], r["conflict_through"]), ("2025-11", "2025-11", "2026-10-31"))
        # 200 + 20 + 5 this year, 30 in December 2025; June 2025 is outside the 12 months; no x12/10
        self.assertEqual(r["w"], [["364", ["376", "840"], 255, "s", 25]])

    def test_world_totals_by_month_written(self):
        r, _ = self.build()
        self.assertEqual((r["m"]["2025-12"], r["m"]["2026-01"], r["m"]["2026-02"], r["m"]["2026-10"]), (30, 0, 200, 5))
        self.assertEqual((r["me"]["2025-12"], r["me"]["2026-02"], r["me"]["2026-10"]), (1, 2, 2))
        self.assertNotIn("2025-06", r["m"])  # outside the 12 months
        self.assertEqual(sorted(r["m"]), sorted(r["me"]))

    def test_without_a_source_for_last_year_counts_from_january(self):
        r, out = self.build(ged=False)
        self.assertEqual((r["w_from"], r["w"]), ("2026-01", [["364", ["376", "840"], 225, "s", 25]]))
        self.assertIn("w_from", out)


class UcdpPageDown(unittest.TestCase):
    """A2 (3rd evaluation of 5 Dec 2026): when the UCDP downloads page does not answer, the build uses the files
    already in the cache and says so, instead of failing."""
    def test_cached_files_used_and_said(self):
        t = WarWindow(); t._cleanups = []
        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, True)
        first, _ = t.build(work=work)
        again, out = t.build(page_down=True, work=work)
        self.assertEqual(again["w"], first["w"])
        self.assertEqual(again["c"], first["c"])
        self.assertIn("UCDP downloads page unreachable", out)
        self.assertIn("UCDP downloads page unreachable", " ".join(risk_scores.NOTES))

    def test_fails_when_nothing_is_cached(self):
        t = WarWindow(); t._cleanups = []
        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, True)
        with self.assertRaises(SystemExit):
            t.build(page_down=True, work=work)


class WorldBankNames(unittest.TestCase):
    """A1 (4th evaluation of 5 Dec 2026): the World Bank gives no ISO code for "Taiwan, China" (and Jersey, Reunion,
    Martinique...); those rows were dropped, so Taiwan had no score. They are matched by name."""
    def test_taiwan_matched_by_name(self):
        wb = (b'[{"page":1},[{"countryiso3code":"IRN","date":"2025","value":-1.5},'
              b'{"countryiso3code":"","country":{"id":"","value":"Taiwan, China"},"date":"2025","value":0.9987}]]')
        r, _ = WarWindow.build(self._t(), wb=wb)
        self.assertEqual(r["c"]["158"]["pv"], 1.0)
        self.assertEqual(r["c"]["158"]["s"], 0)

    def test_name_aliases_cover_the_territories_without_code(self):
        for name in ("Taiwan, China", "Jersey", "Reunion", "Martinique", "French Guiana"):
            self.assertIn(name, risk_scores.WB_ALIAS)

    def _t(self):
        t = WarWindow(); t._cleanups = []
        self.addCleanup(t.doCleanups)
        return t


class WorldBankDown(unittest.TestCase):
    """A3 (4th evaluation of 5 Dec 2026): a World Bank outage with a valid cached file, even older than 30 days, uses
    the cache (an annual indicator) and says so, instead of blocking risk.json."""
    def setUp(self):
        self.t = WarWindow(); self.t._cleanups = []
        self.addCleanup(self.t.doCleanups)

    def test_old_cache_used_and_said(self):
        work = tempfile.mkdtemp()
        first, _ = self.t.build(work=work)
        p = os.path.join(work, "wgi_pv.json")
        old = os.path.getmtime(p) - 40 * 86400
        os.utime(p, (old, old))
        again, out = self.t.build(work=work, wb_down=True)
        self.assertEqual(again["c"], first["c"])
        self.assertIn("World Bank", out)
        self.assertTrue(any("World Bank" in n and "cache" in n for n in risk_scores.NOTES), risk_scores.NOTES)

    def test_fails_without_a_cached_file(self):
        with self.assertRaises(Exception):
            self.t.build(wb_down=True)


class UcdpSides(unittest.TestCase):
    """A5 (4th evaluation of 5 Dec 2026): a war between states whose sides name no known government (UCDP renaming
    "Government of" into something else) would vanish from w without warning; a new column name gave a bare KeyError."""
    def setUp(self):
        self.t = WarWindow(); self.t._cleanups = []
        self.addCleanup(self.t.doCleanups)

    def test_state_war_without_a_known_government_stops_the_build(self):
        bad = war_csv([(7, "2026-10-02", 40, "Iran", "Govt. of Iran", "Govt. of Israel")])
        with self.assertRaises(ValueError) as e:
            self.t.build(last_file=bad)
        self.assertIn("Govt. of Iran", str(e.exception))

    def test_small_state_event_without_a_known_government_tolerated(self):
        ok = war_csv([(7, "2026-10-02", 3, "Iran", "Govt. of Iran", "Govt. of Israel")])
        self.t.build(last_file=ok)

    def test_unclear_actors_placeholder_tolerated(self):
        # UCDP candidate files code state-based events of unclear actors "XXX<country number>" on both sides
        self.t.build(last_file=war_csv([(7, "2026-10-02", 400, "Iran", "XXX630", "XXX630")]))

    # A2 (5th evaluation of 5 Dec 2026): a war on a foreign soil of a single day is left out of w and named in NOTES
    def test_single_day_foreign_soil_war_listed_in_notes(self):
        one_day = war_csv([(7, "2026-10-02", 20, "Lebanon", "Government of Israel", "Hezbollah"),
                           (8, "2026-10-02", 20, "Lebanon", "Government of Israel", "Hezbollah")])
        r, _ = self.t.build(last_file=one_day)
        self.assertFalse(any(w[0] == "422" for w in r["w"]), r["w"])
        self.assertTrue(any("set aside" in n and "422" in n and "376" in n for n in risk_scores.NOTES), risk_scores.NOTES)

    def test_renamed_column_named_in_the_error(self):
        data = war_csv(WarWindow.THIS_YEAR[-2:]).replace(b"side_a,", b"side_a_name,", 1)
        with self.assertRaises(ValueError) as e:
            self.t.build(last_file=data)
        self.assertIn("side_a", str(e.exception))
        self.assertIn("missing", str(e.exception))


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


class TrendWindow(unittest.TestCase):
    """A3 (3rd evaluation of 5 Dec 2026): with GDELT days missing, the "last 7 days" could cover 10 calendar days or
    more and still be compared with a week. The build refuses a window over 8 calendar days and writes its first day."""
    def run_trend(self, missing):
        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, True)
        today = datetime.date.today()
        hist = {(today - datetime.timedelta(days=i)).strftime("%Y%m%d"): {"368": 10} for i in range(1, 65) if i not in missing}
        json.dump(hist, open(os.path.join(work, "h.json"), "w"))
        saved = (risk_trend.WORK, risk_trend.HIST, risk_trend.OUT, risk_trend.get, risk_trend.fips_to_numeric)
        self.addCleanup(lambda: [setattr(risk_trend, k, v) for k, v in zip(("WORK", "HIST", "OUT", "get", "fips_to_numeric"), saved)])
        risk_trend.WORK, risk_trend.HIST, risk_trend.OUT = work, os.path.join(work, "h.json"), os.path.join(work, "out.json")
        risk_trend.get = lambda url: (_ for _ in ()).throw(OSError("offline"))
        risk_trend.fips_to_numeric = lambda: {"IZ": "368"}
        with contextlib.redirect_stdout(io.StringIO()):
            risk_trend.main()
        return json.load(open(risk_trend.OUT, encoding="utf-8")), today

    def test_window_dates_written(self):
        out, today = self.run_trend(missing=set())
        self.assertEqual((out["from"], out["date"]), ((today - datetime.timedelta(days=7)).isoformat(), (today - datetime.timedelta(days=1)).isoformat()))

    def test_eight_calendar_days_accepted(self):
        out, today = self.run_trend(missing={3})
        self.assertEqual(out["from"], (today - datetime.timedelta(days=8)).isoformat())

    def test_window_over_eight_calendar_days_refused(self):
        with self.assertRaises(SystemExit) as e:
            self.run_trend(missing={2, 3, 4})
        self.assertIn("calendar days", str(e.exception))

    def test_check_daily_refuses_a_long_or_undated_window(self):
        self.assertEqual(check_daily(dict(daily(), **{"from": "2026-11-28"}), None, TODAY), [])
        self.assertTrue(any("8 calendar days" in p for p in check_daily(dict(daily(), **{"from": "2026-11-26"}), None, TODAY)))
        self.assertTrue(any("from" in p for p in check_daily({k: v for k, v in daily().items() if k != "from"}, None, TODAY)))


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
