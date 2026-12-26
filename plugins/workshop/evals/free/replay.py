"""The free eval lane: drives workshop's engine through each case with stand-in agents and recorded gh answers. No model, network or credentials.

Usage: replay.py [--case NAME] [--out DIR]
"""

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest import mock

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[1]
sys.path[:0] = [str(PLUGIN), str(PLUGIN / "tests")]

from fakes import FakeSource, FakeThrottle, FakeWorkItems, FakeTools  # noqa: E402
from workshop import __main__ as cli, adr, launch, reconcile, workstreams  # noqa: E402
from workshop.engine import CI_SETTLE, Engine  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.review import decisions  # noqa: E402
from workshop.sources import PrepareSource, WorkItem, noted  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tick import ask_lead, check_work_items  # noqa: E402
from workshop.tools import Tools  # noqa: E402

SHIM = HERE / "bin"
REPO, SLUG = "widgets", "acme/widgets"
HEAD = "1" * 40  # what the stand-in checkout is at, so a cassette's headRefOid can match it
SETTLE_TRIES = 30
# The GitHub-facing methods are the real ones, so the engine's own gh calls reach the shim. herdr, wt, git and the agents stay FakeTools'.
REAL = ("_warmed", "pr_state", "health", "conversation", "approvers", "open_threads", "stale_below", "open_below", "open_stack", "_stack", "in_stack", "approve", "merge", "_merge_stacked", "_merge_async", "checks", "find_pr", "create_pr", "edit_pr", "edit_pr_body", "ask_copilot", "copilot", "answer_thread", "_clean", "mark_ready", "mark_draft", "retarget", "rerequest", "timeline", "pr_context", "rerun_checks", "read_file")


class ReplayTools(FakeTools):
    """FakeTools whose agents are the case's stand-ins: a step's prompt writes that step's next round of files."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.heads = [HEAD]
        self.scripts: dict[str, dict[str, list[Any]]] = {}  # by work item key, then step
        self.doing: dict[str, tuple[Path, str]] = {}  # by agent: the run folder and step of its last step prompt
        self.said: dict[str, list[str]] = {}  # by work item key
        self.exits: list[int] = []  # what each of the repo's commands ends with, in turn

    def prompt(self, name: str, text: str) -> None:
        super().prompt(name, text)
        if found := re.search(r"read `([^`]+/prompt-(.+)-\d+\.md)`", text, re.IGNORECASE):
            self.doing[name] = (Path(found[1]).parent, found[2])
        folder, step = self.doing[name]  # an answer, or a send-back, has no prompt file: the step is the one it was on
        key = folder.name.partition("--")[2]
        self.said.setdefault(key, []).append(self.prompts[-1][1])
        rounds = self.scripts.get(key, {}).get(step, [])
        files = rounds.pop(0) if rounds else {}
        if files is None:  # still working
            return
        for file, content in files.items():
            path = self.work / file.removeprefix("checkout/") if file.startswith("checkout/") else folder / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        self.statuses[name] = "idle"

    def start_command(self, command: str | list[str], work: Path, output: Path, finished: Path, *rest: Any, **how: Any) -> int:
        pid = super().start_command(command, work, output, finished, *rest, **how)
        output.write_text(f"ran {command}\n", encoding="utf-8")
        finished.write_text(f"{self.exits.pop(0)}\n", encoding="utf-8")  # a command the case didn't script breaks it
        return pid


    # The stand-in checkout is also what its base has, so what one run commits is there for the next, as after a merge.
    def file_at(self, work: Path, ref: str, path: str) -> str | None:
        if not path.startswith("docs/"):
            return super().file_at(work, ref, path)
        return (self.work / path).read_text(encoding="utf-8") if (self.work / path).is_file() else None

    def listed_at(self, work: Path, ref: str, folder: str) -> list[str]:
        return sorted(f"{folder}/{found.name}" for found in (self.work / folder).glob("*"))


for _name in REAL:
    setattr(ReplayTools, _name, getattr(Tools, _name))


class Board(FakeSource):
    """The work items of a workstream, as one tracker holds them: each a body, which a note is added to as a real source adds it."""

    def __init__(self, bodies: dict[str, str]) -> None:
        super().__init__()
        self.bodies, self.notes = bodies, []

    def __call__(self, name: str, repo: dict[str, Any], jira: dict[str, Any]) -> "Board":  # stands in for make_source
        return self

    def body(self, key: str) -> str:
        return self.bodies[key]

    def get(self, key: str) -> WorkItem:
        return WorkItem(key, "Title", self.bodies[key])

    def note(self, key: str, origin: str, text: str) -> None:
        self.bodies[key] = noted(self.bodies[key], origin, text)
        self.notes.append(key)


class Refused(RuntimeError):
    pass


@contextmanager
def sealed(root: Path, cassette: Path, refused: list[str]) -> Iterator[Path]:
    """Nothing but gh runs, and gh is the shim. Yields the shim's log."""
    real = subprocess.Popen

    class Guarded(real):  # type: ignore[type-arg, valid-type, misc]
        def __init__(self, args: Any, *rest: Any, **how: Any) -> None:
            if isinstance(args, str) or str(args[0]) != "gh" or how.get("shell"):
                refused.append(args if isinstance(args, str) else " ".join(map(str, args)))
                raise Refused(f"the free lane runs only gh, not {refused[-1]}")
            super().__init__(args, *rest, **how)

    def no_network(sock: socket.socket, address: Any) -> None:
        refused.append(f"a connection to {address}")
        raise Refused("the free lane has no network")

    for folder in ("bin", "home", "tmp", "none"):
        (root / folder).mkdir()
    # The shim's shebang needs python3. A link, as the interpreter's own folder can hold a real gh.
    (root / "bin" / "python3").symlink_to(sys.executable)
    log = root / "gh.log"
    env = {
        "PATH": f"{SHIM}{os.pathsep}{root / 'bin'}",
        "HOME": str(root / "home"),
        "TMPDIR": str(root / "tmp"),
        **{name: str(root / "none") for name in ("WORKSHOP_PIPELINES", "WORKSHOP_PROMPTS", "WORKSHOP_REPOS")},
        "GH_REPLAY": str(cassette),
        "GH_REPLAY_LOG": str(log),
    }
    # Cleared, not added to, so no token or key of the caller's reaches a case.
    with (
        mock.patch.dict(os.environ, env, clear=True),
        mock.patch.object(subprocess, "Popen", Guarded),
        mock.patch.object(socket.socket, "connect", no_network),
        mock.patch.object(socket.socket, "connect_ex", no_network),
        mock.patch.object(launch, "github_repo", lambda path: SLUG),  # asks git, which a case has none of
    ):
        yield log


class Case:
    """One case's engine, and the actions its case.json takes on it."""

    def __init__(self, root: Path) -> None:
        self.root, self.now = root, 1000.0
        self.tools = ReplayTools(root)
        self.sources: dict[str, Any] = {}
        self.work_items: dict[str, FakeWorkItems] = {}  # by key: one a talk was held about, which its delivery reads too
        self.adrs = False  # the repo's `decisions` key
        self.engine = Engine(self.tools, Store(root / "state"), lambda run: self.sources[run.key], FakeThrottle(), clock=lambda: self.now, keeps_adrs=lambda run: self.adrs)
        (root / "checkout").mkdir()

    def load(self, key: str) -> Run:
        return self.engine.store.load(REPO, key)

    def settle(self, run: Run) -> None:
        """Advances until the run stops, or its agent is still working. The clock jumps past CI's settle time between tries."""
        for _ in range(SETTLE_TRIES):
            run = self.engine.advance(run)
            if run.stands != "working":
                return
            if run.phase == "prompted" and run.current["kind"] == "agent" and self.tools.agent_status(run.step_agent or run.agent) == "working":
                return
            self.now += CI_SETTLE + 1
        raise AssertionError(f"{run.key} didn't settle: still running at {run.current['id']}")

    def start(self, action: dict[str, Any]) -> None:
        key, url = action["start"], action.get("fix", "")
        self.sources[key] = self.work_items.get(key) or FakeSource()
        self.tools.scripts[key] = {step: list(rounds) for step, rounds in action.get("agent", {}).items()}
        self.tools.exits = list(action.get("exits", []))
        pipeline = load("fix-ci" if url else action.get("pipeline", "ticket"))
        if only := action.get("steps"):
            pipeline = pipeline | {"steps": [s for s in pipeline["steps"] if s["id"] in only]}
        self.settle(self.engine.start(REPO, key, self.root / "checkout", "main", pipeline, self.sources[key], pr=url, fixing=bool(url), commands=action.get("commands")))

    def seed(self, seed: dict[str, Any]) -> None:
        """A workstream whose first part has merged, or whose lower layer has new work, as the engine would have left it: the record, a run for each work item and the merged or restacked event. The pass has been running since long ago."""
        self.board, self.record = Board(seed["bodies"]), f"{REPO}--{seed['work_items'][0][0]}"
        workstreams.split(self.engine.store, REPO, [(key, after) for key, after in seed["work_items"]], seed["design"])
        reconcile.write_state(self.engine, {"since": "2000-01-01T00:00:00Z"})
        moved = seed.get("moved")  # the PR of a layer got new work, and the layer above moved onto it
        landed = seed.get("merged") or moved["layer"]
        for key, _ in seed["work_items"]:
            self.sources[key] = self.board
            run = Run(repo=REPO, key=key, repo_path=str(self.root / "checkout"), base="main", pipeline=load("ticket"), pr="https://github.com/acme/widgets/pull/1" if key == landed else "", below=moved["layer"] if moved and key == moved["above"] else "")
            if key == landed:
                run.merged_by = "someone" if "merged" in seed else ""
                for name, text in seed["reports"].items():
                    (self.engine.store.files(run) / name).write_text(text, encoding="utf-8")
                if "merged" in seed:
                    self.engine.store.event(run, "merged", by="someone", approved=True)
            if moved and key == moved["above"]:
                self.engine.store.event(run, "restacked", onto=f"workshop/{moved['layer'].lower()}", below=moved["layer"], was="a1", now="a2", merged=False, head="b2")
            self.engine.save(run)

    def reconcile(self, action: dict[str, Any]) -> None:
        cfg = {"repos": {REPO: {"path": str(self.root / "checkout"), "source": "github"}}}
        with mock.patch.object(reconcile, "make_source", self.board):
            if "reply" in action:
                self.tools.replies.append(json.dumps(action["reply"]))
                ask_lead(self.engine, cfg)
            else:
                reconcile.decide(self.engine, cfg, *action["answer"].split())

    def prepare(self, action: dict[str, Any]) -> None:
        """The design talk about a work item, up to your yes."""
        key, prep = action["prepare"], f"prep-{action['prepare']}"
        work_item = self.work_items[key] = FakeWorkItems()
        self.sources[prep] = PrepareSource(work_item, {})
        self.tools.scripts[prep] = {step: list(rounds) for step, rounds in action.get("agent", {}).items()}
        pipeline = load("large")
        at = next(i for i, step in enumerate(pipeline["steps"]) if step["id"] == "interview-work-item-design")
        self.settle(self.engine.start(REPO, prep, self.root / "checkout", "main", pipeline, self.sources[prep], preparing=True, at=at, until=at + 1))

    def act(self, action: dict[str, Any], log: Path) -> list[str]:
        """What a failed expectation says. Every other action only moves the case on."""
        if "start" in action:
            self.start(action)
        elif "prepare" in action:
            self.prepare(action)
        elif "decisions" in action:
            self.adrs = action["decisions"]
        elif "answer" in action:
            self.settle(self.engine.answer(self.load(action["answer"]), action["text"]))
        elif "seed" in action:
            self.seed(action["seed"])
        elif "reconcile" in action:
            self.reconcile(action["reconcile"])
        elif "tick" in action:
            check_work_items(self.engine)
        elif "merge_listed" in action:
            self.engine.person = True  # the case is a go you gave
            cli.merge_listed(self.engine, {"repos": {REPO: {"path": str(self.root / "checkout")}}}, self.load(action["merge_listed"]))
        elif "expect" in action:
            return self.check(action["expect"], log)
        else:
            raise AssertionError(f"unknown action: {action}")
        return []

    def seen(self, key: str, what: str) -> Any:
        run, source = self.load(key), self.sources[key]
        if what in ("stands", "landed"):
            return getattr(run, what)
        if what == "step":
            return run.current["id"] if run.current else None
        if what == "reason":
            return run.reason
        if what == "ask":
            return [item.get("Ask", "") for item in decisions(run.reason)[1]]
        if what == "steps":
            return [f"{e['step']} {e.get('verdict', '')}".strip() for e in self.engine.store.events(run) if e["type"] == "step" and e["state"] == "done"]
        if what == "moves":
            return source.moves
        if what == "said":
            return source.reports
        if what == "prompted":
            return self.tools.said.get(key, [])
        if what == "ticket":
            return [self.work_items[key.removeprefix("prep-")].text]
        if what == "committed":
            return self.tools.commits
        raise AssertionError(f"unknown expectation: {what}")

    def check(self, expect: dict[str, Any], log: Path) -> list[str]:
        wrong = []
        for key, wanted in expect.get("runs", {}).items():
            for what, want in wanted.items():
                if what == "files":
                    for name, holds in want.items():
                        path = self.engine.store.files(self.load(key)) / name
                        found = path.read_text(encoding="utf-8") if path.exists() else None
                        if (found is not None) if holds is None else (found is None or holds not in found):
                            wrong.append(f"{key} {name}: wanted {'no file' if holds is None else repr(holds)}, got {found!r}")
                    continue
                if what == "checkout":  # what workshop would commit
                    for name, holds in want.items():
                        path = self.tools.work / name
                        found = path.read_text(encoding="utf-8") if path.is_file() else None
                        if found is None or holds not in found:
                            wrong.append(f"{key} checkout {name}: wanted {holds!r}, got {found!r}")
                    continue
                if what == "worktree":  # what the stand-in checkout holds
                    for name, holds in want.items():
                        path = self.tools.work / name
                        found = path.read_text(encoding="utf-8") if path.is_file() else ""
                        if holds not in found:
                            wrong.append(f"{key} {name}: wanted {holds!r}, got {found!r}")
                    continue
                if what == "unprompted":  # none of these anywhere among them
                    wrong += [f"{key} prompted with {part!r}" for part in want for text in self.tools.said.get(key, []) if part in text]
                    continue
                found = self.seen(key, what)
                if what == "reason":
                    right = want in found
                elif what in ("said", "prompted", "ticket", "committed"):  # each of these somewhere among them
                    right = all(any(part in text for text in found) for part in want)
                    found = f"{len(found)} without it"
                else:
                    right = found == want
                if not right:
                    wrong.append(f"{key} {what}: wanted {want!r}, got {found!r}")
        seen = {"log": [f"{e['kind']}: {e['text']}" for e in self.engine.store.read(f"workstreams/{self.record}/record.json")["log"]], "cards": [f"{c['sibling']} {c['state']}" for c in reconcile.read_state(self.engine).get("cards", [])], "notes": self.board.notes} if "workstream" in expect else {}
        wrong += [f"workstream {what}: wanted {want!r}, got {seen[what]!r}" for what, want in expect.get("workstream", {}).items() if seen[what] != want]
        calls = [" ".join(json.loads(line)["argv"]) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
        for rule in expect.get("gh", []):
            times = sum(call.startswith(rule["call"]) for call in calls)
            if times != rule["times"]:
                wrong.append(f"gh {rule['call']}: wanted {rule['times']} calls, got {times}")
        rest = iter(calls)
        for want in expect.get("gh_order", []):
            if not any(call.startswith(want) for call in rest):
                wrong.append(f"gh {want}: not called after the ones before it in gh_order")
                break
        return wrong


def run_case(folder: Path) -> list[str]:
    """Why the case fails, empty when it passes. The engine stops a run on an error rather than raising, so the shim's log and the guard's list are read too."""
    spec = json.loads((folder / "case.json").read_text(encoding="utf-8"))
    refused: list[str] = []
    wrong: list[str] = []
    log_lines: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        with sealed(root, folder / "gh.json", refused) as log:
            try:
                case = Case(root)
                for action in spec["actions"]:
                    wrong += case.act(action, log)
                    if wrong:
                        break
            except Exception as broke:  # one broken case mustn't hide the others
                wrong.append(f"{type(broke).__name__}: {broke}")
            if log.exists():
                log_lines = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    unrecorded = [f"unrecorded gh call: {json.dumps(call['argv'])}" for call in log_lines if not call["recorded"]]
    return [*(f"ran what it mustn't: {what}" for what in refused), *unrecorded, *wrong]


def report(results: dict[str, list[str]]) -> str:
    cell = lambda text: text.replace("|", "\\|").replace("\n", " ")  # noqa: E731
    rows = [f"| `{name}` | {'FAIL' if wrong else 'pass'} | {cell('; '.join(wrong))} |" for name, wrong in results.items()]
    passed = sum(not wrong for wrong in results.values())
    return "\n".join([f"# Free evals: {passed} of {len(results)} passed", "", "| Case | Result | Why |", "| --- | --- | --- |", *rows, ""])


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--case", help="run only this case")
    parser.add_argument("--out", type=Path, help="write report.md here too")
    args = parser.parse_args(argv)
    cases = sorted(path.parent for path in HERE.glob("*/case.json") if args.case in (None, path.parent.name))
    if not cases:
        print(f"no case called {args.case}", file=sys.stderr)
        return 2
    results = {folder.name: run_case(folder) for folder in cases}
    text = report(results)
    print(text, end="")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "report.md").write_text(text, encoding="utf-8")
    return 1 if any(results.values()) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
