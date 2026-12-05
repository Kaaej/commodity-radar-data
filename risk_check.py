"""Checks the geopolitical risk files before they are published (5 Dec 2026). Pure function, no network, no writing.

check_risk(new_risk, old_risk, today, accept_level_changes=False) and check_daily(new_daily, old_daily, today) return
the problems of each file (2nd evaluation of 5 Dec 2026: risk.py publishes each file on its own); an empty list means
publishable. check() returns both lists, for compatibility. old_* are the files already in live/ (None when absent):
a run never replaces them with a much poorer file."""
import datetime, json, re
from pathlib import Path

LEVELS = [(80, "severe"), (60, "high"), (40, "elevated"), (20, "guarded"), (0, "low")]
STRAITS = set(json.loads((Path(__file__).parent / "straits.json").read_text(encoding="utf-8")))
MIN_COUNTRIES = 150
MAX_CONFLICT_AGE = 75   # days: UCDP candidate events come out monthly, about a month late
MAX_TREND_AGE = 3       # days: GDELT publishes every day
MAX_LEVEL_CHANGES = 15  # countries changing level against the published file, same World Bank year (evaluation of 5 Dec 2026)
DAY = re.compile(r"^\d{4}-(0[1-9]|1[0-2])-\d{2}$")
MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _count(x):
    return isinstance(x, int) and not isinstance(x, bool) and x >= 0


def _event_ok(e):
    # [date, place, deaths, headline], as written by risk_scores.py for each strait
    return (isinstance(e, list) and len(e) == 4 and isinstance(e[0], str) and bool(DAY.match(e[0]))
            and isinstance(e[1], str) and _count(e[2]) and isinstance(e[3], str))


def _war_ok(w):
    # [country, country, deaths a year, "s" between states or "g" a government on a foreign soil]
    return (isinstance(w, list) and len(w) == 4 and isinstance(w[0], str) and isinstance(w[1], str)
            and _count(w[2]) and w[3] in ("s", "g"))


def _level(s):
    return next(n for f, n in LEVELS if s >= f)


def _age(day, today):
    return (today - datetime.date.fromisoformat(str(day)[:10])).days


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
            p.append(f"risk: {len(moved)} countries change level against the published file (at most {MAX_LEVEL_CHANGES})")
    for cp, v in (risk.get("cp") or {}).items():
        if cp not in STRAITS:
            p.append(f"risk: unknown strait {cp!r}")
        ev = v.get("ev") if isinstance(v, dict) else None
        if not isinstance(ev, list) or not all(_event_ok(e) for e in ev):
            p.append(f"risk: strait {cp} has events not shaped [date, place, deaths, headline]")
    w = risk.get("w")
    if not isinstance(w, list) or not all(_war_ok(x) for x in w):
        p.append("risk: wars (w) not shaped [country, country, deaths a year, s or g]")
    elif not w:
        p.append("risk: no war listed (w is empty)")
    elif old_risk and isinstance(old_risk.get("w"), list) and len(w) < 0.5 * len(old_risk["w"]):
        p.append(f"risk: {len(w)} wars, fewer than half of the {len(old_risk['w'])} already published")
    cf = risk.get("conflict_from")
    if not isinstance(cf, str) or not MONTH.match(cf):
        p.append(f"risk: conflict_from {cf!r} is not YYYY-MM")
    return p


def check_daily(daily, old_daily, today):
    """Problems of risk_daily.json alone (GDELT trend), against the published old_daily (None when absent)."""
    p = []
    try:
        if _age(daily.get("date"), today) > MAX_TREND_AGE:
            p.append(f"trend: GDELT data stops on {daily.get('date')}, more than {MAX_TREND_AGE} days ago")
    except (TypeError, ValueError):
        p.append(f"trend: unreadable date {daily.get('date')!r}")
    if not isinstance(daily.get("c"), dict):
        p.append("trend: no country table")
    else:
        if old_daily and old_daily.get("c") and not daily["c"]:
            p.append("trend: empty, while the published file has countries")
        down = sum(1 for v in daily["c"].values() if isinstance(v, dict) and v.get("t") == "down")
        if down > len(daily["c"]) / 2:
            p.append(f"trend: {down} of {len(daily['c'])} countries down, more than half (missing GDELT days?)")
    return p
