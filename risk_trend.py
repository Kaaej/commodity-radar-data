"""Builds live/risk_daily.json, the daily trend of the geopolitical layer (written 1 Dec 2026 on the site's branch
"civilization" as update_risk_daily.py; moved to commodity-radar-data on 5 Dec 2026: run by risk.py).

Source: GDELT 1.0 daily event files (free, open), https://data.gdeltproject.org/events/YYYYMMDD.export.CSV.zip
A day under 50% of the median daily total of the cached days of the same weekday is refused and never cached (30% until
the 6th evaluation of 5 Dec 2026; against the median of all days until the 9th, when Sundays ran at 60% of it).
A refused day stays out of the trend, and two of them in the last 7 days fail it for a week (window over 8 days):
risk.py --accept-trend lets through by hand a day refused for a known reason (KNOWN_LOW_DAYS: Christmas, New Year) that
still reaches 25% of its weekday median; risk.py names the option only when every day refused has such a reason
(REFUSED, risk_check.trend_option_for), never for a day low without reason (9th evaluation of 5 Dec 2026). For each day, counts the events of violence reported by the world's media (CAMEO root codes 18 assault,
19 fight, 20 mass violence) by the country where they happen (ActionGeo_CountryCode, FIPS 10-4).

Trend per country: events over the last 7 days on file ("from" to "date", refused when GDELT days are missing and
they cover more than 8 calendar days, 3rd evaluation of 5 Dec 2026) against the weekly average of the 8 weeks before.
- "up" when the last 7 days reach 1.5 times the usual level, with at least 40 events;
- "down" when they fall to 0.6 times or less, from a usual level of at least 40 events a week.
GDELT counts news coverage, not facts on the ground: it only flags a change of attention, never a score.

History of daily counts is kept in the work folder (risk_gdelt_history.json, 64 days), so each run downloads only the missing days.
Usage: through risk.py (cache in RISK_CACHE or ~/.cache/commodity-radar-risk, writes OUT)
"""
import csv, datetime, io, json, os, ssl, subprocess, sys, urllib.error, urllib.request, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.environ.get("RISK_CACHE") or os.path.expanduser("~/.cache/commodity-radar-risk")  # download cache, outside git (5 Dec 2026)
HIST = os.path.join(WORK, "risk_gdelt_history.json")  # kept out of git (cache); in production, next to the daily task
OUT = os.path.join(HERE, "live", "risk_daily.json")  # risk.py points it to a temporary file before the checks
FIPS_URL = "https://raw.githubusercontent.com/mysociety/gaze/master/data/fips-10-4-to-iso-country-codes.csv"
ISO_URL = "https://raw.githubusercontent.com/lukes/ISO-3166-Countries-with-Regional-Codes/master/all/all.csv"
DAYS = 64
MAX_WINDOW_DAYS = 8  # the "last 7 days" may skip one missing GDELT day, not more (3rd evaluation of 5 Dec 2026)
UA = {"User-Agent": "commodity-radar-risk/1.0"}


def get(url):
    # 8 Dec 2026: data.gdeltproject.org only accepts TLS 1.3, which the LaunchAgent's /usr/bin/python3 (LibreSSL 2.8.3)
    # cannot speak. On an SSL error only, the same download goes through the system curl (TLS 1.3); other errors raise.
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180) as r:
            return r.read()
    except urllib.error.URLError as e:
        if not isinstance(e.reason, ssl.SSLError):
            raise
        return subprocess.run(["/usr/bin/curl", "-sfL", "--max-time", "180", "-A", UA["User-Agent"], url],
                              check=True, stdout=subprocess.PIPE).stdout


def cached(url, name):
    path = os.path.join(WORK, name)
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        data = get(url)
        open(path + ".part", "wb").write(data)
        os.replace(path + ".part", path)
    return path


def fips_to_numeric():
    iso2 = {r["alpha-2"]: r["country-code"] for r in csv.DictReader(open(cached(ISO_URL, "iso.csv"), encoding="utf-8"))}
    out = {}
    for r in csv.DictReader(open(cached(FIPS_URL, "fips.csv"), encoding="utf-8")):
        if r["ISO 3166"] in iso2:
            out[r["FIPS 10-4"]] = iso2[r["ISO 3166"]]
    return out


# GDELT 1.0 event files: 58 tab-separated columns (57 in older files, without SOURCEURL); EventRootCode is column 28,
# ActionGeo_CountryCode column 51 (ActionGeo_Type 49, ActionGeo_FullName 50)
COLUMNS = (57, 58)
EVENT_ROOT, ACTION_GEO_COUNTRY = 28, 51
# a day below 50% of the usual daily total is a broken file, not a quiet day (30% until the 6th evaluation of 5 Dec 2026,
# when a day at 40% passed; lowest real day of the cache on 5 Dec 2026: 60% of the median, on weekends)
MIN_SHARE = 0.5
# 9th evaluation of 5 Dec 2026: each day against the median of the same weekday (cache of 5 Dec 2026: lowest day at 75%
# of its weekday median), from MIN_SAME_WEEKDAY cached days of that weekday, else against the median of all days
MIN_SAME_WEEKDAY = 3
# days known to be quiet in the world's media; with risk.py --accept-trend, one of them is counted from MIN_HOLIDAY_SHARE
KNOWN_LOW_DAYS = {"1224": "Christmas Eve", "1225": "Christmas Day", "1231": "New Year's Eve", "0101": "New Year's Day"}
MIN_HOLIDAY_SHARE = 0.25
ACCEPT = False  # set by risk.py --accept-trend
REFUSED = {}  # days refused as too low in the last run: {YYYYMMDD: known reason or None}, read by risk.py


class LowDay(ValueError):
    """A day under MIN_SHARE of its usual total; reason: its known reason (day_reason()) or None."""
    def __init__(self, msg, reason=None):
        super().__init__(msg)
        self.reason = reason


def _median(v):
    v = sorted(v)
    return v[len(v) // 2] if len(v) % 2 else (v[len(v) // 2 - 1] + v[len(v) // 2]) / 2


def _date(d):
    return datetime.date(int(d[:4]), int(d[4:6]), int(d[6:8]))


def usual_for(day, totals):
    """Usual total of day (YYYYMMDD): the median of the cached days {YYYYMMDD: total} of the same weekday, from
    MIN_SAME_WEEKDAY of them, else the median of all of them from 7 days, else None (9th evaluation of 5 Dec 2026)."""
    wd = _date(day).weekday()
    same = [t for d, t in totals.items() if d != day and t and _date(d).weekday() == wd]
    if len(same) >= MIN_SAME_WEEKDAY:
        return _median(same)
    every = [t for d, t in totals.items() if d != day and t]
    return _median(every) if len(every) >= 7 else None


def day_reason(day, total, usual):
    """The known reason why day (YYYYMMDD) is low (KNOWN_LOW_DAYS), when its total still reaches MIN_HOLIDAY_SHARE of
    usual; None otherwise (a broken file, even on Christmas)."""
    reason = KNOWN_LOW_DAYS.get((day or "")[4:8])
    return reason if reason and usual and total >= MIN_HOLIDAY_SHARE * usual else None


def count_events(lines, fips, usual_total=None, day=None, accept=False):
    """Violent events (CAMEO roots 18 to 20) by country. Raises ValueError, so the day is skipped and never cached
    (evaluation of 5 Dec 2026: a cached empty day stayed 64 days), when no line has the GDELT 1.0 width, when nothing
    is counted, or (LowDay) when the total falls under MIN_SHARE of usual_total; accept (risk.py --accept-trend) lets a
    low day with a known reason through (day_reason(), 9th evaluation of 5 Dec 2026)."""
    counts, rows = {}, 0
    for line in lines:
        c = line.rstrip("\r\n").split("\t")
        if len(c) not in COLUMNS:
            continue
        rows += 1
        if c[EVENT_ROOT] not in ("18", "19", "20"):
            continue
        code = fips.get(c[ACTION_GEO_COUNTRY])
        if code:
            counts[code] = counts.get(code, 0) + 1
    total = sum(counts.values())
    if not rows:
        raise ValueError(f"no line with {' or '.join(map(str, COLUMNS))} columns: GDELT format changed?")
    if not total:
        raise ValueError("no violent event counted")
    if usual_total and total < MIN_SHARE * usual_total:
        reason = day_reason(day, total, usual_total)
        if accept and reason:
            return counts
        raise LowDay(f"{total} events, under {MIN_SHARE:.0%} of the usual {round(usual_total)} for that weekday"
                     + (f" ({reason}: risk.py --accept-trend counts it)" if reason else ""), reason)
    return counts


def day_counts(day, fips, usual_total=None, accept=False):
    raw = get(f"https://data.gdeltproject.org/events/{day}.export.CSV.zip")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        with z.open(z.namelist()[0]) as f:
            return count_events(io.TextIOWrapper(f, encoding="utf-8", errors="replace"), fips, usual_total, day, accept)


def main():
    os.makedirs(WORK, exist_ok=True)
    fips = fips_to_numeric()
    hist = json.load(open(HIST, encoding="utf-8")) if os.path.exists(HIST) else {}
    today = datetime.date.today()
    wanted = [(today - datetime.timedelta(days=i)).strftime("%Y%m%d") for i in range(1, DAYS + 1)]
    totals = {d: sum(v.values()) for d, v in hist.items() if v}  # the usual total of each day: usual_for()
    REFUSED.clear()
    for day in wanted:
        if day in hist:
            continue
        try:
            hist[day] = day_counts(day, fips, usual_for(day, totals), ACCEPT)
            print("GDELT", day, sum(hist[day].values()), "events")
        except Exception as e:  # a missing day is skipped, never fatal
            if isinstance(e, LowDay):
                REFUSED[day] = e.reason
            print("GDELT", day, "skipped:", e)
    hist = {d: hist[d] for d in sorted(hist) if d in wanted}
    json.dump(hist, open(HIST + ".part", "w", encoding="utf-8"), separators=(",", ":"))
    os.replace(HIST + ".part", HIST)

    days = sorted(hist, reverse=True)
    if len(days) < 21:
        sys.exit("Not enough GDELT days to compute a trend")
    last7, before = days[:7], days[7:63]
    iso = lambda d: d[:4] + "-" + d[4:6] + "-" + d[6:]
    span = (datetime.date.fromisoformat(iso(last7[0])) - datetime.date.fromisoformat(iso(last7[-1]))).days + 1
    if span > MAX_WINDOW_DAYS:
        # GDELT days missing: these 7 days would cover a longer stretch and still be compared with a week
        refused = ", ".join(f"{iso(d)} {r or 'low without known reason'}" for d, r in sorted(REFUSED.items()))
        sys.exit(f"GDELT days missing: the last 7 days on file cover {span} calendar days ({iso(last7[-1])} to "
                 f"{iso(last7[0])}), more than {MAX_WINDOW_DAYS}; trend not built"
                 + (f" (days refused as too low: {refused})" if refused else ""))
    weeks = len(before) / 7
    codes = {k for d in days for k in hist[d]}
    out = {}
    for code in codes:
        w = sum(hist[d].get(code, 0) for d in last7)
        base = sum(hist[d].get(code, 0) for d in before) / weeks
        t = None
        if w >= 40 and w >= 1.5 * max(base, 1):
            t = "up"
        elif base >= 40 and w <= 0.6 * base:
            t = "down"
        if t or w >= 40:
            out[code] = {"w": w, "b": round(base), "t": t}
    res = {
        "date": iso(days[0]),
        "from": iso(last7[-1]),  # first day of the "last 7 days" (at most MAX_WINDOW_DAYS calendar days before date)
        "method": "Violent events reported by the media (GDELT, CAMEO codes 18 to 20) over the last 7 days, against the weekly average of the 8 weeks before. Up: 1.5 times or more (40 events minimum). Down: 0.6 times or less. A change of news attention, not a measure of the fighting.",
        "source": {"name": "GDELT Project, daily events", "url": "https://www.gdeltproject.org/"},
        "c": out,
    }
    json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"{len(out)} countries, {sum(1 for v in out.values() if v['t'] == 'up')} up, {sum(1 for v in out.values() if v['t'] == 'down')} down, through {res['date']}")


if __name__ == "__main__":
    main()
