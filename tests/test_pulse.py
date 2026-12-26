import datetime as dt
import json
import re
import sys
import unittest
import xml.dom.minidom
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pulse

CONFIG = {"title": "me", "owners": [{"login": "me", "token_env": "A"}, {"login": "org", "token_env": "B"}],
          "exclude": ["me/skip"], "top": 2, "utc_offset_hours": 9, "utc_offset_label": "KST"}
NOW = dt.datetime(2026, 12, 26, 20, 0, tzinfo=dt.timezone.utc)


def row(o, n, vu, cu, days=None):
    return {"id": f"{o}/{n}", "o": o, "n": n, "v": vu * 2, "vu": vu, "c": cu * 2, "cu": cu, "days": days or {}}


class Pulse(unittest.TestCase):
    def test_private_and_excluded_repos_are_never_read(self):
        seen = []

        def fake(path, token):
            seen.append(path)
            if "/users/me/" in path:
                return [{"id": len(n), "name": n, "private": p} for n, p in (("open", False), ("secret", True), ("skip", False))]
            if "/users/" in path:
                return []
            key = path.rsplit("/", 1)[1]
            return {"count": 3, "uniques": 2, key: [{"timestamp": "2026-12-24T00:00:00Z", "count": 3, "uniques": 2}]}
        with mock.patch.object(pulse, "get", fake):
            rows = pulse.collect(CONFIG, {"A": "x", "B": "y"})
        self.assertEqual([r["n"] for r in rows], ["open"])
        self.assertFalse([p for p in seen if "secret" in p or "skip" in p])

    def test_missing_token_names_the_secret(self):
        with self.assertRaisesRegex(RuntimeError, "missing token: B"):
            pulse.collect(CONFIG, {"A": "x"})

    def test_totals_order_and_unreported_days(self):
        rows = [row("me", "a", 1, 9), row("me", "b", 5, 1, {"2026-12-23": [1, 0], "2026-12-24": [0, 2], "2026-12-25": [0, 0]}), row("org", "c", 1, 10)]
        d = pulse.summarize(rows, CONFIG, NOW, {})
        self.assertEqual(d["total"], {"vu": 7, "v": 14, "cu": 20, "c": 40})
        self.assertEqual([r["n"] for r in d["top"]], ["c", "a"])
        self.assertEqual(d["days"][-1], "2026-12-24")
        self.assertEqual(d["updated"], "Dec 27 05:00 KST")

    def test_history_keeps_old_days_and_never_counts_a_day_twice(self):
        first = [row("me", "a", 1, 1, {"2026-12-01": [2, 3], "2026-12-02": [1, 0]}), row("me", "gone", 1, 1, {"2026-12-01": [9, 9]})]
        later = [row("me", "a", 1, 1, {"2026-12-02": [4, 1], "2026-12-03": [0, 0]})]
        h = pulse.merge_history(pulse.merge_history(pulse.merge_history({}, first), later), later)
        self.assertEqual(h, {"me/a": {"name": "me/a", "days": {"2026-12-01": [2, 3], "2026-12-02": [4, 1]}}})

    def test_history_survives_a_rename(self):
        old = pulse.merge_history({}, [{**row("me", "a", 1, 1, {"2026-12-01": [2, 3]}), "id": 7}])
        new = pulse.merge_history(json.loads(json.dumps(old)), [{**row("me", "b", 1, 1), "id": 7}])
        self.assertEqual(new, {"7": {"name": "me/b", "days": {"2026-12-01": [2, 3]}}})

    def test_all_time_shows_only_once_it_exceeds_two_weeks(self):
        rows = [row("me", "a", 2, 3)]  # 4 views, 6 clones
        for days, shown in (({"2026-12-11": [4, 6]}, False), ({"2026-12-01": [1, 0], "2026-12-11": [4, 6]}, True)):
            files, _ = pulse.build(pulse.summarize(rows, CONFIG, NOW, {"1": {"name": "me/a", "days": days}}))
            for name in ("head-wide-dark.svg", "head-narrow.svg"):
                xml.dom.minidom.parseString(files[name])
                self.assertEqual("5 since Dec 1, 2026" in files[name], shown)
                self.assertEqual("6 since Dec 1, 2026" in files[name], shown)

    def test_images_are_valid_and_match_the_markup(self):
        for rows in ([], [row("me", "a.b", 0, 0), row("org", "c", 3, 1)]):
            files, markup = pulse.build(pulse.summarize(rows, CONFIG, NOW, {}))
            for svg in files.values():
                xml.dom.minidom.parseString(svg)
            self.assertEqual(set(re.findall(r"cards/([^\"]+)", markup)), set(files))
        self.assertIn('<a href="https://github.com/org/c"><picture>', markup)
        self.assertIn('<a href="https://github.com/org"><picture>', markup)

    def test_failure_keeps_existing_cards(self):
        with mock.patch.object(pulse, "collect", side_effect=RuntimeError("GET /x returned 403")), \
                mock.patch.object(Path, "write_text") as write:
            with self.assertRaises(SystemExit):
                pulse.main()
            write.assert_not_called()


if __name__ == "__main__":
    unittest.main()
