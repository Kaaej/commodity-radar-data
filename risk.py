"""Daily update of the geopolitical risk layer of Commodity Radar (5 Dec 2026, Arthur's choice "La retravailler
d'abord": the layer must update itself before it goes online). No AI, no tokens.

Usage:
  python3 risk.py            build both files, check them, copy into live/ each one that passes (no git)
  python3 risk.py --push     same, then commit and push the files that passed to GitHub (main only) and check the
                             pushed commit online
  python3 risk.py --dry-run  build and check only, live/ untouched (run every morning by a LaunchAgent)
  --accept-level-changes     with any of the above: lets risk.json through when more than MAX_LEVEL_CHANGES countries
                             change level against the published file in the same World Bank year (a new stability_year
                             passes on its own). Manual unblocking only, after a look at the new levels; never in a
                             scheduled run.
  --accept-war-drops         same, for a war that loses more than half its 12-month toll against the published file
                             while it still had deaths over its last 3 months (a heavy month leaving the window can do
                             that; a cut UCDP file too, so look first). Manual only. Never offered, and never enough,
                             with a problem of the months or a war silenced (7th evaluation of 5 Dec 2026).
  --accept-strait-drop       same, for a strait that loses every incident while its latest one in the published file is
                             within the 90-day window (a UCDP revision that recodes the incidents did that for two months,
                             hormuz_recoded; a cut file too, so look first). Manual only, never with a problem of the months
                             (8th evaluation of 5 Dec 2026).
  --accept-trend             same, for risk_daily.json: counts the GDELT days refused as too low against their weekday
                             median when each has a known reason (Christmas, New Year, see risk_trend.KNOWN_LOW_DAYS) and
                             still reaches 25% of it; two refused days in the last 7 would otherwise fail the trend for a
                             week. Named in the FAILED line only when every day refused has such a reason, never for a day
                             low without reason (9th evaluation of 5 Dec 2026). Manual only.
  The options can be given together: when every problem of risk.json has its option, the FAILED line names all of them.

Steps: risk_scores.py (UCDP + World Bank, live/risk.json) and risk_trend.py (GDELT, live/risk_daily.json) write to a
temporary folder. Each file is then handled on its own (2nd evaluation of 5 Dec 2026): risk_check.check_risk() and
check_daily() compare it with the copy already in live/, and it replaces that copy as soon as it passes its own checks;
a file not built or not passing leaves its copy in live/ as it was, without blocking the other one (a GDELT outage no
longer holds back risk.json, nor a UCDP or World Bank outage risk_daily.json). Downloads are cached in RISK_CACHE or
~/.cache/commodity-radar-risk.
The last line printed starts with OK when both files passed, or FAILED (exit code 1) when one of them did not, even if
the other was published; it says which files were published and why the others were not. A risk.json held back by the
cap of level changes starts the FAILED line with that cause and the option --accept-level-changes (3rd evaluation).
Each file that passes its checks, dry run included, is also kept in the cache folder last/ (4th evaluation of 5 Dec 2026);
when live/ has no copy of a file, the checks compare the new file with that last output, so the level and war
comparisons run every day; the FAILED line then names last/. Since the 5th evaluation of 5 Dec 2026 the OK line also
names the wars set aside from w (a war on a foreign soil with all its events on one day), and a latest UCDP month far
below the others (file cut short or emptied) is refused by check_risk. Since the 6th evaluation of 5 Dec 2026, a cut
cumulated UCDP file is refused too (every month of m checked, wars and straits compared with the reference file, see
risk_check.py), and the FAILED line names --accept-level-changes only when the cap is the one problem of risk.json.
Since the 7th evaluation of 5 Dec 2026, the option is chosen by risk_check.option_for(): none when a problem of the
months (inside the 12 months or against the reference file) or a war silenced is present, so a cut or altered UCDP
file is never offered --accept-war-drops nor --accept-level-changes.
Since the 8th evaluation of 5 Dec 2026, a strait gone has its option (--accept-strait-drop), option_for() names every
option needed together (a level cap and a war drop at once), and the FAILED line names the countries ("war Russia (643)
against Ukraine (804)", from the ISO list in the cache).
Since the 9th evaluation of 5 Dec 2026, a World Bank index on another scale is refused with no option (risk_check SCALE),
stability_year is a year covered by 150 countries at least, risk.json says whether Israel and Palestine are projected
(il_projected), and GDELT days are compared with their weekday median (--accept-trend for a known holiday).
Tests: tests/test_risk.py."""
import datetime, json, os, shutil, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))
args = sys.argv[1:]
push, dry = "--push" in args, "--dry-run" in args
accept_levels = "--accept-level-changes" in args  # manual unblocking of a wave of level changes (see the docstring)
accept_wars = "--accept-war-drops" in args  # manual unblocking of a war that lost more than half its toll (see the docstring)
accept_straits = "--accept-strait-drop" in args  # manual unblocking of a strait gone (see the docstring, 8th evaluation)
accept_trend = "--accept-trend" in args  # manual counting of GDELT days low for a known reason (9th evaluation)


def fail(msg):
    print("FAILED: " + msg)
    sys.exit(1)


def git(*a, **k):
    return subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True, **k)


if push and not dry:
    try:
        branch = git("branch", "--show-current", check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as e:
        fail(f"cannot read the git branch ({e}); nothing built or pushed")
    if branch != "main":
        fail(f"the repository is on branch \"{branch or 'detached HEAD'}\", not on main: nothing built or pushed. "
             "Run from a checkout of main, or without --push")

import risk_scores, risk_trend  # noqa: E402
from risk_check import check_risk, check_daily, option_for, trend_option_for, country_names  # noqa: E402

risk_trend.ACCEPT = accept_trend

today = datetime.date.today()
# country names for the FAILED line (8th evaluation of 5 Dec 2026), read after the build has cached the ISO list
names = lambda: country_names(os.path.join(risk_scores.WORK, "iso.csv"), getattr(risk_scores, "ALIAS", {}))
CHECKS = {"risk": lambda new, old: check_risk(new, old, today, accept_levels, accept_wars, accept_straits, names()),
          "risk_daily": lambda new, old: check_daily(new, old, today)}
tmp = Path(tempfile.mkdtemp(prefix="risk-"))
last_dir = Path(risk_scores.WORK) / "last"  # last output that passed its checks, the reference when live/ has no copy
ok, failed = {}, {}  # file name: summary of the new file / reason it is not published
capped = {}  # file name: the option(s) that would let it through, from option_for() (8th evaluation of 5 Dec 2026)
try:
    os.makedirs(risk_scores.WORK, exist_ok=True)
    risk_scores.OUT, risk_trend.OUT = str(tmp / "risk.json"), str(tmp / "risk_daily.json")
    for n, label, mod in (("risk", "UCDP and World Bank scores", risk_scores), ("risk_daily", "GDELT trend", risk_trend)):
        try:
            mod.main()
            new = json.loads((tmp / f"{n}.json").read_text(encoding="utf-8"))
        except BaseException as e:  # SystemExit from the scripts included
            failed[n] = f"{label} not built ({type(e).__name__}: {e})"
            # GDELT days refused for a known reason only (9th evaluation of 5 Dec 2026): --accept-trend is named
            if n == "risk_daily" and trend_option_for(failed[n], getattr(mod, "REFUSED", {})):
                capped[n] = trend_option_for(failed[n], getattr(mod, "REFUSED", {}))
            continue
        p = root / "live" / f"{n}.json"
        ref = p if p.exists() else last_dir / f"{n}.json"  # 4th evaluation of 5 Dec 2026: live/ empty, compare with last/
        problems = CHECKS[n](new, json.loads(ref.read_text(encoding="utf-8")) if ref.exists() else None)
        if problems:
            against = f" (compared with the last output kept in {ref})" if ref.exists() and ref != p else ""
            failed[n] = "checks not passed: " + "; ".join(problems[:8]) + against
            # an option is named only when every problem is of its one kind (7th round of 5 Dec 2026), and never with a
            # problem of the months or a war silenced: a cut UCDP file must never be offered a way through (7th evaluation)
            if n == "risk" and option_for(problems):
                capped[n] = option_for(problems)
            continue
        last_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(tmp / f"{n}.json", last_dir / f"{n}.json.part")
        os.replace(last_dir / f"{n}.json.part", last_dir / f"{n}.json")
        ok[n] = (f"{len(new['c'])} countries, conflict data through {new['conflict_through']}, "
                 f"{len(new.get('cp') or {})} straits with incidents, {len(new.get('w') or [])} wars since {new.get('w_from')}"
                 + "".join(f" ({x})" for x in getattr(risk_scores, "NOTES", []))) if n == "risk" \
            else f"trend {new.get('from')} to {new['date']}"
        if not dry:
            shutil.copyfile(tmp / f"{n}.json", p)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

where = "dry run, live/ untouched" if dry else ("written to live/, not pushed" if not push else "written to live/")
msg = f"Risk layer {today.isoformat()}: " + "; ".join(f"{n}.json {v}" for n, v in ok.items())
status = ((" | passed, not written (dry run): " if dry else " | published: ") + ", ".join(f"{n}.json" for n in ok) if ok else "") + \
    "".join(f" | {n}.json NOT published, live/{n}.json left as it was: {why}" for n, why in failed.items())


def end():
    """Last line: OK when both files passed, FAILED (code 1) when one did not, even if the other was published. A risk.json
    held back by the cap of level changes says so first, with the option that lets it through (3rd evaluation of 5 Dec 2026),
    only when the cap is its one problem (6th evaluation: a cut UCDP file also moves levels); since the 8th evaluation,
    with every option needed when each problem has one (cap, war drop, strait gone), never with a problem of the months."""
    if failed:
        why = {"--accept-level-changes": ("the cap of level changes", "the new levels"),
               "--accept-war-drops": ("a war losing more than half its toll", "the new wars"),
               "--accept-strait-drop": ("a strait gone", "the strait's incidents")}
        opts = (capped.get("risk") or "").split()
        cap = (f"risk.json blocked by {' and '.join(why[o][0] for o in opts)}: look at {' and '.join(why[o][1] for o in opts)}, "
               f"then rerun with {' '.join(opts)}. ") if opts else ""
        if capped.get("risk_daily"):  # 9th evaluation of 5 Dec 2026
            days = ", ".join(f"{d[:4]}-{d[4:6]}-{d[6:]} {r}" for d, r in sorted(risk_trend.REFUSED.items()))
            cap += (f"risk_daily.json blocked by GDELT days low for a known reason ({days}): look at them, "
                    f"then rerun with {capped['risk_daily']}. ")
        fail(f"{cap}{', '.join(f'{n}.json' for n in failed)} ({where}){status}")
    print(f"OK ({where}): {msg}")
    sys.exit(0)


if dry or not push or not ok:
    end()

git("add", *[f"live/{n}.json" for n in ok], check=True)
if git("diff", "--cached", "--quiet").returncode == 0:
    where = "nothing changed"
    end()
try:
    git("commit", "-q", "-m", msg, check=True)
    git("pull", "-q", "--rebase", "origin", "main", check=True)  # a GitHub Action also commits live/market.json
    git("push", "-q", "origin", "HEAD:main", check=True)
except subprocess.CalledProcessError as e:
    fail(f"commit or push failed ({(e.stderr or '').strip()[:300]})" + status)
sha = git("rev-parse", "HEAD").stdout.strip()
from online import raw_base  # noqa: E402
try:
    base = raw_base(sha)
except ValueError as e:
    fail(f"pushed, but the commit hash cannot be read ({e})" + status)
deadline = time.time() + 180
first = next(iter(ok))  # the pushed commit must serve a file published by this run
want = json.loads((root / "live" / f"{first}.json").read_text(encoding="utf-8"))
while True:
    try:
        got = json.load(urllib.request.urlopen(urllib.request.Request(base + f"{first}.json", headers={"User-Agent": "commodity-radar-data-check/1.0"}), timeout=20))
        if got == want:
            break
    except Exception:
        pass
    if time.time() > deadline:
        fail(f"pushed to GitHub but commit {sha[:7]} does not serve live/{first}.json after 3 minutes" + status)
    time.sleep(15)
where = "published and checked online"
end()
