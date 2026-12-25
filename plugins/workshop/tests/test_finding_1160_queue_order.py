import isolation  # noqa: F401
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.backlog import poll  # noqa: E402
from workshop.boardview import backlog  # noqa: E402
from workshop.sources import JiraSource, make_source  # noqa: E402
from workshop.store import Store  # noqa: E402

JIRA = {"base_url": "https://x.test/", "email": "a@b", "token": "t"}


class QueueOrder(unittest.TestCase):
    """Work items labelled by hand have no saved place, so work starts them in the order the source calls them ready."""

    def shown_and_started(self, repo):
        cfg = {"repos": {"app": repo}, "jira": JIRA}
        with mock.patch("workshop.backlog.fetch", lambda *a, **k: []):
            snapshot = poll(cfg, Store(Path(tempfile.mkdtemp())), lambda: 100.0)
        self.assertEqual(snapshot["repos"]["app"]["error"], "")
        lines = backlog(snapshot, {}, lambda repo, key: False, 120, lambda repo, key: 0)
        shown = [part.removeprefix("app/") for line in lines for part in "".join(s.text for s in line.spans).split() if part.startswith("app/")]
        return shown, make_source("app", repo, JIRA).ready()

    def test_github_listed_among_several_sources(self):
        issues = [{"number": n, "title": f"t{n}", "html_url": "u", "labels": [{"name": "ai"}]} for n in (30, 20, 10)]  # GitHub lists newest first
        with mock.patch("workshop.etags.read", return_value=issues):
            shown, started = self.shown_and_started({"path": ".", "sources": [{"provider": "github"}]})
        self.assertEqual(shown, started)

    def test_jira(self):
        issues = [{"key": key, "fields": {"summary": key, "labels": ["app", "ai"], "priority": {"id": "3", "name": "Medium"}, "updated": updated}} for key, updated in (("DE-1", "2026-01-01T09:00:00.000+0000"), ("DE-2", "2026-02-01T09:00:00.000+0000"))]

        def answer(source, method, path, *args, **kwargs):
            oldest_first = "updated ASC" in urllib.parse.unquote_plus(path)
            return {"issues": issues if oldest_first else issues[::-1]}

        with mock.patch.object(JiraSource, "_call", answer):
            shown, started = self.shown_and_started({"path": ".", "source": "jira"})
        self.assertEqual(shown, started)


if __name__ == "__main__":
    unittest.main()
