import isolation  # noqa: F401
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_acting_commands import SKILL  # noqa: E402
from test_lead_never_builds import section  # noqa: E402
from workshop import features  # noqa: E402
from workshop.__main__ import COMMANDS  # noqa: E402
from workshop.tools import lead_brief  # noqa: E402

BRIEF = Path(__file__).resolve().parents[1] / "lead-chat.md"


class Holds(unittest.TestCase):
    def test_the_brief_holds_the_lessons_on_holds_labels_and_load(self):
        for work_items in ("", "[ai]"):
            job = section(lead_brief(work_items), "Drive delivery", "##")
            for wanted in ('`workshop override <repo>/<key> "<note>"` ends a wait on shared files', "First compare the `FILES:` lines in the `tasks.md` of each run", "Lift the hold where the overlap is small", "Leave it where the runs share most files", "standing go to unblock runs covers this", "Before any start or `prepare`, check for a size and a risk label", "Add any that is missing", "agents outside workshop", "An AI rating is fine", "under about three quarters of the cores", "Hold back once load passes the core count", "As a PR opens, check for a clash with `main`", "run `workshop fix-conflict <url>` once that run has finished", 'Send a stopped review back with `workshop send-to <repo>/<key> build "<note>"`', "A plain `retry` reruns the review", "end its turn and leave a shell running. After 10 minutes, that build is stuck", "Read its pane and act"):
                with self.subTest(work_items=work_items, wanted=wanted):
                    self.assertIn(wanted, job)

    def test_the_skill_says_how_each_hold_ends(self):
        holds = section(SKILL.read_text(), "Holds and how each ends", "##")
        for wanted in ("shared files ends by itself once the other PR opens or merges", "To end it sooner, use `override`. To end the run, use `drop`", "A gate ends with `approve`, or with a change: `workshop send-to", "On a failure, `send-to` takes an earlier or a later step", "usage hold shows as `held` on a run. It ends by itself with no command", "`workshop merge-after <repo>/<key>` with no order", "skipped for shared files or `max_open_prs` starts by itself once clear", "`drop`, `answer` and `retry` need a stopped or held run", "`answer` and `retry` refuse a run held for shared files or usage", "At a round cap, `rethink` works too", "Where someone else pushed, `retry` goes on from the PR's head"):
            with self.subTest(wanted=wanted):
                self.assertIn(wanted, holds)

    def test_each_command_named_is_real(self):
        named = re.findall(r"`workshop ([a-z][a-z-]*)", BRIEF.read_text() + SKILL.read_text())
        named += re.findall(r"`([a-z]+(?:-[a-z]+)?)`", section(SKILL.read_text(), "Holds and how each ends", "##").replace("`held`", "").replace("`herdr-workshop`", ""))
        self.assertTrue(named)
        self.assertEqual(set(named) - set(COMMANDS) - set(features.gather("COMMANDS", {}, "")), set())

    def test_neither_file_links_to_a_doc_by_a_relative_path(self):
        for path in (BRIEF, SKILL):
            with self.subTest(path=path.name):
                self.assertNotRegex(path.read_text(), r"\]\((docs/|\.\./)")


if __name__ == "__main__":
    unittest.main()
