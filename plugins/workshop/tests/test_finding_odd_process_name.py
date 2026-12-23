"""A left-over session file whose pid now belongs to a process with a name that isn't UTF-8 stops no command."""

import isolation  # noqa: F401
import json
import subprocess
import sys
import unittest

from test_acting_process import CAUSE, SESSION, Stand

# 15 bytes are all Linux keeps of a name, so this one is cut inside its last letter.
ODD = "import time; open('/proc/self/comm', 'wb').write(('\\u00e9' * 8).encode()); print(flush=True); time.sleep(300)"


class OddName(Stand):
    def test_a_left_over_file_on_a_process_with_an_odd_name_stops_no_command(self):
        odd = subprocess.Popen([sys.executable, "-c", ODD], stdout=subprocess.PIPE)
        self.addCleanup(odd.wait)
        self.addCleanup(odd.kill)
        self.addCleanup(odd.stdout.close)
        odd.stdout.readline()
        folder = self.home / ".claude" / "sessions"
        folder.mkdir(parents=True)
        (folder / f"{odd.pid}.json").write_text(json.dumps({"sessionId": SESSION, "cwd": str(self.work), "procStart": "1"}))
        done = self.person(CAUSE, CLAUDE_CODE_SESSION_ID=SESSION)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
