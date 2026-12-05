"""Checks the geopolitical risk files before they are published (5 Dec 2026). Pure function, no network, no writing.

check_risk(new_risk, old_risk, today, accept_level_changes=False) and check_daily(new_daily, old_daily, today) return
the problems of each file (2nd evaluation of 5 Dec 2026: risk.py publishes each file on its own); an empty list means
publishable. check() returns both lists, for compatibility. old_* are the files already in live/ (None when absent):
a run never replaces them with a much poorer file. check_risk also reads the world totals by month of the new file
(m deaths, me events): the month of conflict_through under 30% of the median of the 11 months before is refused
(5th evaluation of 5 Dec 2026: a UCDP file cut to 15 lines, or with every death at 0, passed)."""
import datetime, json, re
from pathlib import Path

LEVELS = [(80, "severe"), (60, "high"), (40, "elevated"), (20, "guarded"), (0, "low")]
STRAITS = set(json.loads((Path(__file__).parent / "straits.json").read_text(encoding="utf-8")))
MIN_COUNTRIES = 150
MAX_CONFLICT_AGE = 75   # days: UCDP candidate events come out monthly, about a month late
MAX_TREND_AGE = 3       # days: GDELT publishes every day
MAX_TREND_WINDOW = 8   # calendar days covered by the "last 7 days" of the trend (3rd evaluation of 5 Dec 2026)
MAX_LEVEL_CHANGES = 15  # countries changing level against the published file, same World Bank year (evaluation of 5 Dec 2026)
MIN_MONTH_SHARE = 0.3  # latest month of m / me against the median of the months before (5th evaluation of 5 Dec 2026)
MIN_MONTHS_COMPARED = 3  # fewer earlier months: nothing to compare with
LEVEL_CAP = "risk: level-change cap"  # risk.py looks for it to name --accept-level-changes in its FAILED line
DAY = re.compile(r"^\d{4}-(0[1-9]|1[0-2])-\d{2}$")
MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _count(x):
    return isinstance(x, int) and not isinstance(x, bool) and x >= 0


def _event_ok(e):
    # [date, place, deaths, headline], as written by risk_scores.py for each strait
    return (isinstance(e, list) and len(e) == 4 and isinstance(e[0], str) and bool(DAY.match(e[0]))
            and isinstance(e[1], str) and _count(e[2]) and isinstance(e[3], str))


def _codes(x):
    return isinstance(x, list) and len(x) > 0 and all(isinstance(c, str) for c in x)


def _war_ok(w):
    # [country, [adversaries], deaths over the 12 months, "s" between states or "g" on a foreign soil, deaths of the
    # last 3 months], plus [allies] when both sides have several governments (3rd evaluation of 5 Dec 2026)
    return (isinstance(w, list) and len(w) in (5, 6) and isinstance(w[0], str) and _codes(w[1])
            and _count(w[2]) and w[3] in ("s", "g") and _count(w[4]) and w[4] <= w[2]
            and (len(w) == 5 or _codes(w[5])))


def _level(s):
    return next(n for f, n in LEVELS if s >= f)


def _age(day, today):
    return (today - datetime.date.fromisoformat(str(day)[:10])).days


def _months(risk):
    """Problems of the world totals by month (m: deaths, me: events): a new UCDP file cut short or with every death at 0
    passed as OK (5th evaluation of 5 Dec 2026). The latest month (that of conflict_through) may not fall under
    MIN_MONTH_SHARE of the median of the 11 months before, in deaths or in events."""
    p = []
    for k, what in (("m", "deaths"), ("me", "events")):
        v = risk.get(k)
        if not isinstance(v, dict) or not v or not all(isinstance(m, str) and MONTH.match(m) and _count(n) for m, n in v.items()):
            p.append(f"risk: world {what} by month ({k}) missing or not shaped {{YYYY-MM: count}}")
            continue
        last = str(risk.get("conflict_through"))[:7]
        if last not in v:
            p.append(f"risk: world {what} by month ({k}) lack {last}, the month of conflict_through")
            continue
        before = sorted([v[m] for m in sorted(v) if m < last][-11:])
        if len(before) < MIN_MONTHS_COMPARED:
            continue
        mid = len(before) // 2
        median = before[mid] if len(before) % 2 else (before[mid - 1] + before[mid]) / 2
        if v[last] < MIN_MONTH_SHARE * median:
            p.append(f"risk: {last} has {v[last]} world {what}, under {MIN_MONTH_SHARE:.0%} of the median {round(median)} "
                     f"of the months before (UCDP file cut short or empty?)")
    return p


def check(risk, daily, old_risk, old_daily, today, accept_level_changes=False):
    """Both files at once (kept for compatibility): the problems of check_risk then those of check_daily."""
    return check_risk(risk, old_risk, today, accept_level_changes) + check_daily(daily, old_daily, today)


def check_risk(risk, old_risk, today, accept_level_changes=False):
    """Problems of risk.json alone (UCDP and World Bank), against the published old_risk (None when absent)."""
    p = []
    c = risk.get("c") or {}
    if len(c) < MIN_COUNTRIES:
        p.append(f"risk: only {len(c)} countries scored (at least {MIN_COUNTRIES} expected)")
    for code, v in c.items():
        for score, level in (("s", "l"), ("h", "hl")):
            s = v.get(score)
            if not isinstance(s, (int, float)) or not 0 <= s <= 100:
                p.append(f"risk: country {code} has score {score}={s!r} outside 0-100")
            elif v.get(level) != _level(s):
                p.append(f"risk: country {code} level {level}={v.get(level)!r} does not match score {s}")
    if risk.get("updated") != today.isoformat():
        p.append(f"risk: built on {risk.get('updated')!r}, not today")
    try:
        if _age(risk.get("conflict_through"), today) > MAX_CONFLICT_AGE:
            p.append(f"risk: conflict data stops on {risk.get('conflict_through')}, more than {MAX_CONFLICT_AGE} days ago")
    except (TypeError, ValueError):
        p.append(f"risk: unreadable conflict_through {risk.get('conflict_through')!r}")
    if old_risk and len(c) < 0.9 * len(old_risk.get("c") or {}):
        p.append(f"risk: {len(c)} countries, fewer than 90% of the {len(old_risk['c'])} already published")
    # a new World Bank year moves many levels at once (yearly update): not a broken build (2nd evaluation of 5 Dec 2026);
    # risk.py --accept-level-changes lets a wave through by hand after a look at the new file
    if old_risk and not accept_level_changes and risk.get("stability_year") == old_risk.get("stability_year"):
        oc = old_risk.get("c") or {}
        moved = [k for k, v in c.items() if k in oc and v.get("l") != oc[k].get("l")]
        if len(moved) > MAX_LEVEL_CHANGES:
            p.append(f"{LEVEL_CAP}: {len(moved)} countries change level against the published file (at most {MAX_LEVEL_CHANGES})")
    for cp, v in (risk.get("cp") or {}).items():
        if cp not in STRAITS:
            p.append(f"risk: unknown strait {cp!r}")
        ev = v.get("ev") if isinstance(v, dict) else None
        if not isinstance(ev, list) or not all(_event_ok(e) for e in ev):
            p.append(f"risk: strait {cp} has events not shaped [date, place, deaths, headline]")
    w = risk.get("w")
    if not isinstance(w, list) or not all(_war_ok(x) for x in w):
        p.append("risk: wars (w) not shaped [country, [adversaries], deaths over 12 months, s or g, deaths of the last 3 months]")
    elif not w:
        p.append("risk: no war listed (w is empty)")
    elif old_risk and isinstance(old_risk.get("w"), list) and len(w) < 0.5 * len(old_risk["w"]):
        p.append(f"risk: {len(w)} wars, fewer than half of the {len(old_risk['w'])} already published")
    p += _months(risk)
    for k in ("conflict_from", "w_from"):
        v = risk.get(k)
        if not isinstance(v, str) or not MONTH.match(v):
            p.append(f"risk: {k} {v!r} is not YYYY-MM")
    return p


def check_daily(daily, old_daily, today):
    """Problems of risk_daily.json alone (GDELT trend), against the published old_daily (None when absent)."""
    p = []
    try:
        if _age(daily.get("date"), today) > MAX_TREND_AGE:
            p.append(f"trend: GDELT data stops on {daily.get('date')}, more than {MAX_TREND_AGE} days ago")
    except (TypeError, ValueError):
        p.append(f"trend: unreadable date {daily.get('date')!r}")
    try:
        span = (datetime.date.fromisoformat(daily["date"][:10]) - datetime.date.fromisoformat(daily["from"])).days + 1
        if span > MAX_TREND_WINDOW:
            p.append(f"trend: the last 7 days run from {daily['from']} to {daily['date']}, more than {MAX_TREND_WINDOW} calendar days")
    except (KeyError, TypeError, ValueError):
        p.append(f"trend: unreadable window from {daily.get('from')!r} to {daily.get('date')!r}")
    if not isinstance(daily.get("c"), dict):
        p.append("trend: no country table")
    else:
        if old_daily and old_daily.get("c") and not daily["c"]:
            p.append("trend: empty, while the published file has countries")
        down = sum(1 for v in daily["c"].values() if isinstance(v, dict) and v.get("t") == "down")
        if down > len(daily["c"]) / 2:
            p.append(f"trend: {down} of {len(daily['c'])} countries down, more than half (missing GDELT days?)")
    return p
