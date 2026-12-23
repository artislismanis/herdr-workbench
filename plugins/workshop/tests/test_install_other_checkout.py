import isolation  # noqa: F401
import contextlib
import io
import unittest
from unittest import mock

from test_updates import Clone
from workshop import updates
from workshop.features import install


class OtherCheckout(Clone):
    def test_a_tick_from_a_copy_that_is_not_installed_leaves_no_failure(self):
        self.merge("Fine")
        self.store.root.mkdir(exist_ok=True)
        engine = mock.Mock(store=self.store, tools=self.tools)
        elsewhere = self.root / "elsewhere"
        elsewhere.write_text("")
        with mock.patch.object(updates, "CHECKOUT", self.clone), mock.patch.object(updates, "LINK", elsewhere), contextlib.redirect_stdout(io.StringIO()):
            install.tick_last(engine, {"lead": {"act": ["install"]}}, self.store.root)
        self.tools.notify.assert_not_called()
        self.assertEqual(self.store.read(install.STATE), {})


if __name__ == "__main__":
    unittest.main()
