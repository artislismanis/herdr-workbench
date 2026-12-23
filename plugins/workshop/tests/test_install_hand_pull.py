import isolation  # noqa: F401
import contextlib
import io
import unittest
from unittest import mock

from test_updates import Clone
from workshop import updates
from workshop.features import install


class HandPull(Clone):
    def test_a_pull_by_hand_as_the_tick_installs_is_no_failure(self):
        self.merge("Seen by the tick")
        self.store.root.mkdir(exist_ok=True)
        engine = mock.Mock(store=self.store, tools=self.tools)
        guard, moved = updates.guard_clone, []

        def a_hand_pull_lands(checkout, link):
            if not moved:
                moved.append(self.merge("Merged since"))
                self.git(self.clone, "pull", "-q", "--ff-only")
            guard(checkout, link)

        with mock.patch.object(updates, "CHECKOUT", self.clone), mock.patch.object(updates, "LINK", self.link), mock.patch.object(updates, "guard_clone", a_hand_pull_lands), contextlib.redirect_stdout(io.StringIO()):
            install.tick_last(engine, {"lead": {"act": ["install"]}}, self.store.root)
        self.tools.notify.assert_not_called()
        self.assertEqual(self.store.read(install.STATE), {})


if __name__ == "__main__":
    unittest.main()
