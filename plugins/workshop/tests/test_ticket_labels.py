"""No work starts on a ticket without one size label and one risk label."""

import isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_multi_source
from workshop import launch
from workshop.doctor import rating_labels_made
from workshop.engine import Park
from workshop.sources import GitHubSource, SweepSource
from workshop.store import Run


class Held(unittest.TestCase):
    setUp = test_multi_source.Several.setUp
    start_ready = test_multi_source.Several.start_ready

    def unlabelled_first(self):
        self.repo.pop("sources")
        self.repo["source"] = "github"
        self.github["ready"].return_value = ["7", "8"]
        self.github["labels"].side_effect = lambda key: ["size-s"] if key == "7" else ["size-s", "risk-low"]

    def test_the_tick_holds_it_and_starts_the_one_behind(self):
        self.unlabelled_first()
        runs, skipped = self.start_ready()
        self.assertEqual(list(runs), ["8"])
        self.assertIn("no single risk label", skipped["r/7"])
        self.github["claim"].assert_called_once_with("8")

    def test_override_does_not_skip_it(self):
        self.unlabelled_first()
        with self.assertRaisesRegex(Park, "no single risk label"):
            launch.begin(self.engine, self.cfg, "r", "7", override=True)
        self.github["claim"].assert_not_called()
        self.assertEqual(self.engine.store.all(), [])


class Filed(unittest.TestCase):
    def test_a_follow_up_has_both_labels_and_not_the_size_of_its_origin(self):
        made = []
        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / "follow-up.md"
            note.write_text("# Tidy up\nsize: S\nrisk: low\n\nIt is untidy.\n", encoding="utf-8")
            with mock.patch("workshop.launch.make_source", return_value=GitHubSource(Path(folder), "ai")), mock.patch("workshop.sources.run", side_effect=lambda *argv, **_: made.append(argv) or "u/12"), mock.patch("workshop.sources.run_json", return_value={"labels": [{"name": "size-l"}]}):
                launch.follow_up(mock.Mock(), {"repos": {"r": {}}}, Run("r", "7", folder, "main", {"steps": []}), str(note))
        [create] = [argv for argv in made if argv[1:3] == ("issue", "create")]
        self.assertEqual([create[i + 1] for i, word in enumerate(create) if word == "--label"], ["size-s", "risk-low"])

    def test_a_sweep_ticket_has_both_labels(self):
        tickets = mock.Mock()
        tickets.create.return_value = "12"
        tickets.labels.return_value = []
        SweepSource(tickets, "docs", []).create("Title", "Body", "M", "high")
        self.assertEqual([call.args for call in tickets.tag.call_args_list], [("12", "size-m"), ("12", "risk-high")])


class Doctor(unittest.TestCase):
    def test_it_warns_of_a_missing_label(self):
        found = [{"name": name} for name in ("size-s", "size-m", "size-l", "risk-low", "risk-medium")]
        with mock.patch("workshop.doctor.run_json", return_value=found):
            [result] = rating_labels_made("r", {"path": "/x", "source": "github"}, {})
        self.assertIn("no label risk-high.", result.note)


if __name__ == "__main__":
    unittest.main()
