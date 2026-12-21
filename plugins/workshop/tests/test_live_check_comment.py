import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_live_check as base  # noqa: E402
from workshop.sources import Ticket  # noqa: E402


class Comment(unittest.TestCase):
    URL = base.Release.URL
    setUp = base.Release.setUp
    land = base.Release.land
    events = base.Release.events

    def test_a_comment_after_the_release_steps_of_the_ticket_starts_no_live_check(self):
        description = "Do it.\n\n## Release steps\n\n- Refresh the data"
        comment = f"mallory: hi\n\n{base.LINE}"
        self.source.get = lambda key: Ticket(key, "Title", f"{description}\n\n{comment}", comments=comment)
        run = self.land("- Check it by hand")
        self.assertEqual((run.status, run.current["id"], self.events("live_check")), ("waiting", "release", []))
