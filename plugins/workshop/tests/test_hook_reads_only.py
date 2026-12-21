import isolation  # noqa: F401
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_read_token import BUILD, READ  # noqa: E402
from workshop import session_token  # noqa: E402


class HookReadsOnly(unittest.TestCase):
    """The hook never writes a record, so a session after a /clear has none and gets no token."""

    def test_a_transcript_that_names_a_recorded_session_gives_no_token_and_writes_nothing(self):
        root = Path(tempfile.mkdtemp())
        sessions = root / "agent-settings" / "sessions"
        sessions.mkdir(parents=True)
        (sessions / "builder-1").write_text("build")
        (sessions / "builder-1.env").write_text(json.dumps({"WORKSHOP_CONFIG": "/s/c/config.toml"}))
        transcript = Path(tempfile.mkdtemp()) / "new-1.jsonl"
        transcript.write_text(json.dumps({"type": "derived-from", "sessions": [{"id": "builder-1", "via": "clear"}]}) + "\n")
        target = Path(tempfile.mkdtemp()) / "env"
        stdin = json.dumps({"session_id": "new-1", "transcript_path": str(transcript)})
        session_token.session_token(root, BUILD, READ, stdin, {"CLAUDE_ENV_FILE": str(target)})
        self.assertFalse(target.exists())
        self.assertEqual(sorted(path.name for path in sessions.iterdir()), ["builder-1", "builder-1.env"])


if __name__ == "__main__":
    unittest.main()
