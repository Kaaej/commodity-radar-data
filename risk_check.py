"""Checks the geopolitical risk files before they are published (5 Dec 2026). Pure function, no network, no writing.

check_risk(new_risk, old_risk, today, accept_level_changes=False) and check_daily(new_daily, old_daily, today) return
the problems of each file (2nd evaluation of 5 Dec 2026: risk.py publishes each file on its own); an empty list means
publishable. check() returns both lists, for compatibility. old_* are the files already in live/ (None when absent):
a run never replaces them with a much poorer file. check_risk also reads the world totals by month of the new file
(m deaths, me events): the month of conflict_through under 30% of the median of the 11 months before is refused
(5th evaluation of 5 Dec 2026: a UCDP file cut to 15 lines, or with every death at 0, passed).
6th evaluation of 5 Dec 2026 (a cumulated UCDP file cut short passed as OK): each of the 12 months of m and me is
checked against the median of the 11 others, and m must hold exactly the 12 consecutive months from w_from to
conflict_through (conflict_from no earlier than w_from); each war of w is compared with the same pair and kind in the
reference file (more than half of its deaths lost while it had deaths over the last 3 months: refused); a strait of the
reference whose latest incident falls inside the new 90-day window may not vanish from cp; a new stability_year raises
the cap of level changes (MAX_LEVEL_CHANGES_NEW_YEAR) instead of lifting it, and only for countries whose pv moved.
7th evaluation of 5 Dec 2026 (a cumulated file cut at half, every death doubled and Russia-Ukraine silenced passed or
were offered a way through): each month of m and me is compared with the same month of the reference file (a fall of
more than 30% or a rise of more than 50% is refused, thresholds set on the real UCDP revisions, see MAX_MONTH_FALL;
deaths not compared for a month that moved from the candidate files to the yearly GED file, msrc); a war whose last
3 months fall from 1,000 deaths or more to 0 with the same conflict_through is refused (WAR_SILENCED); option_for()
tells risk.py which option it may name, never with a problem of the months or a war silenced; check_daily refuses
more than a third of the countries "up".
8th evaluation of 5 Dec 2026: a strait gone is tagged STRAIT_GONE (risk.py --accept-strait-drop, hormuz_recoded);
option_for() names every option needed together when all the problems have one (a cap and a war drop at once, as at
the GED passage of June), still never with a problem of the months; the messages name the countries ("war Russia (643)
against Ukraine (804)", names read from the cached ISO list by country_names()).
9th evaluation of 5 Dec 2026: a World Bank index outside [-3.5, 3.5] (an index passed to a 0 to 100 scale moved 53
levels and was offered --accept-level-changes) is refused under SCALE, which withholds every option; il_projected must
be true or false (the site reads it); trend_option_for() tells risk.py when to name --accept-trend for risk_daily.json
(GDELT days refused, every one of them for a known reason)."""
import csv, datetime, json, re
from pathlib import Path

LEVELS = [(80, "severe"), (60, "high"), (40, "elevated"), (20, "guarded"), (0, "low")]
STRAITS = set(json.loads((Path(__file__).parent / "straits.json").read_text(encoding="utf-8")))
MIN_COUNTRIES = 150
MAX_CONFLICT_AGE = 75   # days: UCDP candidate events come out monthly, about a month late
MAX_TREND_AGE = 3       # days: GDELT publishes every day
MAX_UP_SHARE = 1 / 3   # countries "up" in the trend (7th evaluation of 5 Dec 2026), as more than half "down" is refused
MAX_TREND_WINDOW = 8   # calendar days covered by the "last 7 days" of the trend (3rd evaluation of 5 Dec 2026)
MAX_LEVEL_CHANGES = 15  # countries changing level against the published file, same World Bank year (evaluation of 5 Dec 2026)
# new World Bank year (6th evaluation of 5 Dec 2026): the cap is raised, not lifted; replayed on the cache of 5 Dec 2026,
# each yearly WGI update from 2021 to 2025 moved 6 to 11 levels on its own
MAX_LEVEL_CHANGES_NEW_YEAR = 30
MIN_MONTH_SHARE = 0.3  # each month of m / me against the median of the 11 others (5th, then 6th evaluation of 5 Dec 2026)
MIN_MONTHS_COMPARED = 3  # fewer other months: nothing to compare with
MAX_WAR_DROP = 0.5  # a war with deaths over the last 3 months may not lose more than half its deaths (6th evaluation)
STRAIT_WINDOW = 90  # days of cp (risk_scores.py): a strait lit inside the new window may not vanish (6th evaluation)
LEVEL_CAP = "risk: level-change cap"  # risk.py looks for it to name --accept-level-changes in its FAILED line
WAR_DROP = "risk: war drop"  # risk.py looks for it to name --accept-war-drops (7th round of 5 Dec 2026)
# 7th evaluation of 5 Dec 2026: the problems of the months (inside the 12 months or against the reference) and of a war
# silenced carry their own tags; with either of them, risk.py offers no option (option_for)
MONTHS = "risk: months"
WAR_SILENCED = "risk: war silenced"
# 8th evaluation of 5 Dec 2026 (hormuz_recoded): a strait gone has its tag, so risk.py can name --accept-strait-drop
STRAIT_GONE = "risk: strait gone"
# 9th evaluation of 5 Dec 2026 (wb_rescale): the World Bank index runs from about -2.5 to 2.5 (real extremes of the
# cache of 5 Dec 2026: -2.72 and 1.76); outside [-MAX_PV, MAX_PV] it is on another scale, and no option lets it through
SCALE = "risk: stability scale"
MAX_PV = 3.5
# the problems that a manual option lets through, in the order risk.py names them (8th evaluation of 5 Dec 2026)
OPTIONS = ((LEVEL_CAP, "--accept-level-changes"), (WAR_DROP, "--accept-war-drops"), (STRAIT_GONE, "--accept-strait-drop"))
# each month of m / me against the same month of the reference file (7th evaluation of 5 Dec 2026). Set on the real
# UCDP files: from the first release of each month of 2026 (monthly candidate files v26_0_1 to v26_0_10) to the
# cumulated files v26_01_26_03, 06 and 09, deaths moved by -6% to +22% and events by -6% to +17%; from the 2025
# candidate files to the yearly GED file 26.1, events moved by -13% to +0% but deaths by -48% to +268% (2025-10), so a
# month that moves from the candidate files ("c") to the yearly file ("g") has its events compared, not its deaths
MAX_MONTH_FALL = 0.30
MAX_MONTH_RISE = 0.50
MIN_SILENCED = 1000  # deaths of the last 3 months of a war that may not fall to 0 with the same conflict_through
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
    passed as OK (5th evaluation of 5 Dec 2026), then a cumulated file cut at half or after March (6th evaluation).
    m and me must hold exactly the 12 consecutive months from w_from to conflict_through, and no month may fall under
    MIN_MONTH_SHARE of the median of the 11 others, in deaths or in events."""
    p = []
    last = str(risk.get("conflict_through"))[:7]
    want = sorted(_last_months(last, 12)) if MONTH.match(last) else None
    for k, what in (("m", "deaths"), ("me", "events")):
        v = risk.get(k)
        if not isinstance(v, dict) or not v or not all(isinstance(m, str) and MONTH.match(m) and _count(n) for m, n in v.items()):
            p.append(f"{MONTHS}: world {what} by month ({k}) missing or not shaped {{YYYY-MM: count}}")
            continue
        if last not in v:
            p.append(f"{MONTHS}: world {what} by month ({k}) lack {last}, the month of conflict_through")
            continue
        if want and (sorted(v) != want or risk.get("w_from") != want[0]):
            gaps = [m for m in want if m not in v]
            p.append(f"{MONTHS}: world {what} by month ({k}) do not hold the 12 consecutive months from w_from "
                     f"{risk.get('w_from')} to {last} (expected {want[0]} to {last}"
                     + (f", missing {', '.join(gaps)}" if gaps else "") + "): UCDP file cut short?")
        for m in sorted(v):
            others = sorted(n for o, n in v.items() if o != m)
            if len(others) < MIN_MONTHS_COMPARED:
                break
            mid = len(others) // 2
            median = others[mid] if len(others) % 2 else (others[mid - 1] + others[mid]) / 2
            if v[m] < MIN_MONTH_SHARE * median:
                p.append(f"{MONTHS}: {m} has {v[m]} world {what}, under {MIN_MONTH_SHARE:.0%} of the median {round(median)} "
                         f"of the other months (UCDP file cut short or empty?)")
    return p


def _months_against(risk, old):
    """Each month of m and me present in both files, against the reference (7th evaluation of 5 Dec 2026: a cumulated
    file cut at half, every month alike, and every death doubled passed the checks inside the 12 months). Deaths of a
    month that moved from the candidate files to the yearly GED file (msrc "c" then "g") are not compared."""
    p = []
    src, old_src = risk.get("msrc"), old.get("msrc")
    src = src if isinstance(src, dict) else {}
    old_src = old_src if isinstance(old_src, dict) else {}
    for k, what in (("m", "deaths"), ("me", "events")):
        v, o = risk.get(k), old.get(k)
        if not (isinstance(v, dict) and isinstance(o, dict)):
            continue
        bad = []
        for m in sorted(set(v) & set(o)):
            if not (_count(v[m]) and _count(o[m])) or not o[m]:
                continue
            if k == "m" and old_src.get(m) == "c" and src.get(m) == "g":
                continue
            # rounded: 7,000 against 10,000 is a fall of exactly 30%, accepted
            if v[m] < round(o[m] * (1 - MAX_MONTH_FALL), 6) or v[m] > round(o[m] * (1 + MAX_MONTH_RISE), 6):
                bad.append(f"{m} {v[m]} against {o[m]} ({v[m] / o[m] - 1:+.0%})")
        if bad:  # one problem per kind, so the FAILED line still shows the problems after it
            p.append(f"{MONTHS}: world {what} by month moved beyond -{MAX_MONTH_FALL:.0%} / +{MAX_MONTH_RISE:.0%} against "
                     f"the reference file (UCDP revises a past month less): {', '.join(bad)}: UCDP file cut short or altered?")
    return p


def option_for(problems):
    """The option(s) risk.py may name in its FAILED line for these problems of risk.json, or None. Never with a problem
    of the months or a war silenced (7th evaluation of 5 Dec 2026: cum_half was offered --accept-war-drops), nor with a
    problem that no option lets through; otherwise every option needed, together, in the order of OPTIONS (8th
    evaluation of 5 Dec 2026: the GED passage of June moves levels and lowers a war at once)."""
    if not problems or any(x.startswith((MONTHS, WAR_SILENCED, SCALE)) for x in problems):
        return None
    if not all(x.startswith(tuple(t for t, _ in OPTIONS)) for x in problems):
        return None
    return " ".join(opt for tag, opt in OPTIONS if any(x.startswith(tag) for x in problems))


TREND_WINDOW = "GDELT days missing"  # start of risk_trend's message when the last 7 days cover too many calendar days


def trend_option_for(why, refused):
    """"--accept-trend" when risk_daily.json failed because GDELT days are missing from its window (why: the reason
    risk.py gives) and every day refused this run has a known reason (refused: risk_trend.REFUSED {day: reason or None},
    9th evaluation of 5 Dec 2026: Christmas falls on a Friday); None otherwise, as option_for: a day low for no known
    reason is never offered a way through."""
    if TREND_WINDOW not in (why or "") or not refused or not all(refused.values()):
        return None
    return "--accept-trend"


def country_names(path, alias=None):
    """{numeric code: short name} from the ISO list cached by risk_scores.py (iso.csv), for the messages (8th
    evaluation of 5 Dec 2026: "war Russia (643) against Ukraine (804)"). alias: risk_scores.ALIAS {UCDP name: alpha-3},
    whose short names ("Russia", "Iran") replace the ISO ones ("Russian Federation"). {} when the file cannot be read."""
    try:
        rows = list(csv.DictReader(open(path, encoding="utf-8")))
    except OSError:
        return {}
    short = {a3: n for n, a3 in (alias or {}).items()}
    out = {}
    for r in rows:
        name = short.get(r.get("alpha-3")) or re.sub(r"\s*\(.*\)|,\s*State of$", "", r.get("name") or "").strip()
        if r.get("country-code") and name:
            out[r["country-code"]] = name
    return out


def _named(code, names):
    return f"{names[code]} ({code})" if names and code in names else str(code)


def _last_months(ym, n):
    """The n months (YYYY-MM) ending with ym (as risk_scores.last_months)."""
    y, m = int(ym[:4]), int(ym[5:7])
    return [f"{y + (m - 1 - k) // 12}-{(m - 1 - k) % 12 + 1:02d}" for k in range(n)]


def _parties(w):
    return {w[0], *w[1], *(w[5] if len(w) > 5 else [])}


def _wars_against(w, old_w, same_through=False, names=None):
    """Each war of the reference with deaths over its last 3 months, against the same pair and kind in w (6th
    evaluation of 5 Dec 2026: a cut UCDP file took Russia-Ukraine from 91,582 to 27,144 deaths). A war regrouped into a
    larger coalition is found among the wars of the same kind that hold all its governments.
    same_through (conflict_through unchanged): a war whose last 3 months fall from MIN_SILENCED deaths or more to 0 is
    refused under WAR_SILENCED, which no option lets through (7th evaluation of 5 Dec 2026, ru_gone_3m).
    names: {code: name} for the messages (8th evaluation of 5 Dec 2026)."""
    p = []
    for o in old_w:
        if not (isinstance(o, list) and _war_ok(o)) or not o[4]:
            continue
        same = [x for x in w if x[0] == o[0] and x[1] == o[1] and x[3] == o[3]]
        same = same or [x for x in w if x[3] == o[3] and _parties(o) <= _parties(x)]
        now = max((x[2] for x in same), default=0)
        war = f"war {_named(o[0], names)} against {', '.join(_named(x, names) for x in o[1])} ({o[3]})"
        if same_through and o[4] >= MIN_SILENCED and max((x[4] for x in same), default=0) == 0:
            p.append(f"{WAR_SILENCED}: {war} falls from {o[4]} deaths over its "
                     f"last 3 months to 0, with the same conflict_through: UCDP file cut short?")
        if now < (1 - MAX_WAR_DROP) * o[2]:
            p.append(f"{WAR_DROP}: {war} falls from {o[2]} to {now} deaths, more than "
                     f"{MAX_WAR_DROP:.0%} lost while it had {o[4]} deaths over its last 3 months (UCDP file cut short?)")
    return p


def _straits_against(risk, old_cp):
    """A strait of the reference whose latest incident falls inside the new 90-day window may not vanish (6th evaluation
    of 5 Dec 2026: Hormuz went dark with a cumulated file cut after March). Tagged STRAIT_GONE since the 8th evaluation
    (a UCDP revision that recodes the incidents is a true reason, let through by hand with --accept-strait-drop)."""
    p = []
    try:
        since = (datetime.date.fromisoformat(str(risk.get("conflict_through"))[:10])
                 - datetime.timedelta(days=STRAIT_WINDOW)).isoformat()
    except ValueError:
        return p
    cp = risk.get("cp") or {}
    for k, v in old_cp.items():
        ev = v.get("ev") if isinstance(v, dict) else None
        latest = max((e[0] for e in ev if _event_ok(e)), default="") if isinstance(ev, list) else ""
        if k not in cp and latest >= since:
            p.append(f"{STRAIT_GONE}: strait {k} gone, while its latest incident ({latest}) is within the {STRAIT_WINDOW} days "
                     f"before {str(risk.get('conflict_through'))[:10]} (UCDP file cut short?)")
    return p


def check(risk, daily, old_risk, old_daily, today, accept_level_changes=False):
    """Both files at once (kept for compatibility): the problems of check_risk then those of check_daily."""
    return check_risk(risk, old_risk, today, accept_level_changes) + check_daily(daily, old_daily, today)


def check_risk(risk, old_risk, today, accept_level_changes=False, accept_war_drops=False, accept_strait_drops=False,
               names=None):
    """Problems of risk.json alone (UCDP and World Bank), against the published old_risk (None when absent). The
    problems of the months come first: they name the cause (a cut UCDP file) of most of the others (6th evaluation).
    accept_*: the manual options of risk.py; names: {code: country name} for the messages (8th evaluation)."""
    p = _months(risk)
    if old_risk:
        p += _months_against(risk, old_risk)
    c = risk.get("c") or {}
    # an index on another scale first: it explains the level changes that follow (9th evaluation of 5 Dec 2026)
    off = sorted(k for k, v in c.items() if isinstance(v, dict) and isinstance(v.get("pv"), (int, float))
                 and not isinstance(v.get("pv"), bool) and abs(v["pv"]) > MAX_PV)
    if off:
        shown = ", ".join(f"{_named(k, names)} {c[k]['pv']}" for k in off[:5]) + (", ..." if len(off) > 5 else "")
        p.append(f"{SCALE}: {len(off)} countries with a World Bank stability index (pv) outside -{MAX_PV} to {MAX_PV} "
                 f"({shown}): index passed to another scale?")
    if not isinstance(risk.get("il_projected"), bool):
        p.append(f"risk: il_projected {risk.get('il_projected')!r} is not true or false")
    if len(c) < MIN_COUNTRIES:
        p.append(f"risk: only {len(c)} countries scored (at least {MIN_COUNTRIES} expected)")
    for code, v in c.items():
        for score, level in (("s", "l"), ("h", "hl")):
            s = v.get(score)
            if not isinstance(s, (int, float)) or not 0 <= s <= 100:
                p.append(f"risk: country {_named(code, names)} has score {score}={s!r} outside 0-100")
            elif v.get(level) != _level(s):
                p.append(f"risk: country {_named(code, names)} level {level}={v.get(level)!r} does not match score {s}")
    if risk.get("updated") != today.isoformat():
        p.append(f"risk: built on {risk.get('updated')!r}, not today")
    try:
        if _age(risk.get("conflict_through"), today) > MAX_CONFLICT_AGE:
            p.append(f"risk: conflict data stops on {risk.get('conflict_through')}, more than {MAX_CONFLICT_AGE} days ago")
    except (TypeError, ValueError):
        p.append(f"risk: unreadable conflict_through {risk.get('conflict_through')!r}")
    if old_risk and len(c) < 0.9 * len(old_risk.get("c") or {}):
        p.append(f"risk: {len(c)} countries, fewer than 90% of the {len(old_risk['c'])} already published")
    # a new World Bank year moves more levels at once (yearly update, 2nd evaluation of 5 Dec 2026): the cap is then
    # raised, not lifted, and the countries whose stability index (pv) did not move still count against the usual cap
    # (6th evaluation); risk.py --accept-level-changes lets a wave through by hand after a look at the new file
    if old_risk and not accept_level_changes:
        oc = old_risk.get("c") or {}
        moved = [k for k, v in c.items() if k in oc and v.get("l") != oc[k].get("l")]
        if risk.get("stability_year") == old_risk.get("stability_year"):
            if len(moved) > MAX_LEVEL_CHANGES:
                p.append(f"{LEVEL_CAP}: {len(moved)} countries change level against the published file (at most {MAX_LEVEL_CHANGES})")
        else:
            same_pv = [k for k in moved if c[k].get("pv") == oc[k].get("pv")]
            if len(moved) > MAX_LEVEL_CHANGES_NEW_YEAR:
                p.append(f"{LEVEL_CAP}: {len(moved)} countries change level against the published file, at most "
                         f"{MAX_LEVEL_CHANGES_NEW_YEAR} with a new stability_year {risk.get('stability_year')}")
            elif len(same_pv) > MAX_LEVEL_CHANGES:
                p.append(f"{LEVEL_CAP}: {len(same_pv)} countries change level with the same stability index (pv), at most "
                         f"{MAX_LEVEL_CHANGES}: the new stability_year {risk.get('stability_year')} does not explain them")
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
    # accept_war_drops: risk.py --accept-war-drops, by hand only, when a heavy month left the 12-month window; it never
    # lets a war silenced through (7th evaluation of 5 Dec 2026)
    if isinstance(w, list) and all(_war_ok(x) for x in w) and old_risk and isinstance(old_risk.get("w"), list):
        same = risk.get("conflict_through") == old_risk.get("conflict_through")
        p += [x for x in _wars_against(w, old_risk["w"], same, names) if not (accept_war_drops and x.startswith(WAR_DROP))]
    if old_risk and isinstance(old_risk.get("cp"), dict) and not accept_strait_drops:
        p += _straits_against(risk, old_risk["cp"])
    for k in ("conflict_from", "w_from"):
        v = risk.get(k)
        if not isinstance(v, str) or not MONTH.match(v):
            p.append(f"risk: {k} {v!r} is not YYYY-MM")
    # the window announced on the site: 12 months at most (6th evaluation of 5 Dec 2026: a cut file announced 2025-08)
    first = str(risk.get("w_from"))
    cf = risk.get("conflict_from")
    if isinstance(cf, str) and MONTH.match(cf) and MONTH.match(first) and cf < first:
        p.append(f"risk: conflict_from {cf} earlier than w_from {first}: a window of more than 12 months")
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
        # 7th evaluation of 5 Dec 2026: a cap on "up" too (highest real share, every other day of November 2026: 21%)
        up = sum(1 for v in daily["c"].values() if isinstance(v, dict) and v.get("t") == "up")
        if up > len(daily["c"]) * MAX_UP_SHARE:
            p.append(f"trend: {up} of {len(daily['c'])} countries up, more than a third (GDELT days missing from the "
                     "8 weeks before, or a burst of duplicates?)")
    return p
