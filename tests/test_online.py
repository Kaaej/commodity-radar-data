"""online.py: the check after push reads the pushed commit itself (5 Dec 2026: add_live.py read .../main/..., which
raw.githubusercontent.com caches 300 s, and reported FAILED after 3 minutes although everything was online soon after).
Run from the repository root:  python -I -m unittest discover -s tests -v
No network: fetch, sleep and clock are fakes."""
import os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import online  # noqa: E402

SHA = "0123456789abcdef0123456789abcdef01234567"


class Clock:
    def __init__(self): self.t = 0.0
    def now(self): return self.t
    def sleep(self, s): self.t += s


class RawBase(unittest.TestCase):
    def test_pinned_to_the_commit_not_main(self):
        b = online.raw_base(SHA)
        self.assertIn(f"/{SHA}/live/", b); self.assertNotIn("/main/", b)

    def test_rejects_a_branch_name(self):
        with self.assertRaises(ValueError):
            online.raw_base("main")


class Wait(unittest.TestCase):
    def test_ok_once_served(self):
        c, calls, urls = Clock(), {"n": 0}, []
        def fetch(url):
            urls.append(url); calls["n"] += 1
            return [{"id": "a"}] if calls["n"] > 2 else []
        self.assertEqual(online.wait_online({"events": {"a"}}, online.raw_base(SHA), fetch, 180, c.sleep, c.now), [])
        self.assertTrue(all(SHA in u and u.endswith("events.json") for u in urls))

    def test_missing_after_timeout(self):
        c = Clock()
        miss = online.wait_online({"editions": {"2026-12-05"}}, online.raw_base(SHA), lambda u: [], 180, c.sleep, c.now)
        self.assertEqual(miss, ["editions/2026-12-05"]); self.assertGreaterEqual(c.t, 180)

    def test_fetch_error_counts_as_missing_then_retries(self):
        c, n = Clock(), {"k": 0}
        def fetch(url):
            n["k"] += 1
            if n["k"] == 1: raise OSError("boom")
            return [{"id": "a"}]
        self.assertEqual(online.wait_online({"events": {"a"}}, online.raw_base(SHA), fetch, 180, c.sleep, c.now), [])


if __name__ == "__main__":
    unittest.main()
