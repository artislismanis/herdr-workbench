"""A feature is one file in workshop/features/, and workshop finds it there with no list to edit."""

import isolation  # noqa: F401
import hashlib
import unittest

from workshop import __main__ as cli, events

# What there was before the first feature file. Only subsets are checked, so an addition needs no edit here.
NEEDS = {
    "tick": 0, "advance": 0, "start": 2, "status": 0, "needs-you": 0, "explain": 1, "resume": 1, "pr": 1, "reply": 1, "fix-ci": 1, "fix-conflict": 1, "talk": 1,
    "rerequest": 1, "merge": 1, "merge-listed": 1, "merge-cancel": 1, "merge-after": 1, "claim": 1, "review": 1, "pr-context": 1, "ci": 1, "follow-up": 2, "prepare": 1, "size": 1,
    "cause": 1, "sample": 0, "update": 0, "sweep": 2, "finish": 0, "approve": 1, "reject": 2, "answer": 2, "keep": 2, "answers": 0, "decisions": 0, "digest": 0,
    "reconcile": 0, "follow-ups": 0, "retry": 1, "rethink": 1, "pass": 1, "drop": 1, "tidy": 1, "list": 0, "doctor": 0, "schedule": 0, "stats": 0, "reset-auto": 2,
    "refresh": 0, "board": 0, "open-board": 0, "lead": 0, "session-token": 0, "acting-guard": 0, "workstream": 2,
}
USAGE = {
    "tick", "advance", "start <repo> <key>... [--override] [--restart]", "status [--json]", "needs-you [--json]", "explain [--json] <[repo/]key>", "resume <[repo/]key>", "pr <url> [--claimed|--silent]",
    "reply <url>", "fix-ci <url>", "fix-conflict <url>", "talk <[repo/]key>", "merge <url> [sha] [<url> [sha]]...", "merge-listed <[repo/]key>", "merge-cancel <url>", "merge-after <[repo/]key> [order]",
    "claim <[repo/]key>", "review <[repo/]key>", "pr-context <[repo/]key>", "ci <[repo/]key>", "follow-up <[repo/]key> <file>", "sample", "update", "prepare <[repo/]key or idea> [--small|--medium|--large] [--low-risk|--medium-risk|--high-risk]",
    "size <[repo/]key or idea>", "cause <[repo/]key> [<cause>[, <cause>]...]", "sweep <repo> <name>", "finish", "approve <[repo/]key> [places]", "reject <[repo/]key> <note> [--to <step>]", "answer <[repo/]key> <text>", "keep <[repo/]key> <text>",
    "answers", "decisions [go|no <number>]", "digest [go|no <number>]", "reconcile [apply|skip <number>]", "follow-ups [--json]", "follow-ups file|skip <number>...", "retry <[repo/]key> [note] [--to <step>]", "rethink <[repo/]key> [note]",
    "pass <[repo/]key> [note]", "drop <[repo/]key> [reason]", "tidy <[repo/]key>", "list [--json]", "doctor [--no-launch] [--probe]", "schedule [<every>|off]", "stats [--json | --share [--since <date>]]", "reset-auto <repo> <source>",
    "refresh", "board", "open-board", "lead", "session-token", "acting-guard", "workstream on|off|open <[repo/]key> [<usd>]",
}
EVENTS = {
    "adrs_written": "1bf4571e", "after_merge": "f75be63f", "answered": "8a24ee2f", "approvals_lost": "f5de5740", "approved": "2ab0026f", "auto_approved": "28b90602", "auto_reset": "5437bf2b", "board_ask": "ebc88a2f",
    "board_session": "abe879bf", "budget": "6da6ddcf", "checked": "faa82395", "check_failed": "543e04b4", "checkout_left": "3eed782e", "checkout_moved": "ea878cad", "ci_started": "88d7bc5f", "claimed": "c2d3cc29",
    "claimed_review": "d4febab8", "committed": "14c7acde", "conflict": "fbeadf69", "correction": "fdecf163", "created": "5f81dbe2", "decision_kept": "e65c3d86", "deployed": "f78545a0", "discarded": "49c2ed54",
    "dropped": "02421390", "files_outside_plan": "7b211dca", "finding": "efbbe876", "finished": "c4ac3370", "follow_up_filed": "47549bcf", "followed_up": "1dcb8eeb", "green": "a307ccde", "guided": "a8f9d485",
    "held": "357be918", "hooks_accepted": "8a662d2a", "intervened": "6228e948", "kept_worktree": "4c05f7ca", "landed": "8d553763", "files_held": "be41d3d0", "independent_review": "ec358d91", "independent_verdict": "b2e124a6",
    "independent_reply": "b8da5829", "later": "297c2f90", "lead_acted": "cf475d1f", "lead_answered": "db1b7e03", "base_red": "8fc5a11b", "lead_left": "2b8a704f", "lead_retried": "b81dd629", "left_alone": "82768f6d",
    "live_check": "d7195b45", "merge_order": "f0bfef4f", "merge_updated": "aa346c1b", "merge_held": "f6f37175", "merge_refused": "d6451b11", "merged": "600a46bb", "move_failed": "86ab8d5e", "not_asked": "75dfc334",
    "hidden_touched": "36a504c7", "noticed": "ade23a44", "offline": "a4a7f906", "stalled": "799ca5dd", "unanswered": "bfbeb03a", "parked": "4d6d122f", "passed": "419af777", "posted": "089f7a68",
    "pr_body_updated": "a268f0dd", "premise_checked": "d2dde0de", "premise_compared": "82ed382d", "placed": "e585b8a8", "published": "0c3ae386", "prepared": "16d97e93", "pushed": "64bb87f6", "quarantined": "3086c187",
    "profiled": "cb18a9e6", "proof": "d7e1ac28", "queued": "87eeee42", "ready": "fdb2521f", "rejected": "9f7dcc9d", "released": "25774dc2", "replied": "38aa809d", "report_failed": "47af6271",
    "rerequest_failed": "4bc15c6a", "rerequested": "ab3bab77", "reconciled": "a129b759", "reconcile_answered": "beaec4be", "reopened": "ba90618f", "rated": "95bcf38f", "restacked": "472dbc59", "resumed": "28178f1b",
    "retried": "1323f0c4", "review": "6455fb61", "review_failed": "b5d2db0c", "reverted": "c0c6d3cf", "refused": "fa60d6f1", "rework": "a1049782", "review_skipped": "77a5bcde", "rule_retried": "72957a88",
    "send_back_cause": "103e4cd2", "sent_back": "1118273a", "scored": "e2ab46ed", "settings_restored": "14c0112c", "shadow": "d0189cbd", "signed_off": "e2472129", "sized": "6f0f5800", "skipped": "8b94566f",
    "spent": "cbaae71e", "split": "f93328a3", "step": "8d0556a6", "swept": "d2e40499", "thread_held": "eea6a2b4", "tidied": "f232b72a", "unparked": "8f6bba13", "unresolved": "0d0cd05c",
    "watch_stopped": "e3a4ba35", "watch_read": "a9016086", "watching": "213e86e0", "write_dropped": "b6b3b699", "write_gave_up": "4c84238a", "write_retried": "7b3e1723", "waiting": "b3d5d35f", "worktree": "478c6775",
    "worktree_gone": "911c0f2e",
}


def entries(text):
    """Each usage entry, as ` | ` also splits the flags inside square brackets."""
    found, word = [], ""
    for part in text.removeprefix("Usage: workshop ").split(" | "):
        word = f"{word} | {part}" if word else part
        if word.count("[") == word.count("]"):
            found.append(word)
            word = ""
    return found


def mark(event):
    return hashlib.sha256(repr(event).encode()).hexdigest()[:8]


class Unmoved(unittest.TestCase):
    def test_every_command_keeps_its_usage_and_the_arguments_it_needs(self):
        self.assertLessEqual(NEEDS.items(), cli.COMMANDS.items())
        self.assertLessEqual(USAGE, set(entries(cli.__doc__)))

    def test_every_event_keeps_its_fields_and_text(self):
        self.assertLessEqual(EVENTS.items(), {kind: mark(event) for kind, event in events.EVENTS.items()}.items())


if __name__ == "__main__":
    unittest.main()
