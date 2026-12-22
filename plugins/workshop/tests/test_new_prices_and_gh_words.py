"""One row for each price and `gh` word, so none can be dropped unseen."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_own_folders import refused  # noqa: E402

from workshop import cost  # noqa: E402
from workshop.tools import read_only_rules  # noqa: E402

# USD for a million tokens of each kind.
PRICES = {"claude-fable-5-2": 74.2, "claude-opus-5-6": 37.2, "claude-sonnet-5-6": 18.6}
NOUNS = "agent agents agent-task agent-tasks alias cache codespace cs config copilot ext extension extensions gist gpg-key skill skills ssh-key"
VERBS = {
    "pr": "create new edit ready update-branch reopen revert lock unlock",
    "issue": "reopen transfer lock unlock pin unpin develop",
    "stack": "merge submit push sync link unstack delete alias",
    "release": "create new edit upload delete-asset",
    "run": "cancel rerun delete",
    "workflow": "run enable disable",
    "secret": "set delete remove",
    "variable": "set delete remove",
    "label": "create edit delete clone",
    "repo": "create new edit rename archive unarchive sync fork",
    "project": "close copy create delete edit field-create field-delete item-add item-archive item-create item-delete item-edit link mark-template unlink",
    "discussion": "create comment edit",
    "auth": "login logout refresh setup-git switch token",
    "repo deploy-key": "add delete",
    "repo autolink": "create new delete",
    "issue artifact": "create new edit delete",
    "event subscription": "create delete",
}


class EachRow(unittest.TestCase):
    def test_each_price(self):
        million = 1_000_000
        usage = {"input_tokens": million, "output_tokens": million, "cache_read_input_tokens": million, "cache_creation_input_tokens": 2 * million, "cache_creation": {"ephemeral_1h_input_tokens": million}}
        for model, usd in PRICES.items():
            with self.subTest(model):
                self.assertAlmostEqual(cost.usd(model, usage) or 0, usd)

    def test_each_noun_and_verb(self):
        deny = read_only_rules()
        commands = [f"gh {noun} x" for noun in NOUNS.split()] + [f"gh {noun} {verb} x" for noun, verbs in VERBS.items() for verb in verbs.split()]
        for command in commands:
            with self.subTest(command):
                self.assertTrue(refused(deny, "Bash", command))


if __name__ == "__main__":
    unittest.main()
