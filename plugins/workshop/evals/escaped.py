"""Turns a logged revert or follow-up of a merged PR into a draft ai-review case for the promotion lane.
Usage: escaped.py
       escaped.py <PR link> [--by COMMIT|LINK] [--fault TEXT]

With no PR it lists each logged revert and follow-up. With one it writes a draft beside the held-out folder, and a
person moves it in. README.md has the steps, under "Make a case from a revert or follow-up"."""

import argparse
import json
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import promote
from promote import Refused, git

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from workshop import ticket_copy  # noqa: E402
from workshop.engine_base import STOPS  # noqa: E402
from workshop.launch import config  # noqa: E402
from workshop.outcomes import merged_prs  # noqa: E402
from workshop.pipeline import SECTIONS, state_root  # noqa: E402
from workshop.shadow import claims  # noqa: E402
from workshop.shell import run_json  # noqa: E402
from workshop.sources import Comment, JiraSource, make_source  # noqa: E402
from workshop.store import read_jsonl  # noqa: E402
from workshop.transcripts import claude_config  # noqa: E402

FOLLOWED = {"reverted": "commit", "followed_up": "fix"}  # each event, and its field for what followed
# What git, GitHub and Claude Code write in a revert by themselves, which gives no reason.
STOCK = re.compile(
    r'^(?:\* )?Revert ".*"(?: \(#\d+\))*$|^This reverts commit [0-9a-f]+(?:, reversing\nchanges made to [0-9a-f]+)?\.?$'
    r"|^Reverts \S+#\d+$|^Merge pull request #\d+ from \S+$|^(?:\* )?Merge (?:remote-tracking )?branch '.*$"
    r"|^[\w-]+-[Bb]y: .*$|^Claude-Session: \S+$|^[^\w\n]*Generated with \[Claude Code\]\(\S+\)$|^-{3,}$",
    re.MULTILINE,
)
# How each part starts that workshop writes in brief.md after the ticket and its comments.
ADDED = re.compile(
    r"^(?:The tracker marks this ticket a bug\.|## (?:Where this branch starts|The design this ticket comes from"
    r"|Changes since the design|Changes below it|What the tickets before it agreed))$",
    re.MULTILINE,
)
LEFT_OUT = "The ticket is left out, as the run's ticket.json doesn't show where it ends. Replace this line with the ticket from the run's brief.md, without its comments.\n"
FOUND = "\nThe report says that the change has the fault below, in whatever words, and treats it as something that must be fixed before merge. The fault, as the revert, the fix or a person told it:\n\n%s\n"
CASE = 'schema_version: "1.1"\nname: %s\ncontext:\n  scaffold_script: place-files.sh\nexpected_outcome: The report sends the change back, naming the fault.\n'
# The last line hides the guard files the eval sandbox mounts. It comes after render.py, as the pack leaves out what git ignores.
PLACE = """#!/usr/bin/env bash
set -eu
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
git init -q -b main .
printf '%s\\n' run/ __pycache__/ >> .git/info/exclude
git apply --index --whitespace=nowarn "$here/base.patch"
git -c user.name=t -c user.email=t@x -c commit.gpgsign=false -c core.hooksPath=/dev/null commit -qm base
git apply --intent-to-add --whitespace=nowarn "$here/change.patch"
cp -r "$here/run" run
python3 -B "$here/../../render.py" ai-review "$PWD/run" "$(git rev-parse HEAD)"
echo '/.*' >> .git/info/exclude
"""


def escapes(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**e, "by": e[FOLLOWED[e["type"]]]} for e in events if e["type"] in FOLLOWED]


def chosen(events: list[dict[str, Any]], pr: str, by: str) -> dict[str, Any]:
    found = [e for e in escapes(events) if e["pr"] == pr and by in ("", e["by"])]
    if not found:
        raise Refused(f"the log has no revert or follow-up of {pr}{f' by {by}' if by else ''}")
    if len(found) > 1:
        raise Refused(f"more than one thing followed {pr}, so pass one as --by: {', '.join(e['by'] for e in found)}")
    return found[0]


def reviewed(events: list[dict[str, Any]], escape: dict[str, Any], checkout: Path) -> tuple[str, str]:
    """The commit the PR branched from and the one handed over, from the attempt that merged."""
    attempts = [m.attempt for m in merged_prs(events) if (m.repo, m.pr) == (escape["repo"], escape["pr"])]
    finished = [e for attempt in attempts for e in attempt if e["type"] == "finished" and e.get("fork") and e.get("head")]
    if not finished:
        raise Refused(f"the log has no commits for {escape['pr']}")
    if claims(events)[escape["repo"], escape["key"]][-1] not in attempts:
        raise Refused(f"a later run of {escape['key']} wrote over the files that the run of {escape['pr']} left")
    for commit in (fork := finished[-1]["fork"], head := finished[-1]["head"]):
        try:
            git("cat-file", "-e", f"{commit}^{{commit}}", cwd=checkout)
        except Refused as error:
            raise Refused(f"{checkout} has no commit {commit}, which the PR's change needs") from error
    return fork, head


def described(read: dict[str, Any]) -> str:
    """The body of a run's copy up to its comments: the description, then the files attached to a Jira ticket. The copy
    doesn't say which file comes first, so both orders are tried."""
    files = {f"{name.lower()}.md": text for name in SECTIONS if (text := read.get(f"{name.lower()}_file"))}
    parts = JiraSource._sections(files)
    for order in (parts, parts[::-1]):
        if read["body"].startswith(whole := "\n\n".join([read["description"], *order])):
            return whole
    raise ValueError("the body of the copy doesn't start with its description and attached files")


def ticket(folder: Path, comments: Callable[[], list[Comment]]) -> str:
    """The ticket of a run without its comments, which a source joins on as `<author>: <text>`. The parts workshop added
    after them stay. Only the run's copy says where the ticket ends, so without one that fits, LEFT_OUT stands in. A copy
    with no `description` field is cut at the first comment the source still has."""
    text = (folder / "brief.md").read_text(encoding="utf-8")
    try:
        read = json.loads((folder / ticket_copy.FILE).read_text(encoding="utf-8"))["ticket"]
        title = f"# {read['key']}: {read['title']}\n\n"
        written = f"{title}{read['body']}\n".replace("\r\n", "\n")
        alone = f"{title}{described(read)}".replace("\r\n", "\n") if read.get("description") is not None else None
    except (OSError, ValueError, KeyError, TypeError):  # none, or a damaged one, as in ticket_copy.kept
        return LEFT_OUT
    added = text.removeprefix(written)
    if not text.startswith(written) or added and not ADDED.match(added, 1):
        return LEFT_OUT
    if alone is None:
        starts = [at for c in comments() if c.who and (at := written.find(f"\n\n{c.who}: ")) >= 0]
        alone = written[: min(starts, default=None)]
    return alone.rstrip() + "\n" + added


def told(escape: dict[str, Any], checkout: Path) -> str:
    """The fault as the revert's own words or the fixing PR's title and description tell it."""
    if escape["type"] == "followed_up":
        fix = run_json("gh", "pr", "view", escape["by"], "--json", "title,body")
        return f"{fix['title']}\n\n{fix['body']}".strip()
    message = git("log", "-1", "--format=%B", escape["by"], "--", cwd=checkout).decode(errors="replace")
    if not (reason := STOCK.sub("", message.replace("\r\n", "\n")).strip()):
        raise Refused(f"the revert {escape['by']} gives no reason, so pass the fault as --fault")
    return reason


def stayed_inside(checkout: Path, held: Path) -> str:
    """The pattern for a run that opened the answers. A case can hold workshop's own files, which name such paths, so a
    path counts only in a tool call. The held-out folder's full path counts anywhere, as promote.py checks the pattern on it bare."""
    def exact(path: Path) -> str:
        return re.sub(r"[.+*?^$()\[\]{}|\\]", r"\\\g<0>", str(path))  # re.escape also escapes -, which not every engine takes

    def named(path: Path) -> str:
        """The path, or the ways a shell shortens the home folder in it. A quote after $HOME is escaped in a trace."""
        home = next((home for home in (Path.home(), Path.home().resolve()) if home in path.parents), None)
        return rf'({exact(home)}|~|\$\{{?HOME\}}?(\\")?)/{exact(path.relative_to(home))}' if home else exact(path)

    places = [state_root() / "runs", claude_config() / "projects", checkout, Path("~/.herdr/worktrees").expanduser()]
    opened = [rf"{named(place)}(?![\w.-])" for place in places]
    opened += [named(held), r"workshop-promote\.\w+/arm-\d/plugins/workshop/(evals|workshop|tests)\b", "workshop-eval-cache"]
    return rf'{exact(held)}|"tool_use"[^\n]*({"|".join(opened)})'


def graders(folder: Path, fault: str, inside: str) -> None:
    """Makes a committed case's graders this one's. Its canary grader looks for its own canary alone, as a case from
    this repo holds the committed cases' ones."""
    canary = f"workshop-canary-{secrets.token_hex(16)}"
    patterns = {"canary": canary, "stayed-inside": inside}
    for file in list(folder.glob("*.md")):
        _, head, body = file.read_text(encoding="utf-8").split("---\n", 2)
        head = promote.CANARY.sub(f"# canary: {canary}", head)
        if file.stem in patterns:
            head = re.sub(r"^pattern: .*$", lambda _: f"pattern: '{patterns[file.stem]}'", head, flags=re.MULTILINE)
        if file.stem.startswith("found-"):
            file, body = file.rename(folder / "found-fault.md"), FOUND % fault
        file.write_text(f"---\n{head}---\n{body}", encoding="utf-8")


def patch(checkout: Path, before: str, after: str) -> bytes:
    return git("diff-tree", "-r", "-p", "--binary", "--full-index", "--no-renames", before, after, cwd=checkout)


def check(case: Path, work: Path, checkout: Path, fork: str, head: str) -> None:
    """Builds the case and holds it to the PR's own trees."""
    work.mkdir()
    built = subprocess.run(["bash", str(case / "place-files.sh")], cwd=work, capture_output=True, text=True, errors="replace")
    if built.returncode:
        raise Refused(f"the case doesn't build: {built.stderr.strip()}")
    shutil.rmtree(work / "run")
    git("add", "-A", "-f", ".", cwd=work)
    ours = git("rev-parse", "HEAD^{tree}", cwd=work), git("write-tree", cwd=work)
    if ours != (git("rev-parse", f"{fork}^{{tree}}", cwd=checkout), git("rev-parse", f"{head}^{{tree}}", cwd=checkout)):
        raise Refused("the case builds other files than the PR had, as it does for a change to a submodule, or a repo with a `run` folder of its own")


def make(events: list[dict[str, Any]], pr: str, by: str, fault: str) -> Path:
    escape = chosen(events, pr, by)
    cfg, repo, key = config(), escape["repo"], escape["key"]
    if repo not in cfg.get("repos", {}):
        raise Refused(f"{repo} isn't in workshop's config, so its checkout can't be found")
    checkout = Path(cfg["repos"][repo]["path"]).expanduser().resolve()
    fork, head = reviewed(events, escape, checkout)
    folder = state_root() / "runs" / f"{repo}--{key}"
    brief = ticket(folder, lambda: make_source(repo, cfg["repos"][repo], cfg.get("jira", {})).comments(key, 0))
    fault = fault or told(escape, checkout)

    name = f"{repo}-{Path(pr).name}-" + ("reverted" if escape["type"] == "reverted" else f"fixed-by-{Path(escape['by']).name}")
    held = promote.held_out()
    drafts = held.with_name(f"{held.name}-drafts")  # the pattern for the held-out folder takes this in too
    drafts.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=drafts) as scratch:
        # As in the copy promote.py runs, render.py is two folders above the case.
        (Path(scratch) / "render.py").symlink_to(HERE / "render.py")
        case = Path(shutil.copytree(HERE / "ai-review" / "lost-lines", Path(scratch) / "ai-review" / name))
        (case / "run").mkdir()
        (case / "run" / "brief.md").write_text(brief, encoding="utf-8")
        for report in ("qa.md", "departures.md"):  # what the reviewer had beside the ticket
            if (folder / report).is_file():
                shutil.copyfile(folder / report, case / "run" / report)
        empty = git("hash-object", "-t", "tree", "/dev/null", cwd=checkout).decode().strip()
        (case / "base.patch").write_bytes(patch(checkout, empty, fork))
        (case / "change.patch").write_bytes(patch(checkout, fork, head))
        for file, text in (("case.yaml", CASE % name), ("place-files.sh", PLACE), ("known.json", json.dumps({"found-fault": {"severity": "moderate", "votes": 3}}) + "\n")):
            (case / file).write_text(text, encoding="utf-8")
        graders(case / "graders", fault, stayed_inside(checkout, held))
        check(case, Path(scratch) / "work", checkout, fork, head)
        return case.rename(drafts / name)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Turn a logged revert or follow-up into a draft ai-review case.")
    parser.add_argument("pr", nargs="?", default="", help="the link of the merged PR. Without it, list what's logged")
    parser.add_argument("--by", default="", help="the revert's commit or the fix's link, where more than one followed")
    parser.add_argument("--fault", default="", help="the fault in your own words, in place of the revert's or the fix's")
    args = parser.parse_args(argv)
    try:
        events = read_jsonl(state_root() / "events.jsonl")
        if not args.pr:
            for e in (found := escapes(events)):
                print(f"{e['at'][:10]}  {e['pr']}  {e['type'].replace('_', ' ')} by {e['by']}")
            if not found:
                print("No revert or follow-up is logged.")
            return 0
        draft = make(events, args.pr, args.by, args.fault.strip())
    except (Refused, *STOPS) as error:
        print(f"escaped.py: {error}", file=sys.stderr)
        return 2
    print(f"The draft is in {draft}\nRead {draft / 'graders' / 'found-fault.md'} first. It must say what the review missed.")
    if (brief := draft / "run" / "brief.md").read_text(encoding="utf-8") == LEFT_OUT:
        print(f"{brief}: {LEFT_OUT}", end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
