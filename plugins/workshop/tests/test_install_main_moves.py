import isolation  # noqa: F401
import contextlib
import io
import unittest
from unittest import mock

from test_updates import Clone
from workshop import updates
from workshop.features import install


class MainMoves(Clone):
    def test_the_commit_left_alone_is_the_one_that_was_tried(self):
        first_new = self.merge("Seen by the tick")
        self.store.root.mkdir(exist_ok=True)
        engine = mock.Mock(store=self.store, tools=self.tools)
        guard, moved = updates.guard_clone, []

        def another_fetch_lands(checkout, link):
            if not moved:
                moved.append(self.merge("Merged since"))
                (self.root / f"log.fail-install-{moved[0][:7]}").write_text("")
                (self.root / f"log.fail-install-{first_new[:7]}").write_text("")
                self.git(self.clone, "fetch", "-q")
            guard(checkout, link)

        with mock.patch.object(updates, "CHECKOUT", self.clone), mock.patch.object(updates, "LINK", self.link), mock.patch.object(updates, "guard_clone", another_fetch_lands), contextlib.redirect_stdout(io.StringIO()):
            install.tick_last(engine, {"lead": {"act": ["install"]}}, self.store.root)
        tried = self.lines()[0].split()[1]
        self.assertEqual(self.store.read(install.STATE)["failed"][:7], tried)


if __name__ == "__main__":
    unittest.main()
