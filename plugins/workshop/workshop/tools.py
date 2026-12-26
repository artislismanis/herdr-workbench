"""The outside world: wt, herdr, git and gh. Tests swap this class for a fake."""

import configparser
import contextlib
import filecmp
import fnmatch
import glob
import json
import math
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import tomllib
import uuid
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Sequence
from contextvars import ContextVar
from datetime import UTC, datetime
from itertools import product, takewhile
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import quote

from . import cost, etags, features, gh_login, hidden, leaks, livecheck, pack, prs, pushes, scanners, spacing, system, transcripts, workstreams
from .gh_login import TOKEN_KEYS, token_env
from .pipeline import ACTING, SUBAGENT_MODEL, config, config_folders, config_path, state_root
from .reason_codes import SHADOWS
from .shell import AUTO_MODE, AUTO_MODE_OFFER, Limited, ToolError, Unanswered, herdr_run, herdr_socket, on_screen, run, run_json, unresolved, write_private
from .spacing import glob as _glob
from .throttle import HIT, LENGTHS, LIMIT_HIT, reset_time, within
from .store import UnknownFormat, run_from, stamp

BOARD = "workshop"  # the board's workspace
BOARD_TAB = "Dashboard"
LEAD_TAB = "Principal"
LEAD_CHAT = Path(__file__).parent.parent / "lead-chat.md"
OPEN_BOARD = "prefix+shift+b opens it on the board."
STOP_ENV = "WORKSHOP_STOP"  # features/asks.md
HANDED_STOP: ContextVar[str] = ContextVar("handed_stop", default="")  # each thread of the board has its own
REVIEW_WAIT = 40  # half-second checks while hunk starts
PREFLIGHT_SECONDS = 120  # a login check that takes longer is waiting for someone to sign in
KILL_GRACE = 30  # seconds a stopped command has to clean up before it's killed
# Wakes workshop once a command is past its limit. The finished file counts too, as an exited wrapper nobody has waited for still answers kill -0.
WATCH = 'while kill -0 "$1" 2>/dev/null && [ ! -e "$2" ]; do [ "$(date +%s)" -ge "$3" ] && { sh -c "$4" >/dev/null 2>&1; exit; }; sleep 1; done'
# The same for a command that waits in a line first: $3 is its limit, counted from the time in $5 once that is written.
LINE_WATCH = 'while kill -0 "$1" 2>/dev/null && [ ! -e "$2" ]; do [ -s "$5" ] && [ "$(date +%s)" -ge "$(( $(cut -d. -f1 "$5") + $3 ))" ] && { sh -c "$4" >/dev/null 2>&1; exit; }; sleep 1; done'
# Running a repo's checks leaves these behind, even where it doesn't ignore them.
USAGE_TIMEOUT = 30
CHAT_TIMEOUT = 120
COMPARE_TIMEOUT = 60
# How git's log of HEAD words a commit it wrote here, unlike one it only moved to.
WRITTEN = re.compile(r"(?:commit|revert|am)\b|cherry-pick: (?!fast-forward$)|(?:merge|pull)\b.*: Merge made by|(?:rebase|pull)[^(]*\((?:pick|continue|reword|edit|squash|fixup|skip)\)")
AUTHORED = re.compile(r"commit(?: \((?:initial|merge)\))?:|revert:|(?:merge|pull)\b.*: Merge made by")  # and with an author of its own, as a replay or an amend keeps the old one
REBASE_TURN = re.compile(r"(?:rebase|pull)\b[^(:]*\((start|finish|abort)\):")
COPIED_FROM = re.compile(r"\(cherry picked from commit ([0-9a-f]{40,64})\)")
# 100 reviews, as each reply you make to a thread is a review too.
WRITERS = ("OWNER", "MEMBER", "COLLABORATOR")  # the author_association of someone with a part in the repo
APPROVAL_REVIEWS = "reviews(last: 100) { nodes { state createdAt author { login __typename } commit { oid } } }"
APPROVALS_QUERY = f"query($url: URI!) {{ resource(url: $url) {{ ... on PullRequest {{ author {{ login }} {APPROVAL_REVIEWS} }} }} }}"
COPILOT ="""query($owner: String!, $repo: String!, $number: Int!) { repository(owner: $owner, name: $repo) { pullRequest(number: $number) {
  reviews(last: 50) { nodes { author { login } submittedAt } }
  reviewThreads(first: 100) { nodes { id isResolved path line comments(first: 1) { nodes { databaseId author { login } body } } } } } } }"""
SAID = """
  reviews(last: 30) { nodes { databaseId state body author { login __typename } } }
  comments(last: 30) { nodes { databaseId body author { login __typename } } }
  reviewThreads(first: 100) { nodes { isResolved path line comments(first: 20) { nodes { databaseId body author { login __typename } } } } }"""
CONVERSATION = f"query($owner: String!, $repo: String!, $number: Int!) {{ viewer {{ login }} repository(owner: $owner, name: $repo) {{ pullRequest(number: $number) {{{SAID} }} }} }}"
# A PR's health, for a query of many PRs. `_rollup` and `_health` read it.
HEALTH = """state isDraft mergeable headRefOid
  commits(last: 1) { nodes { commit { statusCheckRollup { contexts(first: 100) { pageInfo { hasNextPage } nodes { __typename ... on CheckRun { name status conclusion detailsUrl startedAt completedAt } ... on StatusContext { context state targetUrl createdAt } } } } } } }"""
# One watched PR in the batched read: its conversation and whose approval stands. HEALTH goes beside it where a PR needs that.
WATCHED = f"""fragment watched on PullRequest {{{SAID}
  author {{ login }}
  approvals: {APPROVAL_REVIEWS} }}"""
PR_CONTEXT = """query($owner: String!, $repo: String!, $number: Int!) { repository(owner: $owner, name: $repo) { pullRequest(number: $number) {
  reviews(last: 30) { nodes { state body author { login } } }
  comments(last: 30) { nodes { body author { login } } }
  reviewThreads(first: 100) { nodes { isResolved isOutdated path line comments(first: 20) { nodes { body author { login } } } } } } } }"""
GENERATED = ("__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".venv", "node_modules")
# Agents are kept from what git history can't undo, and what speaks for you. Claude Code matches the command's text, so this stops the usual wordings, not every one.
GIT_OPTIONS = ("", "-C * ", "-c * ")
GIT_DENIED = (
    # A push that rewrites or deletes. The last is a ":branch" refspec: written ":*", Claude Code reads it as its old prefix syntax.
    "push --force*", "push -f*", "push * --force*", "push * -f*", "push --mirror*", "push --delete*", "push * --delete*", "push -d*", "push * -d*", "push * :**",
    # Skipping the repo's commit checks. -n counts only straight after commit, as further along it would match a message.
    "commit --no-verify*", "commit * --no-verify*", "commit -n*",
    "reset --hard*", "clean -f*", "clean -*f*", "branch -D*", "branch * -D*", "tag -d*", "update-ref -d*", "reflog expire*", "gc --prune*",
    # Every restore, as a rule can't spare --staged. git reset <path> still unstages.
    "checkout -- *", "restore *", "stash drop*", "stash clear*",
)
# The same behind a full path or a shell's -c. Each is anchored at its start, so an agent can still grep for these words.
GIT_PATH = "/*/git *"
SHELLS = ("sh -c", "bash -c", "bash -lc", "zsh -c")
GIT_SHELLS = tuple(f"{shell} *git *" for shell in SHELLS)
# Each wording that runs `workshop`, anchored at its start so a grep or a commit message that names a command still runs. A compound command is matched part by part.
WORKSHOP_WRAPS = ("", "uv run *", "uvx *", "pipx run *", "env *", "*=* *", "python* -m ", "*/", *(f"{shell} *" for shell in SHELLS))
# One * takes in what GIT_DENIED needs two rules for, which keeps the list short.
GIT_WRAPPED = (
    "push* --force*", "push* -f*", "push* --mirror*", "push* --delete*", "push* -d*", "push* :**", "branch* -D*", "commit* --no-verify*", "commit -n*",
    *(command for command in GIT_DENIED if not command.startswith(("push", "branch", "commit"))),
)
GH_WRITES = ("-X", "--method", "-f", "-F", "--field", "--raw-field", "--input")  # all but the first two make gh api POST
DENY = (
    *(f"Bash(git {options}{command})" for options in GIT_OPTIONS for command in GIT_DENIED),
    *(f"Bash({wrapper}{command})" for wrapper in (GIT_PATH, *GIT_SHELLS) for command in GIT_WRAPPED),
    *(f"Bash(gh pr {verb} *)" for verb in ("merge", "review", "comment", "close")),
    *(f"Bash(gh issue {verb} *)" for verb in ("comment", "close", "delete")),
    "Bash(gh repo delete *)",
    "Bash(gh release delete *)",
    *(f"Bash(gh api {before}{flag}*)" for flag in GH_WRITES for before in ("", "* ")),
    "Bash(gh api graphql *)",
)
# `gh api -iXPUT` is -i and then -X PUT. Outside DENY, as an earlier agent's file is recognised by holding all of that.
GH_GROUPED = tuple(
    f"Bash(gh {command})"
    for flag in (f"{group}{letter}" for group in ("-i", "-ii*") for letter in "XfF")
    for command in (f"api {flag}*", f"api * {flag}*", f"{flag}* api *", f"-* {flag}* api *")
)
# Outside DENY, as an earlier agent's file is recognised by holding all of that. The Principal alone is spared them.
ISSUE_WRITES = tuple(f"Bash(gh issue {verb} *)" for verb in ("create", "new", "edit"))
GH_WRAPS = ("/*/", "env *", *(f"{shell} *" for shell in SHELLS))
GH_WHOLE = tuple(f"Bash({wrap}gh *)" for wrap in GH_WRAPS)  # all of `gh` behind each, for a session with no `gh` write


def gh_wrapped(rules: Iterable[str]) -> list[str]:
    """Each deny rule on a plain `gh` command, behind each of GH_WRAPS. Outside DENY, as an earlier agent's file is recognised by holding all of that."""
    plain = [rule[len("Bash("):-1] for rule in rules if rule.startswith("Bash(gh")]
    # A shell's quote closes where the plain rule wants a space. With a * further in, a loose end would take in `--json mergeable`.
    ends = [text[:-2] + "*" if text.endswith(" *") and text.count("*") == 1 else text for text in plain]
    return [f"Bash({wrap}{text})" for text in ends for wrap in GH_WRAPS]


def unlifted(rules: Iterable[str], phrases: Iterable[str]) -> list[str]:
    """The rules that hold none of the phrases, less the wrapped forms of each `gh` rule that holds one."""
    rules, phrases = list(rules), list(phrases)
    lifted = [rule for rule in rules if any(phrase in rule for phrase in phrases)]
    gone = {*lifted, *gh_wrapped(lifted)}
    return [rule for rule in rules if rule not in gone]


def uncovered(rules: list[str]) -> list[str]:
    """The rules, less each on `gh` that one of GH_WHOLE in the list takes in, as auto mode refuses a long list: features/second_check.md."""
    covered = tuple(rule.removesuffix("*)") for rule in GH_WHOLE if rule in rules)
    return [rule for rule in rules if rule in GH_WHOLE or not rule.startswith(covered)]


# Outside DENY too. A kill by name or pattern, or of process id 0 or a negative id, ends other runs on the machine. A kill of one positive id stays open. The Principal is spared them.
# pkill and killall start the command, as the prepare rules do, so a grep or a commit message that names them still runs.
KILLS = (
    *(f"Bash({wrap}{name}*)" for name in ("pkill", "killall") for wrap in WORKSHOP_WRAPS),
    "Bash(*kill *pgrep*)", "Bash(*kill *pidof*)", "Bash(*xargs*kill*)",
    "Bash(*kill 0*)", "Bash(*kill * 0*)", "Bash(*kill * -$*)", *(f"Bash(*kill * -{digit}*)" for digit in "123456789"), "Bash(*kill -- -*)",
)
# Run by path, so the repo's command gets no PYTHONPATH of workshop's.
HUNG = 128 + signal.SIGRTMAX  # the exit code a shell gives a suite that workshop stopped
HOLD = "import sys; sys.path.insert(0, sys.argv.pop(1)); from workshop.suite import hold; sys.exit(hold(sys.argv[1:]))"
AGENT_ALLOW: list[str] = []  # phrases from [agents] allow: each lifts every deny rule that holds it, for every agent
RESET_RULE = "Bash(*{} reset-auto*)"
BASES: list[str] = []  # the base branch of every repo in the config, which no agent or Principal pushes to
# What can come before and after a base in a push. A bare * would take in `feature/main` and `main-fix`.
BASE_STARTS = (" ", '"', "'", ":", "+", "refs/heads/")
BASE_ENDS = ("", " *", '"*', "'*", ">*", "<*", "&*")
LOCAL_SETTINGS = ".claude/settings.local.json"
LEAD_FLAG = ".claude/settings.flag.json"  # a name the deny list keeps the lead from editing
SHARED_SETTINGS = ".claude/settings.json"
ENV_EXAMPLES = (".example", ".sample", ".template", ".dist")
# Files that set the rules for agents, reviews or checks, so a change to one is worth your look first.
RULE_FILES = {"claude.md", "review.md", "agents.md", "codeowners", ".mcp.json", ".pre-commit-config.yaml", ".pre-commit-config.yml", "lefthook.yml", "lefthook.yaml"}
RULE_FOLDERS = {".claude", ".github", ".workshop", ".husky", ".githooks"}
# Test, lint, type-check, coverage, hook and CI config, by name in lower case, and the folders CI reads.
CHECK_FILES = (
    "pytest.ini", "tox.ini", ".coveragerc", "conftest.py", "mypy.ini", "ruff.toml", ".ruff.toml", ".flake8", "noxfile.py",
    "jest.config.*", "vitest.config.*", "vitest.workspace.*", "playwright.config.*", "cypress.config.*", "karma.conf.*", ".mocharc*",
    ".nycrc*", ".c8rc*", "codecov.yml", "codecov.yaml", ".codecov.y*ml",
    ".eslintrc*", "eslint.config.*", "biome.json*", "tsconfig*.json", "pyrightconfig.json", ".pylintrc", "pylintrc", ".golangci.y*ml", ".golangci.toml", ".golangci.json",
    ".pre-commit-config.yaml", ".pre-commit-config.yml",
    ".gitlab-ci.yml", ".travis.yml", "bitbucket-pipelines.yml", "jenkinsfile", "azure-pipelines.yml",
)
# Files that hold more than check config, so only a change to a check section counts.
SECTIONED = ("pyproject.toml", "setup.cfg")
PYPROJECT_CHECKS = ("pytest", "coverage", "mypy", "pyright", "basedpyright", "ruff", "pylint", "flake8", "black", "isort", "pytype", "bandit", "pydocstyle", "codespell", "tox", "vulture", "interrogate", "pyre")
SETUP_CHECKS = ("tool:pytest", "pytest", "flake8", "pycodestyle", "pep8", "pydocstyle", "isort", "bandit", "tox:tox")
SETUP_CHECK_STARTS = ("coverage:", "mypy", "pylint", "testenv")
CHECK_FOLDERS = (".github/workflows/", ".circleci/")
WORK_ITEM_PHRASES = ("gh issue close", "gh issue comment", "gh pr comment", "gh pr close")  # what `[lead] act = ["tickets"]` lifts, for the Principal alone
WORK_ITEM_KEEPS = ("Bash(gh pr close*-d*)", "Bash(gh pr close*--delete-branch*)", "Bash(gh * comment *--delete-last*)", "Bash(gh * comment *--edit-last*)")  # flags that delete or rewrite, kept refused when `tickets` lifts the four
# A merge by the Principal goes through `workshop merge`, which holds it to `without_me`. The last two words are how that command knows a person. features/without_me.md
LEAD_MERGES = (
    *(f"Bash({wrap}gh {form}{end})" for wrap in WORKSHOP_WRAPS for form in (f"{before}{noun}{between} merge" for noun in ("pr", "stack") for before in ("", "-* ") for between in ("", " -*")) for end in ("", " *", *(() if not wrap.startswith(("env ", *SHELLS)) else ("'*", '"*') if "*" in form else ("*",)))),
    *(f"Bash({wrap}gh api {form}*)" for wrap in WORKSHOP_WRAPS[1:] for form in ("*/merge", "graphql")),
    "Bash(gh -* api *)", *gh_wrapped(["Bash(gh -* api *)"]), "Bash(*WORKSHOP_VIA*)", "Bash(*CLAUDECODE*)",
)
HANDOVERS = "~/.local/state/lead-handover"  # beside the state folder, as each lead is refused edits inside it
LEAD_READS = ("~/.config/workshop", "~/.herdr/worktrees", HANDOVERS)  # with its state folder, the places lead-chat.md names
HANDOVER_READ = "handover.read"  # in the Principal's folder: the time of the handover its last fresh chat began from
HANDED_ON = "Read {} first, then carry on from it."  # typed into a fresh chat, so catch-up never takes it for the person's

MERGE_POLLS, MERGE_POLL_SECONDS = 20, 3  # a stack's merge runs in the background



def tracking_ref(branch: str) -> str:
    return f"refs/remotes/origin/{branch}"


def tracking_refspec(branch: str) -> str:
    return f"+refs/heads/{branch}:{tracking_ref(branch)}"


def last_pane(layout: dict[str, Any], pane: str) -> str:
    """The last pane in the row of `pane`, so a new pane goes after the ones already open."""
    rect = next(p["rect"] for p in layout["panes"] if p["pane_id"] == pane)
    row = [p for p in layout["panes"] if p["rect"]["y"] < rect["y"] + rect["height"] and rect["y"] < p["rect"]["y"] + p["rect"]["height"]]
    return max(row, key=lambda p: p["rect"]["x"] + p["rect"]["width"])["pane_id"]

FAILED_CHECKS = ("FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE")
BASE_RED = tuple(s for s in FAILED_CHECKS if s != "CANCELLED")  # a newer push cancels a run on the base
CODEQL_RUN = "dynamic/github-code-scanning/codeql"  # GitHub's own setup, which tests the head alone
DEPENDABOT_RUN = "dynamic/dependabot/dependabot-updates"  # its update jobs: docs/how-to/deploy.md, "Checks against the base"
RUN_ID = re.compile(r"/actions/runs/(\d+)(?:/|$)")
CHECK_RUNS = {"check_runs": [{"name": str, "status": str, "conclusion": str | None, "details_url": str | None | etags.ABSENT, "head_sha": str | etags.ABSENT}]}  # what `etags.read` keeps of each answer
STATUSES = {"statuses": [{"context": str, "state": str, "target_url": str | None | etags.ABSENT}]}
WORKFLOW_RUNS = {"workflow_runs": [{"id": int, "path": str | etags.ABSENT}]}


def _commit_checks(repo: str, sha: str, stored: bool = False) -> tuple[list[dict[str, str]], set[str]]:
    """A commit's checks, and the names that only Dependabot update jobs left out of them go by.

    GitHub's combined status reads pending for a commit with only check runs, so check runs and statuses are both read.
    """
    runs = etags.read(f"repos/{repo}/commits/{sha}/check-runs?per_page=100", CHECK_RUNS, stored=stored)["check_runs"]
    statuses = etags.read(f"repos/{repo}/commits/{sha}/status?per_page=100", STATUSES, stored=stored)["statuses"]
    updates = _dependabot_checks(repo, runs, stored)
    ignored = [c for c in updates if (c["conclusion"] or "").upper() in BASE_RED]
    kept = [{"name": c["name"], "state": (c["conclusion"] or c["status"]).upper(), "link": c.get("details_url") or ""} for c in runs if c not in ignored]
    others = [{"name": s["context"], "state": s["state"].upper(), "link": s.get("target_url") or ""} for s in statuses]
    repos_own = {c["name"] for c in runs if c not in updates} | {s["name"] for s in others}
    return kept + others, {c["name"] for c in ignored} - repos_own


def _dependabot_checks(repo: str, checks: list[dict[str, Any]], stored: bool) -> list[dict[str, Any]]:
    """The check runs of Dependabot update jobs, read only where a check failed. A check whose run can't be read isn't one, so it still counts."""
    failed = [(c, match[1]) for c in checks if (c["conclusion"] or "").upper() in BASE_RED and (match := RUN_ID.search(c.get("details_url") or ""))]
    if not failed:
        return []
    try:  # by the full commit id, as the list is empty for a branch name
        found = etags.read(f"repos/{repo}/actions/runs?head_sha={failed[0][0].get('head_sha')}&per_page=100", WORKFLOW_RUNS, stored=stored)["workflow_runs"]
    except (ToolError, ValueError) as unread:
        print(f"reading the runs behind the failed checks of {repo}: {unread}", file=sys.stderr)
        return []
    ours = {str(run["id"]) for run in found if run.get("path") == DEPENDABOT_RUN}
    return [c for c in checks if (match := RUN_ID.search(c.get("details_url") or "")) and match[1] in ours]


def _paths(compared: dict[str, Any]) -> list[str] | None:
    """The files a compare lists, a rename as both its names. None where it lists none, or as many as GitHub ever gives, so may be cut short."""
    files = compared.get("files")
    return None if files is None or len(files) >= 300 else [path for f in files for path in (f["filename"], f.get("previous_filename")) if path]


def _checks(pr: dict[str, Any]) -> list[dict[str, str]]:
    return [{"name": c.get("name") or c.get("context", ""), "state": (c.get("conclusion") or c.get("status") or "") if c.get("__typename") == "CheckRun" else c.get("state", ""), "link": c.get("detailsUrl") or c.get("targetUrl") or ""} for c in pr["statusCheckRollup"] or []]


def owner_repo(url: str) -> str:
    return "/".join(url.rstrip("/").split("/")[-4:-2])


def _health(pr: dict[str, Any]) -> dict[str, Any]:
    return {"state": pr["state"], "draft": pr["isDraft"], "mergeable": pr.get("mergeable") or "UNKNOWN", "head": pr["headRefOid"], "checks": _checks(pr)}


def _rollup(pr: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The checks in a PR that HEALTH read. None where they run past one page, so `gh pr view` has to read them all."""
    commits = pr["commits"]["nodes"]
    rollup = commits[-1]["commit"]["statusCheckRollup"] if commits else None
    if not rollup:
        return []
    return None if rollup["contexts"]["pageInfo"]["hasNextPage"] else rollup["contexts"]["nodes"]


def _finished(checks: list[dict[str, Any]]) -> float:
    """When the last of the checks finished, or 0 where GitHub gives no time."""
    return max((stamp(at) for c in checks if (at := c.get("completedAt") or c.get("startedAt") or c.get("createdAt"))), default=0.0)


def _approved(pr: dict[str, Any]) -> list[str]:
    return [who for who, review in prs.latest_reviews(pr).items() if review["state"] == "APPROVED"]


def _key(read: str, *args: Any) -> tuple[str, ...]:
    return (read, *map(repr, args))


def claude_reply(out: str, err: str, model: str) -> dict[str, Any]:
    """What `claude -p --output-format json` said, with what it used. A call that failed raises."""
    try:
        found = json.loads(out)
    except ValueError as bad:
        raise ToolError(f"claude failed: {err.strip() or bad}") from bad
    if found.get("is_error"):
        said = str(found.get("result", ""))
        limit = LIMIT_HIT.search(said)
        if limit and (resets := reset_time(limit, time.time())) is not None and within(resets, time.time(), LENGTHS[HIT[limit["limit"]]]):
            raise UsageLimit(f"claude failed: {said}", resets)
        raise ToolError(f"claude failed: {said}")
    usage = found["usage"]
    return {
        "result": found["result"],
        "model": next(iter(found.get("modelUsage", {})), model),
        "models": list(found.get("modelUsage", {})),
        "turns": found.get("num_turns", 1),
        "tokens_in": sum(usage.get(f, 0) for f in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
        "tokens_out": usage.get("output_tokens", 0),
        "minutes": round(found.get("duration_ms", 0) / 60000, 1),
        "usd": found.get("total_cost_usd"),
    }


# What git, GitHub and Claude Code write in a revert by themselves, which gives no reason.
STOCK = re.compile(
    r'^(?:\* )?Revert ".*"(?: \(#\d+\))*$|^This reverts commit [0-9a-f]+(?:, reversing\nchanges made to [0-9a-f]+)?\.?$'
    r"|^Reverts \S+#\d+$|^Merge pull request #\d+ from \S+$|^(?:\* )?Merge (?:remote-tracking )?branch '.*$"
    r"|^[\w-]+-[Bb]y: .*$|^Claude-Session: \S+$|^[^\w\n]*Generated with \[Claude Code\]\(\S+\)$|^-{3,}$",
    re.MULTILINE,
)


def revert_reason(message: str) -> str:
    """The revert's own words, or nothing."""
    return STOCK.sub("", message.replace("\r\n", "\n")).strip()


def fix_reason(fix: dict[str, Any]) -> str:
    """The fixing PR's title and description."""
    return f"{fix['title']}\n\n{fix['body']}".strip()


class CommitRefused(ToolError):
    """The repo's own commit checks said no. Their output says why."""

    reason_code = "failed"


class HeadMoved(ToolError):
    """The PR has commits you weren't shown when you approved its merge."""

    SAID = re.compile(r"#\d+ changed since you approved it: it's at (\w+) now")  # the board reads the new head back from the command's output

    def __init__(self, url: str, approved: str, head: str) -> None:
        super().__init__(f"#{url.rstrip('/').rsplit('/', 1)[-1]} changed since you approved it: it's at {head} now, not {approved[:7]}.")
        self.url, self.approved, self.head = url, approved, head


class Uncompared(ToolError):
    """git couldn't compare the files of an update with a clean merge, so it's neither taken nor refused."""


class MergeConflict(ToolError):
    """GitHub couldn't merge the base into the PR's branch."""


class Shadowed(ToolError):
    """The clone has a tag or a local branch that git reads in place of a branch on origin."""

    reason_code = "changed"


class UsageLimit(ToolError):
    """`claude -p` was refused by the 5h or weekly limit. It gives up until `resets`."""

    def __init__(self, message: str, resets: float) -> None:
        super().__init__(message)
        self.resets = resets


class Conflict(ToolError):
    """A branch couldn't move onto the one below it without a person's or an agent's call."""

    reason_code = "conflict"


class Lost(NamedTuple):
    """A commit whose change a push would remove, theirs or one that can hold work of theirs, and the command that puts it back."""

    commit: str
    author: str
    back: str


def slug(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")


def looks_secret(path: str) -> bool:
    name = path.rsplit("/", 1)[-1].lower()
    if name == ".env" or name.startswith(".env."):
        return not name.endswith(ENV_EXAMPLES)
    return name.endswith(".pem") or (name.startswith("id_") and "." not in name)


def sets_rules(path: str) -> bool:
    *folders, name = path.lower().split("/")
    return name in RULE_FILES or bool(RULE_FOLDERS & set(folders))


def sets_checks(path: str) -> bool:
    low = path.lower()
    name = low.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in CHECK_FILES) or any(f"/{folder}" in f"/{low}" for folder in CHECK_FOLDERS)


def _check_sections(name: str, text: str) -> dict[str, Any]:
    """The check sections a pyproject.toml or setup.cfg holds. One that isn't there is left out, so an empty one still differs."""
    if name == "pyproject.toml":
        tool = tomllib.loads(text).get("tool", {})
        if not isinstance(tool, dict):
            raise ValueError("tool isn't a table")
        return {section: tool[section] for section in PYPROJECT_CHECKS if section in tool}
    parsed = configparser.ConfigParser(interpolation=None, strict=False)
    parsed.read_string(text)
    return {section: dict(parsed[section]) for section in parsed.sections() if section in SETUP_CHECKS or section.startswith(SETUP_CHECK_STARTS)}


def sections_differ(name: str, before: str | None, after: str | None) -> bool:
    """Whether a check section differs between two copies of a sectioned file, where None is no file. A copy that won't parse counts, which is the safe way to be wrong."""
    try:
        return _check_sections(name, before or "") != _check_sections(name, after or "")
    except (ValueError, configparser.Error):  # a TOML error is a ValueError
        return True


def script(command: str | list[str]) -> str:
    """A command as one shell script. A list runs every step, so one report shows every failure, not only the first."""
    if isinstance(command, str):
        return command
    lines = ["failed="]
    for step in command:
        quoted = shlex.quote(step)
        lines += [f"printf '$ %s\\n' {quoted}", f"sh -c {quoted}; code=$?", f'[ $code = 0 ] || failed="$failed\n  "{quoted}" (exit $code)"']
    return "\n".join([*lines, '[ -z "$failed" ] || { printf \'Failed:%s\\n\' "$failed"; exit 1; }'])


def _names(work: Path, *args: str, env: dict[str, str] | None = None) -> list[str]:
    """Paths from git, each as it is, however odd its name."""
    done = subprocess.run(["git", args[0], "-z", *args[1:]], cwd=work, capture_output=True, env=env)
    if done.returncode != 0:
        raise ToolError(f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()}")
    # git log can put a newline between one commit's names and the next.
    return [name for part in os.fsdecode(done.stdout).split("\0") if (name := part.lstrip("\n"))]


def _unquoted(path: str) -> str:
    """The path itself, where git put an odd name in its C quoting."""
    return os.fsdecode(os.fsencode(path[1:-1]).decode("unicode_escape").encode("latin-1")) if path.startswith('"') else path


def _strays(work: Path, tree: str, paths: list[str]) -> list[tuple[str, str]]:
    """Which of these paths differ on disk from what the tree holds there. What's on disk is written to git, so `git cat-file -p` can give it back."""
    held = {}
    for entry in _names(work, "ls-tree", "-r", tree):
        facts, _, path = entry.partition("\t")
        mode, _, blob = facts.split()
        held[path] = (mode, blob)
    found = []
    for name in paths:
        mode, blob = held.get(name, ("", ""))
        if mode == "160000":  # a submodule, which the proof doesn't write into
            continue
        path = work / name
        now, raw = "", None
        if os.path.islink(path):
            raw = ["--stdin"]
        elif os.path.isfile(path):
            raw = ["--", name]
        if raw:
            stdin = os.fsencode(os.readlink(path)) if raw == ["--stdin"] else None
            done = subprocess.run(["git", "hash-object", "-w", "--no-filters", *raw], cwd=work, input=stdin, capture_output=True)
            now = done.stdout.decode().strip()  # empty where the file can't be read, which still counts as differing
            if now and now != blob and raw != ["--stdin"]:  # line endings and the like, which git converts as it takes a file in
                if subprocess.run(["git", "hash-object", "--", name], cwd=work, capture_output=True).stdout.decode().strip() == blob:
                    continue
        if (raw or blob) and (not now or now != blob):
            found.append((name, now))
    return found


def _session_records() -> Path:
    return gh_login.session_records(state_root())


def marked(entries: list[str]) -> list[str]:
    """The files in these lines of `git ls-files -v` that are marked assume-unchanged or skip-worktree."""
    return [line[2:] for line in entries if line[0].islower() or line[0] == "S"]


def skipped_edits(work: Path) -> list[str]:
    """Marked files that differ on disk from the index, which `git status` leaves out. One not on disk has nothing to lose."""
    names = [name for name in marked(_names(work, "ls-files", "-v")) if os.path.lexists(work / name)]
    if not names:
        return []
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy2(work / run("git", "rev-parse", "--git-path", "index", cwd=work).strip(), f"{folder}/index")  # copy2 keeps its time, which git goes by to spot a rewrite within the same second
        index = {**os.environ, "GIT_INDEX_FILE": f"{folder}/index"}
        for flag in ("--no-assume-unchanged", "--no-skip-worktree"):
            done = subprocess.run(["git", "update-index", flag, "-z", "--stdin"], cwd=work, input=b"".join(os.fsencode(name) + b"\0" for name in names), capture_output=True, env=index)
            if done.returncode != 0:
                raise ToolError(f"git update-index failed: {done.stderr.decode(errors='replace').strip()}")
        return sorted(set(names) & set(_names(work, "diff", "--name-only", env=index)))


def submodules(work: Path) -> list[str]:
    """The folder of each submodule in the index."""
    return [entry.split("\t", 1)[1] for entry in _names(work, "ls-files", "-s") if entry.startswith("160000 ")]


def _log_rows(work: Path, fields: str, *args: str) -> list[tuple[str, ...]]:
    """The fields of each commit in git's log. Split on NUL alone, which no commit can hold, so no name or title can forge one."""
    names = fields.split()
    done = subprocess.run(["git", "log", "-z", "--no-show-signature", f"--format={'%x00'.join(names)}", *args, "--"], cwd=work, capture_output=True)
    if done.returncode != 0:
        raise ToolError(f"git log failed: {done.stderr.decode(errors='replace').strip()}")
    return list(zip(*[iter(os.fsdecode(done.stdout).split("\0")[:-1])] * len(names), strict=True))


def _commits(work: Path, names: list[str]) -> list[str]:
    """Those of these names that git has a commit for."""
    return [name for name in names if name and subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}"], cwd=work, capture_output=True).returncode == 0]


def _replayed(work: Path, heads: list[tuple[str, ...]], moves: list[tuple[str, ...]], known: list[str]) -> list[tuple[list[str], list[str]]]:
    """The copies made in this worktree and what they were made from, by the logs of HEAD and the branch, the oldest first. Those git can't tell apart share a row: docs/reference/safety.md."""

    def named(state: str, *without: str) -> dict[tuple[str, ...], list[str]]:
        found: dict[tuple[str, ...], list[str]] = {}
        for sha, *name in _log_rows(work, "%H %an %ae %at %s", "--reverse", "--topo-order", "--no-merges", state, "--not", *without, *known):
            found.setdefault(tuple(name), []).append(sha)
        return found

    moved = {(before[0], after[0]) for after, before in zip(moves, moves[1:]) if REBASE_TURN.match(after[1])}
    made: list[tuple[list[str], list[str]]] = []
    was, start = "", ("", "")
    for sha, said, *_ in reversed(heads):
        if turn := REBASE_TURN.match(said):
            if turn[1] == "finish" and (start[0], sha) in moved:  # or it rebased a branch HEAD wasn't on
                before, after = named(*start, sha), named(sha, *start)  # a commit on both sides is no copy
                # One copy short, and any of them could be the one that was skipped.
                made += [(copies, before[name]) for name, copies in after.items() if len(copies) == len(before.get(name, []))]
            start = (was, sha) if turn[1] == "start" else ("", "")
        elif said.startswith("commit (amend):") and was != sha:
            made.append(([sha], [was]))
        elif said.startswith(("cherry-pick:", "commit (cherry-pick):")) and WRITTEN.match(said):
            if source := COPIED_FROM.findall(_log_rows(work, "%B", "-1", sha)[0][0]):
                made.append(([sha], source[-1:]))
        was = sha
    return made


def _numstat(work: Path, *revisions: str) -> list[tuple[str, int | None, int | None]]:
    done = subprocess.run(["git", "diff", "--numstat", "-z", "--no-renames", *revisions, "--"], cwd=work, capture_output=True)
    if done.returncode != 0:
        raise ToolError(f"git diff failed: {done.stderr.decode(errors='replace').strip()}")
    rows = (record.split("\t", 2) for record in os.fsdecode(done.stdout).split("\0") if record)
    return [(path, None if added == "-" else int(added), None if deleted == "-" else int(deleted)) for added, deleted, path in rows]


def _from_merge(work: Path, path: str) -> bool:
    """Whether a merge in progress brings this very file, which makes it the other side's and not an agent's."""
    ids = [subprocess.run(["git", "rev-parse", "--quiet", "--verify", f"{ref}:{path}"], cwd=work, capture_output=True, text=True).stdout.strip() for ref in ("MERGE_HEAD", "")]
    return bool(ids[0]) and ids[0] == ids[1]


def _leaks(work: Path, *args: str) -> list[tuple[str, int, str]]:
    """The path, line number and text of each added line that looks like a secret, from a git diff or log. In a merge's combined diff a line counts only where no parent has it. Binary files have no lines."""
    command = ["git", "-c", "core.quotePath=true", args[0], "-p", "-U0", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "--src-prefix=a/", "--dst-prefix=b/", *args[1:]]
    done = subprocess.run(command, cwd=work, capture_output=True)
    if done.returncode != 0:
        raise ToolError(f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()}")
    found, path, parents, number = [], "", 0, 0
    for line in done.stdout.decode(errors="replace").split("\n"):
        if line.startswith("diff "):
            parents = 0  # in a file's header, up to its first hunk
        elif hunk := re.match(r"(@{2,}) [^@]*\+(\d+)", line):
            parents, number = len(hunk[1]) - 1, int(hunk[2])
        elif not parents:
            if line.startswith("+++ "):
                path = line[4:].rstrip("\t")
                path = _unquoted(path).removeprefix("b/")
        elif line.startswith(("+", " ")) and "-" not in line[:parents]:
            if line[:parents] == "+" * parents and leaks.kind_of(line[parents:]):
                found.append((path, number, line[parents:]))
            number += 1
    return found


def claude_settings() -> dict[str, Any]:
    path = Path(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude")).expanduser() / "settings.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def permission_mode() -> str:
    """Yours, from your own Claude settings. A repo's own default, such as plan, would stop an agent nobody is watching."""
    return claude_settings().get("permissions", {}).get("defaultMode") or "default"


def _spellings(path: Path) -> list[str]:
    """A path as a command might write it."""
    home = Path.home()
    return [str(path), *(f"{start}/{path.relative_to(home)}" for start in ("~", "$HOME") if path.is_relative_to(home))]


def _bash_writes(target: str, folder: bool) -> list[str]:
    """The usual ways a command writes to a file, or under a folder. A copy out of the folder counts too when a flag comes before the source, as a rule can't tell which argument is the target."""
    under = f"{target}/" if folder else target
    quotes = ("", '"', "'")
    return [
        *(f"Bash(*>{space}{quote}{under}*)" for space in ("", " ") for quote in quotes),
        *(f"Bash({verb} *{under}*)" for verb in ("tee", "mv", "rm", "truncate")),
        *(f"Bash({verb}{under}*)" for verb in ("sed -i*", "sed * -i*")),
        *(f"Bash(dd *of={quote}{under}*)" for quote in quotes),
        *(f"Bash({verb} * {quote}{under}{'*' if folder else quote})" for verb in ("cp", "rsync", "ln", "install") for quote in quotes),
        # The folder named without its slash.
        *(f"Bash({verb} *{target}{end})" for verb in ("rm", "mv", "cp *", "rsync *", "ln *") if folder for end in ("", '"')),
        *([f"Bash(mv *{target} *)"] if folder else []),  # as what's moved
    ]


CHECK_MARKS = ("--check-", "--rev-")  # in the name of the run folder of a second check and of a second AI review
CHECK_VERBS = ("tee", "mv", "rm", "truncate", "dd", "cp", "rsync", "ln", "install")


def _check_bash(name: str) -> list[str]:
    """Few and loose, as auto mode limits the size of the rules: features/second_check.md."""
    return [f"Bash(*>*{name}*)", *(f"Bash({verb} *{name}*)" for verb in CHECK_VERBS), *(f"Bash({verb}*{name}*)" for verb in ("sed -i*", "sed * -i*"))]


class RunFolder(NamedTuple):
    """An agent's own run folder. The Run record says who checks, as a key or a repo name can hold a mark."""
    path: Path
    checker: bool = False
    check: str = ""  # the folder name of this run's own second check


def _checks_over(state: Path) -> set[str]:
    """The run folders, by name, of the checks and reviews that have ended and whose PR has merged or closed. Read from the run records alone, and one that can't be read frees no folder."""
    runs = {}
    for path in state.glob("runs/*.json"):
        with contextlib.suppress(OSError, ValueError, TypeError, AttributeError, UnknownFormat):
            runs[path.stem] = run_from(path.read_text(encoding="utf-8"), path)
    over = {name: run for name, run in runs.items() if run.merged_by or run.landed in ("merged", "closed")}
    prs_over = {run.pr for run in over.values() if run.pr}
    # `landed` is `reviewed` as a check ends, with its PR still open, so the run it read says what became of that.
    return {name for name, run in runs.items() if run.landed and (f"{run.repo}--{run.check_of}" in over if run.check_of else run.pr in prs_over)}


def _short_paths(folder: Path) -> list[str]:
    """Any command that gives a folder by a path from the home folder, or by a relative one from any folder above it."""
    home = Path.home()
    starts = ("~", "$HOME", "${HOME}", '$HOME"', '${HOME}"') if folder.is_relative_to(home) else ()
    return [
        *(f"Bash(*{start}/{folder.relative_to(home)}*)" for start in starts),
        *(f"Bash(*{before}{folder.relative_to(above)}*)" for above in folder.parents for before in ("./", " ", ">", "=", '"', "'")),
    ]


def _folder_rules(folder: Path, own: Path) -> list[str]:
    """One run folder, by name, for an agent whose own is `own`. Where that name ends the agent's own or is the same in another state folder, the rules say where it starts."""
    under, starts, short = f"/{folder.name}/", [" *"], []
    if folder.name == own.name:
        under, starts, short = f"{folder}/", [f" *{folder.parent}/"], _short_paths(folder)
    elif own.name.endswith(folder.name):
        starts = ["*/", "* ", '*"', "*'"]
    return [
        f"Edit(/{folder}/**)",
        *_check_bash(under),
        *short,
        *(f"Bash({verb}{start}{folder.name}{end})" for verb in ("rm", "mv") for start in starts for end in ("", '"', "'", " *")),
    ]


def _check_rules(states: list[Path], mine: RunFolder | None) -> list[str]:
    """Keeps all but the checker out of the folder of a check. A deny beats every allow, so an agent whose own folder the glob takes in gets each folder still in use by name instead: features/second_check.md."""
    if mine is None or not any(mark in mine.path.name for mark in CHECK_MARKS):
        return [*(f"Edit(/{state}/runs/*{mark}*/**)" for state in states for mark in CHECK_MARKS), *(rule for mark in CHECK_MARKS for rule in _check_bash(mark))]
    own = Path(os.path.abspath(mine.path))
    others = []
    for state in states:
        over = _checks_over(state)
        others += [folder for mark in CHECK_MARKS for folder in state.glob(f"runs/*{mark}*") if folder.is_dir() and folder != own and folder.name not in over]
    if not mine.checker and mine.check:  # its own check, which starts later
        others += [state / "runs" / mine.check for state in states]
    return [rule for folder in others for rule in _folder_rules(folder, own)]


def _widest(paths: list[Path]) -> list[Path]:
    """The paths less each one that another takes in with a *, as in a Bash rule, where a * crosses /."""
    return [path for path in paths if not any(wide != path and _glob(str(wide), str(path)) for wide in paths)]


def _state_bash(path: Path, folder: bool, checks: Path | None) -> list[str]:
    """The Bash rules on one folder or file of workshop. One under `checks`, the live checks outside this one, gets the few loose rules, as an agent in there gets rules on two states and on every other check: features/second_check.md."""
    if checks and path.is_relative_to(checks):
        return _check_bash(str(path.relative_to(checks.parent)))
    return [rule for spelled in _spellings(path) for rule in _bash_writes(spelled, folder)]


def own_folder_rules(work: Path | None = None, whole_state: bool = False, run_folder: RunFolder | None = None, lead: bool = False) -> list[str]:
    """Keeps an agent from writing what workshop decides from: your config, and its state but for the run folders.

    A deny beats every allow, so the state folder is never denied whole: each rule names what it holds beside the run folders. A live check's workshop also keeps the denies of the one outside it. `whole_state` denies the state folder, for a session with no run folder. `run_folder` is the agent's own, which decides what it may write of a check. Only the Principal, `lead`, may write its own handover, and only the leads may write any: the next chat does what one says.
    """
    from . import suite, work_item_copy  # here, as they import this file

    outer = os.environ.get(livecheck.OUTER_CONFIG), os.environ.get(livecheck.OUTER_STATE)
    homes = [(config_path(), state_root())] + ([(Path(outer[0]), Path(outer[1]))] if all(outer) else [])
    folders, files, states, moves, checks = [suite.line_root()], [], [], [], None
    for seen, (config, state) in enumerate(homes):
        state = Path(os.path.abspath(state))
        keep = [state, Path.home(), *([work] if work else [])]
        for number, found in enumerate(config_folders() if not seen else [Path(config).parent]):
            folder = Path(os.path.abspath(found))
            if not any(kept.is_relative_to(folder) for kept in keep):
                folders.append(folder)
            elif not number:  # config.toml sits in a folder that holds more than your settings
                files.append(Path(os.path.abspath(config)))
        folders += [state / "agent-settings", state / "lead", state / workstreams.FOLDER]
        files.append(state / "events.jsonl")
        if not seen:
            folders.append(state / "live-checks")
        else:  # the runs inside a check live under live-checks, so only its own files are denied
            checks = state / "live-checks"
            here = Path(os.path.abspath(state_root())).parent.parent
            files += [here / name for name in livecheck.GUARDED] + [state / "live-checks" / "*" / name for name in livecheck.GUARDED]
            other = state / "live-checks" / "*" / "state" / "workshop"  # the state of every check, which a check beside this one must not edit
            folders += [other / "agent-settings", other / "lead", other / workstreams.FOLDER]
            files += [other / "events.jsonl", other / "lock"]
            states.append(other)
            moves += [state / "live-checks", state / "live-checks" / "*"]  # a check folder moved out is under no deny, so it can't be moved or removed
        states.append(state)
        folders += [state] if whole_state else []
    folders = [f for f in dict.fromkeys(folders) if not any(f != other and f.is_relative_to(other) for other in folders)]
    return list(dict.fromkeys([
        *(f"Edit(/{folder}/**)" for folder in folders),
        *(f"Edit(/{file})" for file in files),
        # Edit only, as a Bash rule's * crosses /, so these would take in the run folders.
        *(f"Edit(/{state}/{name})" for state in states for name in ("*.json", "*.jsonl", "lock", "runs/*.json", f"{etags.FOLDER}/**", f"runs/*/{work_item_copy.FILE}")),
        # Any command that names a saved answer or a copy of a work item, however the path starts. Short, as auto mode limits the size of the rules.
        *(f"Bash(*workshop/{name})" for name in (f"{etags.FOLDER}/*", etags.FOLDER, f"{etags.FOLDER} *", f"runs/*/{work_item_copy.FILE}*")),
        *_check_bash("workshop/audit.json"),  # the decision log and its record in one, and few for the same reason
        *(rule for folder in _widest(folders) for rule in _state_bash(folder, True, checks)),
        *(rule for file in _widest(files) for rule in _state_bash(file, False, checks)),
        *(f"Bash({verb} *{spelled}{end})" for state in _widest([*states, *moves]) for spelled in _spellings(state) for verb in ("rm", "mv") for end in ("", "/", " *", "/ *")),
        *_check_rules(states, run_folder),
        *([] if lead else _handover_rules(handover() if whole_state else handover().parent)),
    ]))


def _handover_rules(kept: Path) -> list[str]:
    """No writes to the Principal's handover, or to the folder of them all. With the first, none that names the folder alone, as a copy into it can bring a `lead.md`."""
    if not kept.suffix:
        return [f"Edit(/{kept / '**'})", *_check_bash(kept.name)]
    folder = kept.parent.name
    return [
        f"Edit(/{kept})",
        *_check_bash(f"{folder}/{kept.name}"),
        f"Bash(rm *{folder}*)",  # whole, as no rule can tell `/*` from the name of one file
        *(f"Bash({verb} *{folder}{slash}{end})" for verb in ("mv", "cp", "rsync", "ln", "install") for slash in ("", "/", "/.") for end in ("", '"', "'", " *", '" *', "' *")),
    ]


HERDR_DRIVES = ("pane run *", "pane send*", "agent prompt *")  # each types into another agent's pane, which runs as the person

KEPT_DRIVES = ("agent send-keys", "agent start", "terminal session control")  # a run agent keeps the plain form
FLAGGED_DRIVES = ("pane run", "pane send", "agent prompt", *KEPT_DRIVES)  # refused with a flag before any of their words
BUILD_DRIVES = ("agent start", "agent prompt")  # how a Lead sends a change on


APPLY_RULES = tuple(f"Bash({wrap}{name} {command}*)" for command in ("apply-edit", "question-guard") for name in ("workshop", "workshop.__main__") for wrap in WORKSHOP_WRAPS)  # for the Principal, where no setting lifts them


def _unmarked() -> dict[str, tuple[str, ...]]:
    """Each feature command that isn't marked as reading and has no rule of its own, with the ways one can end."""
    try:
        added = features.gather("COMMANDS", {}, "")
    except ToolError:
        return {}  # docs/reference/safety.md: no feature command runs then, and raising would refuse every Bash call that names workshop
    return {name: ("", " *", "'*", '"*', ">*", "<*", "&*", "\t*") for name, one in added.items() if not one.reads and name not in ACTING}


def behind_suite(rules: Iterable[str]) -> list[str]:
    """Deny rules, and a form behind `workshop suite` for each on `uv run` or `uvx`, two starts it accepts that run any program. One form for both, as auto mode limits the size of the rules."""
    rules = list(rules)
    return list(dict.fromkeys([*rules, *(f"Bash(*workshop suite *uv*{rule.partition('*')[2]}" for rule in rules if rule.startswith(("Bash(uv run *", "Bash(uvx *")))]))


def acting_rules(grant: Iterable[str] = (), spared: tuple[str, ...] = (), scans: bool = True) -> list[str]:
    """The deny rules on the commands that act for the person, less those of the commands in `grant`, and on the herdr commands that type into a pane, as written plain or with a flag. `spared` lifts the plain form only."""
    trailing = [f"{words}* --session{end}*" for words in dict.fromkeys((*KEPT_DRIVES, *spared)) for end in (" ", "=")]  # herdr reads --session after them too
    return [f"Bash({wrap}workshop {name}{tail})" for name, tails in (ACTING | (_unmarked() if scans else {})).items() if name not in grant for tail in ([tails] if isinstance(tails, str) else tails) for wrap in WORKSHOP_WRAPS] + [f"Bash({wrap}herdr {drive})" for drive in (*(d for d in HERDR_DRIVES if d.removesuffix(" *") not in spared), *_flagged(FLAGGED_DRIVES), *trailing) for wrap in WORKSHOP_WRAPS]


def _flagged(drives: Iterable[str]) -> list[str]:
    """Each command with a flag before at least one of its words."""
    return ["".join(gap + word for gap, word in zip(gaps, words)).lstrip() + "*" for words in map(str.split, drives) for gaps in product((" ", " -* "), repeat=len(words)) if " -* " in gaps]


def _spacings(command: str) -> tuple[str, ...]:
    """The command as typed, then with single spaces, then with its joined lines as one too. The second keeps the line breaks, as a comment that ends in a backslash joins nothing."""
    return command, re.sub(r"[ \t]+", " ", command), spacing.fold(command)


def refuses_acting(command: str, grant: Iterable[str] = ()) -> bool:
    """Whether a Bash command, or any part of a compound one, matches an acting rule that `grant` doesn't lift. A * takes any text."""
    forms = [*_spacings(command), *(map(spacing.fold, spacing.commands(command)) if "\\\n" in command else ())]
    split = (part.strip() for form in forms for part in [*_parts(form), *re.split(r"[&|;()\n]", form)])  # docs/reference/safety.md: both splits, as the finer one cuts through quotes
    parts = {part for part in split if "workshop" in part or "herdr" in part}  # every acting rule names one
    patterns = [rule[len("Bash("):-1] for rule in behind_suite(rule for rule in acting_rules(grant, scans="workshop" in command) if not any(phrase in rule for phrase in AGENT_ALLOW))]
    return any(_glob(pattern, part) for pattern in patterns for part in parts)


def refuses_words(words: list[str], grant: Iterable[str] = ()) -> bool:
    """Whether `workshop` with these words acts for the person in a way `grant` doesn't lift. Matched whole, so a `;` in an argument starts no other command."""
    line = " ".join(["workshop", *words])
    if words[0] == "reset-auto":
        rules = [RESET_RULE.format("workshop")]
    else:
        rules = acting_rules(grant, scans=words[0] != "update")  # docs/reference/commands.md: `update` loads no feature file
    plain = [rule for rule in rules if rule.startswith(("Bash(workshop ", "Bash(*workshop "))]  # a wrapped form would match the words of an argument
    return any(_glob(rule[len("Bash("):-1], line) for rule in plain if not any(phrase in rule for phrase in AGENT_ALLOW))


def _parts(command: str) -> list[str]:
    return [part.strip() for part in re.split(r"&&|\|\||;|\||\n", command)]


# How the person is told of each kind in `transcripts.DENIALS`.
DENIED_BY = {"bash_rule": "a deny rule on a Bash command", "tool_rule": "a deny rule on a tool", "path_rule": "a deny rule on a path", "auto_mode": "the check of auto mode", "safety_check": "the built-in safety check of Claude Code", "guard": "the acting guard of workshop"}


def denied_label(tool: str, kind: str, command: str, rules: list[str]) -> str:
    """A denied call as its program and rule. Nothing else of the command goes in: the program is named only where the rule that matched names it too. Claude Code doesn't write which rule it was, so it is matched here."""
    if tool != "Bash":
        return f"`{tool}`, denied by {DENIED_BY[kind]}"
    parts = (part for form in reversed(_spacings(command)) for part in _parts(form))
    for part in parts if kind in ("bash_rule", "guard") else ():
        bare = re.sub(r"""^(?:\w+=(?:'[^']*'|"[^"]*"|\S*)\s+)+""", "", part)
        for rule in rules:
            pattern = re.sub(r":\*$", "*", rule[len("Bash("):-1])
            if rule.startswith("Bash(") and any(_glob(one, text) for one in (pattern, *spacing.patterns(rule)) for text in (part, bare)):
                name = next(iter(bare.split()), "").rsplit("/", 1)[-1]
                named = re.fullmatch(r"[\w.+-]+", name) and re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", pattern)
                shown = rule.replace(f"/{Path.home()}", "~").replace(str(Path.home()), "~")
                who = f"`{name}`" if named else "a program that can't be told"
                return f"{who}, denied by `{shown}`"
    return f"a Bash command, denied by {DENIED_BY[kind]}"


# Besides the writes in DENY and ISSUE_WRITES.
GH_READ_ONLY = {
    "pr": ("create", "new", "edit", "ready", "update-branch", "reopen", "revert", "lock", "unlock"),
    "issue": ("reopen", "transfer", "lock", "unlock", "pin", "unpin", "develop"),
    "stack": ("merge", "submit", "push", "sync", "link", "unstack", "delete", "alias"),
    "release": ("create", "new", "edit", "upload", "delete-asset"),
    "run": ("cancel", "rerun", "delete"),
    "workflow": ("run", "enable", "disable"),
    "secret": ("set", "delete", "remove"),
    "variable": ("set", "delete", "remove"),
    "label": ("create", "edit", "delete", "clone"),
    "repo": ("create", "new", "edit", "rename", "archive", "unarchive", "sync", "fork"),
    "project": ("close", "copy", "create", "delete", "edit", "field-create", "field-delete", "item-add", "item-archive", "item-create", "item-delete", "item-edit", "link", "mark-template", "unlink"),
    "discussion": ("create", "comment", "edit"),
    "auth": ("login", "logout", "refresh", "setup-git", "switch", "token"),
    "repo deploy-key": ("add", "delete"),
    "repo autolink": ("create", "new", "delete"),
    "issue artifact": ("create", "new", "edit", "delete"),
    "event subscription": ("create", "delete"),
}


# Refused whole, as a Lead needs no read from them. `gh`'s own aliases are spelled out, as the rules match text.
GH_NOUNS = ("agent", "agents", "agent-task", "agent-tasks", "alias", "cache", "codespace", "cs", "config", "copilot", "ext", "extension", "extensions", "gist", "gpg-key", "skill", "skills", "ssh-key")


def _gh_writes() -> list[str]:
    """Each refused `gh` write, as its noun and verb."""
    denied = [rule[len("Bash(gh "):-len(" *)")] for rule in (*DENY, *ISSUE_WRITES) if rule.startswith("Bash(gh ") and not rule.startswith("Bash(gh api ")]
    return [*(f"{noun} {verb}" for noun, verbs in GH_READ_ONLY.items() for verb in verbs), *denied]


def _gh_rules() -> list[str]:
    """The `gh` nouns refused whole, and these and every refused write with a repo flag, which `gh` takes before the noun or the verb."""
    writes = [*_gh_writes(), *GH_NOUNS]
    # Bare or then a space, as a * straight after `merge` would take in `--json mergeable`.
    return [f"Bash(gh {command}{end})" for command in (*GH_NOUNS, *(p.removesuffix("*") for p in _flagged(writes))) for end in ("", " *")]


SUITE_GH = "*workshop suite *gh *"


def no_write_rules() -> list[str]:
    """Every push, every `gh` write and all of `gh` behind a full path, a shell, env or `workshop suite`, on top of what each agent is refused: what a second check and a Lead get."""
    return [
        *(f"Bash(gh {noun} {verb}*)" for noun, verbs in GH_READ_ONLY.items() for verb in verbs),
        *_gh_rules(),
        "Bash(gh -* api *)",  # the `gh api` rules in DENY need `api` straight after `gh`
        *GH_WHOLE,
        f"Bash({SUITE_GH})",
        *(f"Bash({start}push*)" for start in ("git ", "git -* ", GIT_PATH, *GIT_SHELLS, "env *git *")),
    ]


def read_only_rules() -> list[str]:
    """What a Lead is refused. It may still start a run, start and prompt a build agent, and wait for what needs it."""
    return [
        *acting_rules(("start", "wait"), BUILD_DRIVES),
        *(f"Bash({wrap}{command}*)" for command in ("workshop follow-up ", "workshop tick", "workshop advance", *(f"workshop {name}" for name in ("ci", "size", "sample", "refresh", "doctor", "lead", "pr-context", "open-board", "session-token", "stats* --share")), "herdr agent send-keys", "herdr terminal session control") for wrap in WORKSHOP_WRAPS),
        *no_write_rules(),
        *(f"Bash(gh{middle}*)" for middle in ("* --show-token", *(m for flag in ("-t", "-at", "-aa", "-ah") for m in (f" auth* {flag}", f" {flag}", f" -* {flag}* auth", f" -* auth* {flag}")), "* auth* git-credential")),  # each prints the token, and gh takes a flag before `auth` too
    ]


def _base_pushes(bases: Iterable[str]) -> list[str]:
    plain = [*(f"git {options}push *" for options in GIT_OPTIONS), f"{GIT_PATH}push*"]
    shells = [f"{shell}push*" for shell in GIT_SHELLS]
    return [
        f"Bash({before}{start}{base}{end})"
        for before in (*plain, *shells) for base in dict.fromkeys(filter(None, bases)) for start in BASE_STARTS for end in BASE_ENDS
        # Only a shell's quote closes straight after a bare base. Elsewhere it ends a commit message.
        if before in shells or not (start == " " and end in ('"*', "'*"))
    ]


def agent_settings(work: Path | None = None, servers: list[str] | None = None, base: str = "", issues: bool = True, prepare: bool = True, acting: bool = True, grant: Iterable[str] = (), changes_nothing: bool = False, kills: bool = True, bases: bool = True, run_folder: RunFolder | None = None, lead: bool = False) -> dict[str, Any]:
    """What every agent starts with: the deny list, and no MCP server its step didn't name. A wide kill is refused unless `kills` is false. Opening or editing an issue is refused unless `issues` is false, `workshop prepare` unless `prepare` is, and a command that acts for the person unless `acting` is, or its step names it in `grant`. `changes_nothing` adds the rules of a Lead. A push to `base` or to any of BASES is refused, the latter unless `bases` is false."""
    edits = ["Edit(~/.claude/settings*.json)", *([f"Edit(/{work}/.claude/settings*.json)"] if work else [])]
    # Clearing a revert and rating a work item are yours alone. Outside DENY, as an earlier agent's file is recognised by holding all of that.
    resets = [
        *(RESET_RULE.format(name) for name in ("workshop", "workshop.__main__")),  # any wording, though a grep that names it is refused too
        *(f"Bash({wrap}{name} prepare*)" for name in ("workshop", "workshop.__main__") for wrap in WORKSHOP_WRAPS if prepare),  # a first warning: acting.py refuses the command itself
    ]
    # A deny can't be lifted by a settings file an agent edits, so it covers every step that names no server. The allowlist stops servers connecting, and lists from all settings add up.
    pushes = _base_pushes((base, *(BASES if bases else ())))
    gh = [*DENY, *GH_GROUPED, *(ISSUE_WRITES if issues else ())]
    rules = [*gh, *gh_wrapped(gh), *(KILLS if kills else ()), *pushes, *edits, *resets, *(acting_rules(grant) if acting else ()), *(read_only_rules() if changes_nothing else ()), *own_folder_rules(work, changes_nothing, run_folder, lead)]
    deny = behind_suite(uncovered(unlifted(rules, AGENT_ALLOW))) + token_file_rules() + ([] if servers else ["mcp__*"])
    return {"permissions": {"deny": deny}, "hooks": hide_hooks(), "allowedMcpServers": [{"serverUrl" if "://" in s else "serverName": s} for s in servers or []]}


def token_file_rules() -> list[str]:
    """Every token file in the config. Few and broad, as auto mode limits the size of the rules. A path in another spelling gets past: docs/reference/safety.md."""
    github = config().get("github", {}) if config_path().is_file() else {}
    files = dict.fromkeys(Path(github[key]).expanduser() for key in gh_login.FILE_KEYS if key in github)
    return [rule for path in files for rule in (f"Read(/{path})", *(f"Bash(*{spelled}*)" for spelled in _spellings(path)))]


def hide_hooks() -> dict[str, Any]:
    """The hook that hides tokens in every tool's output. On a failed call it can only say that one got through."""
    return {event: [{"hooks": [{"type": "command", "command": leaks.HIDE_HOOK, "timeout": HIDE_TIMEOUT}]}] for event in ("PostToolUse", "PostToolUseFailure")}


def handover(name: str = "lead") -> Path:
    """Where a lead writes what its next chat starts from: the Principal's, or that of the workstream named."""
    return Path(HANDOVERS.replace("~", str(Path.home()), 1)) / f"{name}.md"


def handed_over(home: Path) -> str:
    """Which handover of the Principal no chat has begun from yet, or nothing."""
    note, read = handover(), home / HANDOVER_READ
    written = str(note.stat().st_mtime_ns) if note.exists() else ""
    return "" if read.exists() and read.read_text(encoding="utf-8") == written else written


def lead_brief(work_items: str = "") -> str:
    """The Principal's brief. With `work_items`, the AI tag to start each comment with, it closes and comments without asking."""
    text = LEAD_CHAT.read_text(encoding="utf-8")
    if not work_items:
        return text
    refused = "the `gh` commands that merge, review, comment, close or delete"
    assert refused in text
    return text.replace(refused, "the `gh` commands that merge, review or delete") + (
        "\n## Work items\n\n"
        "- Close and comment on work items and PRs without asking, with `gh issue close`, `gh issue comment`, `gh pr comment` and `gh pr close`. Never delete a branch or a comment, or edit one, with `-d`, `--delete-branch`, `--delete-last` or `--edit-last`. Approvals and every other post still need the person's yes.\n"
        f"- Start every comment with `{work_items}`. That covers the text after `--comment` on a close too. A comment without it reads as the person's own.\n"
    )


class Launch(NamedTuple):
    """What one agent's step adds to how it starts: flags, which a resume loses, and settings, which a resume keeps."""

    args: list[str]
    settings: dict[str, Any]
    grant: tuple[str, ...] = ()  # acting commands its step lets the agent run

    def handed_over(self) -> "Launch":
        """What a delivered worktree keeps. A person's own session there inherits its local settings, so no deny on editing the code or a protected file and no memory switch, and its telemetry counts as your-review."""
        kept = {k: v for k, v in self.settings.items() if k not in ("permissions", "autoMemoryEnabled")}
        if tags := kept.get("env", {}).get(OTEL_TAGS):
            kept["env"] = kept["env"] | {OTEL_TAGS: re.sub(r"(^|,)step=[^,]*$", r"\1step=your-review", tags)}
        return Launch(self.args, kept)


OTEL_TAGS = "OTEL_RESOURCE_ATTRIBUTES"


def otel_tags(tags: dict[str, str]) -> str:
    """Claude Code's telemetry tags for an agent, after any you set yourself, so a collector can tell repo, work item and step apart."""
    yours = claude_settings().get("env", {}).get(OTEL_TAGS) or os.environ.get(OTEL_TAGS, "")
    ours = ",".join(f"{k}={quote(v, safe='')}" for k, v in tags.items())
    return f"{yours},{ours}" if yours else ours


def launch_profile(step: dict[str, Any], work: Path, *, skills: bool, hidden_tests: Path | None = None, mark: str = "", tags: dict[str, str] | None = None, env: dict[str, str] | None = None) -> Launch:
    """Trims what an agent starts with: tools, connectors, skills and memory it has no use for, each of which costs input on every turn."""
    if step.get("no_writes"):
        step = step | {"deny": [*step.get("deny", []), *no_write_rules()]}
    tools = step.get("tools") or []
    args = [*([] if step.get("mcp") else ["--strict-mcp-config"]), *([f"--tools={','.join(tools)}"] if tools else []), *([] if skills else ["--disable-slash-commands"])]
    settings: dict[str, Any] = {"autoMemoryEnabled": False, "promptSuggestionEnabled": False, "env": {"CLAUDE_CODE_SUBAGENT_MODEL": step.get("subagent_model", SUBAGENT_MODEL)}}
    # Edit rules cover every tool that writes a file, so Write still reaches the run's folder and not the checkout.
    deny = protected_edits(work) + ([worktree_edit(work)] if step.get("read_only") and tools and "Edit" not in tools else [])
    deny += hidden.deny_rules(hidden_tests) if hidden_tests else []
    deny += step.get("deny", [])  # a connector's write tools, which a read-only step gets with the rest of the connector
    # A rule matches the command's text, so each Bash one needs a second form for the command behind `workshop suite`.
    suites = [f"*workshop suite *{rule[5:-1].removesuffix(':*').removesuffix('*')}*" for rule in step.get("deny", []) if rule.startswith("Bash(")]
    deny += [f"Bash({form})" for form in suites if not (step.get("no_writes") and _glob(SUITE_GH, form))]
    settings["permissions"] = {"deny": deny}
    if mark:
        settings["env"][system.MARK] = mark
    settings["env"] |= env or {}
    if tags:
        settings["env"][OTEL_TAGS] = otel_tags(tags)
    return Launch(args, settings, tuple(step.get("workshop_commands", ())))


def worktree_edit(work: Path) -> str:
    return f"Edit(/{work}/**)"


def protected_edits(work: Path) -> list[str]:
    """Keeps a run's agents off the files that can widen their rights, at any depth: features/protected_edit.md has the way to ask."""
    return [f"Edit(/{work}/**/.mcp.json)", f"Edit(/{work}/**/.claude/**)"]


def with_launch(settings: dict[str, Any], launch: Launch | None) -> dict[str, Any]:
    """Settings with a launch profile's added: its deny rules join the list and its env joins the env."""
    if launch is None:
        return settings
    extra = launch.settings
    deny = uncovered([*settings.get("permissions", {}).get("deny", []), *extra.get("permissions", {}).get("deny", [])])
    return settings | {k: v for k, v in extra.items() if k not in ("env", "permissions")} | {"permissions": settings.get("permissions", {}) | {"deny": deny}, "env": settings.get("env", {}) | extra["env"]}


def clean_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """The environment of this process, less any GitHub token and what has an agent use its own, with env laid over it. A Principal's token is for its own commands, so an agent or a repo command that sets none gets none."""
    return gh_login.without(os.environ) | (env or {})


SESSION_HOOK = "workshop session-token"
GUARD_HOOK = transcripts.GUARD_HOOK
LEAD_HOOK = {"SessionStart": [{"hooks": [{"type": "command", "command": "workshop label-check"}]}], "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "workshop acting-guard lead || exit 2"}]}, {"matcher": "AskUserQuestion", "hooks": [{"type": "command", "command": "workshop question-guard || exit 1", "timeout": 60}]}], "PostToolUse": [{"matcher": "AskUserQuestion", "hooks": [{"type": "command", "command": "workshop question-guard answered || exit 1", "timeout": 60}]}]}  # one fails shut and one open: features/question_guard.md
HIDE_TIMEOUT = 30  # seconds, far over what a large output takes, as one that times out goes through unhidden


def with_session_hook(settings: dict[str, Any], on: bool) -> dict[str, Any]:
    """Settings with the hooks that give a resumed agent the token of its own kind and refuse it the acting commands, and the one that hides tokens, or without them. A hook of someone else's stays."""
    hooks = dict(settings.get("hooks", {}))
    session = {"SessionStart": [{"hooks": [{"type": "command", "command": SESSION_HOOK}]}], "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": GUARD_HOOK}]}]}
    for event, (group,) in (session | hide_hooks()).items():
        command = group["hooks"][0]["command"]
        kept = [other for other in hooks.get(event, []) if all(h.get("command") != command for h in other.get("hooks", []))]
        if on:
            kept.append(group)
        hooks[event] = kept
    return {**{k: v for k, v in settings.items() if k != "hooks"}, **({"hooks": {k: v for k, v in hooks.items() if v}} if any(hooks.values()) else {})}


def with_guard(settings: dict[str, Any], flag: Path) -> dict[str, Any]:
    """Settings with the guard on spacing, which reads the deny rules from `flag`, the file these settings go to."""
    hooks = settings.get("hooks", {})
    guard = {"matcher": "Bash", "hooks": [{"type": "command", "command": f"{GUARD_HOOK} {shlex.quote(str(flag))}"}]}
    return settings | {"hooks": hooks | {"PreToolUse": [*hooks.get("PreToolUse", []), guard]}}


def token_vars(agent: str, read: str, read_only: bool) -> dict[str, str]:
    """The token variables for an agent that only reads, or one that builds. Without a read-only token, both get the agent token. A builder with none of its own gets none."""
    return token_env(read if read and read_only else agent)


def with_token(settings: dict[str, Any], env: dict[str, str], new_session: str = "read") -> dict[str, Any]:
    """Claude settings for an agent meant to act with these token variables, or as they were with none. They hold no token: `gh` and `git` read it from its file at each call, and the hook puts that `gh` first on PATH. `new_session` is what the hook records a session after a /clear as."""
    if not env:
        return settings
    kept = {k: v for k, v in settings.get("env", {}).items() if k not in TOKEN_KEYS}
    hooks = settings.get("hooks", {})
    return settings | {"env": kept | gh_login.agent_env() | {gh_login.NEW_SESSION: new_session}, "hooks": hooks | {"SessionStart": [*hooks.get("SessionStart", []), {"hooks": [{"type": "command", "command": SESSION_HOOK}]}]}}


def settings_file(path: Path, settings: dict[str, Any]) -> str:
    """For a claude command typed into a pane. The deny list is long, and a terminal can cut a long line short before its shell is ready."""
    write_private(path, json.dumps(settings))
    return shlex.quote(str(path))


def reviewer_settings(folder: Path) -> Path:
    """The settings file of the panel's reviewer in this folder, where no agent may write."""
    return Path(os.path.abspath(state_root())) / "agent-settings" / f"panel-{folder.parent.name}-{folder.name}.json"


def keep_on_resume(work: Path, model: str, advisor: str, before: str | None = None, servers: list[str] | None = None, base: str = "", effort: str = "", ttl: str = "", env: dict[str, str] | None = None, launch: Launch | None = None, hook: bool = False, run_folder: RunFolder | None = None, new_session: str = "read") -> str:
    """herdr brings agents back after a restart with a bare claude --resume, which drops the flags above. The checkout's local settings outlast that, and win over a repo's own, such as an opusplan that turns Sonnet once a plan is approved.

    Written from what was there before any agent, so nothing an agent added carries on. Returns what it wrote.
    """
    path = work / LOCAL_SETTINGS
    # An exclude does nothing for a file the repo tracks, so a fix's git add -A would commit what sends gh to the agent's token.
    if env is not None and (path.parent.is_symlink() or subprocess.run(["git", "ls-files", "--error-unmatch", LOCAL_SETTINGS], cwd=work, capture_output=True).returncode == 0):
        raise ToolError(f"{path} is tracked by the repo, or sits behind a link, so the settings of the agent would be committed. Take it out of git, then retry.")
    found = json.loads(before) if before else {}
    found |= {k: v for k, v in (("model", model), ("effortLevel", effort), ("advisorModel", advisor), ("promptCacheTtl", ttl)) if v}
    rules = found.setdefault("permissions", {})
    rules["defaultMode"] = permission_mode()
    # A named server comes only from the flag, so a resumed agent loses it rather than a later one gaining it.
    kept = rules.get("deny", [])
    if servers and set(DENY) <= set(kept):  # an earlier agent's file, so its block on every server is workshop's
        kept = [rule for rule in kept if rule != "mcp__*"]
    # An earlier read-only step's, which would lock a builder out of the code, another's on hidden tests, which would lock out their writer, and any agent's on protected files, which would outlast a handover.
    kept = [rule for rule in kept if rule not in (worktree_edit(work), *protected_edits(work)) and not hidden.is_rule(rule)]
    # The acting rules ride in the launch flags alone: deny rules from the flags and this file add up, so a talk session in the worktree would be refused them.
    acting = set(behind_suite(acting_rules()))
    # And what an earlier agent in this checkout was refused of a check that this one, as its checker, is not.
    named = _folder_rules(run_folder.path, Path()) if run_folder else []  # as an agent with a mark in its own folder name was refused it
    spared = {*own_folder_rules(work), *named} - set(own_folder_rules(work, run_folder=run_folder))
    kept = [rule for rule in kept if rule not in acting | spared]
    rules["deny"] = list(dict.fromkeys([*kept, *agent_settings(work, servers, base, acting=False, run_folder=run_folder)["permissions"]["deny"]]))
    found["allowedMcpServers"] = []
    found = with_session_hook(with_token(with_launch(found, launch), env or {}, new_session), hook)
    found.get("env", {}).pop(system.MARK, None)  # for the agent as started only: here it would reach the worktree's other agents
    written = json.dumps(found, indent=2) + "\n"
    # Before the write, so the settings of an agent are never in a file git would pick up.
    if subprocess.run(["git", "check-ignore", "-q", str(path)], cwd=work).returncode != 0:
        # Fixes are committed with git add -A, so the file must never ride along.
        exclude = Path(run("git", "rev-parse", "--path-format=absolute", "--git-common-dir", cwd=work).strip()) / "info" / "exclude"
        exclude.parent.mkdir(exist_ok=True)
        with exclude.open("a", encoding="utf-8") as out:
            out.write("/.claude/settings.local.json\n")
        # A .gitignore that lets the file back in beats the exclude.
        if env is not None and subprocess.run(["git", "check-ignore", "-q", str(path)], cwd=work).returncode != 0:
            raise ToolError(f"git doesn't ignore {path}, so the settings of the agent could be committed. Look for a ! rule in the repo's .gitignore, then retry.")
    Tools().restore_settings(work, written)
    return written


def temp_folder() -> str:
    """Where your Claude settings keep temp files, so the checks workshop runs keep theirs there too and off a /tmp held in memory."""
    env = claude_settings().get("env", {})
    return env.get("TMPDIR") or env.get("CLAUDE_CODE_TMPDIR") or ""


LOOKUP_TRIES = 3  # a lookup that fails is asked again after 1 and then 2 seconds, within one tick
LOOKUP_TIMEOUT = 10  # seconds for one lookup, as a hung herdr must not hold a tick


def _herdr_code(done: subprocess.CompletedProcess[str]) -> str:
    """The code in herdr's error answer, which it writes to stderr. The exit status is 1 for a missing agent and for no server alike."""
    try:
        return json.loads(done.stderr or done.stdout)["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return ""


def about_one(code: str) -> bool:
    """Whether herdr's error code is an answer about one agent or pane, as `agent_target_ambiguous` is, and not a sign that herdr as a whole can't answer."""
    return code.startswith(("agent_", "pane_"))


SCRATCHPAD = re.compile(r"claude-(\d+)/s/[^/]+")


def temp_roots() -> set[Path]:
    """Where Claude Code puts its temp folders: its own setting, then the process's, then /tmp."""
    named = [temp_folder(), os.environ.get("CLAUDE_CODE_TMPDIR", ""), tempfile.gettempdir(), "/tmp"]
    return {Path(name).resolve() for name in named if name}


def scratchpad_under(where: str) -> Path:
    """The path with symlinks resolved, if it is a claude-<uid>/s/<id> folder, or inside one, under a temp root and yours. Anything else raises: a transcript names it, and so an agent could."""
    path = Path(where).resolve()
    for root in temp_roots():
        if path.is_relative_to(root) and (found := SCRATCHPAD.fullmatch("/".join(path.relative_to(root).parts[:3]))) and int(found[1]) == os.getuid():
            return path
    raise ToolError(f"{where} isn't a scratchpad under the temp folder, so it stays")


class Tools:
    agent_token = ""  # what builders get in place of your gh login. Workshop's own calls never use it
    read_token = ""  # what steps that only read get, and talks and single calls, where it's set
    lead_token = ""  # what the Principal and Leads get, and so the workshop commands they run
    silent = ""  # why herdr gave no answer this tick, or nothing
    asked = False  # whether herdr was called this tick

    def __init__(self, agent_token: str = "", read_token: str = "", lead_token: str = "") -> None:
        self.agent_token = agent_token
        self.read_token = read_token
        self.lead_token = lead_token
        self.unread: set[str] = set()  # runs whose checkout or diff couldn't be read this tick

    def env_for(self, read_only: bool) -> dict[str, str]:
        return token_vars(self.agent_token, self.read_token, read_only)

    @property
    def new_session(self) -> str:
        """What a session with no record is recorded as, by the keys set as its agent starts. With no read-only key it gets the agent token."""
        return "read-build" if self.agent_token and not self.read_token else "read"

    def record_session(self, read_only: bool, launch: "Launch | None" = None, role: str = "") -> list[str]:
        """The flag that gives a start its own session id, after writing under that id what the hooks of a resume read: the record of its kind, for a live check the four paths of its own config and state, and the role of a step agent or a talk with the commands its step grants. Nothing where there is none of these."""
        env = launch.settings.get("env", {}) if launch else {}
        own = {key: env[key] for key in livecheck.OWN if key in env} if livecheck.OUTER_CONFIG in env else {}
        kind = self.kind(read_only) or (("read-build" if read_only else "build") if self.agent_token and role else "")
        if kind == "build":
            kind = "builder" if self.agent_token else "login"
        if not kind and not own and not role:
            return []
        session = str(uuid.uuid4())
        folder = _session_records()
        folder.mkdir(parents=True, exist_ok=True)
        if kind:
            write_private(folder / session, kind)
        if own:
            write_private(folder / f"{session}.env", json.dumps(own))
        if role:
            write_private(folder / f"{session}.guard", json.dumps({"role": role, "grant": list(launch.grant) if launch else []}))
        return ["--session-id", session]

    def kind(self, read_only: bool) -> str:
        """Which token a start uses: "read" or "build", or "" where there's no read-only key, so a run that never had one never has to start again."""
        return ("read" if read_only else "build") if self.read_token else ""

    def redacted(self, text: str) -> str:
        for token in filter(None, (self.agent_token, self.read_token, self.lead_token)):
            text = text.replace(token, "<token>")
        return text

    def warm(self, read: str, *args: Any) -> Any:
        """A read made before the lock, for the next same call to use once."""
        found = getattr(self, read)(*args)
        self._seed(found, read, *args)
        return found

    def cool(self) -> None:
        """Drops the reads made before the lock, once waiting for it has made them old."""
        self.__dict__.pop("warmed", None)

    def _seed(self, found: Any, read: str, *args: Any) -> None:
        self.__dict__.setdefault("warmed", {})[_key(read, *args)] = found

    def _warmed(self, read: str, *args: Any) -> Any:
        return self.__dict__.get("warmed", {}).pop(_key(read, *args), None)

    @property
    def reads(self) -> Counter[str]:
        """How many calls this process has made to GitHub for PR health, conversations and approvals, by owner/repo."""
        return self.__dict__.setdefault("counted", Counter())

    def read_watched(self, urls: Sequence[str], approvals: Collection[str], healths: Collection[str]) -> dict[str, str]:
        """Warms the conversation of each PR with one query per repo, and the approvals and health of those named. Says why each repo that failed did. A PR it misses is read on its own."""
        repos: dict[str, list[str]] = {}
        for url in dict.fromkeys(urls):
            if re.search(r"[^/]+/[^/]+/pull/[0-9]+/?$", url):
                repos.setdefault(owner_repo(url), []).append(url)
        failed = {}
        for name, group in repos.items():
            owner, repo = name.split("/")
            aliases = " ".join(f"p{n}: pullRequest(number: {int(url.rstrip('/').rsplit('/', 1)[-1])}) {{ {HEALTH if url in healths else ''} ...watched }}" for n, url in enumerate(group))
            query = f"query($owner: String!, $repo: String!) {{ viewer {{ login }} repository(owner: $owner, name: $repo) {{ {aliases} }} }}\n{WATCHED}"
            self.reads[name] += 1
            try:
                data = run_json("gh", "api", "graphql", "-f", f"owner={owner}", "-f", f"repo={repo}", "-f", f"query={query}")["data"]
                seeds = [
                    seed for n, url in enumerate(group) if (pr := data["repository"].get(f"p{n}"))
                    for seed in self._seeds(url, pr, data["viewer"]["login"], url in approvals, url in healths)
                ]
            except (ToolError, OSError, KeyError, TypeError, ValueError) as refused:  # a reply of the wrong shape mustn't stop the tick
                failed[name] = str(refused)
                continue
            for found, read, url in seeds:  # only once every PR parsed, so a failed repo seeds nothing
                self._seed(found, read, url)
        return failed

    def _seeds(self, url: str, pr: dict[str, Any], viewer: str, approvals: bool, health: bool) -> list[tuple[Any, str, str]]:
        found = []
        if health and (checks := _rollup(pr)) is not None:
            found.append((_health(pr | {"statusCheckRollup": checks}), "health", url))
        found.append(({part: pr[part] for part in ("reviews", "comments", "reviewThreads")} | {"viewer": viewer}, "conversation", url))
        if approvals:
            found.append((_approved({"author": pr["author"], "reviews": pr["approvals"]}), "approvers", url))
        return found

    def unresolved(self, hosts: list[str]) -> list[str]:
        return unresolved(hosts)

    def identity_ok(self, repo: Path) -> bool:
        settings = ("user.name", "user.email")
        return all(subprocess.run(["git", "config", s], cwd=repo, capture_output=True).returncode == 0 for s in settings)

    def worktree(self, repo: Path, branch: str, base: str) -> Path:
        # wt, not herdr's own worktree command, so the setup hooks run.
        known = subprocess.run(["git", "rev-parse", "--verify", "--quiet", branch], cwd=repo, capture_output=True)
        args = [branch] if known.returncode == 0 else ["--create", branch, "--base", base]
        return Path(run_json("wt", "switch", *args, "--no-cd", "--yes", "--format=json", cwd=repo)["path"])

    def pr_worktree(self, repo: Path, number: str, base: str) -> tuple[Path, str]:
        """The PR's own branch, which is how hunk-pr-push finds the PR."""
        run("git", "fetch", "origin", base, cwd=repo)
        path = Path(run_json("wt", "switch", f"pr:{number}", "--no-cd", "--yes", "--format=json", cwd=repo)["path"])
        return path, run("git", "branch", "--show-current", cwd=path).strip()

    def checkout_at(self, repo: Path, path: Path, commit: str, base: str, branch: str) -> None:
        """A checkout of one commit on no branch, for a second check. The base is fetched, as what's new is told from it."""
        missing = subprocess.run(["git", "cat-file", "-e", f"{commit}^{{commit}}"], cwd=repo, capture_output=True).returncode != 0  # pushed by someone else
        run("git", "fetch", "--no-tags", "origin", tracking_refspec(base), *([tracking_refspec(branch)] if missing else []), cwd=repo)
        if path.exists():
            self.remove_checkout(repo, path)
        self.add_checkout(repo, path, commit)

    def add_checkout(self, repo: Path, path: Path, commit: str) -> None:
        run("git", "worktree", "add", "--detach", str(path), commit, cwd=repo)

    def commit_tree(self, work: Path, tree: str, parent: str) -> str:
        """A commit of this tree that no branch holds, so it can be checked out."""
        return run("git", "commit-tree", tree, "-p", parent, "-m", "workshop: the change as a reviewer reads it", cwd=work).strip()

    def start_reviewer(self, folder: Path, work: Path, model: str, effort: str, base: str, servers: list[str], launch: Launch, limit: float, closed: list[Path]) -> int:
        """A reviewer with no pane, in a checkout of its own. It reads folder/prompt.md and answers in folder/answer.json, then writes its exit code to folder/exit. It can't read or edit what's `closed`."""
        pushes.guard_pushes(work, (base, *BASES))
        flag = reviewer_settings(folder)
        settings = with_launch(agent_settings(work, servers, base, run_folder=RunFolder(folder)), launch)
        settings["permissions"]["deny"] += [f"Edit(/{flag.parent}/**)", *(f"{tool}(/{path}/**)" for tool in ("Read", "Edit") for path in closed)]
        flag.parent.mkdir(parents=True, exist_ok=True)
        write_private(flag, json.dumps(with_guard(with_session_hook(with_token(settings, self.env_for(True), self.new_session), True), flag)))
        argv = ["timeout", "--foreground", str(math.ceil(limit)), "claude", "-p", "--model", model, *(["--effort", effort] if effort else []), "--permission-mode", permission_mode(), "--output-format", "json", "--no-session-persistence", "--settings", str(flag), "--add-dir", str(folder / "in"), *launch.args, *self.record_session(True, launch, role="run")]
        command = f"{shlex.join(argv)} < {shlex.quote(str(folder / 'prompt.md'))} > {shlex.quote(str(folder / 'answer.json'))}"
        return self.start_command(command, work, folder / "log", folder / "exit")

    def remove_checkout(self, repo: Path, path: Path) -> None:
        run("git", "worktree", "remove", "--force", str(path), cwd=repo)

    def since_checked(self, work: Path, base: str, last: str) -> str:
        """The tree to diff HEAD against for the lines added since last: last with what has since come in from the base. Nothing where last has left the history."""
        if not self.contains(work, last):
            return ""
        done = subprocess.run(["git", "merge-tree", "--write-tree", last, self.fork_point(work, base)], cwd=work, capture_output=True, text=True)
        if done.returncode not in (0, 1):  # 1 is a conflict, whose resolution is then among the new lines
            raise ToolError(f"git merge-tree failed: {done.stderr.strip()}")
        return done.stdout.split()[0]

    def look_alikes(self, repo: Path, *branches: str) -> None:
        """Raises Shadowed where the clone has a tag or a local branch named `origin/<branch>`: docs/reference/safety.md."""
        refs = [f"refs/{kind}/origin/{branch}" for branch in dict.fromkeys(branches) if branch for kind in ("tags", "heads")]
        found = run("git", "for-each-ref", "--format=%(refname)", *refs, cwd=repo).split()
        if not (hit := next((ref for ref in refs if ref in found), "")):  # exact, as the patterns also match what starts with them
            return
        name = hit.split("/", 2)[2]
        if hit.startswith("refs/tags/"):
            what, fix = "tag", f"Delete it on GitHub first: git push origin --delete {shlex.quote(hit)}. Then in the clone: git tag -d {shlex.quote(name)}."
        else:
            what, fix = "local branch", f"Delete it on GitHub first where it is there too. Then in the clone, delete or rename it: git branch -m {shlex.quote(name)} <new name>."
        raise Shadowed(f"The clone at {repo} has a {what} named `{name}`, {SHADOWS}. Workshop leaves it for you. {fix} Then try again.")

    def follow_pr(self, work: Path, branch: str, base: str, to: str = "") -> None:
        """to is the commit to stop at, where the branch may have moved past the one that was looked at."""
        run("git", "fetch", "--no-tags", "origin", tracking_refspec(base), tracking_refspec(branch), cwd=work)
        run("git", "reset", "--keep", to or tracking_ref(branch), cwd=work)

    def own_commits(self, work: Path, since: str, tip: str = "HEAD") -> int:
        return int(run("git", "rev-list", "--count", f"{since}..{tip}", cwd=work))

    def reset_onto(self, work: Path, base: str) -> None:
        run("git", "fetch", "--no-tags", "origin", tracking_refspec(base), cwd=work)
        run("git", "reset", "--keep", tracking_ref(base), cwd=work)

    def head(self, work: Path, ref: str = "HEAD") -> str:
        return run("git", "rev-parse", ref, cwd=work, timeout=pack.SECONDS).strip()

    def contains(self, work: Path, commit: str) -> bool:
        return subprocess.run(["git", "merge-base", "--is-ancestor", commit, "HEAD"], cwd=work, capture_output=True).returncode == 0

    def on_pr(self, work: Path, url: str, pr_head: str) -> bool:
        """Whether the checkout holds nothing the PR's head doesn't, as one left behind by "Update branch" on GitHub doesn't."""
        if self.head(work) == pr_head:
            return True
        if subprocess.run(["git", "cat-file", "-e", f"{pr_head}^{{commit}}"], cwd=work, capture_output=True).returncode != 0:
            # The PR's own ref, as its branch is usually deleted on merge.
            run("git", "fetch", "-q", "origin", f"refs/pull/{url.rstrip('/').rsplit('/', 1)[-1]}/head", cwd=work)
        return subprocess.run(["git", "merge-base", "--is-ancestor", "HEAD", pr_head], cwd=work, capture_output=True).returncode == 0

    def lone_commit(self, work: Path, url: str = "", pr_head: str = "") -> str:
        """A commit this worktree has been on that would go with it, or "". One is safe on a local branch, on origin, in the PR, or in the log of the branch checked out, which outlasts the worktree."""
        been = self._been_on(work, "HEAD")
        if not been:
            raise ToolError("git kept no log of its HEAD, so a commit it moved away from can't be seen")
        branch = self.current_branch(work)
        safe = self._been_on(work, f"refs/heads/{branch}") if branch else []

        def lone() -> str:
            return run("git", "rev-list", "--max-count=1", *been, "--not", "--branches", "--remotes=origin", *safe, cwd=work).strip()

        if (found := lone()) and pr_head:
            self.on_pr(work, url, pr_head)  # fetches the head where it isn't here
            safe.append(pr_head)
            return lone()
        return found

    def _been_on(self, work: Path, ref: str) -> list[str]:
        return list(dict.fromkeys(run("git", "log", "--walk-reflogs", "--format=%H", ref, "--", cwd=work).split()))

    def fork_point(self, work: Path, base: str, ref: str = "HEAD") -> str:
        return run("git", "merge-base", f"origin/{base}", ref, cwd=work).strip()

    def workspace(self, path: Path, label: str) -> str:
        made = run_json("herdr", "workspace", "create", "--cwd", str(path), "--label", label, "--no-focus")
        return made["result"]["root_pane"]["pane_id"]

    def linked(self, repo: Path, path: Path, label: str) -> str:
        # Linked, so herdr groups it under the repo's workspace, opening that if it has to. It must start from the main checkout.
        made = run_json("herdr", "worktree", "open", "--cwd", str(repo), "--path", str(path), "--label", label, "--no-focus")
        return made["result"]["root_pane"]["pane_id"]

    def copy(self, text: str) -> None:
        # Its own output, not a pipe: wl-copy stays behind holding the clipboard, and a pipe would wait for it.
        try:
            subprocess.run(["wl-copy"], input=text, text=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=True)
        except (OSError, subprocess.SubprocessError) as failed:
            raise ToolError(f"wl-copy failed: {failed}") from failed

    def open_link(self, url: str) -> str:
        """What the opener said, as in WSL it can only pass the link on."""
        return run("xdg-open", url).strip()

    def workshop(self, *args: str) -> str:
        # The command, not the engine, so the board takes the same lock as everything else.
        stop = HANDED_STOP.get()
        return run(f"{Path.home()}/.local/bin/workshop", *args, env=os.environ | {"WORKSHOP_VIA": "board"} | ({STOP_ENV: stop} if stop else {}))

    def open_edit(self, key: str) -> None:
        """The diff to a protected file and its yes, in a pane beside the board. The shell stays, so you can read what became of it."""
        made = run_json("herdr", "pane", "split", "--current", "--direction", "right", "--cwd", str(Path.home()), "--focus")
        run("herdr", "pane", "run", made["result"]["pane"]["pane_id"], f"{Path.home()}/.local/bin/workshop apply-edit {shlex.quote(key)}")

    def focus(self, pane: str) -> None:
        run("herdr", "workspace", "focus", pane.split(":")[0])

    def focus_tab(self, pane: str) -> None:
        """The tab that holds the pane, for a session that is a tab among the board's, where its workspace alone would show whichever tab was last in front."""
        run("herdr", "tab", "focus", run_json("herdr", "pane", "get", pane)["result"]["pane"]["tab_id"])

    def open_board(self) -> None:
        """A second press goes back to the same board, and starts it again where a herdr restart left a bare shell."""
        for space in run_json("herdr", "workspace", "list")["result"]["workspaces"]:
            if space.get("label") == BOARD:
                self._revive_board(space["workspace_id"])
                run("herdr", "workspace", "focus", space["workspace_id"])
                return
        made = run_json("herdr", "workspace", "create", "--cwd", str(Path.home()), "--label", BOARD, "--focus")
        run("herdr", "tab", "rename", made["result"]["tab"]["tab_id"], BOARD_TAB)
        run("herdr", "pane", "run", made["result"]["root_pane"]["pane_id"], f"exec {Path.home()}/.local/bin/workshop board")
        self._to_top(made["result"]["workspace"]["workspace_id"])

    def _revive_board(self, space: str) -> None:
        tab = next((t["tab_id"] for t in run_json("herdr", "tab", "list", "--workspace", space)["result"]["tabs"] if t["label"] == BOARD_TAB), None)
        if tab is None:
            made = run_json("herdr", "tab", "create", "--workspace", space, "--cwd", str(Path.home()), "--label", BOARD_TAB, "--focus")
            pane = made["result"]["root_pane"]["pane_id"]
        else:
            pane = next(p["pane_id"] for p in run_json("herdr", "pane", "list", "--workspace", space)["result"]["panes"] if p["tab_id"] == tab)
            running = run_json("herdr", "pane", "process-info", "--pane", pane)["result"]["process_info"]["foreground_processes"]
            if any("board" in p["argv"] and any(a.endswith("workshop") for a in p["argv"]) for p in running):
                return
            run("herdr", "tab", "focus", tab)
        run("herdr", "pane", "run", pane, f"exec {Path.home()}/.local/bin/workshop board")

    def open_lead(self, home: Path, servers: list[str] | None = None, allow: list[str] | None = None, name: str = LEAD_TAB, work_items: str = "", fresh: bool = False, remote_control: bool = False) -> None:
        """A Claude session to talk things through with, in a tab beside the board. A second press goes back to it. `fresh` opens a new chat from the handover and closes the old tab. A `work_items` tag lets it close and comment, and starts its comments with that tag. `remote_control` lets the person reach it from a phone."""
        if fresh and not handed_over(home):
            raise ToolError(f"Write {handover()} first, as the fresh chat starts from it.")
        self.open_board()
        space = next(s["workspace_id"] for s in run_json("herdr", "workspace", "list")["result"]["workspaces"] if s.get("label") == BOARD)
        old = [tab["tab_id"] for tab in run_json("herdr", "tab", "list", "--workspace", space)["result"]["tabs"] if tab["label"] == LEAD_TAB]
        if old and not fresh:
            run("herdr", "tab", "focus", old[0])
            return
        self._lead_tab(space, home, lead_brief(work_items), servers, [*(allow or []), *(WORK_ITEM_PHRASES if work_items else ())], LEAD_TAB, name, resume=True, issues=False, prepare=False, keep=WORK_ITEM_KEEPS if work_items else (), remote_control=remote_control)
        for tab in old:
            run("herdr", "tab", "close", tab)  # last, as the Principal runs this in the tab it closes

    def open_workstream_lead(self, home: Path, brief: str, servers: list[str] | None, allow: list[str] | None, label: str) -> str:
        """A fresh session for one workstream, in a tab of its own beside the board, and its pane. Its brief is the folder's CLAUDE.md, written anew each start. It never builds, and `allow` lifts no rule."""
        self.open_board()
        space = next(s["workspace_id"] for s in run_json("herdr", "workspace", "list")["result"]["workspaces"] if s.get("label") == BOARD)
        return self._lead_tab(space, home, brief, servers, None, label, label, resume=False, changes_nothing=True)

    def _lead_tab(self, space: str, home: Path, brief: str, servers: list[str] | None, allow: list[str] | None, label: str, name: str, resume: bool, issues: bool = True, prepare: bool = True, changes_nothing: bool = False, keep: tuple[str, ...] = (), remote_control: bool = False) -> str:
        home.mkdir(parents=True, exist_ok=True)
        # Files, not flags, as herdr brings an agent back with a bare claude --resume.
        (home / "CLAUDE.md").write_text(brief, encoding="utf-8")
        (home / ".claude").mkdir(exist_ok=True)
        settings = with_token(agent_settings(home, servers, issues=issues, prepare=prepare, acting=False, changes_nothing=changes_nothing, kills=changes_nothing, lead=resume), token_env(self.lead_token), "lead")
        settings["env"] = settings.get("env", {}) | {OTEL_TAGS: otel_tags({"role": "principal" if resume else "lead"})}
        # Each phrase lifts every deny rule that holds it, so `gh pr merge` lifts the merge however it's typed.
        settings["permissions"]["deny"] = behind_suite([*unlifted((*settings["permissions"]["deny"], *(LEAD_MERGES if resume else ())), allow or []), *keep, *gh_wrapped(keep), *(APPLY_RULES if resume else ())])
        for event, groups in (LEAD_HOOK if resume else {}).items():
            settings["hooks"][event] = [*settings["hooks"].get(event, []), *groups]
        handover().parent.mkdir(parents=True, exist_ok=True)  # Claude Code gives no access to a folder that isn't there
        settings = with_guard(settings, home / LEAD_FLAG)
        folders = [str(home.parent), *(str(Path(f.replace("~", str(Path.home()), 1))) for f in LEAD_READS)]
        local = settings | {"model": "opus", "permissions": settings["permissions"] | {"defaultMode": permission_mode(), "additionalDirectories": folders}}
        if not resume:  # lead/ holds the Principal's own brief, which Claude Code would load from above this folder and which says to act without asking
            local["claudeMdExcludes"] = [str(home.parent / name) for name in ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md")]
        text = json.dumps(local, indent=2) + "\n"
        write_private(home / LOCAL_SETTINGS, text)
        flag = settings_file(home / LEAD_FLAG, settings)
        made = run_json("herdr", "tab", "create", "--workspace", space, "--cwd", str(home), "--label", label, "--focus")
        talked = resume and any((Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(home))).glob("*.jsonl"))
        handed = handed_over(home) if resume else ""
        # Typed, not herdr agent start, which fails while the first open waits for you to trust the folder.
        pane = made["result"]["root_pane"]["pane_id"]
        run("herdr", "pane", "run", pane, f"claude --settings {flag} --name {shlex.quote(name)}" + (f" --remote-control {shlex.quote(label)}" if remote_control else "") + (f" {shlex.quote(HANDED_ON.format(handover()))}" if handed else " --continue" if talked else ""))
        if handed:
            (home / HANDOVER_READ).write_text(handed, encoding="utf-8")
        return pane

    def _to_top(self, workspace: str) -> None:
        # Only the socket API can reorder workspaces. The board works anywhere, so failing here doesn't matter.
        path = herdr_socket()  # never the caller's own, which can be another server's
        request = {"id": "workshop", "method": "workspace.move", "params": {"workspace_id": workspace, "insert_index": 0}}
        try:
            with socket.socket(socket.AF_UNIX) as server:
                server.settimeout(5)
                server.connect(path)
                server.sendall(json.dumps(request).encode() + b"\n")
                server.recv(4096)
        except OSError:
            pass

    def split(self, pane: str, path: Path) -> str:
        last = last_pane(run_json("herdr", "pane", "layout", "--pane", pane)["result"]["layout"], pane)
        made = run_json("herdr", "pane", "split", last, "--direction", "right", "--cwd", str(path), "--no-focus")
        return made["result"]["pane"]["pane_id"]

    def background(self, work: Path, since: float) -> set[str]:
        return transcripts.background(work, since)

    def cut_off(self, work: Path, since: float) -> float:
        return transcripts.cut_off(work, since)

    def cut_window(self, work: Path, since: float) -> str:
        return transcripts.cut_window(work, since)

    def limited(self, work: Path, since: float) -> bool:
        return transcripts.limited(work, since)

    def replied(self, work: Path, since: float) -> bool:
        return transcripts.replied(work, since)

    def api_error(self, work: Path, since: float) -> tuple[str, bool]:
        return transcripts.api_error(work, since)

    def model_refused(self, work: Path, since: float) -> str:
        return transcripts.model_refused(work, since)

    def spent(self, work: Path, since: float, until: float) -> dict[str, Any]:
        return cost.spent(work, since, until)

    def approvers(self, url: str) -> list[str]:
        """Whose approval stands on the PR."""
        return hit if (hit := self._warmed("approvers", url)) is not None else _approved(self._reviewed(url))

    def blockers(self, url: str) -> list[str]:
        """Who asked for changes and still does. GitHub's own decision is blank where the rules ask for no review."""
        return [who for who, review in prs.latest_reviews(self._reviewed(url)).items() if review["state"] == "CHANGES_REQUESTED"]

    def _reviewed(self, url: str) -> dict[str, Any]:
        """The PR's reviews. Read by GraphQL, as gh pr view doesn't say which reviewers are bots."""
        self.reads[owner_repo(url)] += 1
        pr = run_json("gh", "api", "graphql", "-f", f"url={url}", "-f", f"query={APPROVALS_QUERY}")["data"]["resource"]
        if not pr:
            raise ToolError(f"GitHub has no PR at {url}")
        return pr

    def rerequest(self, repo: Path, number: str, also: Sequence[str] = ()) -> None:
        """Those who asked for changes, as nobody else is holding the PR, and also those a push cost an approval."""
        reviews = run_json("gh", "pr", "view", number, "--json", "latestReviews", cwd=repo)["latestReviews"]
        who = list(dict.fromkeys([*(r["author"]["login"] for r in reviews if r["state"] == "CHANGES_REQUESTED"), *also]))
        if who:
            run("gh", "pr", "edit", number, "--add-reviewer", ",".join(who), cwd=repo)

    def pr_state(self, url: str, fresh: bool = False) -> dict[str, Any]:
        """`fresh` asks GitHub even where a tick has read it already."""
        if not fresh and (hit := self._warmed("pr_state", url)) is not None:
            return hit
        pr = run_json("gh", "pr", "view", url, "--json", "state,isDraft,reviewDecision,headRefOid,baseRefName,body,mergeCommit,mergedAt,mergedBy,latestReviews")
        # GitHub leaves the decision blank on a branch whose rules ask for no review, though people approved it.
        if not pr.get("reviewDecision"):
            standing = {r["state"] for r in pr.get("latestReviews") or []}
            pr["reviewDecision"] = "APPROVED" if "APPROVED" in standing and "CHANGES_REQUESTED" not in standing else ""
        return pr

    def timeline(self, url: str) -> list[dict[str, Any]]:
        """Everything GitHub lists on the PR's own page, such as when it was marked ready."""
        if (hit := self._warmed("timeline", url)) is not None:
            return hit
        owner, repo, _, number = url.rstrip("/").split("/")[-4:]
        return [event for page in run_json("gh", "api", f"repos/{owner}/{repo}/issues/{number}/timeline", "--paginate", "--slurp") for event in page]

    def base_log(self, repo: Path, base: str, since: float) -> list[tuple[str, float, str]]:
        """The commits on origin's base made since then: each one's hash, commit time and message."""
        run("git", "fetch", "-q", "origin", base, cwd=repo)
        after = datetime.fromtimestamp(since, UTC).isoformat()
        found = run("git", "log", "-z", "--format=%H%x1f%ct%x1f%B", f"--since={after}", f"origin/{base}", "--", cwd=repo)
        return [(commit, float(at), message) for commit, at, message in (record.split("\x1f", 2) for record in found.split("\0") if record)]

    def escape(self, repo: Path, kind: str, by: str) -> tuple[str, list[str], str]:
        """The reason a revert's commit or a fix's PR gives, the files it changed, and that PR's number, empty for a commit with no PR."""
        if kind == "followed_up":
            fix = run_json("gh", "pr", "view", by, "--json", "title,body,files")
            return fix_reason(fix), [file["path"] for file in fix["files"]], by.rsplit("/", 1)[-1]
        message = run("git", "log", "-1", "--format=%B", by, "--", cwd=repo)
        changed = run("git", "diff", "--name-only", "--no-renames", "-z", f"{by}^1", by, "--", cwd=repo)
        number = next((str(pr["number"]) for pr in run_json("gh", "api", f"repos/{{owner}}/{{repo}}/commits/{by}/pulls", cwd=repo) if pr["merged_at"]), "")
        return revert_reason(message), [file for file in changed.split("\0") if file], number

    def approve(self, url: str, body: str) -> None:
        try:
            run("gh", "pr", "review", url, "--approve", "--body", body)
        except ToolError as refused:
            if "own pull request" not in str(refused):  # GitHub never lets you approve your own, and nothing needs it to
                raise

    def author(self, url: str) -> str:
        """Who opened the PR. Read apart from pr_state, so only a tick merge asks for it."""
        return (run_json("gh", "pr", "view", url, "--json", "author").get("author") or {}).get("login", "")

    def merge(self, url: str, admin: bool, sha: str) -> None:
        """By the first method the repo allows, squash before a merge commit before a rebase. GitHub refuses it if the PR's head isn't sha."""
        allowed = run_json("gh", "repo", "view", url.split("/pull/")[0], "--json", "squashMergeAllowed,mergeCommitAllowed,rebaseMergeAllowed")
        method = next(flag for key, flag in (("squashMergeAllowed", "--squash"), ("mergeCommitAllowed", "--merge"), ("rebaseMergeAllowed", "--rebase")) if allowed[key])
        try:
            try:
                run("gh", "pr", "merge", url, method, "--match-head-commit", sha, *(["--admin"] if admin else []))
            except ToolError as refused:
                if "part of a stack" not in str(refused):
                    raise
                self._merge_stacked(url, method.removeprefix("--"), admin, sha)
        except ToolError as refused:
            self._refuse_if_moved(url, sha, refused)
            raise

    def _refuse_if_moved(self, url: str, sha: str, refused: ToolError) -> None:
        """Raises HeadMoved where the PR's head isn't sha. Read again, not from gh's words, which vary. Where that fails too, the first error says more."""
        try:
            head = self.checks(url)[0]
        except (ToolError, ValueError, KeyError):
            raise refused
        if head != sha:
            raise HeadMoved(url, sha, head) from refused

    def _merge_stacked(self, url: str, method: str, admin: bool, sha: str) -> None:
        """GitHub merges a stacked PR only through its async API, with those below it.

        An admin passes branch protection without asking. Bypassing a ruleset works only on the bottom PR, so it's the second try.
        """
        try:
            self._merge_async(url, method, False, sha)
        except ToolError:
            if not admin:
                raise
            self._merge_async(url, method, True, sha)

    def _merge_async(self, url: str, method: str, bypass: bool, sha: str) -> None:
        owner, repo, _, number = url.rstrip("/").split("/")[-4:]
        path = f"repos/{owner}/{repo}/pulls/{number}/merge-async"
        found = run_json("gh", "api", "-X", "PUT", path, "-f", f"merge_method={method}", "-F", f"bypass_rules={str(bypass).lower()}", "-f", f"sha={sha}")
        for _ in range(MERGE_POLLS):
            if found["status"] in ("merged", "enqueued"):
                return
            if found["status"] != "pending":  # failed, or cancelled, as a push does
                raise ToolError(f"GitHub didn't merge {url}: {(found.get('details') or {}).get('message') or found['status']}")
            time.sleep(MERGE_POLL_SECONDS)
            found = run_json("gh", "api", f"{path}/{found['details']['uuid']}")
        raise ToolError(f"GitHub is still merging {url}. The board catches up once it lands.")

    def against_base(self, url: str, head: str) -> dict[str, Any]:
        """How far head is behind its base branch, and the base's head. GitHub's mergeStateStatus says BEHIND only where branch protection asks for it, so the two are compared."""
        pr = run_json("gh", "pr", "view", url, "--json", "baseRefName,mergeable")
        found = self._compare(url, pr["baseRefName"], head)
        theirs = None
        if found["behind_by"]:
            try:
                theirs = _paths(self._compare(url, head, found["base_commit"]["sha"]))
            except (ToolError, ValueError) as failed:  # not knowing brings the PR up to date
                print(f"reading what {pr['baseRefName']} changed since {url}: {failed}")
        return {"behind": found["behind_by"], "base": found["base_commit"]["sha"], "branch": pr["baseRefName"], "mergeable": pr.get("mergeable") or "UNKNOWN", "files": _paths(found), "theirs": theirs}

    def behind(self, url: str, base: str, head: str) -> int:
        return self._compare(url, base, head)["behind_by"]

    def files_between(self, url: str, old: str, new: str) -> list[str] | None:
        """The files changed from one commit of the base to a later one. None where the list may be cut short, or old isn't on the way to new."""
        found = self._compare(url, old, new)
        return None if found["behind_by"] else _paths(found)

    def tested_base(self, url: str, head: str, checks: list[dict[str, str]], required: list[str]) -> str:
        """The commit of the base that the PR's checks ran on, or nothing where that can't be told: docs/how-to/deploy.md, "Checks against the base".

        It's the first parent of GitHub's merge commit for the PR. GitHub can remake that commit after the checks ran, so it must be older than each run behind them.
        """
        made = run_json("gh", "pr", "view", url, "--json", "potentialMergeCommit")["potentialMergeCommit"]
        if not made:
            return ""
        api, number = f"repos/{owner_repo(url)}", int(url.rstrip("/").split("/")[-1])
        commit = run_json("gh", "api", f"{api}/commits/{made['oid']}")
        parents = [parent["sha"] for parent in commit["parents"]]
        if len(parents) != 2 or parents[1] != head:
            return ""
        found = run_json("gh", "api", f"{api}/actions/runs?head_sha={head}&per_page=100")
        if found["total_count"] > len(found["workflow_runs"]):
            return ""
        runs = {str(run["id"]): run for run in found["workflow_runs"]}
        passed, others = set(), False
        for check in checks:
            match = RUN_ID.search(check["link"])
            ran = runs.get(match[1], {}) if match else {}
            prs = [pr["number"] for pr in ran.get("pull_requests") or []]
            if ran.get("event") == "pull_request" and (not prs or number in prs):
                if ran["created_at"] <= commit["commit"]["committer"]["date"]:  # a rerun renews its other times
                    return ""
                if check["state"] == "SUCCESS":
                    passed.add(check["name"])
            elif ran.get("path") != CODEQL_RUN and (match or check["name"] != "CodeQL"):
                others = True
        proven = set(required) <= passed if required else passed and not others
        return parents[0] if proven else ""

    def strict(self, url: str, branch: str) -> bool:
        """Whether the base asks for an up-to-date branch. Classic protection hides that from read access, so GitHub's state for the PR stands in."""
        owner, repo = url.rstrip("/").split("/")[-4:-2]
        path, name = f"repos/{owner}/{repo}", quote(branch, safe="")
        rules = run_json("gh", "api", f"{path}/rules/branches/{name}?per_page=100")
        if any(rule["type"] == "required_status_checks" and rule["parameters"].get("strict_required_status_checks_policy") for rule in rules):
            return True
        state = run_json("gh", "pr", "view", url, "--json", "mergeStateStatus")["mergeStateStatus"]
        if state == "BEHIND":
            return True
        found = run_json("gh", "api", f"{path}/branches/{name}")
        return state in ("BLOCKED", "UNKNOWN") and found["protected"] and bool(found["protection"]["required_status_checks"]["contexts"])

    def commit_sha(self, repo: str, ref: str) -> str:
        return run_json("gh", "api", f"repos/{repo}/commits/{quote(ref)}")["sha"]

    def _rules(self, path: str, name: str) -> list[dict[str, Any]]:
        try:
            return run_json("gh", "api", f"{path}/rules/branches/{name}?per_page=100")
        except ToolError as refused:
            if "to enable this feature" not in str(refused):  # a private repo on a plan with no rules has none to enforce
                raise
            return []

    def required_checks(self, url: str, branch: str) -> list[str]:
        """The names of the checks the base requires, by its rulesets and its classic protection. Raises where it can't tell, so that never reads as none.

        Classic protection is read off the branch, which read access may see, unlike its /protection.
        """
        owner, repo = url.rstrip("/").split("/")[-4:-2]
        path, name = f"repos/{owner}/{repo}", quote(branch, safe="")
        rules = self._rules(path, name)
        if any(rule["type"] == "workflows" for rule in rules):
            raise ToolError(f"{branch} requires whole workflows, whose checks can't be named before they start")
        scans = [scan["tool"] for rule in rules if rule["type"] == "code_scanning" for scan in rule["parameters"]["code_scanning_tools"]]  # GitHub names the check of each after its tool
        found = run_json("gh", "api", f"{path}/branches/{name}")
        classic = found["protection"]["required_status_checks"]["contexts"] if found["protected"] else []
        return [check["context"] for rule in rules if rule["type"] == "required_status_checks" for check in rule["parameters"]["required_status_checks"]] + scans + classic

    def review_asked(self, url: str, branch: str) -> bool:
        """Whether the base's rules ask for a review. Raises where it can't tell, as required_checks does. Classic protection says so only to an admin."""
        owner, repo = url.rstrip("/").split("/")[-4:-2]
        path, name = f"repos/{owner}/{repo}", quote(branch, safe="")
        rules = self._rules(path, name)
        asks = [rule["parameters"] for rule in rules if rule["type"] == "pull_request"]
        if any(ask["required_approving_review_count"] or ask.get("require_code_owner_review") or ask.get("require_last_push_approval") or ask.get("required_reviewers") for ask in asks):
            return True
        found = run_json("gh", "api", f"{path}/branches/{name}")
        return bool(found["protected"] and found["protection"].get("enabled", True) and "required_pull_request_reviews" in run_json("gh", "api", f"{path}/branches/{name}/protection"))

    def closes(self, url: str) -> dict[str, list[str]]:
        """The work items GitHub says the PR closes, by number, with the labels of each. Raises where one is in another repo, there are more than it lists, or the PR comes from someone with no part in the repo, as anyone can write "closes" on theirs."""
        query = "query($url:URI!){resource(url:$url){...on PullRequest{authorAssociation baseRepository{nameWithOwner} closingIssuesReferences(first:50){totalCount nodes{number repository{nameWithOwner} labels(first:100){nodes{name}}}}}}}"
        pr = run_json("gh", "api", "graphql", "-f", f"url={url}", "-f", f"query={query}")["data"]["resource"]
        if pr["authorAssociation"] not in WRITERS:
            raise ToolError(f"{url} waits for you: its author has no part in the repo.")
        issues = pr["closingIssuesReferences"]
        if issues["totalCount"] > len(issues["nodes"]) or any(issue["repository"] != pr["baseRepository"] for issue in issues["nodes"]):
            raise ToolError(f"{url} waits for you: workshop can't read every work item it closes.")
        return {str(issue["number"]): [label["name"] for label in issue["labels"]["nodes"]] for issue in issues["nodes"]}

    def _compare(self, url: str, base: str, head: str) -> dict[str, Any]:
        owner, repo = url.rstrip("/").split("/")[-4:-2]
        return run_json("gh", "api", f"repos/{owner}/{repo}/compare/{quote(base)}...{head}")

    def _stack(self, url: str) -> dict[str, Any] | None:
        """The open GitHub stack that holds the PR, from one read of the repo's stacks."""
        owner, repo, _, number = url.rstrip("/").split("/")[-4:]
        # A PR's own record has no stack field, so its stack is found in the repo's list, whose layers are only numbers and states.
        stacks = [stack for page in run_json("gh", "api", f"repos/{owner}/{repo}/stacks", "--paginate", "--slurp") for stack in page]
        return next((stack for stack in stacks if stack.get("open") and any(pr["number"] == int(number) for pr in stack["pull_requests"])), None)

    def in_stack(self, url: str) -> bool:
        return self._stack(url) is not None

    def stack_base(self, url: str) -> str:
        """The branch under the bottom layer of the PR's stack."""
        owner, repo = url.rstrip("/").split("/")[-4:-2]
        return run_json("gh", "api", f"repos/{owner}/{repo}/stacks/{self._stack(url)['number']}")["pull_requests"][0]["base"]["ref"]

    def open_below(self, url: str) -> list[dict[str, Any]]:
        """The open PRs below this one in its GitHub stack, bottom first, as GitHub merges those with it. A PR in no stack costs one read of the repo's stacks."""
        owner, repo, _, number = url.rstrip("/").split("/")[-4:]
        stack = self._stack(url)
        if stack is None or stack["pull_requests"][0]["number"] == int(number):
            return []
        layers = run_json("gh", "api", f"repos/{owner}/{repo}/stacks/{stack['number']}")["pull_requests"]
        return [layer for layer in takewhile(lambda one: one["number"] != int(number), layers) if layer["state"] == "open"]

    def open_stack(self, url: str) -> list[str]:
        """The layers of the PR's GitHub stack from the lowest that hasn't merged to the top open one, or none where this PR is in no stack or has merged.

        A layer closed unmerged stays in between, as its commits would still land with those above it.
        Each link is built from this PR's own, as GitHub's differ once the repo is renamed. Raises where the stack lacks this PR, so that never reads as no stack.
        """
        owner, repo, _, number = url.rstrip("/").split("/")[-4:]
        if not (stack := self._stack(url)):
            return []
        every = run_json("gh", "api", f"repos/{owner}/{repo}/stacks/{stack['number']}")["pull_requests"]
        layers = [one for one in every if not one.get("merged_at")]
        while layers and layers[-1]["state"] != "open":
            layers.pop()
        if int(number) in (found := [one["number"] for one in layers]):
            return [f"{url.rstrip('/').rsplit('/', 1)[0]}/{one}" for one in found]
        if any(one["number"] == int(number) and one.get("merged_at") for one in every):
            return []
        raise ToolError(f"GitHub lists {url} in stack {stack['number']}, but not among its open layers.")

    def stale_below(self, url: str) -> dict[str, Any] | None:
        """The lowest of those that's behind its own base."""
        for layer in self.open_below(url):
            if (behind := self._compare(url, layer["base"]["ref"], layer["head"]["sha"])["behind_by"]):
                return {"url": layer["html_url"], "branch": layer["base"]["ref"], "behind": behind}
        return None

    def update_branch(self, url: str, expected: str) -> None:
        """Has GitHub merge the base into the PR's branch, which it does a moment later. It refuses if the PR's head isn't expected."""
        owner, repo, _, number = url.rstrip("/").split("/")[-4:]
        try:
            run("gh", "api", "-X", "PUT", f"repos/{owner}/{repo}/pulls/{number}/update-branch", "-f", f"expected_head_sha={expected}")
        except ToolError as refused:
            self._refuse_if_moved(url, expected, refused)
            if "merge conflict" in str(refused).lower():
                raise MergeConflict(str(refused)) from refused
            raise

    def parents(self, url: str, sha: str) -> list[str]:
        owner, repo = url.rstrip("/").split("/")[-4:-2]
        return [parent["sha"] for parent in run_json("gh", "api", f"repos/{owner}/{repo}/commits/{sha}")["parents"]]

    def open_threads(self, url: str) -> int:
        owner, repo, _, number = url.rstrip("/").split("/")[-4:]
        query = "query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n){reviewThreads(first:100){nodes{isResolved}}}}}"
        found = run_json("gh", "api", "graphql", "-F", f"o={owner}", "-F", f"r={repo}", "-F", f"n={number}", "-f", f"query={query}")
        return sum(not t["isResolved"] for t in found["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"])

    def checks(self, url: str) -> tuple[str, list[dict[str, str]]]:
        """The PR's head and its checks, check runs and commit statuses alike, so it doesn't matter which CI reports them."""
        found = run_json("gh", "pr", "view", url, "--json", "headRefOid,statusCheckRollup")
        return found["headRefOid"], _checks(found)

    def checks_done(self, url: str) -> float:
        """When the last of the PR's checks finished, or 0 where GitHub gives no time."""
        return _finished(run_json("gh", "pr", "view", url, "--json", "statusCheckRollup")["statusCheckRollup"] or [])

    def commit_checks(self, repo: str, sha: str, *, stored: bool = False) -> list[dict[str, str]]:
        """A commit's checks, check runs and commit statuses alike, without its failed Dependabot update jobs. `stored` is for a caller that only shows them, as in `etags.read`."""
        return _commit_checks(repo, sha, stored)[0]

    def ignored_checks(self, repo: str, sha: str) -> set[str]:
        """The names that only the checks commit_checks leaves out go by."""
        return _commit_checks(repo, sha)[1]

    def health(self, url: str, fresh: bool = False) -> dict[str, Any]:
        """What the watch looks at, in one read. mergeable is UNKNOWN until GitHub has worked it out. `fresh` is as in `pr_state`."""
        if not fresh and (hit := self._warmed("health", url)) is not None:
            return hit
        self.reads[owner_repo(url)] += 1
        return _health(run_json("gh", "pr", "view", url, "--json", "state,isDraft,mergeable,headRefOid,statusCheckRollup"))

    def conversation(self, url: str, fresh: bool = False) -> dict[str, Any]:
        """The PR's reviews, comments and threads, and viewer, your own login. The reply's brief and the watch both read it. `fresh` is as in `pr_state`."""
        if not fresh and (hit := self._warmed("conversation", url)) is not None:
            return hit
        self.reads[owner_repo(url)] += 1
        owner, repo, _, number = url.rstrip("/").split("/")[-4:]
        data = run_json("gh", "api", "graphql", "-F", f"owner={owner}", "-F", f"repo={repo}", "-F", f"number={number}", "-f", f"query={CONVERSATION}")["data"]
        return data["repository"]["pullRequest"] | {"viewer": data["viewer"]["login"]}

    def rerun_checks(self, work: Path, links: list[str]) -> None:
        """Runs the failed jobs again, in each GitHub Actions run or Azure Pipelines build these checks came from."""
        actions = [RUN_ID.search(link) for link in links]
        azure = [re.match(r"https://dev\.azure\.com/([^/]+)/([^/]+)/_build/results\?buildId=(\d+)", link) for link in links]
        if not all(a or b for a, b in zip(actions, azure)):
            raise ToolError("only a GitHub Actions or Azure Pipelines check can be rerun")
        # By run, not job: gh warns that the number in a job's link isn't always the id it takes.
        for number in dict.fromkeys(match[1] for match in actions if match):
            run("gh", "run", "rerun", number, "--failed", cwd=work)
        for org, project, build in dict.fromkeys(match.groups() for match in azure if match):
            run("az", "devops", "invoke", "--org", f"https://dev.azure.com/{org}", "--area", "build", "--resource", "builds", "--route-parameters", f"project={project}", f"buildId={build}", "--http-method", "PATCH", "--query-parameters", "retry=true", "--api-version", "7.1", "-o", "none", cwd=work)

    def run_head(self, pr: str, link: str) -> str:
        """The commit of the Actions run behind this link, or none where it isn't a run in the PR's repo."""
        repo = pr.rsplit("/pull/", 1)[0]
        if not (found := re.match(rf"{re.escape(repo)}/actions/runs/(\d+)(?:/|$)", link)):
            return ""
        return run_json("gh", "run", "view", found[1], "--repo", repo.split("://")[-1], "--json", "headSha")["headSha"]

    def reached(self, repo: Path, pr: str, commit: str, branches: list[str]) -> bool:
        """Whether a merged PR is on any of these branches. Promotions can squash, so if its commit isn't there, its changes can be."""
        if (hit := self._warmed("reached", repo, pr, commit, branches)) is not None:
            return hit
        changes = run("gh", "pr", "diff", pr, cwd=repo)
        for branch in branches:
            if subprocess.run(["git", "fetch", "-q", "origin", branch], cwd=repo, capture_output=True).returncode != 0:
                continue
            tip = run("git", "rev-parse", "FETCH_HEAD", cwd=repo).strip()
            if subprocess.run(["git", "merge-base", "--is-ancestor", commit, tip], cwd=repo, capture_output=True).returncode == 0:
                return True
            with tempfile.TemporaryDirectory() as scratch:
                index = {**os.environ, "GIT_INDEX_FILE": str(Path(scratch) / "index")}
                run("git", "read-tree", tip, cwd=repo, env=index)
                if subprocess.run(["git", "apply", "--cached", "--reverse", "--check"], cwd=repo, input=changes, text=True, capture_output=True, env=index).returncode == 0:
                    return True
        return False

    def remove_worktree(self, repo: Path, work: Path, keep_branch: bool = False) -> None:
        # No --force: wt refuses a dirty worktree and keeps an unmerged branch, the same as the key.
        run("wt", "remove", "--foreground", "--yes", "-C", str(repo), *(["--no-delete-branch"] if keep_branch else []), str(work))

    def processes_in(self, work: Path, panes: Sequence[str] = ()) -> list[str]:
        """What runs in a folder, less the shell of each pane and the Claude agent in front of it. What those started counts."""
        spared: set[int] = set()
        for pane in panes:
            if self.pane_exists(pane):
                found = run_json("herdr", "pane", "process-info", "--pane", pane)["result"]["process_info"]
                front = found["foreground_process_group_id"]
                spared |= {found["shell_pid"], *(p["pid"] for p in found["foreground_processes"] if p["pid"] == front and p["name"] == "claude")}
        return system.working_in(work, spared)

    def back_to_board(self, pane: str) -> None:
        """Closing the workspace you're in would drop you on whichever is next. Anywhere else, you stay put."""
        try:
            spaces = run_json("herdr", "workspace", "list")["result"]["workspaces"]
            if any(space["workspace_id"] == pane.split(":")[0] and space["focused"] for space in spaces):
                self.open_board()
        except ToolError:
            pass  # it only decides where you land

    def close_workspace(self, pane: str) -> None:
        try:
            run("herdr", "workspace", "close", pane.split(":")[0])
        except ToolError as failed:
            if "workspace_not_found" not in str(failed):  # gone already is closed
                raise

    def panes_beside(self, panes: Sequence[str]) -> bool:
        """Whether their workspace holds any other pane. One that's gone holds none."""
        try:
            found = run_json("herdr", "pane", "list", "--workspace", panes[0].split(":")[0])["result"]["panes"]
        except ToolError as failed:
            if "workspace_not_found" in str(failed):
                return False
            raise
        return any(pane["pane_id"] not in panes for pane in found)

    def pane_alive(self, pane: str) -> bool:
        return herdr_run(["herdr", "pane", "get", pane], capture_output=True).returncode == 0

    def pane_exists(self, pane: str) -> bool:
        """Whether herdr has the pane. Any other failure raises, as not being able to tell isn't a gone pane."""
        try:
            done = herdr_run(["herdr", "pane", "get", pane], capture_output=True, text=True, timeout=LOOKUP_TIMEOUT)
        except subprocess.TimeoutExpired as hung:
            raise Unanswered(f"Can't tell whether pane {pane} is there. herdr pane get ran past {LOOKUP_TIMEOUT} seconds.") from hung
        if done.returncode == 0:
            return True
        if _herdr_code(done) == "pane_not_found":
            return False
        raise Unanswered(f"Can't tell whether pane {pane} is there. herdr pane get failed: {(done.stderr or done.stdout).strip()[:200]}")

    def close_pane(self, pane: str) -> None:
        herdr_run(["herdr", "pane", "close", pane], capture_output=True)

    def open_review(self, pane: str, work: Path, against: str, reload: bool = False) -> list[dict[str, Any]]:
        """Opens hunk beside the agent, or reuses a review already open, and returns its files."""
        if reload and self.review_open(work):
            run("hunk", "session", "reload", "--repo", str(work), "--", "diff", against)
        if not self.review_open(work):
            run("herdr", "pane", "run", self.split(pane, work), f"hunk diff {against}")
            for _ in range(REVIEW_WAIT):
                if self.review_open(work):
                    break
                time.sleep(0.5)
            else:
                raise ToolError("hunk didn't open a review.")
        return run_json("hunk", "session", "review", "--repo", str(work), "--json")["review"]["files"]

    def review_open(self, work: Path) -> bool:
        return subprocess.run(["hunk", "session", "get", "--repo", str(work)], capture_output=True).returncode == 0

    def load_threads(self, work: Path) -> None:
        # Best effort, and the same script as a key: without them the review still stands.
        subprocess.run([f"{Path.home()}/.config/herdr/bin/hunk-pr-notes", "--quiet", str(work)], capture_output=True)

    def replace_notes(self, work: Path, notes: list[dict[str, Any]]) -> None:
        # Your own notes stay: clear only takes agent notes without --include-user.
        run("hunk", "session", "comment", "clear", "--repo", str(work), "--yes")
        if notes:
            run("hunk", "session", "comment", "apply", "--repo", str(work), "--stdin", stdin=json.dumps({"comments": notes}))

    def mark(self, pane: str, label: str) -> None:
        """The run's state beside its workspace in herdr's sidebar, as the $workshop token. Best effort: a closed workspace is fine."""
        token = ["--token", f"workshop={label}"] if label else ["--clear-token", "workshop"]
        herdr_run(["herdr", "workspace", "report-metadata", pane.split(":")[0], "--source", "workshop", *token], capture_output=True)

    def title(self, pane: str, label: str) -> None:
        herdr_run(["herdr", "pane", "rename", pane, *([label] if label else ["--clear"])], capture_output=True)

    def point_review(self, work: Path, pane: str) -> None:
        """Sets the pane hunk sends review comments to. hunkdiff keeps the last agent it saw in a worktree, which can be a pane workshop has closed."""
        state = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "herdr/plugins/jhochenbaum.hunkdiff"
        index, lock = state / "review-index.json", state / "review-index.json.lock"
        if not state.is_dir():
            return
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)  # the lock hunkdiff takes itself
        except OSError:
            return  # best effort: hunkdiff is writing, and its own next event wins
        try:
            os.close(fd)
            entries = json.loads(index.read_text(encoding="utf-8")) if index.exists() else {}
            key = os.path.realpath(work)
            entries[key] = {**entries.get(key, {"worktree": key, "agentName": "claude", "sent": []}), "agentPaneId": pane}
            tmp = index.with_name(f"{index.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(entries, indent=2), encoding="utf-8")
            tmp.rename(index)
        except (OSError, ValueError):
            pass
        finally:
            lock.unlink(missing_ok=True)

    def notify(self, title: str, body: str) -> None:
        # Best effort: a notification must never stop a run.
        # A click on a notification sent this way does nothing in herdr, so it says how to reach the board.
        argv = ["herdr", "notification", "show", title, "--body", f"{body} {OPEN_BOARD}", "--sound", "request"]
        for _ in range(3):
            if '"rate_limited"' not in herdr_run(argv, capture_output=True, text=True).stdout:
                return
            time.sleep(1)  # herdr shows one a second and drops the rest

    def screen(self, pane: str) -> str:
        """What a pane is showing, on one line: usually the prompt that stopped its agent. The last 300 characters only."""
        return self.screen_text(pane)[-300:]

    def screen_text(self, pane: str) -> str:
        """The whole read, as the auto-mode offer is too long for `screen`."""
        if not pane:
            return ""
        done = herdr_run(["herdr", "pane", "read", pane, "--lines", "14"], capture_output=True, text=True)
        return " | ".join(line.strip() for line in done.stdout.splitlines() if line.strip())

    def pane_text(self, pane: str) -> str:
        """All a pane shows, to tell a frozen agent from a moving one: a working Claude's spinner counts the seconds. Empty when it can't be read."""
        if not pane:
            return ""
        return herdr_run(["herdr", "pane", "read", pane, "--source", "visible"], capture_output=True, text=True).stdout

    def nudge(self, name: str, pane: str, text: str) -> None:
        """Escape first, as a frozen turn takes no prompt, and herdr would see it working already."""
        run("herdr", "pane", "send-keys", pane, "esc")
        time.sleep(2)  # for Claude Code to end the turn and take input again
        self._clear_offer(name)
        run("herdr", "agent", "prompt", name, text)

    def tell(self, name: str, text: str) -> None:
        """Sends a line to a working agent, with no key before it and no wait for its status to change."""
        run("herdr", "agent", "prompt", name, text)

    def left_running(self, mark: str) -> list[str]:
        return system.marked(mark)

    def begin_tick(self) -> None:
        """A tick asks herdr again in full. Called at the start of each, as the board's process lives on."""
        self.silent = ""
        self.asked = False
        self.unread.clear()

    def _asked(self, what: str) -> None:
        """Raises, with no call made, once a lookup this tick got no answer from herdr: a hung one would otherwise cost every run's lookup the full wait."""
        if self.silent:
            raise Unanswered(f"Can't tell whether {what}. herdr gave no answer earlier in this tick: {self.silent}")

    def agent_status(self, name: str) -> str:
        """The agent's status, or "gone" when herdr says it knows no such agent. Any other failure raises Unanswered, as a run must not end on a lookup that failed. One that gets no answer from herdr at all stops the tick's other lookups, and one unreadable answer doesn't."""
        what = f"agent {name} is alive"
        self._asked(what)
        failure, silences = "", True
        for tried in range(LOOKUP_TRIES):
            if tried:
                time.sleep(tried)
            self.asked = True
            try:
                done = herdr_run(["herdr", "agent", "get", name], capture_output=True, text=True, timeout=LOOKUP_TIMEOUT)
            except subprocess.TimeoutExpired:
                failure, silences = f"herdr agent get ran past {LOOKUP_TIMEOUT} seconds", True
                continue
            if done.returncode == 0:
                try:
                    return json.loads(done.stdout)["result"]["agent"]["agent_status"]
                except (ValueError, KeyError, TypeError):
                    failure, silences = f"herdr agent get gave an answer that can't be read: {done.stdout.strip()[:200]}", False
                    continue
            code = _herdr_code(done)
            if code == "agent_not_found":
                return "gone"
            failure, silences = f"herdr agent get failed: {(done.stderr or done.stdout).strip()[:200]}", not about_one(code)
        if silences:
            self.silent = failure
        raise Unanswered(f"Can't tell whether {what}. {failure}")

    def pane_agent_active(self, pane: str) -> bool:
        """Whether a pane holds an agent that is working or waiting on a person. A finished one is let go of as usual."""
        what = f"pane {pane} holds a live agent"
        self._asked(what)
        self.asked = True
        try:
            done = herdr_run(["herdr", "pane", "get", pane], capture_output=True, text=True, timeout=LOOKUP_TIMEOUT)
        except subprocess.TimeoutExpired:
            self.silent = f"herdr pane get ran past {LOOKUP_TIMEOUT} seconds"
            raise Unanswered(f"Can't tell whether {what}. {self.silent}") from None
        if done.returncode != 0:
            if _herdr_code(done) == "pane_not_found":
                return False
            failure = f"herdr pane get failed: {(done.stderr or done.stdout).strip()[:200]}"
            if not about_one(_herdr_code(done)):
                self.silent = failure
            raise Unanswered(f"Can't tell whether {what}. {failure}")
        try:
            pane_info = json.loads(done.stdout)["result"]["pane"]
            status = pane_info.get("agent_status") if pane_info.get("agent") else None
        except (ValueError, KeyError, TypeError, AttributeError) as bad:
            raise Unanswered(f"Can't tell whether {what}. herdr pane get gave an answer that can't be read: {bad}") from bad
        return status in ("working", "blocked")

    def start_agent(self, name: str, pane: str, files: Path, model: str = "", advisor: str = "", work: Path | None = None, servers: list[str] | None = None, before: str | None = None, wrote: Callable[[str], None] | None = None, base: str = "", effort: str = "", ttl: str = "", launch: Launch | None = None, handover: bool = False, *, flag: Path, read_only: bool = False, own: RunFolder | None = None) -> None:
        """wrote gets what went into the checkout's local settings, before the start, which can fail. flag is the file for this agent's settings, in a folder of such files only."""
        # Run files stay out of the repo, so agents need leave to reach them. Settings given here win over the repo's.
        # The cache TTL goes here too, as this beats the local file a later step rewrites.
        own = own or RunFolder(files)
        settings = with_launch(agent_settings(work, servers, base, grant=launch.grant if launch else (), run_folder=own) | {k: v for k, v in (("advisorModel", advisor), ("promptCacheTtl", ttl)) if v}, launch)
        # A file, as herdr types the command into the pane, and a shell that isn't ready cuts a long line. No agent may edit it.
        settings["permissions"]["deny"].append(f"Edit(/{flag.parent}/**)")
        flag.parent.mkdir(parents=True, exist_ok=True)
        write_private(flag, json.dumps(with_guard(with_token(settings, self.env_for(read_only), self.new_session), flag)))
        if work is not None:
            written = self.keep_settings(work, model, advisor, before, servers, base, effort, ttl, launch.handed_over() if launch and handover else launch, read_only, own)
            if wrote:
                wrote(written)
        run("herdr", "agent", "start", name, "--kind", "claude", "--pane", pane, "--", "--add-dir", str(files), "--permission-mode", permission_mode(), *(["--model", model] if model else []), *(["--effort", effort] if effort else []), "--settings", str(flag), *(launch.args if launch else []), *self.record_session(read_only, launch, role="run"), env=clean_env())

    def keep_settings(self, work: Path, model: str = "", advisor: str = "", before: str | None = None, servers: list[str] | None = None, base: str = "", effort: str = "", ttl: str = "", launch: Launch | None = None, read_only: bool = False, run_folder: RunFolder | None = None) -> str:
        """What an agent in this checkout resumes with, written without starting one."""
        pushes.guard_pushes(work, (base, *BASES))  # before every start and resume, so a run already under way gets it too
        # With both keys the file is the same for every agent, as the record of a session says which token it gets.
        env = self.env_for(True) if self.agent_token and self.read_token else self.env_for(read_only) if self.agent_token or self.read_token else None
        return keep_on_resume(work, model, advisor, self._unleashed(before), servers, base, effort, ttl, env, launch, True, run_folder=run_folder, new_session=self.new_session)  # the hook always: it holds the acting guard

    def _unleashed(self, before: str | None) -> str | None:
        """What the local settings held, less any token of workshop's and what has an agent use one. A token a person put there stays."""
        if not before:
            return before
        found = json.loads(before)
        mine = {self.agent_token, self.read_token} - {""}
        env = found.get("env", {})
        env = {k: v for k, v in (gh_login.without(env) if gh_login.ours(env) else env).items() if not (k in TOKEN_KEYS and v in mine)}
        return json.dumps(found | {"env": env} if "env" in found else found)

    def local_settings(self, work: Path) -> str | None:
        path = work / LOCAL_SETTINGS
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None

    def restore_settings(self, work: Path, text: str) -> None:
        path = work / LOCAL_SETTINGS
        path.parent.mkdir(exist_ok=True)
        write_private(path, text)  # never through a link an agent left there

    def launched_settings(self, pane: str) -> dict[str, Any]:
        """The --settings the agent in this pane is running with, from its process."""
        found = run_json("herdr", "pane", "process-info", "--pane", pane)["result"]["process_info"]["foreground_processes"]
        for process in found:
            argv = Path(f"/proc/{process['pid']}/cmdline").read_text(encoding="utf-8", errors="replace").split("\0")
            if "--settings" in argv[:-1]:
                given = argv[argv.index("--settings") + 1]
                return json.loads(given if given.startswith("{") else Path(given).read_text(encoding="utf-8"))
        return {}

    def launched_session(self, pane: str) -> tuple[str, str]:
        """The session id the agent in this pane was given, or "", and the environment its process started with."""
        found = run_json("herdr", "pane", "process-info", "--pane", pane)["result"]["process_info"]["foreground_processes"]
        for process in found:
            argv, environ = (Path(f"/proc/{process['pid']}/{name}").read_text(encoding="utf-8", errors="replace") for name in ("cmdline", "environ"))
            words = argv.split("\0")
            if "--settings" in words[:-1]:
                return words[words.index("--session-id") + 1] if "--session-id" in words[:-1] else "", environ
        return "", ""

    def offered_tools(self, work: Path, since: float) -> list[str] | None:
        """The deferred and MCP tool names an agent's session in this checkout was told about, or None without a session to read."""
        sessions = [p for p in transcripts.transcripts(work).glob("*.jsonl") if p.stat().st_mtime >= since]
        names: set[str] = set()
        for path in sessions:
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                with contextlib.suppress(ValueError, AttributeError):
                    entry = json.loads(line)
                    names |= set((entry.get("attachment") or {}).get("addedNames") or [])
                    content = (entry.get("message") or {}).get("content")
                    names |= {block["name"] for block in content if isinstance(block, dict) and block.get("type") == "tool_use"} if isinstance(content, list) else set()
        return sorted(names) if sessions else None

    def turn_end(self, work: Path, files: Path, since: float) -> float:
        return transcripts.turn_end(transcripts.transcripts(work), files, since, _session_records())

    def refused(self, work: Path, since: float) -> list[str]:
        return transcripts.refused(transcripts.transcripts(work), since)

    def denied_commands(self, work: Path) -> dict[str, str]:
        return transcripts.denied_commands(transcripts.transcripts(work))

    def _clean(self, work: Path, text: str) -> str:
        """The one way out for the words of a PR."""
        from .engine_base import scrubbed

        return scrubbed(text, self.denied_commands(work))

    def denied_calls(self, work: Path, since: float, until: float) -> list[tuple[str, str, str]]:
        return transcripts.denials(transcripts.transcripts(work), since, until)

    def commands_run(self, work: Path, since: float, until: float) -> dict[str, str] | None:
        return transcripts.ran(transcripts.transcripts(work), since, until)

    def timed_calls(self, work: Path, since: float, until: float, wanted: Callable[[str], bool]) -> list[tuple[float, float]]:
        return transcripts.timed(transcripts.transcripts(work), since, until, wanted)

    def hidden_touched(self, work: Path, since: float, until: float, folder: Path, public: str, base: str) -> tuple[list[str], list[str]]:
        """What an agent's sessions in this checkout did in this window that reached the hidden tests in this folder: the calls that got through, and those the settings refused."""
        home = str(Path.home())
        spots = [str(folder), *(str(folder).replace(home, mark, 1) for mark in ("~", "$HOME", "${HOME}") if str(folder).startswith(home))]
        codes = {code for tree in hidden.trees(folder) for path in tree.rglob("*") if path.is_file() for code in hidden.code_lines(path, public)}
        return transcripts.touched(transcripts.transcripts(work), since, until, spots, codes, lambda lines: self._at_base(work, base, lines))

    def _at_base(self, work: Path, base: str, lines: set[str]) -> set[str]:
        """The lines, of these, that a file at the run's fork point holds."""
        found = subprocess.run(["git", "grep", "-h", "-F", "-f", "-", self.fork_point(work, base), "--"], cwd=work, input="\n".join(lines), capture_output=True, text=True)
        if found.returncode > 1:
            raise ToolError(f"git grep failed: {found.stderr.strip()}")
        return {line for line in lines if line in found.stdout}

    def saw(self, work: Path, since: float, text: str) -> bool:
        """Whether this text is anywhere in what an agent's sessions in this checkout hold since then."""
        return any(text in path.read_text(encoding="utf-8", errors="replace") for path in transcripts.transcripts(work).glob("**/*.jsonl") if path.stat().st_mtime >= since)

    def unread_fields(self, work: Path, since: float) -> tuple[list[str], list[str]]:
        """What an agent's transcript in this checkout lacks of what workshop reads from it, and what it couldn't show."""
        missing, unseen = transcripts.unread(transcripts.transcripts(work), since)
        return [*missing, *transcripts.unread_sessions(work, since)], unseen

    def scratchpads(self, work: Path, files: Path) -> list[str]:
        """The scratchpads of the sessions in this checkout that were given the run's folder."""
        return transcripts.scratchpads(transcripts.transcripts(work), files)

    def scratchpads_in_use(self, files: Path) -> set[str]:
        """The scratchpads of the sessions running now that weren't given the run's folder."""
        return transcripts.in_use(files)

    def remove_scratchpad(self, where: str) -> subprocess.Popen[bytes] | None:
        """Moves a scratchpad aside, so it's gone at once, and deletes it in the background: one can hold 300,000 files, and a tick holds the lock."""
        path = scratchpad_under(where)
        if not path.is_dir():
            return None  # an earlier sweep took it
        aside = path.with_name(f"{path.name}.removing-{uuid.uuid4().hex[:8]}")
        path.rename(aside)
        return subprocess.Popen(["rm", "-rf", "--", str(aside)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def talk(self, pane: str, files: Path, text: str) -> None:
        """A plain Claude session for you to talk to, not a step agent, so the run never waits on it."""
        # The prompt first: --add-dir takes several folders, and would take the prompt for one.
        # Flags only: this can run in your main checkout, whose settings are yours.
        extra = "".join(f" {part}" for part in self.record_session(True, role="talk"))
        flag = files / "talk-settings.json"
        settings = with_guard(with_token(agent_settings(prepare=False, acting=False), self.env_for(True), self.new_session), flag)
        run("herdr", "pane", "run", pane, f"claude {shlex.quote(text)} --add-dir {shlex.quote(str(files))} --settings {settings_file(flag, settings)}{extra}", env=clean_env())

    def _clear_offer(self, name: str) -> None:
        """Closes the offer to teach auto mode, or its dialog, that Claude Code can put over an idle agent. The Enter that ends a prompt would pick `1. Yes` on it and drop the text. Keys go only to an agent that shows one of them."""
        for _ in range(2):
            if on_screen(self._agent_screen(name)) not in (AUTO_MODE, AUTO_MODE_OFFER):
                return
            run("herdr", "agent", "send-keys", name, "esc")
            time.sleep(1)
        shown = on_screen(self._agent_screen(name))
        if shown in (AUTO_MODE, AUTO_MODE_OFFER):
            raise ToolError(f"{name} still shows {shown} after esc")

    def _agent_screen(self, name: str) -> str:
        done = herdr_run(["herdr", "agent", "read", name, "--source", "visible", "--lines", "14"], capture_output=True, text=True)
        return " | ".join(line.strip() for line in done.stdout.splitlines() if line.strip())

    def prompt(self, name: str, text: str) -> None:
        self._clear_offer(name)
        # Waits only until the agent has started, so "idle" afterwards means it finished.
        run("herdr", "agent", "prompt", name, text, "--wait", "--until", "working", "--timeout", "60000")

    def changes(self, work: Path) -> list[str]:
        lines = run("git", "--no-optional-locks", "status", "--porcelain", "--untracked-files=all", cwd=work, timeout=pack.SECONDS).splitlines()
        return sorted(line for line in lines if not any(f"{g}/" in line for g in GENERATED))

    def unseen_work(self, work: Path, main: Path) -> str:
        """Why a worktree holding what `git status` leaves out must stay, or nothing. Raises where git can't say."""
        if not self.current_branch(work) and not run("git", "for-each-ref", "--count=1", "--contains", "HEAD", "refs/heads", "refs/remotes", cwd=work).strip():
            return f"its HEAD is detached at {self.head(work)[:12]}, a commit no branch holds"
        found = run("git", "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--", ":(glob)**/.env*", ":(glob)**/*.db", ":(glob)**/*.sqlite*", cwd=work)
        for path in filter(None, found.split("\0")):
            if set(GENERATED) & set(Path(path).parts[:-1]):
                continue
            if not (main / path).is_file() or not filecmp.cmp(work / path, main / path, shallow=False):
                return f"git ignores {path}, and {main} has no equal copy of it"
        if skipped := marked(run("git", "ls-files", "-v", cwd=work).splitlines()):
            return f"git status skips edits to {skipped[0]}, which is marked assume-unchanged or skip-worktree"
        return self.submodule_repo(work)

    def submodule_repo(self, work: Path) -> str:
        """Why a worktree with a submodule repo of its own must stay, or nothing."""
        modules = work / run("git", "rev-parse", "--git-path", "modules", cwd=work).strip()
        if modules.is_dir() and any(modules.iterdir()):
            return f"it has a submodule repo of its own, which would go with it, in {modules}"
        for path in submodules(work):
            if (work / path / ".git").is_dir():
                where = str(work / path / ".git").encode(errors="backslashreplace").decode()
                return f"it has a submodule repo of its own, which would go with it, in {where}"
        return ""

    def tracked_changes(self, work: Path) -> list[str]:
        return run("git", "status", "--porcelain", "--untracked-files=no", cwd=work).splitlines()

    def snapshot(self, work: Path) -> str:
        """The worktree as a git tree, new files included, touching nothing. What a review looked at, whether or not it's committed."""
        excludes = [f":(exclude,glob)**/{g}/**" for g in GENERATED]
        with tempfile.TemporaryDirectory() as folder:
            index = {**os.environ, "GIT_INDEX_FILE": f"{folder}/index"}
            run("git", "add", "-A", "--", ".", *excludes, cwd=work, env=index)
            return run("git", "write-tree", cwd=work, env=index).strip()

    def proof_snapshot(self, work: Path) -> str:
        """Like snapshot, but with every tracked file, ignored ones too, as the proof writes a tree back over the worktree."""
        excludes = [f":(exclude,glob)**/{g}/**" for g in GENERATED]
        real = work / run("git", "rev-parse", "--git-path", "index", cwd=work).strip()
        with tempfile.TemporaryDirectory() as folder:
            if real.is_file():
                shutil.copy2(real, f"{folder}/index")  # with its time, which git goes by to spot a file rewritten within the same second
            index = {**os.environ, "GIT_INDEX_FILE": f"{folder}/index"}
            run("git", "add", "-A", "--", ".", *excludes, cwd=work, env=index)
            run("git", "add", "-u", "--", ".", cwd=work, env=index)
            return run("git", "write-tree", cwd=work, env=index).strip()

    def export_before(self, work: Path, base: str, into: Path) -> None:
        """Writes the repo as it was before this branch's work into the folder, where the branch or the disk holds any."""
        fork = self.fork_point(work, base)
        if self.head(work) == fork and not self.changes(work):
            return
        into.mkdir(parents=True)
        with tempfile.TemporaryDirectory() as folder:
            index = {**os.environ, "GIT_INDEX_FILE": f"{folder}/index"}
            run("git", "read-tree", fork, cwd=work, env=index)
            run("git", "checkout-index", "--all", f"--prefix={into}/", cwd=work, env=index)

    def base_tree(self, work: Path, base: str, head: str, files: list[str]) -> tuple[str, list[str]]:
        """The base's tree with these files of head's laid over it, and those head doesn't have."""
        missing = []
        with tempfile.TemporaryDirectory() as folder:
            index = {**os.environ, "GIT_INDEX_FILE": f"{folder}/index"}
            run("git", "read-tree", base, cwd=work, env=index)
            for name in files:
                inside = not name.startswith("/") and ".." not in name.split("/")
                entries = _names(work, "ls-tree", "-r", head, "--", name) if inside else []
                if not entries:
                    missing.append(name)
                for entry in entries:
                    facts, _, path = entry.partition("\t")
                    mode, _, blob = facts.split()
                    run("git", "update-index", "--add", "--replace", "--cacheinfo", f"{mode},{blob},{path}", cwd=work, env=index)
            return run("git", "write-tree", cwd=work, env=index).strip(), missing

    def with_files(self, work: Path, tree: str, files: dict[str, str]) -> str:
        """The tree with these files written into it, by path and content."""
        with tempfile.TemporaryDirectory() as folder:
            index = {**os.environ, "GIT_INDEX_FILE": f"{folder}/index"}
            run("git", "read-tree", tree, cwd=work, env=index)
            for path, content in files.items():
                copy = Path(folder) / "copy"
                copy.write_text(content, encoding="utf-8")
                blob = run("git", "hash-object", "-w", "--no-filters", str(copy), cwd=work).strip()
                run("git", "update-index", "--add", "--replace", "--cacheinfo", f"100644,{blob},{path}", cwd=work, env=index)
            return run("git", "write-tree", cwd=work, env=index).strip()

    def in_the_way(self, work: Path, head: str, base: str) -> list[str]:
        """The files on disk that laying base over head would overwrite or delete, and head doesn't hold as they are, so nothing could put them back."""
        held = set(_names(work, "ls-tree", "-r", "--name-only", head))
        # One git was told not to look at, such as with update-index --skip-worktree, can differ from what head holds under its name.
        differ = [name for name in _names(work, "diff-tree", "-r", "--no-renames", "--name-only", head, base) if name in held]
        found = {name for name, blob in _strays(work, head, differ) if blob}
        for name in _names(work, "diff-tree", "-r", "--no-renames", "--name-only", "--diff-filter=A", head, base):
            path = work
            for part in Path(name).parts:
                path = path / part
                if path.is_symlink() or not path.is_dir():
                    if os.path.lexists(path) and (at := path.relative_to(work).as_posix()) not in held:
                        found.add(at)
                    break
            else:  # a folder where base has a file, which goes with all that's in it
                inside = (Path(folder) / entry for folder, folders, names in os.walk(path) for entry in [*names, *(f for f in folders if (Path(folder) / f).is_symlink())])
                found.update(at for file in inside if (at := file.relative_to(work).as_posix()) not in held)
        return sorted(found)

    def committed(self, work: Path, folder: Path, paths: list[str]) -> tuple[list[str], list[str]]:
        """Of these paths, the ones HEAD holds, as two lists: those the file in the folder matches byte for byte and the disk has untouched, and those it differs from."""
        held = {}
        for entry in _names(work, "ls-tree", "-r", "HEAD"):
            facts, _, path = entry.partition("\t")
            held[path] = facts.split()[2]
        same, differs = [], []
        for name in (name for name in paths if name in held):
            if held[name] != run("git", "hash-object", "--no-filters", str(folder / name), cwd=work).strip():
                differs.append(name)
            elif (path := work / name).is_file() and not path.is_symlink() and run("git", "hash-object", "--no-filters", str(path), cwd=work).strip() == held[name]:
                same.append(name)
        return same, differs

    def unlay(self, work: Path, folder: Path, names: list[str]) -> list[str]:
        """Takes out the copies laid at these paths: a file HEAD holds goes back as committed, any other goes. Returns the paths it left, as the disk holds a folder there, or neither HEAD's file nor the copy, and an agent's work would be lost."""
        held = {}
        for entry in _names(work, "ls-tree", "-r", "HEAD"):
            facts, _, path = entry.partition("\t")
            held[path] = facts.split()[2]

        def blob(path: Path) -> str:
            return run("git", "hash-object", "--no-filters", str(path), cwd=work).strip()

        left = []
        for name in names:
            path = work / name
            if path.is_dir() and not path.is_symlink():
                left.append(name)
            elif path.is_file() and not path.is_symlink() and blob(path) not in {held.get(name), blob(folder / name)}:
                left.append(name)
            elif name in held:
                run("git", "checkout", "HEAD", "--", f":(literal){name}", cwd=work)
            else:
                path.unlink(missing_ok=True)
        return left

    def lay_tree(self, work: Path, before: str, after: str) -> None:
        """Writes into the worktree the files that differ between two trees, as after has them. The real index and the branch aren't touched, nor is a file the trees agree on."""
        differ = ["diff-tree", "-r", "--no-renames", "--name-only"]
        for name in _names(work, *differ, "--diff-filter=D", before, after):
            path = work / name
            if path.is_symlink() or path.is_file():
                path.unlink()
                for parent in path.parents:
                    if parent == work or any(parent.iterdir()):
                        break
                    parent.rmdir()
        if not (changed := _names(work, *differ, "--diff-filter=AMT", before, after)):
            return
        with tempfile.TemporaryDirectory() as folder:
            index = {**os.environ, "GIT_INDEX_FILE": f"{folder}/index"}
            run("git", "read-tree", after, cwd=work, env=index)
            done = subprocess.run(["git", "checkout-index", "-f", "-z", "--stdin"], cwd=work, env=index, input=b"".join(os.fsencode(name) + b"\0" for name in changed), capture_output=True)
            if done.returncode != 0:
                raise ToolError(f"git checkout-index failed: {done.stderr.decode(errors='replace').strip()}")
        kept = {work / name for name in _names(work, "ls-tree", "-r", "--name-only", after)}
        for path in (work / name for name in changed if name.endswith(".py")):
            for stale in path.parent.glob(f"__pycache__/{glob.escape(path.stem)}.*.pyc"):  # Python runs it in place of a file with its size and second
                if stale not in kept:
                    stale.unlink(missing_ok=True)

    def kept_edits(self, work: Path, base: str, head: str) -> list[tuple[str, str]]:
        """The files laying head back over base would overwrite that no longer hold what base has, each with the blob its content is now kept in. The blob is empty where there's nothing to keep, as for a file that has gone."""
        return _strays(work, base, _names(work, "diff-tree", "-r", "--no-renames", "--name-only", head, base))

    def touched(self, work: Path, before: str, after: str) -> list[str]:
        """The files that differ between two snapshots. Trees, as a file that was already modified looks the same to git status."""
        return _names(work, "diff-tree", "-r", "--name-only", before, after)

    def blobs(self, work: Path, ref: str) -> dict[str, str]:
        """The mode and hash of each file in a tree, by path."""
        return {path: held for held, _, path in (line.partition("\t") for line in _names(work, "ls-tree", "-r", ref))}

    def listed(self, work: Path, pattern: str) -> list[str]:
        """The files a pattern finds in the worktree, new ones included and ignored ones left out."""
        found = _names(work, "ls-files", "--cached", "--others", "--exclude-standard", "--", f":(glob){pattern}")
        return sorted({path for path in found if (work / path).is_file()})

    def edits(self, work: Path, since: str, path: str) -> bool:
        """Whether a file differs from the commit, committed or not. No snapshot, which would cost the review its own."""
        return bool(_names(work, "diff", "--name-only", since, "--", path)) or bool(run("git", "status", "--porcelain", "--untracked-files=all", "--", path, cwd=work).strip())

    def patch(self, work: Path, before: str, after: str) -> str:
        """The diff between two commits or trees, as text."""
        done = subprocess.run(["git", "diff", "--no-ext-diff", "--no-textconv", before, after, "--"], cwd=work, capture_output=True)
        if done.returncode != 0:
            raise ToolError(f"git diff failed: {done.stderr.decode(errors='replace').strip()}")
        return done.stdout.decode(errors="replace")

    def blamed(self, work: Path, since: str, path: str, first: int, last: int) -> list[int] | None:
        """Those of a file's lines that the branch changed since a commit, committed or not. None where the worktree doesn't hold them all."""
        root = Path(os.path.realpath(work))
        file = Path(os.path.realpath(root / path))  # a link is read as the file it names, and `resolve` raises on one that loops
        if file.is_relative_to(root) and not file.exists() and len(ends := self.listed(work, f"**/{glob.escape(path)}")) == 1:
            file = Path(os.path.realpath(root / ends[0]))  # the path was only the end of one
        if not file.is_relative_to(root) or not file.is_file():
            return None
        text, name = file.read_bytes(), str(file.relative_to(root))
        if not 1 <= first <= last <= text.count(b"\n") + bool(text and not text.endswith(b"\n")):
            return None
        if _names(work, "ls-files", "--others", "--exclude-standard", "--", f":(literal){name}"):  # blame refuses a file git doesn't track
            return list(range(first, last + 1))
        # `--no-ignore-revs-file`, or a branch could list its own commit and its lines would look old.
        try:
            # Not `run`, which turns a carriage return into a new line: features/pre_existing.md.
            done = subprocess.run(["git", "blame", "--incremental", "--root", "--no-ignore-revs-file", "--no-textconv", "-L", f"{first},{last}", f"^{since}", "--", name], cwd=work, capture_output=True, timeout=pack.SECONDS)
        except subprocess.TimeoutExpired:
            raise ToolError(f"git blame ran past {pack.SECONDS:g} seconds") from None
        if done.returncode != 0:
            raise ToolError(f"git blame failed: {done.stderr.decode(errors='replace').strip()}")
        old, lines, commit = set(), [], ""
        for line in done.stdout.decode(errors="replace").split("\n"):
            if group := re.fullmatch(r"([0-9a-f]{40,64}) \d+ (\d+) (\d+)", line):
                commit = group[1]
                lines += [(commit, int(group[2]) + n) for n in range(int(group[3]))]
            elif line == "boundary":  # git gives this once a commit, at its first lines
                old.add(commit)
        return sorted(number for commit, number in lines if commit not in old)

    def tree_id(self, work: Path, ref: str) -> str:
        """The tree a commit holds, or the tree itself."""
        return run("git", "rev-parse", "--verify", f"{ref}^{{tree}}", cwd=work).strip()

    def pack(self, work: Path, before: str, after: str, skip: Sequence[str] = ()) -> str:
        return pack.build(work, before, after, skip)

    def stage(self, work: Path) -> None:
        excludes = [f":(exclude,glob)**/{g}/**" for g in GENERATED]
        run("git", "add", "-A", "--", ".", *excludes, cwd=work)

    def claude_usage(self) -> str:
        """Live limits, for every machine on the account. It costs no tokens, and reads stdin unless told not to."""
        try:
            return subprocess.run(["claude", "-p", "/usage", "--no-session-persistence"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=USAGE_TIMEOUT).stdout
        except (OSError, subprocess.TimeoutExpired):
            return ""

    def claude(self, prompt: str, model: str, tools: list[str], add_dirs: Sequence[Path] = (), user_settings_only: bool = False, timeout: float = CHAT_TIMEOUT, max_usd: float = 0, writes: bool = False, tags: dict[str, str] | None = None) -> dict[str, Any]:
        """One call with only these tools, or none, on stdin because --allowedTools takes all that follows it. Its dollars are the API equivalent, like everything else here. Tags tell a collector whose spend it is."""
        # Allowing tools removes none, and these calls read what others wrote. One that needs a connector keeps them.
        settings = agent_settings(bases=False)  # less the rules on bases: docs/reference/safety.md
        if any(t.startswith("mcp__") for t in tools):
            settings = {"permissions": {"deny": [rule for rule in settings["permissions"]["deny"] if rule != "mcp__*"]}, "hooks": settings["hooks"]}
        if tags:  # in the settings, as the env block of your own settings beats the process environment
            settings = settings | {"env": {OTEL_TAGS: otel_tags(tags)}}
        settings = with_token(settings, token_env(self.agent_token) if writes else self.env_for(True), self.new_session)  # a publisher writes, so it keeps the builder's
        session = self.record_session(not writes)
        # Never started in a checkout, whose own settings, hooks and CLAUDE.md would load: one is only a folder to read.
        reach = [*(["--add-dir", *map(str, add_dirs)] if add_dirs else []), *(["--setting-sources", "user"] if user_settings_only else [])]
        cap = ["--max-budget-usd", str(max_usd)] if max_usd else []
        # Your own settings can allow more than a call asks for, so a call that reads a checkout has no other tools at all.
        only = ["--tools", ",".join(tools)] if add_dirs and tools else []
        # In a file, as Linux allows 128 KiB for one argument. A name of its own, as calls can overlap.
        flag = Path(os.path.abspath(state_root())) / "agent-settings" / f"one-off-{uuid.uuid4().hex}.json"
        try:
            flag.parent.mkdir(parents=True, exist_ok=True)
            try:
                write_private(flag, json.dumps(with_guard(settings, flag)))
                done = subprocess.run(["claude", "-p", "--model", model, "--output-format", "json", "--no-session-persistence", "--settings", str(flag), *reach, *only, *cap, *session, *(["--allowedTools", *tools] if tools else ["--tools", ""])], cwd=Path.home(), input=prompt, capture_output=True, text=True, timeout=timeout, env=clean_env())
            finally:
                flag.unlink(missing_ok=True)
        except (OSError, subprocess.TimeoutExpired) as failed:
            raise ToolError(f"claude failed: {failed}") from failed
        return claude_reply(done.stdout, done.stderr, model)

    def start_command(self, command: str | list[str], work: Path, output: Path, finished: Path, then: str = "", limit: float = 0, stack_dump: int = 0, env: dict[str, str] | None = None, line: Path | None = None) -> int:
        """Runs a repo's own command in the background, because it can outlast a tick. The exit code lands in finished, then the then command runs, which also runs once the command is past its limit in seconds. With line, it waits for the machine's line for full test suites, and that file gets the time it was taken."""
        # Unbuffered, so the board shows Python's output as it comes, not in blocks at the end.
        extra = {"PYTHONUNBUFFERED": "1"} | (env or {})
        env = os.environ | extra
        if stack_dump:  # a stuck pytest test then says where it is, before the limit stops it. Anything else ignores it
            env["PYTEST_ADDOPTS"] = f"{env.get('PYTEST_ADDOPTS', '')} -o faulthandler_timeout={stack_dump}".strip()
        output.write_bytes(b"")
        # Appending, so what a stopped command prints while it cleans up lands after workshop's own lines, not over them.
        with output.open("ab") as log:
            # What has a Principal use its token is dropped for the repo command alone: then is workshop, which keeps the login of its shell.
            path = f"PATH={shlex.quote(gh_login.past(env['PATH']))} " if gh_login.ours(env) and "PATH" in env else ""
            run_it = f'env $4 {path}"$5" -P -c "$6" "$7" "$8" sh -c "$1"' if line else f'env $4 {path}sh -c "$1"'
            wrapper = f'{run_it}; echo $? > "$2"; sh -c "$3" >/dev/null 2>&1'
            held = [sys.executable, HOLD, str(Path(__file__).resolve().parents[1]), str(line)] if line else []
            drop = " ".join(f"-u {k}" for k in (*TOKEN_KEYS, *sorted(env.keys() - gh_login.without(env).keys() - {*TOKEN_KEYS})) if k not in extra)
            pid = subprocess.Popen(["sh", "-c", wrapper, "sh", script(command), str(finished), then, drop, *held], cwd=work, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True, env=env).pid
        if limit and then:
            # A second past the limit, so the check has passed when it wakes. In its own session, as stopping the command would otherwise stop the wake part-way.
            watch = [LINE_WATCH, "sh", str(pid), str(finished), str(math.ceil(limit) + 1), then, str(line)] if line else [WATCH, "sh", str(pid), str(finished), str(math.ceil(time.time() + limit) + 1), then]
            subprocess.Popen(["sh", "-c", *watch], cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return pid

    def in_line(self, work: Path, since: float, until: float) -> float:
        """The seconds between the two that commands of this worktree stood in line for a full test suite."""
        from . import suite  # here, as it imports this file

        return suite.in_line(suite.waits(work, since), since, until)

    def running(self, pid: int) -> bool:
        """Whether a command started here is still there. One that ended has written its exit code, unless it was killed."""
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            pass
        return True

    def live_workshop(self, env: dict[str, str], *argv: str) -> str:
        """Runs workshop with another config and state, as a live check keeps its own."""
        return run(str(Path(__file__).resolve().parent.parent / "bin" / "workshop"), *argv, env=os.environ | env, timeout=600)

    def stop_command(self, pid: int, grace: float = KILL_GRACE) -> None:
        """Asks the command to stop, and kills whatever of it is left after the grace, which gives a trap time to clean up."""
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        subprocess.Popen(["sh", "-c", 'sleep "$1"; kill -9 -"$2"', "sh", str(grace), str(pid)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def commit_all(self, work: Path, message: str) -> list[str]:
        """Commits what the agents left, but for files that look like secrets. Returns their names, with the line where it's what was added that looks like one."""
        self.stage(work)
        staged = _names(work, "diff", "--cached", "--name-only", "--no-renames", "--diff-filter=AMT")
        held = [path for path in staged if self._secret(path) and not _from_merge(work, path)]
        if held:
            run("git", "reset", "-q", "--", *(f":(literal){path}" for path in held), cwd=work)
        merging, leaked = self.merging(work), []
        for path in (path for path in staged if not self._secret(path)):
            added = _leaks(work, "diff", "--cached", "--diff-filter=AMT", "--", f":(literal){path}")
            theirs = None
            if added and merging:  # the base's lines show as added, and they're its own
                done = subprocess.run(["git", "cat-file", "blob", f"MERGE_HEAD:{path}"], cwd=work, capture_output=True)
                if done.returncode == 0:
                    theirs = set(done.stdout.decode(errors="replace").split("\n"))
                    added = [one for one in added if one[2] not in theirs]
            if added:
                # In a merge the base's copy goes in, as ours from before it would undo the base's changes. The file on disk keeps both.
                run("git", "reset", "-q", *(["MERGE_HEAD"] if theirs is not None else []), "--", f":(literal){path}", cwd=work)
                leaked += [f"{path}:{number}" for _, number, _ in added]
        if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=work).returncode != 0:
            done = subprocess.run(["git", "commit", "-m", message], cwd=work, capture_output=True, text=True)
            if done.returncode != 0:
                raise CommitRefused(f"git commit failed:\n{done.stdout.strip()}\n{done.stderr.strip()}".strip())
        return held + leaked

    def _secret(self, path: str) -> bool:
        """A file that looks like a secret, or the local settings while they hold the agent token, should an agent's .gitignore let them in."""
        return looks_secret(path) or (bool(self.agent_token or self.read_token) and path == LOCAL_SETTINGS)

    def merging(self, work: Path) -> bool:
        return subprocess.run(["git", "rev-parse", "--quiet", "--verify", "MERGE_HEAD"], cwd=work, capture_output=True).returncode == 0

    def clashing(self, work: Path, commit: str) -> list[str]:
        """The files a merge of a fetched commit would leave in conflict. The checkout isn't touched."""
        done = subprocess.run(["git", "merge-tree", "--write-tree", "--name-only", "--no-messages", "HEAD", commit], cwd=work, capture_output=True, text=True)
        if done.returncode not in (0, 1):
            raise ToolError(f"git merge-tree failed: {done.stderr.strip()}")
        return done.stdout.splitlines()[1:]

    def merge_in(self, work: Path, commit: str) -> None:
        """Merges a commit that's been fetched into HEAD. One that fails leaves the checkout as it was."""
        if self.merging(work):  # before the abort below, which would throw that one away
            raise Conflict(f"a merge is already in progress in {work}")
        done = subprocess.run(["git", "merge", "--no-edit", commit], cwd=work, capture_output=True, text=True)
        if done.returncode != 0:
            subprocess.run(["git", "merge", "--abort"], cwd=work, capture_output=True)
            raise Conflict((done.stdout + done.stderr).strip())

    def undo(self, work: Path, old: str) -> list[str]:
        """The commands that revert what's been committed since old, newest first. One can't cover both kinds, as a merge needs its first parent named."""
        found = run("git", "log", "--first-parent", "--format=%H %P", f"{old}..HEAD", cwd=work).splitlines()
        return [f"git revert {'-m 1 ' if len(parents) > 1 else ''}{commit[:12]}" for commit, *parents in (line.split() for line in found) if old not in parents[1:]]  # a merge of old itself brought in nothing that wasn't pushed already

    def scan(self, work: Path, since: str) -> str:
        """What the scanners find in the files changed since, uncommitted and new ones included."""
        try:
            changed = _names(work, "diff", "--name-only", "--no-renames", "--diff-filter=d", since, self.proof_snapshot(work), "--")
        except (ToolError, OSError):
            return "- Every scanner skipped, so nothing is known: git couldn't list the changed files"
        return scanners.scan(work, changed)

    def secrets_committed(self, work: Path, since: str, base: str) -> list[str]:
        """Files that look like secrets, and lines that do as path:line, added or changed by a commit after since that isn't the base's. A merge counts only what differs from both its sides."""
        commits = ["--format=", "--diff-merges=combined", "--diff-filter=AMT", f"{since}..HEAD", f"^origin/{base}", "--"]
        named = {path for path in _names(work, "log", "--name-only", "--no-renames", *commits) if self._secret(path)}
        return sorted(named | {f"{path}:{number}" for path, number, _ in _leaks(work, "log", *commits) if not self._secret(path)})

    def branch_secrets(self, work: Path, base: str) -> list[str]:
        """Files that look like secrets in any of the branch's own commits, as one removed later still ships in the history."""
        return self.secrets_committed(work, f"origin/{base}", base)

    def rule_changes(self, work: Path, base: str) -> list[str]:
        """The files that set rules which the branch changes, deletions included."""
        return [path for path in _names(work, "diff", "--name-only", "--no-renames", f"origin/{base}...HEAD", "--") if sets_rules(path)]

    def check_changes(self, work: Path, base: str) -> list[str]:
        """The files that set tests, linting, type checks, coverage or CI which the branch changes, deletions included."""
        return self.check_edits(work, self.fork_point(work, base))

    def check_edits(self, work: Path, old: str) -> list[str]:
        """The files that set those which commits after old change. A sectioned one counts only where a check section differs."""
        found = []
        for path in _names(work, "diff", "--name-only", "--no-renames", old, "HEAD", "--"):
            name = path.rsplit("/", 1)[-1].lower()
            if sets_checks(path) or name in SECTIONED and sections_differ(name, self.file_at(work, old, path), self.file_at(work, "HEAD", path)):
                found.append(path)
        return found

    def test_edits(self, work: Path, fork: str, added: bool = False) -> str:
        """What the worktree adds to and takes from files the fork point has, committed or not, with no context lines.

        `added` puts in the files the fork point hasn't got, whole.
        """
        shape = ["--no-color", "--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/"]  # whatever your git config says
        done = subprocess.run(["git", "-c", "core.quotepath=false", "diff", "-U0", "-M", f"--diff-filter={'AMR' if added else 'MR'}", *shape, fork, "--"], cwd=work, capture_output=True)
        if done.returncode != 0:
            raise ToolError(f"git diff failed: {done.stderr.decode(errors='replace').strip()}")
        return done.stdout.decode(errors="replace")

    def changed_lines(self, work: Path, base: str) -> list[tuple[str, int | None, int | None]]:
        """Each file the branch changes, with its lines added and deleted, None for a binary one. A rename counts as both its paths."""
        return _numstat(work, f"origin/{base}...HEAD")

    def sized_lines(self, work: Path, base: str) -> int:
        """Lines the branch adds and deletes, committed or not, with lockfiles and generated files left out: features/big_diff.md."""
        from .app_evidence import LOCKFILES  # here, as it imports a module that imports this one

        fork = self.fork_point(work, base)
        rows = _numstat(work, fork, self.proof_snapshot(work))  # not `snapshot`, which drops tracked files in the folders it skips
        # The marks are read at the fork point, so the branch can't mark its own files.
        asked = subprocess.run(["git", "check-attr", f"--source={fork}", "-z", "--stdin", "linguist-generated"], cwd=work, input=os.fsencode("".join(f"{path}\0" for path, _, _ in rows)), capture_output=True)
        if asked.returncode != 0:
            raise ToolError(f"git check-attr failed: {asked.stderr.decode(errors='replace').strip()}")
        fields = os.fsdecode(asked.stdout).split("\0")
        generated = {path for path, value in zip(fields[::3], fields[2::3]) if value in ("set", "true")}
        locks = LOCKFILES - {"requirements.txt"}  # often written by hand
        return sum((added or 0) + (deleted or 0) for path, added, deleted in rows if path not in generated and Path(path).name not in locks)

    def changed_parts(self, work: Path, base: str, ref: str = "HEAD") -> list[str]:
        """Each part of a file the branch changes, as `path#name` or a bare path. A new class field, method or dict row ends in `NEW`."""
        from .features.plan_check import changed  # a feature file imports the engine, which imports this

        return changed(work, base, ref)

    def planned_parts(self, work: Path, planned: list[str]) -> list[str]:
        """The planned list, with a new class field, method or dict row marked `NEW`, and the bare path for any other part not in its file."""
        from .features.plan_check import planned_parts

        return planned_parts(work, planned)

    def changed_since(self, repo: Path, url: str, base: str, fork: str, handed: str, merge_commit: str, head: str) -> int | None:
        """Lines the merged head differs by from the commit handed over, once that's moved onto the base the head ended on. None where moving it conflicts.

        Run in the main checkout, as the run's worktree may be gone. A binary file counts as 1.
        """
        number = url.rstrip("/").rsplit("/", 1)[-1]
        # The PR's own ref holds a head pushed from elsewhere, even once its branch is deleted.
        run("git", "fetch", "-q", "origin", f"refs/pull/{number}/head", f"refs/heads/{base}", cwd=repo)
        # The merge commit's first parent is the base before the merge, however it merged. The base as it is now would hold the head already.
        onto = run("git", "merge-base", f"{merge_commit}^1", head, cwd=repo).strip()
        # A fork further back means the commits below went in with this one, so nothing under the handover has moved.
        if subprocess.run(["git", "merge-base", "--is-ancestor", onto, fork], cwd=repo, capture_output=True).returncode != 0:
            done = subprocess.run(["git", "merge-tree", "--write-tree", f"--merge-base={fork}", onto, handed], cwd=repo, capture_output=True, text=True)
            if done.returncode == 1:
                return None  # counting it would count the conflict markers
            if done.returncode != 0:
                raise ToolError(f"git merge-tree failed: {done.stderr.strip()}")
            handed = done.stdout.splitlines()[0]
        return sum(1 if added is None else added + (deleted or 0) for _, added, deleted in _numstat(repo, handed, head))

    def file_at(self, work: Path, ref: str, path: str) -> str | None:
        """A file as a commit has it, or None where it has none."""
        done = subprocess.run(["git", "cat-file", "blob", f"{ref}:{path}"], cwd=work, capture_output=True)
        return done.stdout.decode("utf-8", errors="replace") if done.returncode == 0 else None

    def listed_at(self, work: Path, ref: str, folder: str) -> list[str]:
        """The files a commit has directly in a folder."""
        return _names(work, "ls-tree", "--name-only", ref, "--", f"{folder}/")

    def read_file(self, path: Path) -> str | None:
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None

    def ahead(self, work: Path, base: str) -> int:
        return int(run("git", "rev-list", "--count", f"origin/{base}..HEAD", cwd=work, timeout=pack.SECONDS).strip())

    def unpushed(self, work: Path, branch: str, tip: str = "HEAD") -> int:
        return int(run("git", "rev-list", "--count", f"origin/{branch}..{tip}", cwd=work).strip())

    def delete_branch(self, repo: Path, branch: str, at: str) -> None:
        """Deletes the branch only while it's still at `at` and checked out nowhere."""
        ref = f"refs/heads/{branch}"
        if where := run("git", "for-each-ref", "--format=%(worktreepath)", ref, cwd=repo).strip():
            raise ToolError(f"it's checked out in {where}")
        try:
            run("git", "update-ref", "-d", ref, at, cwd=repo)  # not `branch -D`, which also takes a commit made since the check
        except ToolError:
            if run("git", "rev-parse", ref, cwd=repo).strip() == at:
                raise
            raise ToolError("it moved after the check, so it can hold a new commit") from None
        subprocess.run(["git", "config", "--remove-section", f"branch.{branch}"], cwd=repo, capture_output=True)  # fails where it has none

    def has_branch(self, repo: Path, branch: str) -> bool:
        return subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], cwd=repo, capture_output=True).returncode == 0

    def discard(self, work: Path, paths: list[str]) -> None:
        """Puts each file back as HEAD has it, and removes those HEAD hasn't got. Each is as status gives it, so an odd name is in quotes and a rename names both. A repo inside this one stays."""
        for path in (_unquoted(name) for found in paths for name in re.findall(r'(?:^| -> )("(?:\\.|[^"\\])*"|.+?)(?= -> |$)', found)):
            if subprocess.run(["git", "cat-file", "-e", f"HEAD:{path}"], cwd=work, capture_output=True).returncode == 0:
                run("git", "restore", "--source=HEAD", "--staged", "--worktree", "--", f":(literal){path}", cwd=work)
            else:
                run("git", "rm", "-q", "--cached", "--ignore-unmatch", "--", f":(literal){path}", cwd=work)
                if not path.endswith("/"):
                    (work / path).unlink(missing_ok=True)

    def current_branch(self, work: Path) -> str:
        """The branch the worktree has checked out, or "" when HEAD is detached."""
        return run("git", "branch", "--show-current", cwd=work, timeout=pack.SECONDS).strip()

    def checked_out(self, work: Path, branch: str) -> bool:
        return self.current_branch(work) == branch

    def push(self, work: Path, branch: str) -> None:
        run("git", "push", "-u", "origin", branch, cwd=work)

    def remote_tip(self, work: Path, branch: str) -> str:
        """The branch's commit on origin, or "" where origin has no such branch."""
        if not run("git", "ls-remote", "origin", f"refs/heads/{branch}", cwd=work).strip():
            return ""
        return self.tip(work, branch)

    def made_here(self, work: Path, commit: str) -> bool:
        """Whether this worktree's HEAD has been on the commit, as it has for any an agent made and pushed here."""
        return commit in self._been_on(work, "HEAD")

    def made_elsewhere(self, work: Path, branch: str, tip: str, known: list[str]) -> bool:
        """Whether `tip` or the logs of the branch hold a commit that this worktree didn't write. What `known` reaches is on another branch."""
        known, ref, who = _commits(work, known), f"refs/heads/{branch}", "%an %ae %at"
        heads, moves, pushed = (_log_rows(work, f"%H %gs %ct {who}", "--walk-reflogs", at) for at in ("HEAD", ref, tracking_ref(branch)))
        written = {sha for sha, said, *_ in heads + moves if WRITTEN.match(said)}
        authored = {tuple(author) for _, said, committed, *author in heads + moves if AUTHORED.match(said) and committed == author[-1]}
        held = _log_rows(work, f"%H {who}", tip, *dict.fromkeys(row[0] for row in moves + pushed), "--not", *known)
        return any(sha not in written or tuple(author) not in authored for sha, *author in held)

    def lost_work(self, work: Path, branch: str, tip: str, known: list[str]) -> list[Lost]:
        """The commits at `tip` whose change the local `branch` lacks, the oldest first. What `known` reaches is on another branch. Raises where git can't tell. What counts as kept: docs/reference/safety.md."""

        def ask(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(["git", *args], cwd=work, capture_output=True, text=True, errors="replace")

        ref = f"refs/heads/{branch}"
        known = _commits(work, known)
        found = _log_rows(work, "%H %h %P %an", "--reverse", "--topo-order", tip, "--not", ref, *known)
        if not found:
            return []
        heads, moves = (_log_rows(work, "%H %gs", "--walk-reflogs", at) for at in ("HEAD", ref))
        kept = {sha for sha, in _log_rows(work, "%H", "--no-merges", ref, "--not", *known)}
        for copies, sources in reversed(_replayed(work, heads, moves, known)):
            if kept.issuperset(copies):
                kept.update(sources)
        ours = self.head(work, f"{ref}^{{tree}}")

        def merged(*args: str) -> str:
            """The tree of a clean merge, or "" where it conflicts."""
            done = ask("merge-tree", "--write-tree", *args)
            if done.returncode not in (0, 1):
                raise ToolError(f"git merge-tree failed: {done.stderr.strip()}")
            return "" if done.returncode else done.stdout.split()[0]

        lost = []
        for sha, short, above, author in found:
            parents = above.split()
            if sha in kept or len(parents) == 2 and merged(*parents) == self.head(work, f"{sha}^{{tree}}"):
                continue
            # The parent that is on the base, so putting a merge back doesn't bring the base along.
            side = next((n for n, p in enumerate(parents) if not run("git", "rev-list", "--max-count=1", p, "--not", *known, cwd=work).strip()), 0)
            if not parents or merged(f"--merge-base={parents[side]}", ref, sha) != ours:
                lost.append(Lost(short, author, f"git cherry-pick {f'-m {side + 1} ' if len(parents) > 1 else ''}-x {short}"))
        return lost

    def tip(self, work: Path, branch: str) -> str:
        run("git", "fetch", "--no-tags", "origin", tracking_refspec(branch), cwd=work)
        return run("git", "rev-parse", tracking_ref(branch), cwd=work).strip()

    def same_work(self, work: Path, was: str, now: str, base: str, sat: tuple[str, ...] = ()) -> bool:
        """Whether a branch at `now` is what `was` becomes once it sits on what `now` sits on: its old work replayed there gives the files of `now`. A move, or taking in what it sat on, passes; more work, an edit put elsewhere, or a conflict doesn't. What a commit sat on is the nearest of the merge base with the base and the `sat` commits that are its ancestors. The base is fetched first, as a look may run before anything else has. Needs git 2.40 for `--merge-base`."""
        run("git", "fetch", "origin", base, cwd=work)

        def under(commit: str) -> str:
            found = [run("git", "merge-base", f"origin/{base}", commit, cwd=work).strip()]
            found += [c for c in sat if c and c != commit and subprocess.run(["git", "merge-base", "--is-ancestor", c, commit], cwd=work, capture_output=True).returncode == 0]
            return min(found, key=lambda c: int(run("git", "rev-list", "--count", f"{c}..{commit}", cwd=work)))

        replayed = subprocess.run(["git", "merge-tree", "--write-tree", f"--merge-base={under(was)}", under(now), was], cwd=work, capture_output=True, text=True)
        return replayed.returncode == 0 and replayed.stdout.split()[0] == run("git", "rev-parse", f"{now}^{{tree}}", cwd=work).strip()

    def took_base(self, work: Path, url: str, was: str, taken: str, now: str, base: str) -> bool:
        """Whether `now` is `was` with `taken`, a commit of the base, merged in and nothing else: its files are those of a clean merge of the two. Raises Uncompared where git can't tell."""
        try:
            run("git", "fetch", "-q", "--no-tags", "origin", tracking_refspec(base), f"refs/pull/{url.rstrip('/').rsplit('/', 1)[-1]}/head", cwd=work, timeout=COMPARE_TIMEOUT)
            # `^{tree}`, as a whole sha resolves even where the clone lacks the commit
            *_, made = [run("git", "rev-parse", "--verify", f"{sha}^{{tree}}", cwd=work).strip() for sha in (was, taken, now)]
            on_base = subprocess.run(["git", "merge-base", "--is-ancestor", taken, tracking_ref(base)], cwd=work, capture_output=True, text=True)
            if on_base.returncode == 1:
                return False
            if on_base.returncode != 0:
                raise ToolError(on_base.stderr.strip())
            merged = subprocess.run(["git", "merge-tree", "--write-tree", was, taken], cwd=work, capture_output=True, text=True)
            if merged.returncode not in (0, 1):  # 1 is a conflict
                raise ToolError(merged.stderr.strip())
        except (ToolError, OSError) as failed:
            raise Uncompared(f"the files of {now[:7]} on {url} can't be compared: {failed}") from failed
        return merged.returncode == 0 and merged.stdout.split()[0] == made

    def move_onto(self, work: Path, base: str, old: str) -> None:
        """The commits after old, replayed onto the base. A conflict leaves the branch as it was."""
        if subprocess.run(["git", "rebase", "--onto", tracking_ref(base), old], cwd=work, capture_output=True).returncode != 0:
            subprocess.run(["git", "rebase", "--abort"], cwd=work, capture_output=True)
            raise Conflict(f"moving onto {base} hit a conflict")

    def force_push(self, work: Path, branch: str, lease: str = "") -> None:
        run("git", "push", f"--force-with-lease={branch}:{lease}" if lease else "--force-with-lease", "origin", branch, cwd=work)

    def retarget(self, work: Path, pr: str, base: str) -> None:
        run("gh", "pr", "edit", pr, "--base", base, cwd=work)

    def find_pr(self, work: Path, branch: str) -> str:
        """The open PR of this branch, or nothing. A PR from a fork can have the same branch name, and never counts."""
        found = run_json("gh", "pr", "list", "--head", branch, "--state", "open", "--limit", "1000", "--json", "url,isCrossRepository", cwd=work)
        return next((pr["url"] for pr in found if not pr["isCrossRepository"]), "")

    def head_branch(self, url: str) -> str:
        """The branch the PR is from, or nothing for one from a fork, which can use any name."""
        pr = run_json("gh", "pr", "view", url, "--json", "headRefName,isCrossRepository")
        return "" if pr["isCrossRepository"] else pr["headRefName"]

    def ask_copilot(self, work: Path, pr: str) -> bool:
        """Whether GitHub took the request. A repo without Copilot accepts the edit and requests nobody."""
        run("gh", "pr", "edit", pr, "--add-reviewer", "@copilot", cwd=work)
        events = run_json("gh", "api", f"repos/{{owner}}/{{repo}}/issues/{pr.rstrip('/').rsplit('/', 1)[-1]}/timeline", "--paginate", "--slurp", cwd=work)
        return any(e.get("event") == "review_requested" and (e.get("requested_reviewer") or {}).get("login", "").lower().startswith("copilot") for page in events for e in page)

    def copilot(self, work: Path, pr: str, since: float) -> tuple[bool, list[dict[str, Any]]]:
        """Whether Copilot has reviewed since then, and its open threads: id, comment, path, line and body."""
        found = run_json("gh", "api", "graphql", "-F", "owner={owner}", "-F", "repo={repo}", "-F", f"number={pr.rstrip('/').rsplit('/', 1)[-1]}", "-f", f"query={COPILOT}", cwd=work)
        pull = found["data"]["repository"]["pullRequest"]
        bot = lambda node: (node.get("author") or {}).get("login", "").startswith("copilot")  # noqa: E731
        reviewed = any(bot(r) and r["submittedAt"] and stamp(r["submittedAt"]) >= since for r in pull["reviews"]["nodes"])
        threads = [{"id": t["id"], "comment": first["databaseId"], "path": t["path"], "line": t["line"], "body": first["body"]} for t in pull["reviewThreads"]["nodes"] if not t["isResolved"] and t["comments"]["nodes"] and bot(first := t["comments"]["nodes"][0])]
        return reviewed, threads

    def answer_thread(self, work: Path, pr: str, comment: int, thread: str, body: str) -> None:
        """Replies on the thread, then resolves it. Only ever used on a bot's thread. No body means its reply is out already."""
        if body:
            run("gh", "api", f"repos/{{owner}}/{{repo}}/pulls/{pr.rstrip('/').rsplit('/', 1)[-1]}/comments/{comment}/replies", "-f", f"body={self._clean(work, body)}", cwd=work)
        try:
            run("gh", "api", "graphql", "-f", "query=mutation($id: ID!) { resolveReviewThread(input: {threadId: $id}) { thread { isResolved } } }", "-F", f"id={thread}", cwd=work)
        except Limited as held:
            held.posted = True
            raise

    def pr_context(self, url: str, work: Path) -> dict[str, Any]:
        """The PR, its checks and every review thread, resolved or not."""
        pr = run_json("gh", "pr", "view", url, "--json", "state,isDraft,mergeable,mergeStateStatus,reviewDecision,headRefOid,baseRefName,statusCheckRollup", cwd=work)
        found = run_json("gh", "api", "graphql", "-F", "owner={owner}", "-F", "repo={repo}", "-F", f"number={url.rstrip('/').rsplit('/', 1)[-1]}", "-f", f"query={PR_CONTEXT}", cwd=work)
        return pr | found["data"]["repository"]["pullRequest"] | {"checks": _checks(pr)}

    def ci_status(self, command: str, work: Path, branch: str) -> str:
        done = subprocess.run(["sh", "-c", command], cwd=work, env=clean_env({"BRANCH": branch}), capture_output=True, text=True)
        return (done.stdout + done.stderr).strip()

    def start_ci(self, command: str, work: Path, branch: str) -> None:
        run("sh", "-c", command, cwd=work, env=clean_env({"BRANCH": branch}))

    def mark_ready(self, work: Path | None, pr: str) -> None:
        """work may be None where pr is a URL, which names its repo."""
        run("gh", "pr", "ready", pr, cwd=work)

    def mark_draft(self, work: Path | None, pr: str) -> None:
        run("gh", "pr", "ready", pr, "--undo", cwd=work)

    def edit_pr(self, work: Path, pr: str, title: str, body: str) -> None:
        run("gh", "pr", "edit", pr, "--title", self._clean(work, title), "--body", self._clean(work, body), cwd=work)

    def edit_pr_body(self, work: Path, pr: str, body: str) -> None:
        run("gh", "pr", "edit", pr, "--body", self._clean(work, body), cwd=work)

    def create_pr(self, work: Path, branch: str, base: str, title: str, body: str) -> str:
        made = run("gh", "pr", "create", "--draft", "--base", base, "--head", branch, "--title", self._clean(work, title), "--body", self._clean(work, body), cwd=work)
        return made.strip().splitlines()[-1]


__all__ = ["CommitRefused", "ToolError", "Tools", "UsageLimit", "slug"]
