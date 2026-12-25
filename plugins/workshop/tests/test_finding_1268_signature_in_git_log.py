import isolation  # noqa: F401

import subprocess
import unittest

import test_finding_1158_restack_drops_their_work as drops
from test_engine_dropping import git


class SignatureInGitLog(drops.RestackDropsTheirWork):
    def test_a_move_reads_a_log_that_shows_signatures(self):
        key = self.root / "key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
        for name, value in (("gpg.format", "ssh"), ("user.signingkey", f"{key}.pub"), ("commit.gpgsign", "true")):
            git(self.other, "config", name, value)
        git(self.repo, "config", "log.showSignature", "true")
        self.commit(self.other, "theirs")
        self.take_theirs()
        run = self.move("working")
        self.assertEqual(run.stands, "working", run.reason)
        self.assertIn("theirs", self.on_origin())
        self.assertIn("below-moves", self.on_origin())


for name in dir(drops.RestackDropsTheirWork):
    if name.startswith("test_"):
        setattr(SignatureInGitLog, name, None)


if __name__ == "__main__":
    unittest.main()
