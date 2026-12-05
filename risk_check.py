"""Checks the geopolitical risk files before they are published (5 Dec 2026). Pure function, no network, no writing.

check(new_risk, new_daily, old_risk, old_daily, today) returns the list of problems; an empty list means publishable.
old_* are the files already in live/ (None when absent): a run never replaces them with a much poorer file."""
import datetime, json
from pathlib import Path

LEVELS = [(80, "severe"), (60, "high"), (40, "elevated"), (20, "guarded"), (0, "low")]
STRAITS = set(json.loads((Path(__file__).parent / "straits.json").read_text(encoding="utf-8")))
MIN_COUNTRIES = 150
MAX_CONFLICT_AGE = 75   # days: UCDP candidate events come out monthly, about a month late
MAX_TREND_AGE = 3       # days: GDELT publishes every day


def _level(s):
    return next(n for f, n in LEVELS if s >= f)


def _age(day, today):
    return (today - datetime.date.fromisoformat(str(day)[:10])).days


def check(risk, daily, old_risk, old_daily, today):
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
    for cp in (risk.get("cp") or {}):
        if cp not in STRAITS:
            p.append(f"risk: unknown strait {cp!r}")
    try:
        if _age(daily.get("date"), today) > MAX_TREND_AGE:
            p.append(f"trend: GDELT data stops on {daily.get('date')}, more than {MAX_TREND_AGE} days ago")
    except (TypeError, ValueError):
        p.append(f"trend: unreadable date {daily.get('date')!r}")
    if not isinstance(daily.get("c"), dict):
        p.append("trend: no country table")
    elif old_daily and old_daily.get("c") and not daily["c"]:
        p.append("trend: empty, while the published file has countries")
    return p
