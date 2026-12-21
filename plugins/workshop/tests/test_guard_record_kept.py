import isolation  # noqa: F401

import json
import tempfile
import unittest
from pathlib import Path

from workshop import session_token
from workshop.tools import GRANT_VAR, ROLE_VAR


class Record(unittest.TestCase):
    def test_a_later_hook_call_cannot_make_a_run_agent_a_talk_or_widen_its_grant(self):
        start = json.dumps({"session_id": "builder-1"})
        call = json.dumps({"session_id": "builder-1", "tool_name": "Bash", "tool_input": {"command": "workshop approve r/5"}})
        for later in ({ROLE_VAR: "talk"}, {ROLE_VAR: "run", GRANT_VAR: "approve"}):
            root = Path(tempfile.mkdtemp())
            session_token.session_token(root, "", "", start, {ROLE_VAR: "run", GRANT_VAR: ""})
            session_token.session_token(root, "", "", start, later)
            self.assertTrue(session_token.acting_guard(root, call, {}), later)
