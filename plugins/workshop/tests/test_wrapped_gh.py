"""A deny rule on `gh` holds behind a shell, `env` and a full path: docs/reference/safety.md."""

import isolation  # noqa: F401
import json
import random
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Iterable
from itertools import product
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_spaced_commands import LEAD_FLAG, checker, lead  # noqa: E402
from test_workstream_lead_commands import MADE, SPACES  # noqa: E402
from workshop import spacing, tools  # noqa: E402
from workshop.pipeline import blocks  # noqa: E402
from workshop.tools import DENY, LOCAL_SETTINGS, SHELLS, WORK_ITEM_PHRASES, Tools, _gh_rules, agent_settings, keep_on_resume, launch_profile, with_launch  # noqa: E402

FORMS = ("/usr/bin/{}", "env {}", "env A=1 {}", *(f"{shell} {quote}{{}}{quote}" for shell in SHELLS for quote in ("'", '"')))
SEED = 1164
NOUNS = ("pr", "issue", "repo", "release", "stack", "gist", "auth")
VERBS = ("merge", "review", "comment", "close", "create", "edit", "delete", "new", "view", "list")
FLAGS = ("-R o/r", "-X PUT", "-iXPUT", "-ii", "-iif", "-f a", "--input a", "--json mergeable", "-d", "--delete-last", "--show-token")
PATHS = ("repos/o/r/pulls", "repos/o/r/pulls/5/merge", "graphql")


def deny_of(settings: dict) -> list[str]:
    return settings["permissions"]["deny"]


def let_by(deny: list[str], commands: Iterable[str]) -> list[str]:
    """The commands that no rule takes whole. Claude Code splits none inside quotes."""
    patterns = {pattern for rule in deny if rule.startswith("Bash(") for pattern in spacing.patterns(rule)}
    return [command for command in dict.fromkeys(commands) if not any(spacing.glob(pattern, command) for pattern in patterns)]


def refused(deny: list[str], command: str) -> bool:
    return not let_by(deny, [command])


def on_gh(deny: list[str]) -> list[str]:
    """The rules that name `gh`, as no other has a part in what these tests ask of many commands."""
    return [rule for rule in deny if "gh" in rule]


def wrapped(command: str) -> list[str]:
    return [form.format(command) for form in FORMS]


def talk() -> dict:
    files = Path(tempfile.mkdtemp())
    with mock.patch("workshop.tools.run"):
        Tools().talk("p1", files, "hello")
    return json.loads((files / "talk-settings.json").read_text())


def repo() -> Path:
    work = Path(tempfile.mkdtemp())
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    return work


def lead_allowing(*allow: str) -> list[str]:
    home = Path(tempfile.mkdtemp()) / "lead"
    with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[SPACES, {"result": {"tabs": []}}, MADE]), mock.patch("workshop.tools.run"):
        Tools().open_lead(home, allow=list(allow))
    return deny_of(json.loads((home / LEAD_FLAG).read_text()))


def lists() -> dict[str, list[str]]:
    """The deny list of each kind of session."""
    launch = launch_profile(blocks()["second-check"], Path("/w"), skills=False)
    leads = {"Lead": lead(True), "Principal": lead(False), "Principal with work items": lead(False, "[ai]")}
    return {
        "run agent": deny_of(agent_settings(Path("/w"), base="main")),
        "run agent on a resume": deny_of(json.loads(keep_on_resume(repo(), "", "", base="main"))),
        "talk": deny_of(talk()),
        "one-off call": deny_of(agent_settings(bases=False)),
        **{f"{name}, {file}": deny_of(json.loads((home / file).read_text())) for name, home in leads.items() for file in (LEAD_FLAG, LOCAL_SETTINGS)},
        "second check": deny_of(with_launch(checker(inside=False), launch)),
        "second check inside a live check": deny_of(with_launch(checker(inside=True), launch)),
        "second check on a resume": deny_of(json.loads(keep_on_resume(repo(), "", "", launch=launch))),
    }


def old_gh_rules(name: str) -> list[str]:
    """A copy of how the rules on `gh` were built before each had its wrapped forms."""
    wraps = ("", "uv run *", "uvx *", "pipx run *", "env *", "*=* *", "python* -m ", "*/", "sh -c *", "bash -c *", "bash -lc *", "zsh -c *")
    lifted = WORK_ITEM_PHRASES if "work items" in name else ()
    rules = [f"gh {words} *" for words in ("pr merge", "pr review", "pr comment", "pr close", "issue comment", "issue close", "issue delete", "repo delete", "release delete", "api graphql")]
    rules += [f"gh api {before}{flag}*" for flag in ("-X", "--method", "-f", "-F", "--field", "--raw-field", "--input") for before in ("", "* ")]
    for flag in (f"{group}{letter}" for group in ("-i", "-ii*") for letter in "XfF"):
        rules += [f"gh api {flag}*", f"gh api * {flag}*", f"gh {flag}* api *", f"gh -* {flag}* api *"]
    if "Principal" not in name:
        rules += [f"gh issue {verb} *" for verb in ("create", "new", "edit")]
    else:
        forms = [f"{before}{noun}{between} merge" for noun in ("pr", "stack") for before in ("", "-* ") for between in ("", " -*")]
        rules += [f"{wrap}gh {form}{end}" for wrap in wraps for form in forms for end in ("", " *")]
        rules += [f"{wrap}gh api {form}*" for wrap in wraps[1:] for form in ("*/merge", "graphql")] + ["gh -* api *"]
    if "Lead" in name or "check" in name:
        rules += [f"gh {noun} {verb}*" for noun, verbs in tools.GH_READ_ONLY.items() for verb in verbs]
        rules += [rule[len("Bash("):-1] for rule in _gh_rules()] + ["gh -* api *", *(f"{wrap} *gh *" for wrap in ("env", *SHELLS))]
    if "Lead" in name:
        for flag in ("-t", "-at", "-aa", "-ah"):
            rules += [f"gh auth* {flag}*", f"gh {flag}*", f"gh -* {flag}* auth*", f"gh -* auth* {flag}*"]
        rules += ["gh* --show-token*", "gh* auth* git-credential*"]
    kept = ["gh pr close*-d*", "gh pr close*--delete-branch*", "gh * comment *--delete-last*", "gh * comment *--edit-last*"] if lifted else []
    return [f"Bash({rule})" for rule in (*(rule for rule in rules if not any(phrase in rule for phrase in lifted)), *kept)]


def old_deny() -> list[str]:
    """`DENY` written out, as an earlier version of workshop left it in a checkout."""
    pushes = "push --force*|push -f*|push * --force*|push * -f*|push --mirror*|push --delete*|push * --delete*|push -d*|push * -d*|push * :**"
    commits = "commit --no-verify*|commit * --no-verify*|commit -n*"
    rest = "reset --hard*|clean -f*|clean -*f*|tag -d*|update-ref -d*|reflog expire*|gc --prune*|checkout -- *|restore *|stash drop*|stash clear*"
    loose = "push* --force*|push* -f*|push* --mirror*|push* --delete*|push* -d*|push* :**|branch* -D*|commit* --no-verify*|commit -n*"
    plain = "|".join((pushes, commits, rest, "branch -D*|branch * -D*")).split("|")
    git = [f"git {options}{command}" for options, command in product(("", "-C * ", "-c * "), plain)]
    git += [f"{wrap}{command}" for wrap, command in product(("/*/git *", "sh -c *git *", "bash -c *git *", "bash -lc *git *", "zsh -c *git *"), f"{loose}|{rest}".split("|"))]
    return [f"Bash({rule})" for rule in git] + [rule for rule in old_gh_rules("run agent") if " -i" not in rule and "gh issue create" not in rule and "gh issue new" not in rule and "gh issue edit" not in rule]


class Wrapped(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lists = lists()

    def generated(self, count: int = 300) -> list[str]:
        """Plain `gh` commands of random words, with a flag in any gap."""
        pick = random.Random(SEED)
        made = []
        for _ in range(count):
            words = ["api", pick.choice(PATHS)] if pick.random() < 0.3 else [pick.choice(NOUNS), pick.choice(VERBS), *pick.choices(("", "5"))]
            made.append(" ".join(["gh", *(part for word in [*words, ""] for part in (pick.choice(FLAGS) if pick.random() < 0.3 else "", word) if part)]))
        return made

    def assert_runs(self, name: str, *commands: str):
        self.assertEqual(let_by(self.lists[name], commands), list(commands), name)

    def assert_refused(self, name: str, *commands: str):
        self.assertEqual(let_by(on_gh(self.lists[name]), commands), [], name)

    def test_the_three_of_the_work_item_are_refused_wherever_the_plain_command_is(self):
        for name, deny in self.lists.items():
            self.assert_refused(name, "/usr/bin/gh pr merge 5")
            for command in ("bash -c 'gh pr create'", "env gh pr create"):
                self.assertEqual(refused(deny, command), refused(deny, "gh pr create"), (name, command))

    def test_each_rule_on_gh_holds_behind_each_prefix(self):
        for name, deny in self.lists.items():
            plain = [rule for rule in deny if rule.startswith("Bash(gh")]
            self.assertGreater(len(plain), 40, name)
            samples = {pattern.replace("gh*", "gh x").replace("*", "x") for rule in plain for pattern in spacing.patterns(rule)}
            self.assert_refused(name, *(form for sample in samples for form in wrapped(sample)))

    def test_whatever_is_refused_plain_is_refused_behind_each_prefix(self):
        for name, deny in self.lists.items():
            plain = set(self.generated()) - set(let_by(on_gh(deny), self.generated()))
            self.assertGreater(len(plain), 20, name)
            self.assert_refused(name, *(form for command in plain for form in wrapped(command)))

    def test_plain_commands_are_judged_as_before_and_no_refusal_is_lost(self):
        for name, deny in self.lists.items():
            old = old_gh_rules(name)
            self.assertEqual(set(old) - set(deny), set(), name)
            self.assertEqual(let_by(on_gh(deny), self.generated()), let_by(old, self.generated()), name)
            forms = [form for command in self.generated() for form in wrapped(command)]
            self.assert_refused(name, *(set(forms) - set(let_by(old, forms))))

    def test_a_phrase_that_lifts_a_plain_rule_lifts_its_wrapped_forms(self):
        pick = random.Random(SEED)
        rules = old_gh_rules("run agent")
        for rule in pick.sample(rules, 25):
            text = rule[len("Bash("):-1]
            for phrase in (rule, text, text.rstrip("* "), text[:pick.randint(len("gh "), len(text))]):
                with mock.patch.object(tools, "AGENT_ALLOW", [phrase]):
                    deny = deny_of(agent_settings())
                lifted = {r for r in rules if phrase in r}
                left = set(tools.gh_wrapped(set(rules) - lifted))
                self.assertEqual(set(deny) & set(tools.gh_wrapped(rules)), left, phrase)

    def test_a_command_with_nothing_after_its_verb_is_refused(self):
        for name in self.lists:
            self.assert_refused(name, "bash -c 'gh pr merge'", 'sh -c "gh repo delete"', "/usr/bin/gh pr merge")
        self.assert_refused("run agent", 'sh -c "gh issue create"', "env gh pr close")
        self.assert_refused(f"Principal, {LEAD_FLAG}", "sh -c 'gh pr -x merge'", 'zsh -c "gh -R o/r stack merge"')

    def test_a_command_further_along_in_the_shell_text_is_refused(self):
        for name in self.lists:
            self.assert_refused(name, "bash -c 'cd /w && gh pr merge 5'", 'bash -lc "true; /usr/bin/gh pr merge 5"')

    def test_what_a_run_agent_may_run_still_runs(self):
        for name in ("run agent", "run agent on a resume"):
            self.assert_runs(
                name, "gh pr create", "bash -c 'gh pr create'", "env gh pr view 5", "/usr/bin/gh pr view 5 --json mergeable", "bash -c 'gh -R o/r pr view 5 --json mergeable'", "bash -c 'gh api repos/o/r/pulls'",
                "grep -rn 'gh pr merge' docs", "git commit -m 'Refuse /usr/bin/gh pr merge 5'",
            )

    def test_a_session_with_no_gh_write_loses_all_of_gh_by_one_rule_for_each_prefix(self):
        for name in (name for name in self.lists if name.startswith(("second check", "workstream"))):
            self.assert_refused(name, "/usr/bin/gh gist create a", "/usr/bin/gh pr view 5")
            self.assert_runs(name, "gh pr view 5", "gh pr diff 5", "gh api repos/o/r/pulls")
            self.assertEqual(sum(rule.startswith("Bash(/*/gh ") for rule in self.lists[name]), 1, name)

    def test_an_allow_that_lifts_a_broad_rule_leaves_the_narrow_ones_of_the_others(self):
        with mock.patch.object(tools, "AGENT_ALLOW", ["/*/gh *"]):
            deny = deny_of(agent_settings(changes_nothing=True))
        self.assertFalse(refused(deny, "/usr/bin/gh pr view 5"))
        self.assertTrue(refused(deny, "/usr/bin/gh pr merge 5"))
        self.assertTrue(refused(deny, "env gh pr view 5"))

    def test_agents_allow_lifts_one_command_behind_a_shell_too(self):
        with mock.patch.object(tools, "AGENT_ALLOW", ["gh issue create"]):
            deny = deny_of(agent_settings())
        self.assertFalse(refused(deny, "bash -c 'gh issue create -t x'"))
        self.assertTrue(refused(deny, "env gh issue edit 5"))

    def test_the_lead_tab_keeps_what_it_may_run_and_no_more(self):
        for file in (LEAD_FLAG, LOCAL_SETTINGS):
            plain, work_items = f"Principal, {file}", f"Principal with work items, {file}"
            self.assert_runs(plain, "bash -c 'gh issue create -t x'", "bash -c 'gh pr -R o/r view 5 --json mergeable'")
            self.assert_refused(plain, "env gh -R o/r api -X PUT x", "env gh pr close 5")
            self.assert_runs(work_items, "env gh pr close 5")
            self.assert_refused(work_items, "env gh pr close 5 -d", "/usr/bin/gh issue comment 5 --delete-last")

    def test_lead_allow_lifts_a_whole_rule_behind_each_prefix(self):
        for phrase in ("gh pr review", "Bash(gh pr review *)"):
            deny, both = lead_allowing(phrase), ["gh pr review 5", *wrapped("gh pr review 5")]
            self.assertEqual(let_by(deny, both), both, phrase)
            self.assertTrue(refused(deny, "env gh pr merge 5"))

    def test_a_file_from_before_is_still_an_earlier_agents(self):
        self.assertEqual(set(old_deny()), set(DENY))
        before = json.dumps({"permissions": {"deny": [*old_deny(), "mcp__*"]}})
        deny = deny_of(json.loads(keep_on_resume(repo(), "", "", before, ["local"])))
        self.assertNotIn("mcp__*", deny)
        self.assertTrue(refused(deny, "/usr/bin/gh pr merge 5"))


if __name__ == "__main__":
    unittest.main()
