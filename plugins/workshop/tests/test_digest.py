import isolation  # noqa: F401
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features import digest  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Store  # noqa: E402

WEEK = digest.EVERY


def spent(key, step, usd, repo="a"):
    return {"at": "2026-12-01T10:00:00Z", "type": "spent", "repo": repo, "key": key, "step": step, "turns": 1, "tokens_in": 1, "tokens_out": 1, "minutes": 1.0, "usd": usd}


def rework(key):
    return {"at": "2026-12-01T10:00:00Z", "type": "rework", "repo": "a", "key": key}


class Digest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.engine = mock.Mock()
        self.engine.store = Store(Path(tmp.name))
        self.now = 10 * WEEK
        self.engine.clock.side_effect = lambda: self.now

    def log(self, events):
        with (self.engine.store.root / "events.jsonl").open("w", encoding="utf-8") as out:
            out.writelines(json.dumps(e) + "\n" for e in events)

    def week(self):
        found = digest.consult(self.engine, {})
        if found:
            digest.settle(self.engine, found)
        return found

    def test_names_your_review_send_backs_first_with_one_action(self):
        self.log([rework("1"), rework("2"), rework("3"), spent("1", "build", 1.0), spent("1", "qa", 1.0), spent("1", "design", 1.0), {"at": "2026-12-01T10:00:00Z", "type": "sent_back", "repo": "a", "key": "1", "step": "build", "by": "qa", "verdict": "FAILED"}])
        first = self.week()["findings"][0]
        self.assertEqual(first["source"], "send-backs")
        self.assertIn("Your review feedback", first["finding"])
        self.assertTrue(first["action"])

    def test_findings_stop_at_five(self):
        events = [rework(str(n)) for n in range(4)]
        events += [spent(str(n), "build", 1.0) for n in range(4)] + [spent("9", "build", 30.0)]
        events += [{"at": "2026-12-01T10:00:00Z", "type": "held", "held_as": "stop", "repo": "a", "key": "1", "reason": "x"}] * 3
        self.log(events)
        shares = self.engine.store.root / "shares"
        shares.mkdir()
        (shares / "stats-share-2026-12-01.json").write_text(json.dumps({"shadow": [{"source": "ticket", "judged": 9, "matched": 3, "false_approvals": 4, "missed_savings": 2, "agreement": 0.33}]}), encoding="utf-8")
        found = self.week()["findings"]
        self.assertEqual(len(found), 5)
        self.assertEqual({one["source"] for one in found}, {"send-backs", "spend", "stops", "shadow", "outliers"})
        self.assertEqual([one["id"] for one in found], [1, 2, 3, 4, 5])

    def test_quiet_log_adds_no_finding_and_no_notice(self):
        self.log([spent("1", "build", 1.0), spent("2", "design", 1.0), spent("3", "qa", 1.0)])
        self.assertEqual(self.week()["findings"], [])
        self.engine.tools.notify.assert_not_called()

    def test_empty_log_gives_no_digest_and_no_notice(self):
        self.assertEqual(self.week()["findings"], [])
        self.engine.tools.notify.assert_not_called()
        self.assertEqual(digest.cards(self.engine), "No findings are waiting.")

    def test_a_bad_export_is_ignored(self):
        shares = self.engine.store.root / "shares"
        shares.mkdir()
        (shares / "stats-share-2026-12-01.json").write_text("{", encoding="utf-8")
        self.assertEqual(digest.latest_export(self.engine.store.root), {})

    def test_two_ticks_in_a_week_make_one_digest_and_one_notice(self):
        self.log([rework("1"), rework("2")])
        self.assertIsNotNone(self.week())
        self.now += 3600
        self.assertIsNone(self.week())
        self.engine.tools.notify.assert_called_once()
        self.now += WEEK
        self.assertIsNotNone(self.week())

    def test_go_and_no_change_only_the_card_and_a_second_answer_is_refused(self):
        self.log([rework("1"), rework("2"), spent("1", "build", 1.0)])
        self.week()
        before = self.engine.store.read(digest.DIGEST)["findings"]
        self.assertIn("Nothing is filed", digest.decide(self.engine, "go", "1"))
        after = self.engine.store.read(digest.DIGEST)["findings"]
        self.assertEqual(after[0]["state"], "go")
        self.assertEqual([{k: v for k, v in one.items() if k != "state"} for one in after], [{k: v for k, v in one.items() if k != "state"} for one in before])
        with self.assertRaises(ToolError):
            digest.decide(self.engine, "no", "1")
        with self.assertRaises(ToolError):
            digest.decide(self.engine, "maybe", "2")
        self.engine.tools.assert_not_called()

    def test_only_a_pick_takes_the_lock(self):
        self.week()
        taken = mock.Mock()
        with mock.patch("builtins.print"):
            digest.command(self.engine, {}, ["digest"], taken)
            taken.assert_not_called()
            digest.command(self.engine, {}, ["digest", "go", "1"], taken)
        taken.assert_called_once()


if __name__ == "__main__":
    unittest.main()
