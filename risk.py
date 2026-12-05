"""Daily update of the geopolitical risk layer of Commodity Radar (5 Dec 2026, Arthur's choice "La retravailler
d'abord": the layer must update itself before it goes online). No AI, no tokens.

Usage:
  python3 risk.py            build both files, check them, copy them into live/ when they pass (no git)
  python3 risk.py --push     same, then commit and push to GitHub (main only) and check the pushed commit online
  python3 risk.py --dry-run  build and check only, live/ untouched

Steps: risk_scores.py (UCDP + World Bank, live/risk.json) and risk_trend.py (GDELT, live/risk_daily.json) write to a
temporary folder; risk_check.check() compares them with the files already in live/; if anything is wrong, live/ is
left as it was. Downloads are cached in RISK_CACHE or ~/.cache/commodity-radar-risk.
The last line printed starts with OK or FAILED. Tests: tests/test_risk.py."""
import datetime, json, os, shutil, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))
args = sys.argv[1:]
push, dry = "--push" in args, "--dry-run" in args
FILES = ("risk", "risk_daily")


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
from risk_check import check  # noqa: E402

tmp = Path(tempfile.mkdtemp(prefix="risk-"))
try:
    os.makedirs(risk_scores.WORK, exist_ok=True)
    risk_scores.OUT, risk_trend.OUT = str(tmp / "risk.json"), str(tmp / "risk_daily.json")
    for name, mod in (("UCDP and World Bank scores", risk_scores), ("GDELT trend", risk_trend)):
        try:
            mod.main()
        except BaseException as e:  # SystemExit from the scripts included
            fail(f"{name} not built ({type(e).__name__}: {e}); live/ untouched")
    new = {n: json.loads((tmp / f"{n}.json").read_text(encoding="utf-8")) for n in FILES}
    old = {}
    for n in FILES:
        p = root / "live" / f"{n}.json"
        old[n] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    problems = check(new["risk"], new["risk_daily"], old["risk"], old["risk_daily"], datetime.date.today())
    if problems:
        fail("checks not passed, live/ untouched: " + "; ".join(problems[:8]))
    r, d = new["risk"], new["risk_daily"]
    msg = (f"Risk layer {r['updated']}: {len(r['c'])} countries, conflict data through {r['conflict_through']}, "
           f"{len(r.get('cp') or {})} straits with incidents, trend through {d['date']}")
    if dry:
        print("OK (dry run, live/ untouched): " + msg)
        sys.exit(0)
    for n in FILES:
        shutil.copyfile(tmp / f"{n}.json", root / "live" / f"{n}.json")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

if not push:
    print("OK (written to live/, not pushed): " + msg)
    sys.exit(0)

git("add", *[f"live/{n}.json" for n in FILES], check=True)
if git("diff", "--cached", "--quiet").returncode == 0:
    print("OK (nothing changed): " + msg)
    sys.exit(0)
try:
    git("commit", "-q", "-m", msg, check=True)
    git("pull", "-q", "--rebase", "origin", "main", check=True)  # a GitHub Action also commits live/market.json
    git("push", "-q", "origin", "HEAD:main", check=True)
except subprocess.CalledProcessError as e:
    fail(f"commit or push failed ({(e.stderr or '').strip()[:300]})")
sha = git("rev-parse", "HEAD").stdout.strip()
from online import raw_base  # noqa: E402
try:
    base = raw_base(sha)
except ValueError as e:
    fail(f"pushed, but the commit hash cannot be read ({e})")
deadline = time.time() + 180
while True:
    try:
        got = json.load(urllib.request.urlopen(urllib.request.Request(base + "risk.json", headers={"User-Agent": "commodity-radar-data-check/1.0"}), timeout=20))
        if got.get("updated") == r["updated"] and len(got.get("c") or {}) == len(r["c"]):
            break
    except Exception:
        pass
    if time.time() > deadline:
        fail(f"pushed to GitHub but commit {sha[:7]} does not serve live/risk.json after 3 minutes")
    time.sleep(15)
print("OK: published and checked online: " + msg)
