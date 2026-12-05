"""Builds live/risk.json, the country risk scores of the geopolitical layer (written 1 Dec 2026 on the site's branch
"civilization" as update_risk.py; moved to commodity-radar-data on 5 Dec 2026 so that it updates itself: run by risk.py).

Sources (both free, reuse allowed with attribution):
- UCDP Candidate Events Dataset (Uppsala Conflict Data Program), monthly: deaths from organised violence
  (state-based, non-state and one-sided) in the current year, https://ucdp.uu.se/downloads/
- World Bank, Worldwide Governance Indicators, "Political Stability and Absence of Violence/Terrorism"
  (GOV_WGI_PV.EST, annual, -2.5 to 2.5), https://www.worldbank.org/en/publication/worldwide-governance-indicators

Score (0 to 100) = 100 x (1 - (1 - conflict) x (1 - 0.6 x instability)): a war alone reaches the top of the scale,
instability alone stops at 60:
- conflict = (log10(1 + deaths over 12 months) - log10(26)) / (log10(50001) - log10(26)), between 0 and 1
  (nothing below 25 deaths a year, UCDP's threshold for an armed conflict; a government at war abroad is credited
  half of the deaths of that war; Gaza and the West Bank count for Palestine; a country struck on its soil by a foreign
  state 3 times or more gets a conflict part of at least 0.45)
  (deaths over 12 months = deaths since January + last year's missing months event by event from the yearly GED file,
  which count in d, k (strikes) and the straits as in w since the 8th evaluation of 5 Dec 2026 (Cambodia was "low 5"
  with 29 deaths while its war with Thailand counted 162); pro rata from the country-year file only when no yearly GED
  file covers that year (Israel and Palestine then projected from this year's months); before the country-year file is
  out, as after a new UCDP version in February, the events of the missing months from the previous version's candidate
  files; deaths from non-state violence, such as cartels,
  gangs and communal clashes, count at half since Arthur's choice of 1 Dec 2026: the score is about geopolitics and flows);
- instability = (0.5 - stability) / 3, capped between 0 and 1 (a stability of -2.5 gives 1, 0.5 or more gives 0).
Levels: 0-19 low, 20-39 guarded, 40-59 elevated, 60-79 high, 80+ severe.

Straits, risk.json "cp": an incident needs a ship, a port or a crew in one of its headlines; "fishermen" only with a word
of the sea or of a boat in the same headline (8th evaluation of 5 Dec 2026, is_sea_incident).

Wars, risk.json "w" (format of the 3rd evaluation of 5 Dec 2026), 25 deaths or more, largest first:
  [country, [adversaries], deaths over the 12 months, kind, deaths of the last 3 months]
  - kind "s", a war between states: country = the government alone on its side (Iran), adversaries = the governments
    on the other side (Israel and the United States); two single states in code order;
  - kind "g", a government fighting armed groups on another country's soil without that country's government at its
    side: country = that soil (Lebanon; Palestine for Gaza), adversaries = the foreign government(s) (Israel);
  - a coalition is ONE entry with its whole toll (events whose sides share governments make one war, group_wars());
  - deaths over the same 12 months as d ("w_from", normally conflict_from, to conflict_through): this year's events and
    last year's missing months event by event (yearly GED file, else the previous version's candidate files), never
    annualised; "w_from" later than conflict_from means no source covered last year's months;
  - deaths of the last 3 months: the month of conflict_through and the two before (0: no deadly fighting lately);
  - a 6th item [allies] only when both sides have several governments (country = first of the smaller side);
  - a "g" war whose events all fall on one day is set aside and named in NOTES (5th evaluation of 5 Dec 2026: "Houthi
    forces fight in Iraq", 27 deaths in 3 events of 29 July 2026, was a UCDP coding error).
Covered months (6th evaluation of 5 Dec 2026): a month counts only with 100 events or more (MIN_MONTH_EVENTS), and
from the first one every month read must be covered: a candidate file cut short stops the build (ValueError).
World totals, risk.json "m" and "me" (5th evaluation of 5 Dec 2026): deaths (UCDP best, every kind in full) and events
of the whole world by month over the 12 months, so risk_check can refuse a new monthly file cut short or emptied;
"msrc" (7th evaluation of 5 Dec 2026) gives the source of each month, "g" the yearly GED file or "c" the candidate files,
so that risk_check compares a month's deaths with the reference file only while its source stays the same.
If the UCDP downloads page does not answer, the build uses the UCDP files already in the cache and says so (NOTES);
likewise for the World Bank API, with a valid cached file of any age (the indicator is annual; 4th evaluation of 5 Dec 2026).
World Bank rows without an ISO code ("Taiwan, China", Jersey, Reunion...) are matched by name (WB_ALIAS).
stability_year (9th evaluation of 5 Dec 2026): the latest World Bank year with at least MIN_STABILITY_COUNTRIES (150)
countries; a more recent year published for fewer countries is ignored for every country and named in NOTES (25
countries of 2026 made the whole site say "World Bank 2026"); no such year stops the build (stability_index()).
"il_projected" (9th evaluation of 5 Dec 2026): true only when Israel and Palestine are projected from this year's months
(no yearly GED file for last year's missing months), false otherwise; the site shows its special window only then.
The build stops (ValueError, risk.py prints FAILED) when a UCDP file lacks a column it reads (named in the message), and
when state-based events of 25 deaths or more name no known government on either side (a war would vanish from w).

Usage: through risk.py (downloads into RISK_CACHE or ~/.cache/commodity-radar-risk, writes OUT)
"""
import csv, io, json, math, os, re, sys, time, urllib.request, zipfile, datetime, calendar

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.environ.get("RISK_CACHE") or os.path.expanduser("~/.cache/commodity-radar-risk")  # download cache, outside git (5 Dec 2026)
OUT = os.path.join(HERE, "live", "risk.json")  # risk.py points it to a temporary file before the checks
UCDP_PAGE = "https://ucdp.uu.se/downloads/"
WB_URL = "https://api.worldbank.org/v2/country/all/indicator/GOV_WGI_PV.EST?source=3&format=json&date=2018:2030&per_page=5000"
ISO_URL = "https://raw.githubusercontent.com/lukes/ISO-3166-Countries-with-Regional-Codes/master/all/all.csv"

# UCDP names that differ from the ISO list (after removing the part in brackets), as ISO alpha-3 codes
ALIAS = {
    "Antigua & Barbuda": "ATG", "Bosnia-Herzegovina": "BIH", "Cape Verde": "CPV", "Czech Republic": "CZE",
    "DR Congo": "COD", "Congo": "COG", "East Timor": "TLS", "Federated States of Micronesia": "FSM", "Ivory Coast": "CIV",
    "Kingdom of eSwatini": "SWZ", "Vatican City State": "VAT", "Myanmar": "MMR", "Russia": "RUS", "Iran": "IRN",
    "Syria": "SYR", "Bolivia": "BOL", "Venezuela": "VEN", "Tanzania": "TZA", "Laos": "LAO", "Vietnam": "VNM",
    "North Korea": "PRK", "South Korea": "KOR", "Moldova": "MDA", "United States of America": "USA",
    "United Kingdom": "GBR", "Taiwan": "TWN", "Turkey": "TUR", "Palestine": "PSE", "Brunei": "BRN",
    "Macedonia, FYR": "MKD", "North Macedonia": "MKD", "Yemen": "YEM", "Cambodia": "KHM", "Zimbabwe": "ZWE",
}
# World Bank rows that come without an ISO code (countryiso3code ""), matched by their name (4th evaluation of
# 5 Dec 2026: "Taiwan, China" was dropped, so Taiwan had no score); names checked in the API answer of 5 Dec 2026
WB_ALIAS = {
    "Taiwan, China": "TWN", "Jersey": "JEY", "Reunion": "REU", "Martinique": "MTQ", "French Guiana": "GUF",
    "Anguilla": "AIA", "Cook Islands": "COK", "Niue": "NIU",
}
LEVELS = [(80, "severe"), (60, "high"), (40, "elevated"), (20, "guarded"), (0, "low")]
MAX_UNKNOWN_DEATHS = 25  # an unmatched UCDP country name with this many deaths stops the build (evaluation of 5 Dec 2026)
MAX_STRAIT_EVENTS = 10  # events kept per strait in cp[*].ev (2nd evaluation of 5 Dec 2026)
MIN_MONTHS_WITHOUT_PREV = 6  # fewer months of this year and no previous-year file: one month would be multiplied by 12
MIN_MONTH_EVENTS = 100  # a month covered by the candidate files has this many events (real months: 1,450 to 2,400)
# a World Bank year counts from this many countries (9th evaluation of 5 Dec 2026; 214 to 215 countries in 2018 to 2025)
MIN_STABILITY_COUNTRIES = 150

# 1 Dec 2026 (external review): the event itself must involve a ship, a port or a crew; a place merely "near the strait"
# (fighting towards Mokha, Jabal Kahbub) is a land battle, so the place name and the words "strait" and "sea" no longer count;
# "port city" and "port town" name a town on land, not a harbour (4th evaluation of 5 Dec 2026: an attack on Al Mukha)
SEA = re.compile(r"\b(ships?|vessels?|tankers?|boats?|crews?|sailors?|seafarers?|cargo|shipping|freighters?|maritime|naval|navy|port(?!\s+(?:city|town))|harbou?r|frigates?|warships?|sea mines?|naval mines?)\b", re.I)  # not "mine" alone: land mines on the Yemeni coast are not sea incidents
# "fishermen" or "fishing" alone is not enough (8th evaluation of 5 Dec 2026: "8 fishermen killed as 93 Saudi air, missile
# strikes hit Yemen" was a land strike): they count with a word of the sea or of a boat
FISH = re.compile(r"\b(fishermen|fisherman|fishing)\b", re.I)
AT_SEA = re.compile(r"\b(seas?|boats?|dhows?|skiffs?|waters|offshore|coast\s*guard)\b", re.I)


def is_sea_incident(headline, place):
    """A strait incident must say so in its headline. The UCDP place is not read (evaluation of 5 Dec 2026): it says
    "near the port of Mocha" for air strikes on land. A ship, a port or a crew is enough; fishermen need a word of the
    sea or of a boat, in the same headline (8th evaluation of 5 Dec 2026: UCDP joins its sources' headlines with ";", and
    the "Sea" of another source let "8 fishermen killed as 93 Saudi air, missile strikes hit Yemen" through)."""
    return any(SEA.search(h) or (FISH.search(h) and AT_SEA.search(h)) for h in re.split(r"\s*;\s*", headline or ""))


def check_unknown(unknown):
    """unknown: {UCDP country name: deaths}. A name the ISO list does not know is dropped from the scores; from 25 deaths
    (UCDP's threshold for an armed conflict) that would hide a war, so the build stops until ALIAS is completed."""
    big = {k: v for k, v in unknown.items() if v >= MAX_UNKNOWN_DEATHS}
    if big:
        raise ValueError("UCDP country names not matched, add them to ALIAS: " + ", ".join(f"{k} ({v} deaths)" for k, v in sorted(big.items())))


def covered_months(counts, min_events=None):
    """Months (YYYY-MM, in order) covered by the candidate files read, from counts {month: events} (6th evaluation of
    5 Dec 2026: one April line of the October file counted as a month, and a cumulated file cut after March gave a
    window of 15 months). A month of fewer than MIN_MONTH_EVENTS events is not covered; before the first covered month
    it is ignored (a stray event), from it on every month up to the latest one read must be covered, else ValueError."""
    least = MIN_MONTH_EVENTS if min_events is None else min_events
    full = sorted(m for m, n in counts.items() if n >= least)
    if not full:
        raise ValueError(f"no month with {least} UCDP events or more: {dict(sorted(counts.items()))}")
    want, m = [], full[0]
    while m <= max(counts):
        want.append(m)
        y, mo = int(m[:4]), int(m[5:7])
        m = f"{y + mo // 12}-{mo % 12 + 1:02d}"
    gaps = [f"{x} ({counts.get(x, 0)} events)" for x in want if counts.get(x, 0) < least]
    if gaps:
        raise ValueError(f"UCDP months not covered after {full[0]} (fewer than {least} events): {', '.join(gaps)}: "
                         "candidate file cut short or missing?")
    return want


def check_previous_year(prev, n_months, prev_year):
    """Without last year's country-year file, the 12 months are the months covered by the candidate files (this year's,
    completed by the previous version's when listed), annualised: acceptable from 6 months, not before (one month would
    be multiplied by 12 without warning)."""
    if not prev and n_months < MIN_MONTHS_WITHOUT_PREV:
        raise ValueError(f"no {prev_year} UCDP country-year data and only {n_months} month(s) this year: 12 months cannot be estimated")


def headline(h):
    # UCDP lists several press headlines per event, separated by ";". Shown: the first one that passed the sea filter
    # (3rd round of 5 Dec 2026: the sheet showed a land attack headline for an event kept for another one), else the first.
    parts = [x.strip().strip('"') for x in re.split(r"\s*;\s*", (h or "").strip())]
    h = next((x for x in parts if is_sea_incident(x, "")), parts[0])
    return h if len(h) <= 90 else h[:87].rsplit(" ", 1)[0] + "..."


def strait_summary(hits):
    """{n: incidents, d: deaths, ev: the MAX_STRAIT_EVENTS latest [date, place, deaths, headline]} for one strait.
    Up to 10 events since the 2nd evaluation of 5 Dec 2026 (3 before), so the site's sheet lists as many as it counts."""
    hits = sorted(hits, key=lambda r: r["date_start"], reverse=True)
    return {"n": len(hits), "d": sum(int(r["best"] or 0) for r in hits),
            "ev": [[r["date_start"][:10], re.sub(r"\s+(town|city|island|county|village)$", "", r["where_coordinates"]).strip(),
                    int(r["best"] or 0), headline(r["source_headline"])] for r in hits[:MAX_STRAIT_EVENTS]]}


MIN_WAR_DEATHS = 25  # a war is listed in w from 25 deaths over the 12 months (UCDP's threshold for an armed conflict)
MIN_SOIL_WAR_DAYS = 2  # a war on a foreign soil ("g") needs events on 2 distinct days (5th evaluation of 5 Dec 2026)


def group_wars(events, last3, min_deaths=MIN_WAR_DEATHS, dropped=None):
    """Wars of risk.json "w" (3rd evaluation of 5 Dec 2026). events: [(kind, links, deaths, "YYYY-MM-DD")], one per UCDP
    event; links: (side A government, side B government) for "s", (soil, foreign government) for "g". The links of one
    event belong to the same war, so a coalition (Iran against Israel and the United States) makes one entry with its
    whole toll; two campaigns that never share an event stay apart (Iraq against the same coalition).
    Returns [country, [adversaries], deaths, kind, deaths in the months of last3] (+ [allies] when both sides have
    several governments), 25 deaths or more, largest first. For "s" the country is the side with fewer governments
    (codes in order between two single states); for "g" it is the soil and the adversaries are the foreign governments.
    A "g" war whose events all fall on one day is set aside (5th evaluation of 5 Dec 2026: "Houthi forces fight in Iraq",
    3 events of 29 July 2026 in Mosul and Diyala, was a UCDP coding error); its row goes into dropped (a list) when given."""
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            x = parent[x]
        return x
    node = lambda kind, l: (kind, frozenset(l)) if kind == "s" else (kind, l)
    for kind, links, _, _ in events:
        for l in links:
            parent[find(node(kind, l))] = find(node(kind, links[0]))
    wars = {}
    for kind, links, d, day in events:
        if not links:
            continue
        w = wars.setdefault(find(node(kind, links[0])), {"kind": kind, "links": set(), "d": 0, "d3": 0, "days": set()})
        w["links"] |= set(links)
        w["d"] += d
        w["d3"] += d if day[:7] in last3 else 0
        w["days"].add(day[:10])
    out = []
    for w in wars.values():
        if round(w["d"]) < min_deaths:
            continue
        sides = None
        if w["kind"] == "g":
            row = [min(a for a, _ in w["links"]), sorted({b for _, b in w["links"]})]
        else:
            nb = {}
            for a, b in w["links"]:
                nb.setdefault(a, set()).add(b); nb.setdefault(b, set()).add(a)
            side, todo = {min(nb): 0}, [min(nb)]
            while todo:  # two-colour the governments: each link joins two opposite sides
                x = todo.pop()
                for y in nb[x]:
                    if y not in side:
                        side[y] = 1 - side[x]; todo.append(y)
            sides = sorted((sorted(c for c in side if side[c] == k) for k in (0, 1)), key=lambda s: (len(s), s))
            row = [sides[0][0], sides[1]]
        row += [round(w["d"]), w["kind"], round(w["d3"])]
        if sides and len(sides[0]) > 1:
            row.append(sides[0][1:])
        if w["kind"] == "g" and len(w["days"]) < MIN_SOIL_WAR_DAYS:
            if dropped is not None:
                dropped.append(row)
            continue
        out.append(row)
    return sorted(out, key=lambda r: (-r[2], r[0], r[1]))


def valid_world_bank(data):
    """World Bank API answer with data: [page info, [rows]]. An error comes back as a one-item list, with status 200."""
    try:
        j = json.loads(data)
    except ValueError:
        return False
    return isinstance(j, list) and len(j) > 1 and isinstance(j[1], list) and len(j[1]) > 0


UCDP_COLUMNS = {"id", "country", "best", "date_start"}
# columns read for every event (4th evaluation of 5 Dec 2026: a renamed column gave a bare KeyError)
UCDP_READ = ["id", "country", "best", "date_start", "latitude", "longitude", "adm_1", "where_description",
             "where_coordinates", "type_of_violence", "side_a", "side_b", "source_headline"]


def check_columns(fields, source):
    """Raises ValueError naming the columns that the UCDP file lacks."""
    missing = [c for c in UCDP_READ if c not in (fields or [])]
    if missing:
        raise ValueError(f"UCDP file {source}: column(s) missing: {', '.join(missing)} (renamed by UCDP?)")


UNCLEAR = re.compile(r"^XXX\d+$")


def check_state_sides(nameless):
    """nameless: {"side A / side B": deaths} of state-based events (type 1) where no side names a known government
    (unclear actors "XXX<number>" excepted), summed over the events of that pair of sides.
    From 25 deaths that is a war lost from w without warning (4th evaluation of 5 Dec 2026: "Government of" renamed),
    so the build stops until the side names are read again (govs_of) or ALIAS is completed."""
    big = {k: v for k, v in nameless.items() if v >= MAX_UNKNOWN_DEATHS}
    if big:
        raise ValueError("UCDP state-based events with no known government on either side: "
                         + ", ".join(f"{k} ({v} deaths)" for k, v in sorted(big.items())))


def valid_ucdp_csv(data):
    """A UCDP candidate events file starts with its CSV header (not an HTML error page)."""
    header = data.split(b"\n", 1)[0].decode("utf-8", "replace").strip().lstrip("\ufeff")
    return UCDP_COLUMNS <= {c.strip().strip('"') for c in header.split(",")}


def valid_zip(data):
    return zipfile.is_zipfile(io.BytesIO(data))


CANDIDATE = r'https://ucdp\.uu\.se/downloads/candidateged/GEDEvent_v(\d\d)_[0-9_]+\.csv'


def candidate_files(page):
    """(files of the latest UCDP candidate version, files of the version before it) listed on the downloads page."""
    urls = {m.group(0): m.group(1) for m in re.finditer(CANDIDATE, page)}
    versions = sorted(set(urls.values()), reverse=True)
    pick = lambda v: sorted(u for u, uv in urls.items() if uv == v)
    return (pick(versions[0]) if versions else []), (pick(versions[1]) if len(versions) > 1 else [])


def last_months(ym, n):
    """The n months (YYYY-MM) ending with ym."""
    y, m = int(ym[:4]), int(ym[5:7])
    return [f"{y + (m - 1 - k) // 12}-{(m - 1 - k) % 12 + 1:02d}" for k in range(n)]


def months_to_complete(months):
    """Months (YYYY-MM) of last year that make, with this year's months, the 12 months ending at the latest one."""
    ym = max(months)
    y, m = int(ym[:4]), int(ym[5:7])
    return [f"{y - 1}-{k:02d}" for k in range(m + 1, 13)] if m < 12 else []


def fetch(url, path, max_days=None, valid=None):
    """Downloads once into the cache; max_days refreshes a file that changes (World Bank). Written to a temporary
    file then renamed, so a cut connection never leaves an empty file that breaks every later run.
    valid(bytes) -> bool (2nd evaluation of 5 Dec 2026): an answer that fails it raises ValueError and is never cached
    (a World Bank error was kept 30 days), and a cached file that fails it is downloaded again."""
    stale = max_days is not None and os.path.exists(path) and (time.time() - os.path.getmtime(path)) > max_days * 86400
    bad = valid is not None and os.path.exists(path) and not valid(open(path, "rb").read())
    if not os.path.exists(path) or os.path.getsize(path) == 0 or stale or bad:
        req = urllib.request.Request(url, headers={"User-Agent": "commodity-radar-risk/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
        if valid is not None and not valid(data):
            raise ValueError(f"invalid answer from {url} ({data[:120]!r}), not cached")
        with open(path + ".part", "wb") as f:
            f.write(data)
        os.replace(path + ".part", path)
    return path


def stability_index(rows, by_a3, min_countries=None):
    """({numeric code: (year, value)}, stability_year, {year ignored: countries}) from the World Bank rows. stability_year
    is the latest year with at least min_countries (MIN_STABILITY_COUNTRIES) countries; each country takes its latest
    value up to that year, a more recent year being ignored for all (9th evaluation of 5 Dec 2026: 25 countries of 2026
    made the whole site say "World Bank 2026"). ValueError when no year has enough countries."""
    least = MIN_STABILITY_COUNTRIES if min_countries is None else min_countries
    vals = []
    for r in rows:
        a3 = r.get("countryiso3code") or WB_ALIAS.get((r.get("country") or {}).get("value"), "")
        if r.get("value") is not None and a3 in by_a3:
            vals.append((by_a3[a3], str(r["date"]), r["value"]))
    per_year = {}
    for code, y, _ in vals:
        per_year.setdefault(y, set()).add(code)
    full = [y for y, cs in per_year.items() if len(cs) >= least]
    if not full:
        raise ValueError(f"no World Bank year with {least} countries or more: "
                         + ", ".join(f"{y} ({len(cs)})" for y, cs in sorted(per_year.items())))
    year = max(full)
    stab = {}
    for code, y, v in vals:
        if y <= year and (code not in stab or y > stab[code][0]):
            stab[code] = (y, v)
    return stab, year, {y: len(cs) for y, cs in sorted(per_year.items()) if y > year}


def world_bank():
    """Path of the World Bank file, refreshed after 30 days. When the API fails and a valid copy is cached, even older
    than 30 days, the copy is used and the build says so (4th evaluation of 5 Dec 2026: the indicator is annual, an
    outage no longer blocks risk.json); without a valid copy the error goes on."""
    path = os.path.join(WORK, "wgi_pv.json")
    try:
        return fetch(WB_URL, path, max_days=30, valid=valid_world_bank)
    except Exception as e:
        if not (os.path.exists(path) and valid_world_bank(open(path, "rb").read())):
            raise
        age = int((time.time() - os.path.getmtime(path)) // 86400)
        note(f"World Bank unreachable ({type(e).__name__}: {e}): stability index from the cache, downloaded {age} days ago")
        return path


NOTES = []  # facts of the last build that risk.py adds to its summary line (UCDP page unreachable, short war window)
CACHED = {"GEDEvent_": "candidateged/", "organizedviolencecy-": "organizedviolencecy/", "ged": "ged/"}


def note(msg):
    print(msg)
    NOTES.append(msg)


def cached_page():
    """A downloads page rebuilt from the UCDP files already in the cache (3rd evaluation of 5 Dec 2026): a UCDP outage
    no longer stops the build while the files of the latest version are on disk."""
    links = []
    for f in sorted(os.listdir(WORK)):
        sub = next((v for k, v in CACHED.items() if f.startswith(k)), None)
        if sub and (f.endswith(".csv") or f.endswith("-csv.zip")) and os.path.getsize(os.path.join(WORK, f)):
            links.append(f'<a href="{UCDP_PAGE}{sub}{f}">')
    return " ".join(links)


def ucdp_page():
    try:
        req = urllib.request.Request(UCDP_PAGE, headers={"User-Agent": "commodity-radar-risk/1.0"})
        return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
    except Exception as e:
        page = cached_page()
        if not candidate_files(page)[0]:
            sys.exit(f"UCDP downloads page unreachable ({e}) and no UCDP candidate file in the cache {WORK}")
        note(f"UCDP downloads page unreachable ({type(e).__name__}: {e}): built from the cached UCDP files")
        return page


GED = r'https://ucdp\.uu\.se/downloads/ged/ged(\d+)-csv\.zip'


def ged_rows(page, year):
    """Events of one past year from the latest yearly UCDP GED file listed (about 40 MB, kept in the cache). The year's
    rows are extracted once into a small CSV next to it, so later runs do not read the whole file again."""
    v = sorted(set(re.findall(GED, page)), key=int)
    if not v:
        return None
    url = f"https://ucdp.uu.se/downloads/ged/ged{v[-1]}-csv.zip"
    extract = os.path.join(WORK, f"ged{v[-1]}-{year}.csv")
    if not os.path.exists(extract) or not os.path.getsize(extract):
        with zipfile.ZipFile(fetch(url, os.path.join(WORK, url.rsplit("/", 1)[1]), valid=valid_zip)) as z:
            name = next(n for n in z.namelist() if n.endswith(".csv"))
            reader = csv.DictReader(io.TextIOWrapper(z.open(name), encoding="utf-8"))
            rows = [r for r in reader if r["date_start"][:4] == year]
        if not rows:
            return None  # the yearly file does not cover that year yet
        with open(extract + ".part", "w", encoding="utf-8", newline="") as f:
            wr = csv.DictWriter(f, fieldnames=reader.fieldnames)
            wr.writeheader(); wr.writerows(rows)
        os.replace(extract + ".part", extract)
    return list(csv.DictReader(open(extract, encoding="utf-8")))


def main():
    os.makedirs(WORK, exist_ok=True)
    NOTES.clear()
    page = ucdp_page()
    files, prev_files = candidate_files(page)
    if not files:
        sys.exit("No UCDP candidate file found on " + UCDP_PAGE)

    iso_rows = list(csv.DictReader(open(fetch(ISO_URL, os.path.join(WORK, "iso.csv")), encoding="utf-8")))
    by_name = {r["name"]: r["country-code"] for r in iso_rows}
    by_a3 = {r["alpha-3"]: r["country-code"] for r in iso_rows}

    deaths, abroad, struck, war_events, month_n, last_date, seen, geo = {}, {}, {}, [], {}, "", set(), []
    unknown, nameless = {}, {}
    world_d, world_n = {}, {}  # deaths and events of the whole world by month, every row read (risk.json m and me)
    world_g = {}  # events by month read from the yearly GED file (msrc "g", 7th evaluation of 5 Dec 2026)
    def read(urls, keep=None, wars_only=False):
        """Adds the events of these candidate files; keep: the only months taken (previous version, A1)."""
        for url in urls:
            path = fetch(url, os.path.join(WORK, url.rsplit("/", 1)[1]), valid=valid_ucdp_csv)
            rows = csv.DictReader(open(path, encoding="utf-8"))
            check_columns(rows.fieldnames, url.rsplit("/", 1)[1])
            read_rows(rows, keep, wars_only)

    def read_rows(rows, keep=None, wars_only=False, yearly=False):
        """wars_only: only the wars of w take these events (last year's missing months, when d uses the country-year file);
        yearly: the rows come from the yearly GED file (counted in world_g for msrc)."""
        for r in rows:
                if keep is not None and r["date_start"][:7] not in keep:
                    continue
                if r["id"] in seen:  # the monthly files and a cumulated file could list the same event
                    continue
                seen.add(r["id"])
                wm = r["date_start"][:7]
                world_d[wm] = world_d.get(wm, 0) + int(r["best"] or 0)
                world_n[wm] = world_n.get(wm, 0) + 1
                if yearly:
                    world_g[wm] = world_g.get(wm, 0) + 1
                if r["latitude"] and r["longitude"] and not wars_only:
                    geo.append(r)
                name = re.sub(r"\s*\(.*\)", "", r["country"]).strip()
                code = by_a3.get(ALIAS[name]) if name in ALIAS else by_name.get(name)
                if not code:
                    if not wars_only:
                        unknown[r["country"]] = unknown.get(r["country"], 0) + int(r["best"] or 0)
                    continue
                # Gaza and the West Bank are coded under Israel by UCDP; the map has a Palestine shape (275)
                if code == by_a3["ISR"] and re.search(r"Gaza|West Bank", r["adm_1"] + " " + r["where_description"]):
                    code = by_a3["PSE"]
                # state-based (1) and one-sided (3) violence count in full, non-state violence (2: cartels, gangs, communal clashes) at half
                w = 0.5 if r["type_of_violence"] == "2" else 1.0
                n = w * int(r["best"] or 0)
                if not wars_only:
                    deaths[code] = deaths.get(code, 0) + n
                # a government fighting a war abroad (state-based violence) is credited half of those deaths: a belligerent
                # carries sanctions, mobilisation and retaliation risk (Russia in Ukraine, Israel in Lebanon)
                if r["type_of_violence"] == "1":
                    # a side can group several governments: "Government of Israel, Government of United States of America"
                    def govs_of(side):
                        out = []
                        for g in re.findall(r"Government of ([^,]+?(?:\s*\([^)]*\))?)(?=,|$)", side):
                            gname = re.sub(r"\s*\(.*\)", "", g).strip()
                            gc = by_a3.get(ALIAS[gname]) if gname in ALIAS else by_name.get(gname)
                            if gc:
                                out.append(gc)
                        return out
                    host = by_a3["ISR"] if code == by_a3["PSE"] else code  # Gaza: Israel is the host government, not a foreign one
                    sides = [govs_of(r["side_a"]), govs_of(r["side_b"])]
                    # "XXX<country number>" on both sides: UCDP's code for unclear actors, not a renamed government
                    if not (sides[0] or sides[1]) and not all(UNCLEAR.match(x.strip()) for x in (r["side_a"], r["side_b"])):
                        k = f'{r["side_a"]} / {r["side_b"]}'
                        nameless[k] = nameless.get(k, 0) + int(r["best"] or 0)
                    for gs in sides:
                        for gcode in gs:
                            if gcode != host and not wars_only:
                                abroad[gcode] = abroad.get(gcode, 0) + 0.5 * n
                    # struck by a foreign state: a foreign government on a side that does not include the host government
                    # (a foreign army fighting rebels alongside the host, as in Iraq or Mozambique, is not a strike on the country)
                    if code != by_a3["PSE"] and any(any(g != host for g in gs) and host not in gs for gs in sides) and not wars_only:
                        struck[code] = struck.get(code, 0) + 1
                    # relations (the map's "who fights whom" arcs), two kinds:
                    # "s" governments on opposite sides (a war between states), links (side A, side B);
                    # "g" a government fighting armed groups on another country's soil without that country's government at its side
                    # (Israel in Lebanon, Israel in Gaza, Turkey in Iraq), links (the country, the government);
                    # group_wars() makes one war of the links of the same events, with its whole toll (3rd evaluation of 5 Dec 2026)
                    links = sorted({(a, b) for a in sides[0] for b in sides[1] if a != b})
                    kind = "s"
                    # (only against a non-state side: two states fighting in a third country's waters, as off Sri Lanka, do not make it a party)
                    if not (sides[0] and sides[1]):
                        links = sorted({(code, g) for gs in sides for g in gs if g != code and (host not in gs or code == by_a3["PSE"])})
                        kind = "g"
                    if links:
                        war_events.append((kind, links, n, r["date_start"][:10]))
                if not wars_only:
                    month_n[r["date_start"][:7]] = month_n.get(r["date_start"][:7], 0) + 1
    read(files)
    # covered months: 100 events or more, one after the other (6th evaluation of 5 Dec 2026)
    months = covered_months(month_n)
    # data run to the end of the last month covered (events are filed by their start date)
    ym = max(months)
    last_date = f"{ym}-{calendar.monthrange(int(ym[:4]), int(ym[5:7]))[1]:02d}"

    # last 12 months = this year's months + the missing months of last year at last year's monthly average
    # (UCDP organised violence country-year dataset); multiplying a few months by 12 was fragile early in the year
    prev, prev_year = {}, str(int(last_date[:4]) - 1)
    ov = sorted(set(re.findall(r'https://ucdp\.uu\.se/downloads/organizedviolencecy/organizedviolencecy-(\d+)-csv\.zip', page)), key=int)
    ov = [f"https://ucdp.uu.se/downloads/organizedviolencecy/organizedviolencecy-{v}-csv.zip" for v in ov]
    if ov and len(months) < 12:
        zpath = fetch(ov[-1], os.path.join(WORK, ov[-1].rsplit("/", 1)[1]), valid=valid_zip)
        with zipfile.ZipFile(zpath) as z:
            name_csv = next(n for n in z.namelist() if n.endswith(".csv"))
            for r in csv.DictReader(io.TextIOWrapper(z.open(name_csv), encoding="utf-8")):
                if r["year"] != prev_year:
                    continue
                name = re.sub(r"\s*\(.*\)", "", r["country"]).strip()
                code = by_a3.get(ALIAS[name]) if name in ALIAS else by_name.get(name)
                if code:
                    v = lambda k: float(r.get(k) or 0)
                    prev[code] = v("sb_total_deaths_best") + v("os_total_deaths_best") + 0.5 * v("ns_total_deaths_best")
    # a new UCDP version (v27 from about February) comes out before last year's country-year file (about June): the
    # missing months are then taken, event by event, from the previous version's candidate files (2nd evaluation of
    # 5 Dec 2026: the build failed until June); it fails only when no source covers them
    if not prev and len(months) < 12 and prev_files:
        read(prev_files, keep=set(months_to_complete(months)))
        months = covered_months(month_n)
    # the wars of w cover the same 12 months as d (3rd evaluation of 5 Dec 2026, no more x12/n): when d completes last
    # year with the country-year file, w takes the events of the missing months from the yearly GED file, else from the
    # previous version's candidate files; without either, w counts from January only (w_from says so)
    w_from = min(months)
    in_full = False  # last year's missing months read event by event for d, k and the straits too (8th evaluation)
    if prev and len(months) < 12:
        missing = set(months_to_complete(months))
        rows = ged_rows(page, prev_year)
        if rows is not None:
            check_columns(list(rows[0].keys()) if rows else UCDP_READ, f"ged{prev_year}")
            # 8th evaluation of 5 Dec 2026: Cambodia was "low 5" (29 deaths) while its war with Thailand counted 162,
            # December 2025 (128 deaths) being pro rata for d but event by event for w; the yearly file now counts in full
            read_rows(rows, keep=missing, yearly=True)
            w_from = min(missing)
            in_full = True
        elif prev_files:
            read(prev_files, keep=missing, wars_only=True)
            w_from = min(missing)
        else:
            note(f"Warning: no UCDP event file for {prev_year} listed: wars (w) counted from w_from {w_from} only")
    m12 = sorted(set(last_months(ym, 12)) & set(world_d))  # the months of m and me (5th evaluation of 5 Dec 2026)
    n_months = max(1, len(months))
    check_previous_year(prev, n_months, prev_year)
    fill = (12 - n_months) / 12 if prev and not in_full else 0
    per_year = 12 / n_months if not in_full else 1  # d and a: 12 months of events, or the months read annualised
    if n_months < 12 and not prev:
        print(f"Warning: no {prev_year} country-year file yet; the 12 months are projected from {n_months} month(s) of UCDP candidate events")
    # Israel and Palestine: the country-year file puts Gaza under Israel, so with the pro rata both are projected from this
    # year's months only; with last year's events in full (in_full), Gaza is read as Palestine event by event
    no_fill = {by_a3["ISR"], by_a3["PSE"]} if not in_full else set()

    check_unknown(unknown)
    check_state_sides(nameless)

    wb = json.load(open(world_bank(), encoding="utf-8"))[1]
    stab, stab_year, ignored = stability_index(wb, by_a3)
    for y, n in ignored.items():
        note(f"World Bank {y} ignored, {n} countries only (at least {MIN_STABILITY_COUNTRIES}): stability {stab_year}")

    # straits: incidents at sea or on the strait's coast and islands within 150 km over the last 90 days (UCDP), the facts that
    # light a strait on the map (Arthur, 1 Dec 2026: a strait lit by its neighbour's risk was only a guess)
    with open(os.path.join(HERE, "straits.json"), encoding="utf-8") as f:
        cps = {k: tuple(v) for k, v in json.load(f).items()}  # [lon, lat], copied from the site's CHOKE list
    since = (datetime.date.fromisoformat(last_date) - datetime.timedelta(days=90)).isoformat()
    def km(a, b):
        la1, lo1, la2, lo2 = map(math.radians, (a[1], a[0], b[1], b[0]))
        return 2 * 6371 * math.asin(math.sqrt(math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2))
    straits = {}
    for cp, at in cps.items():
        hits = [r for r in geo if r["date_start"][:10] >= since and km(at, (float(r["longitude"]), float(r["latitude"]))) <= 150
                and is_sea_incident(r["source_headline"], r["where_description"])]
        if hits:
            straits[cp] = strait_summary(hits)

    out = {}
    for code in sorted(set(stab) | set(deaths) | set(abroad) | set(prev)):
        if in_full:
            d12 = round(deaths.get(code, 0))
        elif prev and code not in no_fill:
            d12 = round(deaths.get(code, 0) + prev.get(code, 0) * fill)
        else:
            d12 = round(deaths.get(code, 0) * 12 / n_months)
        a12 = round(abroad.get(code, 0) * per_year)
        # below 25 deaths a year (UCDP's own threshold for an armed conflict) the conflict part stays at 0: a handful of
        # deaths used to add 15 to 25 points to quiet countries
        part = lambda d: min(1.0, max(0.0, math.log10(1 + d) - math.log10(26)) / (math.log10(50001) - math.log10(26)))
        conflict, home = part(d12 + a12), part(d12)
        # struck by a foreign state at least 3 times: the conflict part is at least 0.45 (elevated at the lowest), whatever the toll
        if struck.get(code, 0) >= 3:
            conflict, home = max(conflict, 0.45), max(home, 0.45)
        pv = stab.get(code, (None, None))[1]
        instab = min(1.0, max(0.0, (0.5 - pv) / 3)) if pv is not None else conflict
        # a war alone is enough for the top of the scale; instability alone tops out at 60
        score = round(100 * (1 - (1 - conflict) * (1 - 0.6 * instab)))
        # "on its soil": the same score without the deaths of wars fought abroad, used for the supply at risk of each commodity
        # (a belligerent's own mines and oil fields are not where the fighting is, e.g. the United States in 2026)
        soil = round(100 * (1 - (1 - home) * (1 - 0.6 * instab)))
        # struck at least once by a foreign state (Oman on the Hormuz coast): at least guarded
        if struck.get(code, 0) >= 1:
            score, soil = max(score, 20), max(soil, 20)
        level = next(name for floor, name in LEVELS if score >= floor)
        soil_level = next(name for floor, name in LEVELS if soil >= floor)
        # no stability index (Taiwan, some territories) and no conflict: no score, rather than a misleading 0
        if pv is None and d12 < 25 and a12 < 25 and struck.get(code, 0) < 3:
            continue
        out[code] = {"s": score, "l": level, "h": soil, "hl": soil_level, "d": d12, "a": a12, "k": struck.get(code, 0), "pv": round(pv, 2) if pv is not None else None}

    dropped = []
    wars = group_wars(war_events, set(last_months(ym, 3)), dropped=dropped)
    for x in dropped:  # a war on a foreign soil whose events all fall on one day: a coding error, not a war (5th evaluation)
        note(f"set aside from w, all its events on one day: {x[0]} against {', '.join(x[1])}, {x[2]} deaths")
    risk = {
        "updated": datetime.date.today().isoformat(),
        "conflict_through": last_date,
        "conflict_months": n_months,
        "conflict_from": (prev_year + "-" + str(n_months + 1).zfill(2)) if prev and n_months < 12 else min(months),
        "stability_year": stab_year,
        "method": "Score 0-100 combining conflict (UCDP deaths over the last 12 months, log scale from 25 deaths, 50,000 or more = maximum; criminal and communal violence counts at half; a government at war abroad is credited half of those deaths; a country struck by a foreign state is at least guarded, and at least elevated from 3 events) and instability (World Bank political stability, -2.5 = maximum). A war alone reaches 100; instability alone stops at 60.",
        "sources": [
            {"name": "UCDP Candidate Events Dataset (Uppsala University)", "url": "https://ucdp.uu.se/downloads/"},
            {"name": "World Bank, Worldwide Governance Indicators: Political Stability and Absence of Violence", "url": "https://www.worldbank.org/en/publication/worldwide-governance-indicators"},
        ],
        "c": out,
        # incidents near each strait (UCDP, last 90 days): count, deaths, the 10 latest [date, place, deaths, headline]
        "cp": straits, "cp_since": since,
        # wars between states or on a foreign state's soil, 25 deaths or more over the 12 months (3rd evaluation of 5 Dec 2026):
        # [country, [adversaries], deaths from w_from to conflict_through, "s" or "g", deaths of the last 3 months of data]
        # (+ [allies] when both sides have several governments); a coalition is one entry with its whole toll (group_wars)
        "w": wars,
        "w_from": w_from,
        # deaths (UCDP best estimate, every kind of violence in full) and events of the whole world by month, over the
        # 12 months: risk_check refuses a latest month far below the others (a cut or empty UCDP file, 5th evaluation)
        "m": {k: world_d[k] for k in m12}, "me": {k: world_n[k] for k in m12},
        # source of each month of m: "g" yearly GED file (most of its events), "c" candidate files; risk_check compares
        # the deaths of a month with the reference file only while its source stays the same (7th evaluation of 5 Dec 2026)
        "msrc": {k: "g" if 2 * world_g.get(k, 0) > world_n[k] else "c" for k in m12},
        # Israel and Palestine projected from this year's months (no yearly GED file for last year): the site shows
        # its special window "January to ... annualised" only then (9th evaluation of 5 Dec 2026)
        "il_projected": not in_full and n_months < 12,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(risk, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{len(out)} countries, conflict data through {last_date} ({n_months} months), stability {stab_year}")
    if unknown:
        print("UCDP names not matched:", ", ".join(sorted(unknown)))


if __name__ == "__main__":
    main()
