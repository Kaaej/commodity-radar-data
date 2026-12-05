"""Check after push for add_live.py (5 Dec 2026). The files are read at the pushed commit
(raw.githubusercontent.com/<owner>/<repo>/<sha>/live/<name>.json): that address is new for each commit, so the
300 s cache of .../main/... cannot hide them, and a FAILED really means the push is not on GitHub.
The site itself reads .../main/... and sees the new data within about 5 minutes. Tests: tests/test_online.py."""
import re, time

REPO = "https://raw.githubusercontent.com/Kaaej/commodity-radar-data/"


def raw_base(sha):
    if not re.fullmatch(r"[0-9a-f]{40}", sha or ""):
        raise ValueError(f"not a full commit hash: {sha!r}")
    return f"{REPO}{sha}/live/"


def wait_online(expected, base, fetch, timeout=180, sleep=time.sleep, clock=time.time):
    """expected: {name: set of ids}; fetch(url) -> list of rows. Returns the ids still missing ([] when all served)."""
    deadline = clock() + timeout
    while True:
        missing = []
        for name, ids in expected.items():
            try:
                served = {r["id"] for r in fetch(base + f"{name}.json")}
            except Exception:
                served = set()
            missing += [f"{name}/{i}" for i in sorted(ids - served)]
        if not missing or clock() > deadline:
            return missing
        sleep(15)
