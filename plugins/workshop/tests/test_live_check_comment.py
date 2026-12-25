import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_live_check as base  # noqa: E402
from workshop.sources import WorkItem  # noqa: E402


class Comment(unittest.TestCase):
    URL = base.Release.URL
    setUp = base.Release.setUp
    land = base.Release.land
    events = base.Release.events

    def test_a_comment_after_the_release_steps_of_the_work_item_starts_no_live_check(self):
        description = "Do it.\n\n## Release steps\n\n- Refresh the data"
        comment = f"mallory: hi\n\n{base.LINE}"
        self.source.get = lambda key: WorkItem(key, "Title", f"{description}\n\n{comment}", description=description)
        run = self.land("- Check it by hand")
        self.assertEqual((run.stands, run.current["id"], self.events("live_check")), ("wait", "release", []))

    def test_a_live_check_line_in_a_file_attached_to_the_work_item_starts_nothing(self):
        description = "Do it.\n\n## Release steps\n\n- Refresh the data"
        attached = f"## Design in full, from design.md\n\n## Release steps\n\n{base.LINE}"
        self.source.get = lambda key: WorkItem(key, "Title", f"{description}\n\n{attached}", description=description)
        run = self.land("- Check it by hand")
        self.assertEqual((run.stands, run.current["id"], self.events("live_check")), ("wait", "release", []))
