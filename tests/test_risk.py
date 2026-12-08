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
    first = months12(through)[0]
    return {"updated": "2026-12-05", "conflict_through": through, "conflict_from": first, "stability_year": "2025", "c": c,
            "cp": {"hormuz": {"n": 1, "d": 1, "ev": [["2026-09-23", "Strait of Hormuz", 1, "Sailor killed in attack on vessel"]]}},
            "w": [["643", ["804"], 84810, "s", 20000], ["422", ["376"], 5533, "g", 300]], "w_from": first,
            "m": {m: 13000 for m in months12(through)}, "me": {m: 2000 for m in months12(through)}, "il_projected": False}


def daily(n=50, date="2026-12-04"):
    start = (datetime.date.fromisoformat(date) - datetime.timedelta(days=6)).isoformat()
    # no trend for most countries, as in the real files (7th evaluation of 5 Dec 2026: more than a third "up" is refused)
    return {"date": date, "from": start, "c": {f"{i:03d}": {"t": None} for i in range(n)}}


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
        new, old = risk(), self.wave()
        new["stability_year"] = "2026"
        for k in self.moved(old, new):
            new["c"][k]["pv"] = 0.4
        self.assertEqual(check(new, daily(), old, None, TODAY), [])

    def moved(self, old, new):
        return [k for k in new["c"] if new["c"][k]["l"] != old["c"][k]["l"]]

    # A4 (6th evaluation of 5 Dec 2026): a new stability_year raised the cap, it no longer lifts it; the moves it lets
    # through are those of countries whose stability index (pv) moved
    def test_new_stability_year_does_not_excuse_moves_with_the_same_index(self):
        new = risk(); new["stability_year"] = "2026"
        p = check_risk(new, self.wave(), TODAY)
        self.assertTrue(any("level-change cap" in x and "stability index" in x for x in p), p)

    def test_new_stability_year_raises_the_cap_without_removing_it(self):
        old, new = risk(), risk()
        new["stability_year"] = "2026"
        for i in range(31):
            code = f"{i * 5 + 1:03d}"
            old["c"][code]["l"] = "severe" if old["c"][code]["l"] != "severe" else "low"
            new["c"][code]["pv"] = 0.4
        p = check_risk(new, old, TODAY)
        self.assertTrue(any("level-change cap" in x and "31" in x for x in p), p)
        old["c"]["001"]["l"] = new["c"]["001"]["l"]
        self.assertEqual(check_risk(new, old, TODAY), [])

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
ALIAS = {"Russia": "RUS"}  # short names of the real risk_scores.ALIAS, read by risk.py for the FAILED line
def main():
    if os.environ.get("FAKE_SCORES") == "fail":
        sys.exit("simulated UCDP outage")
    t = datetime.date.today()
    c = {"%03d" % i: {"s": 10, "l": "low", "h": 10, "hl": "low", "d": 0, "a": 0, "k": 0, "pv": 0.1} for i in range(160)}
    through = t - datetime.timedelta(days=30)
    months = ["%d-%02d" % (through.year - (through.month <= k), (through.month - 1 - k) % 12 + 1) for k in range(12)]
    cp = {"hormuz": {"n": 1, "d": 1, "ev": [["2026-09-23", "Strait of Hormuz", 1, "Sailor killed in attack on vessel"]]}}
    w = [["643", ["804"], 84810, "s", 20000], ["422", ["376"], 5533, "g", 300]]
    m = {m: 13000 for m in months}
    if os.environ.get("FAKE_SCORES") in ("cut", "cum_half"):  # a cut UCDP file: Russia-Ukraine loses most of its deaths
        w[0] = ["643", ["804"], 20000, "s", 5000]
    if os.environ.get("FAKE_SCORES") == "cum_half":  # every month cut alike: nothing to see inside the 12 months
        m = {m: 3250 for m in months}
    if os.environ.get("FAKE_SCORES") == "rescale":  # World Bank index passed to a 0 to 100 scale (wb_rescale)
        for v in c.values():
            v["pv"] = 52.0
    if os.environ.get("FAKE_SCORES") == "strait_gone":  # a UCDP revision recodes the Hormuz incidents (hormuz_recoded)
        cp = {}
    json.dump({"updated": t.isoformat(), "conflict_through": through.isoformat(),
               "conflict_from": months[-1], "stability_year": "2025", "c": c, "cp": cp, "w": w,
               "w_from": months[-1], "m": m, "me": {m: 2000 for m in months}, "il_projected": False},
              open(OUT, "w"))
"""
FAKE_TREND = """import datetime, json, os, sys
WORK = os.environ["RISK_CACHE"]
OUT = None
ACCEPT = False  # set by risk.py --accept-trend
REFUSED = {}
def main():
    if os.environ.get("FAKE_TREND") in ("holiday", "broken") and not ACCEPT:  # two days refused: the window fails a week
        REFUSED.update({"20261225": "Christmas Day", "20261224": "Christmas Eve"})
        if os.environ.get("FAKE_TREND") == "broken":
            REFUSED["20261223"] = None
        sys.exit("GDELT days missing: the last 7 days on file cover 9 calendar days; trend not built")
    age = 6 if os.environ.get("FAKE_TREND") == "stale" else 1  # a GDELT outage of 5 days leaves a 6-day-old trend
    d = datetime.date.today() - datetime.timedelta(days=age)
    json.dump({"date": d.isoformat(), "from": (d - datetime.timedelta(days=6)).isoformat(),
               "c": {"%03d" % i: {"t": "up" if i < 8 else None} for i in range(50)}}, open(OUT, "w"))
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
        # the reference's Hormuz incident falls inside the fakes' 90-day window whatever the day the tests run
        old["risk"]["cp"]["hormuz"]["ev"][0][0] = (datetime.date.today() - datetime.timedelta(days=40)).isoformat()
        for v in old["risk"]["c"].values():
            v["l"] = old_levels
        for n, v in old.items():
            if in_live:
                (live / f"{n}.json").write_text(json.dumps(v), encoding="utf-8")
        Path(d, "cache").mkdir()
        Path(d, "cache", "iso.csv").write_text("name,alpha-3,country-code\nRussian Federation,RUS,643\nUkraine,UKR,804\n", encoding="utf-8")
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

    # 6th evaluation of 5 Dec 2026: a cut file also moves levels; letting it through by hand would publish it. Since the
    # 7th evaluation a cut file trips the months (cum_half), which withholds every option
    def test_accept_level_changes_not_offered_for_a_cut_file(self):
        r, changed = self.run_risk("--dry-run", scores="cum_half", old_levels="severe")
        last = r.stdout.splitlines()[-1]
        self.assertEqual(r.returncode, 1, last)
        self.assertNotIn("rerun with", last)
        self.assertIn("643", last)

    # 8th evaluation of 5 Dec 2026: cap and war drop together, without a month problem, name both options; the FAILED
    # line names the countries
    def test_cap_and_war_drop_name_both_options(self):
        r, _ = self.run_risk("--dry-run", scores="cut", old_levels="severe")
        last = r.stdout.splitlines()[-1]
        self.assertEqual(r.returncode, 1, last)
        self.assertIn("rerun with --accept-level-changes --accept-war-drops", last)
        self.assertIn("the cap of level changes and a war losing more than half its toll", last)
        self.assertIn("war Russia (643) against Ukraine (804)", last)
        r, _ = self.run_risk("--dry-run", "--accept-level-changes", "--accept-war-drops", scores="cut", old_levels="severe")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_strait_gone_offers_its_option(self):
        r, _ = self.run_risk("--dry-run", scores="strait_gone")
        last = r.stdout.splitlines()[-1]
        self.assertEqual(r.returncode, 1, last)
        self.assertIn("rerun with --accept-strait-drop", last)
        self.assertIn("hormuz", last)
        r, _ = self.run_risk("--dry-run", "--accept-strait-drop", scores="strait_gone")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.splitlines()[-1].startswith("OK"))

    def test_options_documented_in_the_header(self):
        doc = (ROOT / "risk.py").read_text(encoding="utf-8").split('"""')[1]
        for opt in ("--dry-run", "--push", "--accept-level-changes", "--accept-war-drops", "--accept-strait-drop", "--accept-trend"):
            self.assertIn(opt, doc)

    # 9th evaluation of 5 Dec 2026: two GDELT days refused for a known reason (Christmas) failed the trend for a week
    def test_holiday_days_offer_accept_trend(self):
        r, _ = self.run_risk("--dry-run", trend="holiday")
        last = r.stdout.splitlines()[-1]
        self.assertEqual(r.returncode, 1, last)
        self.assertIn("rerun with --accept-trend", last)
        self.assertIn("Christmas Day", last)
        r, _ = self.run_risk("--dry-run", "--accept-trend", trend="holiday")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_day_low_without_reason_offers_nothing(self):
        r, _ = self.run_risk("--dry-run", trend="broken")
        last = r.stdout.splitlines()[-1]
        self.assertEqual(r.returncode, 1, last)
        self.assertNotIn("rerun with", last)

    def test_scale_problem_offers_no_option(self):
        r, _ = self.run_risk("--dry-run", scores="rescale", old_levels="severe")
        last = r.stdout.splitlines()[-1]
        self.assertEqual(r.returncode, 1, last)
        self.assertIn("stability scale", last)
        self.assertNotIn("rerun with", last)

    # 7th evaluation of 5 Dec 2026: cum_half was refused, but the FAILED line offered --accept-war-drops; a month problem
    # (against the reference or inside the 12 months) withholds every option
    def test_cum_half_offered_no_option(self):
        r, changed = self.run_risk("--dry-run", scores="cum_half")
        last = r.stdout.splitlines()[-1]
        self.assertEqual((changed, r.returncode), (set(), 1), last)
        self.assertIn("643", last)
        self.assertIn("months", last)
        self.assertNotIn("rerun with", last)

    def test_war_drop_alone_offers_its_option(self):
        r, _ = self.run_risk("--dry-run", scores="cut")
        last = r.stdout.splitlines()[-1]
        self.assertEqual(r.returncode, 1, last)
        self.assertIn("rerun with --accept-war-drops", last)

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

    # A2 (8th evaluation of 5 Dec 2026): "8 fishermen killed as 93 Saudi air, missile strikes hit Yemen" was counted as an
    # incident at sea; "fishermen" alone needs a word of the sea or of a boat, a ship or a port suffices on its own
    def test_fishermen_alone_refused(self):
        self.assertFalse(risk_scores.is_sea_incident("8 fishermen killed as 93 Saudi air, missile strikes hit Yemen", ""))
        self.assertFalse(risk_scores.is_sea_incident("Fishing village shelled in Hodeidah", ""))

    def test_each_headline_judged_on_its_own(self):
        # the real event 647471: UCDP joins the headlines of its sources with ";", and "Sea" came from another one
        h = ("Houthis say 8 fishermen killed as 93 Saudi air, missile strikes hit Yemen;CIMP DAILY ALERT 21 OCT 2026;"
             "From Sa'ada, Taiz to depths of Sea: Saudi Enemy's massacres are expanding, exposing international complicity")
        self.assertFalse(risk_scores.is_sea_incident(h, "off the coast of Al Kadahah in Dhubab."))
        self.assertTrue(risk_scores.is_sea_incident("Clashes in Taiz; Fishing boat hit off Mocha", ""))

    def test_fishermen_with_a_sea_or_boat_word_kept(self):
        self.assertTrue(risk_scores.is_sea_incident("Fishermen killed at sea off Hodeidah", ""))
        self.assertTrue(risk_scores.is_sea_incident("Fishing boat hit by missile", ""))
        self.assertTrue(risk_scores.is_sea_incident("Eritrean navy fires on Yemeni fishermen", ""))

    def test_headline_shown_follows_the_same_rule(self):
        self.assertEqual(risk_scores.headline("8 fishermen killed as Saudi strikes hit Yemen; Tanker hit off Mocha"), "Tanker hit off Mocha")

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
        saved = (risk_scores.WORK, risk_scores.OUT, risk_scores.urllib.request.urlopen, risk_scores.MIN_MONTH_EVENTS,
                 risk_scores.MIN_STABILITY_COUNTRIES)
        try:
            risk_scores.WORK, risk_scores.OUT = work, os.path.join(work, "risk.json")
            risk_scores.MIN_MONTH_EVENTS = 1  # one event a month in these fixtures
            risk_scores.MIN_STABILITY_COUNTRIES = 1  # one World Bank row in these fixtures
            risk_scores.urllib.request.urlopen = lambda req, timeout=None: FakeResponse(net[req.full_url])
            with contextlib.redirect_stdout(io.StringIO()):
                risk_scores.main()
            return json.load(open(risk_scores.OUT, encoding="utf-8"))
        finally:
            (risk_scores.WORK, risk_scores.OUT, risk_scores.urllib.request.urlopen, risk_scores.MIN_MONTH_EVENTS,
             risk_scores.MIN_STABILITY_COUNTRIES) = saved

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

    def build(self, ged=True, page_down=False, work=None, wb=None, wb_down=False, last_file=None, cum_file=None, min_events=1,
              last_year=None, min_stability=1):
        """wb: World Bank answer; wb_down: the World Bank API raises; last_file: bytes of the latest candidate file;
        cum_file: bytes of the cumulated candidate file; min_events: MIN_MONTH_EVENTS (one event a month in the fixtures);
        last_year: events of the yearly GED file (LAST_YEAR by default); min_stability: MIN_STABILITY_COUNTRIES."""
        work = work or tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, True)
        page = f'<a href="{UCDP}GEDEvent_v26_01_26_09.csv"> <a href="{UCDP}GEDEvent_v26_0_10.csv"> <a href="{OV}">'
        net = {
            risk_scores.UCDP_PAGE: (page + (f' <a href="{GED}">' if ged else "")).encode(),
            UCDP + "GEDEvent_v26_01_26_09.csv": cum_file or war_csv(self.THIS_YEAR[:-2]),
            UCDP + "GEDEvent_v26_0_10.csv": last_file or war_csv(self.THIS_YEAR[-2:]),
            OV: zipped("ov.csv", "country,year,sb_total_deaths_best,os_total_deaths_best,ns_total_deaths_best\nIran,2025,1200,0,0\n"),
            GED: zipped("GEDEvent_v26_1.csv", war_csv(self.LAST_YEAR if last_year is None else last_year).decode()),
            risk_scores.ISO_URL: (b"name,alpha-3,country-code\nIran,IRN,364\nIsrael,ISR,376\nLebanon,LBN,422\n"
                                  b"United States,USA,840\nPalestine,PSE,275\n\"Taiwan, Province of China\",TWN,158\n"
                                  b"Cambodia,KHM,116\nThailand,THA,764\n"),
            risk_scores.WB_URL: wb or self.WB,
        }
        out = io.StringIO()

        def urlopen(req, timeout=None):
            if page_down and req.full_url == risk_scores.UCDP_PAGE:
                raise risk_scores.urllib.error.URLError("timed out")
            if wb_down and req.full_url == risk_scores.WB_URL:
                raise risk_scores.urllib.error.URLError("simulated World Bank outage")
            return FakeResponse(net[req.full_url])
        saved = (risk_scores.WORK, risk_scores.OUT, risk_scores.urllib.request.urlopen, risk_scores.MIN_MONTH_EVENTS,
                 risk_scores.MIN_STABILITY_COUNTRIES)
        try:
            risk_scores.WORK, risk_scores.OUT = work, os.path.join(work, "risk.json")
            risk_scores.MIN_MONTH_EVENTS = min_events
            risk_scores.MIN_STABILITY_COUNTRIES = min_stability
            risk_scores.urllib.request.urlopen = urlopen
            with contextlib.redirect_stdout(out):
                risk_scores.main()
            return json.load(open(risk_scores.OUT, encoding="utf-8")), out.getvalue()
        finally:
            (risk_scores.WORK, risk_scores.OUT, risk_scores.urllib.request.urlopen, risk_scores.MIN_MONTH_EVENTS,
             risk_scores.MIN_STABILITY_COUNTRIES) = saved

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


class LastYearInFull(unittest.TestCase):
    """A1 (8th evaluation of 5 Dec 2026): Cambodia was "Low risk 5" with about 29 deaths on its soil while its war with
    Thailand counted about 162 deaths: last year's missing months were estimated pro rata for the score but counted event
    by event for the wars. When the yearly GED file covers them, they now count in d, k and the straits too."""
    CAMBODIA = [(200 + i, f"2025-12-{i + 8:02d}", 16, "Cambodia", "Government of Cambodia (Kampuchea)", "Government of Thailand")
                for i in range(8)]  # 128 deaths in December 2025, as in the GED file 26.1

    def setUp(self):
        self.t = WarWindow(); self.t._cleanups = []
        self.addCleanup(self.t.doCleanups)

    def test_december_war_counts_in_d_and_k(self):
        r, _ = self.t.build(last_year=WarWindow.LAST_YEAR + self.CAMBODIA)
        self.assertGreaterEqual(r["c"]["116"]["d"], 128, r["c"].get("116"))
        self.assertGreaterEqual(r["c"]["116"]["k"], 1, r["c"].get("116"))
        self.assertIn(["116", ["764"], 128, "s", 0], r["w"])

    def test_events_replace_the_pro_rata(self):
        # Iran: 220 deaths this year and 30 in December 2025 (the country-year file says 1,200 for 2025, which pro rata
        # would add 200); d and w now tell the same story
        r, _ = self.t.build()
        self.assertEqual(r["c"]["364"]["d"], 250)

    def test_pro_rata_kept_without_the_yearly_file(self):
        r, _ = self.t.build(ged=False)
        self.assertEqual(r["c"]["364"]["d"], 220 + 200)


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
        self.assertEqual(risk_trend.count_events([gdelt_line()] * 500, self.FIPS, usual_total=1000), {"368": 500})

    def test_day_at_40_percent_raises(self):
        # A4 (6th evaluation of 5 Dec 2026): the threshold went from 30% to 50% (lowest real day of the cache: 60%)
        with self.assertRaises(ValueError):
            risk_trend.count_events([gdelt_line()] * 400, self.FIPS, usual_total=1000)
        with self.assertRaises(ValueError):
            risk_trend.count_events([gdelt_line()] * 499, self.FIPS, usual_total=1000)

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


# 6th evaluation of 5 Dec 2026: a cumulated UCDP file (January to September) cut short passed as OK. The cases of the
# evaluator's harness (eval8/sim/h.py), with the real figures of the files built from them:
#   cum_half: the cumulated file cut at half its lines (Russia-Ukraine from 91,582 to 27,144 deaths, 15 level changes);
#   cum_cut: the cumulated file cut after March (Hormuz gone, window announced from 2025-08);
#   only_oct: the cumulated file missing, October alone (already refused).
BASE_M = {"2025-11": 15202, "2025-12": 14207, "2026-01": 39917, "2026-02": 14165, "2026-03": 17324, "2026-04": 12518,
          "2026-05": 12262, "2026-06": 9473, "2026-07": 9724, "2026-08": 11341, "2026-09": 13471, "2026-10": 13065}
BASE_ME = {"2025-11": 1679, "2025-12": 1768, "2026-01": 1698, "2026-02": 1450, "2026-03": 2055, "2026-04": 1800,
           "2026-05": 1769, "2026-06": 1997, "2026-07": 2021, "2026-08": 1860, "2026-09": 1990, "2026-10": 2387}
BASE_W = [["643", ["804"], 91582, "s", 18173], ["422", ["376"], 4665, "g", 69], ["364", ["376", "840"], 3864, "s", 26],
          ["275", ["376"], 1459, "g", 379], ["004", ["586"], 738, "s", 49], ["116", ["764"], 162, "s", 0],
          ["004", ["586"], 117, "g", 50], ["368", ["376", "840"], 95, "s", 0], ["840", ["862"], 81, "s", 0],
          ["148", ["566"], 68, "g", 9], ["682", ["887"], 57, "g", 57], ["148", ["729"], 29, "g", 5]]
BASE_CP = {"hormuz": {"n": 3, "d": 4, "ev": [["2026-09-23", "Strait of Hormuz", 1, "Sailor killed in attack on vessel"],
                                               ["2026-08-31", "Strait of Hormuz", 2, "Two dead after attack on tanker"]]},
           "bab": {"n": 1, "d": 8, "ev": [["2026-10-20", "Kadahah", 8, "8 fishermen killed"]]}}


def real(**k):
    """risk.json of 5 Dec 2026 (data through October 2026), with k replaced."""
    r = risk(through="2026-10-31")
    r.update({"conflict_from": "2025-11", "w_from": "2025-11", "m": dict(BASE_M), "me": dict(BASE_ME),
              "w": copy.deepcopy(BASE_W), "cp": copy.deepcopy(BASE_CP)})
    r.update(k)
    return r


class EveryMonth(unittest.TestCase):
    """A1 (6th evaluation of 5 Dec 2026): each of the 12 months of m and me is checked, not only the latest, and m must
    hold exactly the 12 consecutive months from w_from to conflict_through."""
    def test_real_file_of_today_passes(self):
        self.assertEqual(check_risk(real(), real(), TODAY), [])

    def test_month_in_the_middle_far_below_the_others_refused(self):
        m = dict(BASE_M, **{"2026-05": 1000})
        p = check_risk(real(m=m), None, TODAY)
        self.assertTrue(any("2026-05" in x and "deaths" in x for x in p), p)

    def test_threshold_is_30_percent_of_the_median_of_the_other_months(self):
        others = sorted(v for k, v in BASE_ME.items() if k != "2026-06")
        median = others[5]  # 11 other months
        ok = dict(BASE_ME, **{"2026-06": int(0.3 * median) + 1})
        bad = dict(BASE_ME, **{"2026-06": int(0.3 * median) - 1})
        self.assertEqual(check_risk(real(me=ok), None, TODAY), [])
        self.assertTrue(any("2026-06" in x and "events" in x for x in check_risk(real(me=bad), None, TODAY)))

    def test_month_problems_listed_first(self):
        w = [x for x in BASE_W if x[0] != "682"]
        p = check_risk(real(w=w, w_from="2026-01"), real(), TODAY)
        self.assertIn("12 consecutive months", p[0])

    def test_cum_cut_months_missing_refused(self):
        m = {k: v for k, v in BASE_M.items() if k not in ("2026-05", "2026-06", "2026-07")}
        m.update({"2026-04": 1, "2026-08": 3, "2026-09": 260})
        me = {k: (1 if k in ("2026-04", "2026-08") else v) for k, v in BASE_ME.items() if k in m}
        p = check_risk(real(m=m, me=me), None, TODAY)
        self.assertTrue(any("12 consecutive months" in x for x in p), p)
        self.assertTrue(any("2026-04" in x for x in p), p)

    def test_months_not_starting_at_w_from_refused(self):
        p = check_risk(real(w_from="2026-01"), None, TODAY)
        self.assertTrue(any("12 consecutive months" in x and "w_from" in x for x in p), p)

    def test_window_longer_than_12_months_refused(self):
        # cum_cut announced its window from 2025-08: 15 months
        p = check_risk(real(conflict_from="2025-08"), None, TODAY)
        self.assertTrue(any("conflict_from" in x and "2025-08" in x for x in p), p)


class WarAgainstReference(unittest.TestCase):
    """A2 (6th evaluation of 5 Dec 2026): each war is compared with the same pair (and kind) in the reference file."""
    def test_cum_half_russia_ukraine_cut_refused(self):
        w = copy.deepcopy(BASE_W); w[0][2], w[0][4] = 27144, 6237
        p = check_risk(real(w=w), real(), TODAY)
        self.assertTrue(any("643" in x and "804" in x and "91582" in x and "27144" in x for x in p), p)

    def test_drop_of_less_than_half_accepted(self):
        w = copy.deepcopy(BASE_W); w[0][2] = 46000
        self.assertEqual(check_risk(real(w=w), real(), TODAY), [])

    def test_drop_of_a_war_without_recent_deaths_accepted(self):
        w = copy.deepcopy(BASE_W); w[5][2] = 30  # Cambodia-Thailand, no death over the last 3 months
        self.assertEqual(check_risk(real(w=w), real(), TODAY), [])

    def test_war_with_recent_deaths_gone_refused(self):
        w = [x for x in BASE_W if x[0] != "682"]
        p = check_risk(real(w=w), real(), TODAY)
        self.assertTrue(any("682" in x and "887" in x for x in p), p)

    def test_same_pair_of_another_kind_not_mixed_up(self):
        w = copy.deepcopy(BASE_W); w[6][2], w[6][4] = 50, 20  # "g" Pakistan on Afghan soil halved, the "s" war intact
        p = check_risk(real(w=w), real(), TODAY)
        self.assertTrue(any("004" in x and "117" in x for x in p), p)

    def test_war_regrouped_into_a_coalition_still_found(self):
        w = copy.deepcopy(BASE_W); w[2] = ["364", ["376", "840"], 3864, "s", 26, ["368"]]
        self.assertEqual(check_risk(real(w=w), real(), TODAY), [])


class WarDropOverride(unittest.TestCase):
    """A war can lose more than half its 12-month toll for a true reason (a heavy month leaving the window): risk.py
    --accept-war-drops lets it through by hand, after a look (7th round of 5 Dec 2026)."""
    def test_override_lets_the_drop_through(self):
        w = copy.deepcopy(BASE_W); w[0][2], w[0][4] = 27144, 6237
        self.assertEqual(check_risk(real(w=w), real(), TODAY, accept_war_drops=True), [])

    def test_war_drop_problem_is_tagged(self):
        from risk_check import WAR_DROP
        w = copy.deepcopy(BASE_W); w[0][2], w[0][4] = 27144, 6237
        p = check_risk(real(w=w), real(), TODAY)
        self.assertTrue(p and all(x.startswith(WAR_DROP) for x in p), p)

    def test_override_does_not_hide_other_problems(self):
        w = copy.deepcopy(BASE_W); w[0][2], w[0][4] = 27144, 6237
        r = real(w=w); r["c"] = dict(list(r["c"].items())[:100])
        self.assertTrue(check_risk(r, real(), TODAY, accept_war_drops=True))


class StraitAgainstReference(unittest.TestCase):
    """A2 (6th evaluation of 5 Dec 2026): a strait of the reference whose latest incident is less than 90 days before the
    new conflict_through may not vanish (cum_cut: Hormuz went dark)."""
    def test_cum_cut_hormuz_gone_refused(self):
        cp = {"bab": BASE_CP["bab"]}
        p = check_risk(real(cp=cp), real(), TODAY)
        self.assertTrue(any("hormuz" in x and "2026-09-23" in x for x in p), p)

    def test_strait_with_old_incidents_may_go(self):
        old = real(); old["cp"]["hormuz"]["ev"] = [["2026-07-20", "Strait of Hormuz", 1, "Tanker hit"]]
        self.assertEqual(check_risk(real(cp={"bab": BASE_CP["bab"]}), old, TODAY), [])


class CoveredMonths(unittest.TestCase):
    """A3 (6th evaluation of 5 Dec 2026): a month of fewer than MIN_MONTH_EVENTS events is not a covered month (one
    April line of the October file counted as April), and covered months must follow each other."""
    def test_full_months_kept(self):
        self.assertEqual(risk_scores.covered_months({"2026-01": 1698, "2026-02": 1450, "2026-03": 2055}),
                         ["2026-01", "2026-02", "2026-03"])

    def test_threshold_is_100_events(self):
        self.assertEqual(risk_scores.MIN_MONTH_EVENTS, 100)

    def test_stray_month_before_the_first_covered_one_ignored(self):
        self.assertEqual(risk_scores.covered_months({"2025-12": 3, "2026-01": 1698, "2026-02": 1450}), ["2026-01", "2026-02"])

    def test_cum_cut_refused(self):
        with self.assertRaises(ValueError) as e:
            risk_scores.covered_months({"2026-01": 1698, "2026-02": 1450, "2026-03": 2055, "2026-04": 1, "2026-08": 1,
                                        "2026-09": 27, "2026-10": 2389})
        self.assertIn("2026-04", str(e.exception))
        self.assertIn("2026-05", str(e.exception))

    def test_thin_latest_month_refused(self):
        with self.assertRaises(ValueError):
            risk_scores.covered_months({"2026-09": 1984, "2026-10": 40})

    def test_build_stops_on_a_cut_cumulated_file(self):
        t = WarWindow(); t._cleanups = []
        self.addCleanup(t.doCleanups)
        cut = war_csv([(60 + i, f"2026-0{m}-0{i + 1}", 0, "Lebanon", "Government of Lebanon", "Civilians")
                       for m in (1, 2, 3) for i in range(2)])
        with self.assertRaises(ValueError) as e:
            t.build(cum_file=cut, last_file=war_csv([(90, "2026-04-02", 1, "Lebanon", "Government of Lebanon", "Civilians"),
                                                      (91, "2026-10-02", 1, "Lebanon", "Government of Lebanon", "Civilians"),
                                                      (92, "2026-10-03", 1, "Lebanon", "Government of Lebanon", "Civilians")]),
                    min_events=2)
        self.assertIn("2026-04", str(e.exception))

# 7th evaluation of 5 Dec 2026, built from the evaluator's harness (eval9/sim/h.py) on the cache of 5 Dec 2026:
#   cum_half: the cumulated file cut at half its lines (each month alike, so nothing showed inside the 12 months);
#   double_best: every death doubled (Russia-Ukraine at 162,257);
#   ru_gone_3m: the Russian events of August to October removed (Russia-Ukraine published "no longer active").
CUM_HALF_M = {"2025-11": 15202, "2025-12": 14207, "2026-01": 22290, "2026-02": 4570, "2026-03": 6532, "2026-04": 3041,
              "2026-05": 2675, "2026-06": 2225, "2026-07": 2063, "2026-08": 1704, "2026-09": 2221, "2026-10": 13156}
CUM_HALF_ME = {"2025-11": 1679, "2025-12": 1768, "2026-01": 929, "2026-02": 802, "2026-03": 1170, "2026-04": 901,
               "2026-05": 861, "2026-06": 947, "2026-07": 944, "2026-08": 819, "2026-09": 959, "2026-10": 2389}
RU_GONE_M = dict(BASE_M, **{"2026-08": 5632, "2026-09": 7236, "2026-10": 6817})
RU_GONE_ME = dict(BASE_ME, **{"2026-08": 1540, "2026-09": 1729, "2026-10": 2118})
# first release of each month (monthly candidate files v26_0_1 to v26_0_3), revised in the cumulated file v26_01_26_09
# (BASE_M): the largest revisions of 2026, +21.8% deaths (February) and +16.9% events (March)
FIRST_RELEASE_M = dict(BASE_M, **{"2026-01": 33856, "2026-02": 12359, "2026-03": 14413})
FIRST_RELEASE_ME = dict(BASE_ME, **{"2026-01": 1724, "2026-02": 1281, "2026-03": 1758})


class MonthsAgainstReference(unittest.TestCase):
    """A1 (7th evaluation of 5 Dec 2026): each month of m and me is compared with the same month of the reference file;
    a fall of more than 30% or a rise of more than 50% is refused (UCDP revises a past month little)."""
    def test_normal_ucdp_revisions_pass(self):
        old = real(m=FIRST_RELEASE_M, me=FIRST_RELEASE_ME)
        self.assertEqual(check_risk(real(), old, TODAY), [])
        self.assertEqual(check_risk(old, real(), TODAY), [])  # the other way round: falls of 15% to 18%

    def test_cum_half_refused(self):
        w = copy.deepcopy(BASE_W); w[0][2], w[0][4] = 27144, 6237
        p = check_risk(real(m=CUM_HALF_M, me=CUM_HALF_ME, w=w), real(), TODAY)
        self.assertTrue(any("2026-05" in x and "deaths" in x and "12262" in x and "2675" in x for x in p), p)
        self.assertTrue(any("2026-05" in x and "events" in x for x in p), p)

    def test_double_best_refused(self):
        p = check_risk(real(m={k: 2 * v for k, v in BASE_M.items()}), real(), TODAY)
        self.assertTrue(any("2026-10" in x and "deaths" in x and "26130" in x for x in p), p)

    def test_ru_gone_3m_months_refused(self):
        p = check_risk(real(m=RU_GONE_M, me=RU_GONE_ME), real(), TODAY)
        self.assertTrue(any("2026-08" in x and "deaths" in x for x in p), p)

    def test_thresholds_fall_30_rise_50_percent(self):
        for v, ok in ((7000, True), (6999, False), (15000, True), (15001, False)):
            p = check_risk(real(m=dict(BASE_M, **{"2026-06": v})), real(m=dict(BASE_M, **{"2026-06": 10000})), TODAY)
            self.assertEqual(p == [], ok, (v, p))

    def test_month_problems_are_tagged(self):
        from risk_check import MONTHS
        p = check_risk(real(m={k: 2 * v for k, v in BASE_M.items()}), real(), TODAY)
        self.assertTrue(p and all(x.startswith(MONTHS) for x in p), p)
        p = check_risk(real(m=dict(BASE_M, **{"2026-05": 1000})), None, TODAY)
        self.assertTrue(p and all(x.startswith(MONTHS) for x in p), p)

    def test_months_of_one_file_only_ignored(self):
        old = real(m=dict(BASE_M, **{"2025-10": 1}), me=dict(BASE_ME, **{"2025-10": 1}))
        del old["m"]["2026-10"], old["me"]["2026-10"]
        self.assertEqual(check_risk(real(), old, TODAY), [])

    # a past year's months move from the candidate files ("c") to the yearly GED file ("g") once a year, with large
    # revisions of deaths (2025-10: 19,931 to 71,978; 2025-09: 15,986 to 8,252), while events moved by 13% at most
    def test_switch_to_the_yearly_file_compares_events_only(self):
        src = {k: "c" for k in BASE_M}
        old = real(m=dict(BASE_M, **{"2025-11": 3000}), msrc=src)
        new = real(msrc=dict(src, **{"2025-11": "g"}))
        self.assertEqual(check_risk(new, old, TODAY), [])
        new["me"]["2025-11"] = 900
        self.assertTrue(any("2025-11" in x and "events" in x for x in check_risk(new, old, TODAY)))
        self.assertTrue(any("2025-11" in x and "deaths" in x for x in check_risk(real(msrc=src), old, TODAY)))

    def test_source_of_each_month_written(self):
        t = WarWindow(); t._cleanups = []
        self.addCleanup(t.doCleanups)
        r, _ = t.build()
        self.assertEqual(r["msrc"]["2025-12"], "g")
        self.assertEqual(r["msrc"]["2026-02"], "c")
        self.assertEqual(sorted(r["msrc"]), sorted(r["m"]))


class WarSilenced(unittest.TestCase):
    """A2 (7th evaluation of 5 Dec 2026): a war whose last 3 months fall from 1,000 deaths or more to 0 while
    conflict_through did not change is refused, with no option (ru_gone_3m: Russia-Ukraine "no longer active")."""
    def ru_gone(self, d3_before=18173):
        old = real(); old["w"][0][4] = d3_before
        w = copy.deepcopy(BASE_W); w[0][2], w[0][4] = 73409, 0
        return real(w=w), old

    def test_ru_gone_3m_refused_even_with_accept_war_drops(self):
        from risk_check import WAR_SILENCED
        new, old = self.ru_gone()
        for accept in (False, True):
            p = check_risk(new, old, TODAY, accept_war_drops=accept)
            self.assertTrue(any(x.startswith(WAR_SILENCED) and "643" in x and "18173" in x for x in p), p)

    def test_under_1000_deaths_accepted(self):
        new, old = self.ru_gone(d3_before=999)
        self.assertEqual(check_risk(new, old, TODAY), [])

    def test_new_month_of_data_not_concerned(self):
        new, old = self.ru_gone()
        old["conflict_through"] = "2026-09-30"
        self.assertFalse(any("silenced" in x for x in check_risk(new, old, TODAY)))


class OptionOffered(unittest.TestCase):
    """A3 (7th evaluation of 5 Dec 2026): risk.py names --accept-war-drops or --accept-level-changes only when every
    problem is of that kind, and never with a month problem."""
    def test_options(self):
        from risk_check import option_for, LEVEL_CAP, WAR_DROP, WAR_SILENCED, MONTHS
        self.assertEqual(option_for([f"{WAR_DROP}: x", f"{WAR_DROP}: y"]), "--accept-war-drops")
        self.assertEqual(option_for([f"{LEVEL_CAP}: x"]), "--accept-level-changes")
        self.assertIsNone(option_for([f"{WAR_DROP}: x", f"{MONTHS}: 2026-05"]))
        self.assertIsNone(option_for([f"{WAR_SILENCED}: x"]))
        self.assertIsNone(option_for([]))

    # 8th evaluation of 5 Dec 2026 (GED passage of June: 5 to 7 months change source, cap and war drop together): every
    # option needed is named together when all the problems are of kinds that have one, never with a month problem
    def test_several_kinds_name_every_option(self):
        from risk_check import option_for, LEVEL_CAP, WAR_DROP, STRAIT_GONE, MONTHS
        self.assertEqual(option_for([f"{LEVEL_CAP}: x", f"{WAR_DROP}: y"]), "--accept-level-changes --accept-war-drops")
        self.assertEqual(option_for([f"{STRAIT_GONE}: x"]), "--accept-strait-drop")
        self.assertEqual(option_for([f"{WAR_DROP}: y", f"{STRAIT_GONE}: x", f"{LEVEL_CAP}: z"]),
                         "--accept-level-changes --accept-war-drops --accept-strait-drop")
        self.assertIsNone(option_for([f"{LEVEL_CAP}: x", f"{STRAIT_GONE}: y", f"{MONTHS}: 2026-05"]))
        self.assertIsNone(option_for([f"{LEVEL_CAP}: x", "risk: only 100 countries scored"]))


class StraitGone(unittest.TestCase):
    """A3 (8th evaluation of 5 Dec 2026, case hormuz_recoded): a UCDP revision that recodes a strait's incidents blocked
    risk.json for two months with no way through. The problem is tagged STRAIT_GONE and --accept-strait-drop lets it
    through by hand."""
    def test_tagged_and_accepted_by_hand(self):
        from risk_check import STRAIT_GONE
        r = real(cp={"bab": BASE_CP["bab"]})
        p = check_risk(r, real(), TODAY)
        self.assertTrue(p and all(x.startswith(STRAIT_GONE) and "hormuz" in x for x in p), p)
        self.assertEqual(check_risk(r, real(), TODAY, accept_strait_drops=True), [])

    def test_override_does_not_hide_a_month_problem(self):
        r = real(cp={"bab": BASE_CP["bab"]}, m={k: 2 * v for k, v in BASE_M.items()})
        self.assertTrue(check_risk(r, real(), TODAY, accept_strait_drops=True))


class CountryNames(unittest.TestCase):
    """A3 (8th evaluation of 5 Dec 2026): the FAILED line names the countries, "war Russia (643) against Ukraine (804)"."""
    def test_war_problem_names_the_countries(self):
        w = copy.deepcopy(BASE_W); w[0][2], w[0][4] = 27144, 6237
        p = check_risk(real(w=w), real(), TODAY, names={"643": "Russia", "804": "Ukraine"})
        self.assertTrue(any("war Russia (643) against Ukraine (804)" in x for x in p), p)

    def test_codes_alone_without_names(self):
        w = copy.deepcopy(BASE_W); w[0][2], w[0][4] = 27144, 6237
        self.assertTrue(any("war 643 against 804" in x for x in check_risk(real(w=w), real(), TODAY)))

    def test_short_names_from_the_iso_list(self):
        from risk_check import country_names
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "iso.csv")
        Path(p).write_text('name,alpha-3,country-code\nRussian Federation,RUS,643\nUkraine,UKR,804\n'
                           '"Iran (Islamic Republic of)",IRN,364\n"Palestine, State of",PSE,275\n', encoding="utf-8")
        self.assertEqual(country_names(p, {"Russia": "RUS"}), {"643": "Russia", "804": "Ukraine", "364": "Iran", "275": "Palestine"})
        self.assertEqual(country_names(os.path.join(d, "none.csv")), {})


class TrendUpCap(unittest.TestCase):
    """A4 (7th evaluation of 5 Dec 2026): more than a third of the countries "up" is refused, as more than half "down"
    (highest real share on the cache of 5 Dec 2026, every other day of November: 21%)."""
    def with_up(self, n_up, n=30):
        d = daily(n=n)
        for i in range(n_up):
            d["c"][f"{i:03d}"]["t"] = "up"
        return check_daily(d, None, TODAY)

    def test_a_third_accepted(self):
        self.assertEqual(self.with_up(10), [])

    def test_more_than_a_third_refused(self):
        self.assertTrue(any("up" in p and "11 of 30" in p for p in self.with_up(11)))


# 9th evaluation of 5 Dec 2026 (civilization c62ca59, data 37bf681), with the cases of the evaluator's harness eval11/sim/h2.py
class StabilityScale(unittest.TestCase):
    """A1: the World Bank stability index runs from about -2.5 to 2.5; an index passed to a 0 to 100 scale (wb_rescale)
    moved 53 levels and was offered --accept-level-changes. A pv outside [-3.5, 3.5] is refused under its own tag, which
    no option lets through."""
    def test_index_on_another_scale_refused(self):
        from risk_check import SCALE
        r = real(); r["c"]["050"]["pv"] = 51.4; r["c"]["051"]["pv"] = -3.6
        p = check_risk(r, real(), TODAY)
        self.assertTrue(any(x.startswith(SCALE) and "050" in x and "051" in x for x in p), p)

    def test_real_range_and_missing_index_accepted(self):
        r = real(); r["c"]["050"]["pv"] = -2.72; r["c"]["051"]["pv"] = 3.5; r["c"]["052"]["pv"] = None
        self.assertEqual(check_risk(r, real(), TODAY), [])

    def test_no_option_with_a_scale_problem(self):
        from risk_check import option_for, SCALE, LEVEL_CAP
        self.assertIsNone(option_for([f"{SCALE}: x", f"{LEVEL_CAP}: y"]))
        self.assertIsNone(option_for([f"{SCALE}: x"]))


WB_ROWS = [{"countryiso3code": a3, "date": y, "value": v} for a3, y, v in
           (("IRN", "2025", -1.5), ("FRA", "2025", 0.3), ("ISR", "2025", -1.0), ("IRN", "2026", -2.3), ("FRA", "2024", 0.2))]


class StabilityYear(unittest.TestCase):
    """A2: a World Bank year published for 25 countries only (wb_partial_year) became stability_year for the whole site.
    A year counts only when at least MIN_STABILITY_COUNTRIES countries have it; a more recent year is ignored for all."""
    BY_A3 = {"IRN": "364", "FRA": "250", "ISR": "376"}

    def test_threshold_is_150_countries(self):
        self.assertEqual(risk_scores.MIN_STABILITY_COUNTRIES, 150)

    def test_partial_year_ignored_for_every_country(self):
        stab, year, ignored = risk_scores.stability_index(WB_ROWS, self.BY_A3, min_countries=3)
        self.assertEqual(year, "2025")
        self.assertEqual(stab["364"], ("2025", -1.5))  # Iran's 2026 value ignored
        self.assertEqual(ignored, {"2026": 1})

    def test_full_year_taken(self):
        stab, year, ignored = risk_scores.stability_index(WB_ROWS, self.BY_A3, min_countries=1)
        self.assertEqual((year, stab["364"], ignored), ("2026", ("2026", -2.3), {}))

    def test_no_full_year_stops_the_build(self):
        with self.assertRaises(ValueError):
            risk_scores.stability_index(WB_ROWS, self.BY_A3, min_countries=4)

    def test_build_says_the_year_ignored(self):
        t = WarWindow(); t._cleanups = []
        self.addCleanup(t.doCleanups)
        wb = (b'[{"page":1},[{"countryiso3code":"IRN","date":"2025","value":-1.5},{"countryiso3code":"ISR","date":"2025",'
              b'"value":-1.0},{"countryiso3code":"IRN","date":"2026","value":-2.3}]]')
        r, _ = t.build(wb=wb, min_stability=2)
        self.assertEqual((r["stability_year"], r["c"]["364"]["pv"]), ("2025", -1.5))
        self.assertTrue(any("2026" in n and "World Bank" in n for n in risk_scores.NOTES), risk_scores.NOTES)


class IsraelProjected(unittest.TestCase):
    """A4: risk.json says whether Israel and Palestine are projected from this year's months (no yearly GED file for
    last year), so the site shows its special window only then."""
    def setUp(self):
        self.t = WarWindow(); self.t._cleanups = []
        self.addCleanup(self.t.doCleanups)

    def test_false_with_last_year_in_full(self):
        r, _ = self.t.build()
        self.assertIs(r["il_projected"], False)

    def test_true_without_the_yearly_file(self):
        r, _ = self.t.build(ged=False)
        self.assertIs(r["il_projected"], True)

    def test_checked(self):
        for bad in ("yes", None, 1):
            r = real(); r["il_projected"] = bad
            self.assertTrue(any("il_projected" in x for x in check_risk(r, None, TODAY)), bad)
        r = real(); del r["il_projected"]
        self.assertTrue(any("il_projected" in x for x in check_risk(r, None, TODAY)))


def ymd(d):
    return d.strftime("%Y%m%d")


class WeekdayMedian(unittest.TestCase):
    """A3: GDELT Sundays run at 60% of the median of all days; each day is now compared with the median of the same
    weekday among the cached days."""
    def totals(self):
        start = datetime.date(2026, 10, 1)
        return {ymd(start + datetime.timedelta(days=i)): (4000 if (start + datetime.timedelta(days=i)).weekday() == 6 else 8000)
                for i in range(63)}

    def test_same_weekday_median(self):
        t = self.totals()
        self.assertEqual(risk_trend.usual_for("20261206", t), 4000)  # a Sunday
        self.assertEqual(risk_trend.usual_for("20261204", t), 8000)  # a Friday

    def test_too_few_days_of_that_weekday_falls_back_to_all_days(self):
        t = {ymd(datetime.date(2026, 11, 2) + datetime.timedelta(days=i)): 7000 for i in range(14)}
        t["20261108"] = 3000; t["20261115"] = 3000  # two Sundays only
        self.assertEqual(risk_trend.usual_for("20261122", t), 7000)
        self.assertIsNone(risk_trend.usual_for("20261122", {"20261115": 3000}))

    def test_quiet_sunday_kept_by_the_build(self):
        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, True)
        today = datetime.date.today()
        sunday = today - datetime.timedelta(days=(today.weekday() + 1) % 7 or 7)  # last Sunday before today
        hist = {}
        for i in range(1, 65):
            d = today - datetime.timedelta(days=i)
            if d != sunday:
                hist[ymd(d)] = {"368": 40 if d.weekday() == 6 else 80}
        json.dump(hist, open(os.path.join(work, "h.json"), "w"))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("day.CSV", gdelt_line() * 30)  # 75% of the Sundays, 37% of all days
        saved = (risk_trend.WORK, risk_trend.HIST, risk_trend.OUT, risk_trend.get, risk_trend.fips_to_numeric)
        self.addCleanup(lambda: [setattr(risk_trend, k, v) for k, v in zip(("WORK", "HIST", "OUT", "get", "fips_to_numeric"), saved)])
        risk_trend.WORK, risk_trend.HIST, risk_trend.OUT = work, os.path.join(work, "h.json"), os.path.join(work, "out.json")
        risk_trend.get = lambda url: buf.getvalue()
        risk_trend.fips_to_numeric = lambda: {"IZ": "368"}
        with contextlib.redirect_stdout(io.StringIO()):
            risk_trend.main()
        self.assertEqual(json.load(open(risk_trend.HIST, encoding="utf-8"))[ymd(sunday)], {"368": 30})


class AcceptTrend(unittest.TestCase):
    """A3: a low day with a known reason (Christmas, New Year) can be let through by hand with risk.py --accept-trend;
    a day low for no known reason, or far too low even for a holiday, never."""
    FIPS = {"IZ": "368"}

    def test_known_reasons(self):
        self.assertTrue(risk_trend.day_reason("20261225", 400, 1000))
        self.assertTrue(risk_trend.day_reason("20270101", 400, 1000))
        self.assertIsNone(risk_trend.day_reason("20261203", 400, 1000))
        self.assertIsNone(risk_trend.day_reason("20261225", 100, 1000))  # under 25%: a broken file, even on Christmas

    def test_low_day_raises_with_its_reason(self):
        with self.assertRaises(risk_trend.LowDay) as e:
            risk_trend.count_events([gdelt_line()] * 400, self.FIPS, usual_total=1000, day="20261225")
        self.assertTrue(e.exception.reason)
        with self.assertRaises(risk_trend.LowDay) as e:
            risk_trend.count_events([gdelt_line()] * 400, self.FIPS, usual_total=1000, day="20261203")
        self.assertIsNone(e.exception.reason)

    def test_accept_lets_only_a_known_reason_through(self):
        self.assertEqual(risk_trend.count_events([gdelt_line()] * 400, self.FIPS, 1000, day="20261225", accept=True), {"368": 400})
        with self.assertRaises(ValueError):
            risk_trend.count_events([gdelt_line()] * 400, self.FIPS, 1000, day="20261203", accept=True)
        with self.assertRaises(ValueError):
            risk_trend.count_events([gdelt_line()] * 100, self.FIPS, 1000, day="20261225", accept=True)

    def test_option_named_only_when_every_refused_day_has_a_reason(self):
        from risk_check import trend_option_for
        why = "GDELT trend not built (SystemExit: GDELT days missing: the last 7 days on file cover 9 calendar days)"
        self.assertEqual(trend_option_for(why, {"20261225": "Christmas Day", "20261224": "Christmas Eve"}), "--accept-trend")
        self.assertIsNone(trend_option_for(why, {"20261225": "Christmas Day", "20261203": None}))
        self.assertIsNone(trend_option_for(why, {}))
        self.assertIsNone(trend_option_for("checks not passed: trend: 40 of 90 countries up", {"20261225": "Christmas Day"}))


if __name__ == "__main__":
    unittest.main()


class TlsFallback(unittest.TestCase):
    """8 Dec 2026: data.gdeltproject.org only accepts TLS 1.3, which the LaunchAgent's /usr/bin/python3 (LibreSSL 2.8.3)
    cannot speak: every GDELT day failed with TLSV1_ALERT_PROTOCOL_VERSION from 5 Dec. get() falls back to curl on an
    SSL error only."""

    def _patched(self, exc):
        import urllib.error, urllib.request
        real = urllib.request.urlopen

        def boom(*a, **k):
            raise exc
        urllib.request.urlopen = boom
        self.addCleanup(setattr, urllib.request, "urlopen", real)

    def test_ssl_error_falls_back_to_curl(self):
        import ssl, urllib.error
        self._patched(urllib.error.URLError(ssl.SSLError("[SSL: TLSV1_ALERT_PROTOCOL_VERSION] tlsv1 alert protocol version")))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "day.zip")
            p.write_bytes(b"gdelt bytes")
            self.assertEqual(risk_trend.get(p.as_uri()), b"gdelt bytes")

    def test_other_errors_are_not_retried(self):
        import urllib.error
        self._patched(urllib.error.URLError(ConnectionRefusedError("refused")))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "day.zip")
            p.write_bytes(b"x")
            with self.assertRaises(urllib.error.URLError):
                risk_trend.get(p.as_uri())

    def test_curl_failure_raises(self):
        import ssl, urllib.error
        self._patched(urllib.error.URLError(ssl.SSLError("tlsv1 alert protocol version")))
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(Exception):
                risk_trend.get(Path(d, "missing.zip").as_uri())
