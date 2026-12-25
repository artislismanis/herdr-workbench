"""A board over real run files, a real engine and the command line, for the tests of one list of what needs you. Helpers only, never tests of their own."""

import isolation  # noqa: F401
import contextlib
import copy
import curses
import io
import json
import os
import re
import sys
import tempfile
import time
import tomllib
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop.events import logged_as
from workshop import __main__ as cli  # noqa: E402
from workshop.boardview import refs  # noqa: E402
from workshop.board import BACKLOG, DELIVERY, NOW, OPERATE, REVIEW, TABS, Board  # noqa: E402, F401
from workshop.engine import Engine  # noqa: E402
from workshop.engine_base import AFTER_MERGE_STEP  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402

WIDTH = 120  # one list across the window, with no panel beside it
HEADER = 400  # wide enough that every tab keeps its name
WORK_ITEM = load("ticket")
STEPS = len(WORK_ITEM["steps"])
RELEASE = {"id": "release", "stage": "Deploy", "kind": "gate", "report": "release", "go": "They're done", "change": "Say what went wrong"}
ASKS = ("held", "fix", "ask", "check", "merge", "respond", "review")  # the order under Needs you
YOURS = ("held", "drafted")  # sidebar words that colour rules match
TABBED = {"Backlog": BACKLOG, "Delivery": DELIVERY, "Review": REVIEW, "Operate": OPERATE}
ALL_DAY = {day: [0, 24] for day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}
HOUR = 3600
AN_HOUR = r"\b(an|one|1) ?h(ou)?r\b"  # the three snooze choices, as their labels say them
NEXT_DAY = r"working day|tomorrow|morning|next day|start of"
CHANGES = r"chang"


def joined_note(board):
    return "\n".join(line.text for line in board.note(WIDTH))


def url(number):
    return f"https://github.com/o/r/pull/{number}"


class Throttle(FakeThrottle):
    def hold_new(self, running):
        return ""


class World(unittest.TestCase):
    """Run files, an event log and a PR snapshot in a state folder, as a real machine holds them."""

    hours = ALL_DAY
    extra = ""  # more top-level config lines
    repo_extra = ""  # more lines of the repo's own config

    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.tmp = tmp
        self.root = tmp / "workshop"
        self.store = Store(self.root)
        self.now = float(int(time.time()))
        clock = mock.patch("time.time", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.config = tmp / "config.toml"
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(self.config), "XDG_STATE_HOME": str(tmp)})
        env.start()
        self.addCleanup(env.stop)
        self.tools = FakeTools(tmp)
        self.tools.workshop = self.from_board
        self.engine = Engine(self.tools, self.store, lambda run: FakeSource(), Throttle(), clock=lambda: self.now)
        self.prs, self.work_items = [], []
        self.configure()
        self.write_snapshot()

    def configure(self, **settings):
        lines = ["done_hours = 24", *(f"{name} = {value}" for name, value in settings.items()), self.extra, "[repos.r]", f"path = '{self.tmp}'", self.repo_extra, "[throttle.hours]", *(f"{day} = [{span[0]}, {span[1]}]" for day, span in self.hours.items())]
        self.config.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.cfg = tomllib.loads(self.config.read_text(encoding="utf-8"))

    # What's on disk

    def at(self, hours_ago):
        return datetime.fromtimestamp(self.now - hours_ago * HOUR, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def add(self, key, quiet=5.0, **fields):
        """A run whose last event was `quiet` hours ago."""
        pipeline = copy.deepcopy(fields.pop("pipeline", WORK_ITEM))
        fields.setdefault("step", 0 if fields.get("state", "working") != "finished" else len(pipeline["steps"]))
        run = Run(repo="r", key=key, repo_path=str(self.tmp), base="main", pipeline=pipeline, pane=f"w{key}:p1", **fields)
        self.store.save(run)
        (self.store.files(run) / "work-item.md").write_text(f"# {key}: Work item {key}\n", encoding="utf-8")
        self.log(key, "claimed", quiet)
        return run

    def at_release(self, key, **fields):
        """At the release gate, once workshop has handled the merge and it's in prod."""
        pipeline = copy.deepcopy(WORK_ITEM)
        pipeline["steps"].append(dict(RELEASE))
        return self.add(key, pipeline=pipeline, step=len(pipeline["steps"]) - 1, stands="wait", reason="It's in prod, and it has release steps to do by hand.", **fields)

    def after_merge(self, key, **fields):
        """At the gate the after-merge step leaves for checks only a person can do, with no environment set."""
        pipeline = copy.deepcopy(WORK_ITEM)
        pipeline["steps"].append(dict(AFTER_MERGE_STEP))
        rule = AFTER_MERGE_STEP["then"]["PERSON"]["hand"]
        pipeline["steps"].append({"id": "after-merge-by-hand", "stage": "Deploy", "kind": "gate", "report": "after-merge", "go": "They hold", "change": "Say what failed", "ask": rule})
        return self.add(key, pipeline=pipeline, step=len(pipeline["steps"]) - 1, stands="wait", reason=rule, **fields)

    def change(self, key, **fields):
        run = self.store.load("r", key)
        for name, value in fields.items():
            setattr(run, name, value)
        self.store.save(run)

    def log(self, key, kind, hours_ago, **fields):
        with (self.root / "events.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps({"at": self.at(hours_ago), **logged_as(kind), "repo": "r", "key": key, **fields}) + "\n")

    def pr(self, number, move="you", mine=False, state="needs review", quiet=5.0, **fields):
        item = {"repo": "r", "number": number, "title": f"Change {number}", "url": url(number), "head": f"head{number}", "author": "you" if mine else "them", "mine": mine, "move": move, "state": state, "checks": "SUCCESS", "threads": 0, "reviews": {}, "waiting_on": [], "beaten": [], "updated": self.at(quiet), **fields}
        self.prs = [p for p in self.prs if p["number"] != number] + [item]
        self.write_snapshot()
        return item

    def drop_pr(self, number):
        self.prs = [p for p in self.prs if p["number"] != number]
        self.write_snapshot()

    def work_item(self, key, column="new"):
        self.work_items.append({"key": key, "title": f"Work item {key}", "url": "", "column": column})
        self.write_snapshot()

    def write_snapshot(self):
        self.store.write("board.json", {"repos": {"r": {"polled_at": self.now, "error": "", "items": self.work_items}}, "prs": {"polled_at": self.now, "error": "", "items": self.prs}})

    # Workshop at work

    def cli(self, *argv):
        out = io.StringIO()
        with cli_patch("Engine", return_value=self.engine), cli_patch("read_limits"), cli_patch("sample"), cli_patch("agents_open", return_value=0), mock.patch("workshop.updates.look"), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(list(argv))
        return code, out.getvalue()

    def from_board(self, *args):
        """What the board sends to the command line. A refresh would go to GitHub, which this machine has no part of."""
        if args and args[0] == "refresh":
            return ""
        with mock.patch.dict(os.environ, {"WORKSHOP_VIA": "board"}):
            code, out = self.cli(*args)
        if code:
            raise AssertionError(f"workshop {' '.join(args)} exited {code}: {out}")
        return out

    def board(self):
        return Board(self.engine, self.cfg, lambda: self.now)

    def look(self):
        """Workshop sees the state as it is: the board opens on every tab, and the five-minute sample runs."""
        board = self.board()
        for tab in range(len(TABS)):
            board.tab = tab
            board.listing(WIDTH)
            board.header(HEADER)
        self.assertEqual(self.cli("sample")[0], 0)
        return self.board()

    def needs_you_json(self):
        code, out = self.cli("needs-you", "--json")
        self.assertEqual(code, 0)
        return [(r["repo"], r["key"]) for r in json.loads(out)["runs"]]

    def status_json(self):
        code, out = self.cli("status", "--json")
        self.assertEqual(code, 0)
        return json.loads(out)

    # What the board shows

    def listing(self, board, tab, width=WIDTH):
        board.tab, board.open, board.viewing, board.framed = tab, None, "", None
        return board.listing(width)

    def count(self, board, name):
        found = re.search(rf"{name} (\d+)", board.header(HEADER).text)
        return int(found[1]) if found else 0

    def section(self, lines, title):
        """The rows under a heading, up to the next line that isn't a row. A blank line before the first row is passed over."""
        rows, inside = [], False
        for line in lines:
            text = line.text.strip()
            if not self.is_row(line) and re.match(rf"^[\W]*{title}\b", text):
                inside = True
            elif inside and self.is_row(line):
                rows.append(line)
            elif inside and (rows or text):
                break
        return rows

    def is_row(self, line):
        return line.ref is not None or any(isinstance(span.action, tuple) for span in line.spans)

    def under(self, lines, title):
        return [line.ref for line in self.section(lines, title) if line.ref]

    def waiting_on(self, board, tab):
        """The asks a tab lists under Needs you. The Backlog lays work items out as cards, so there it's each talk whose card says what you do."""
        lines = self.listing(board, tab)
        if tab != BACKLOG or any(re.match(r"^[\W]*Needs you\b", line.text.strip()) for line in lines):
            return self.under(lines, "Needs you")
        return list(dict.fromkeys(span.action for line in lines for span in line.spans if isinstance(span.action, tuple) and span.action[0] != "#work-item" and span.text.strip() in ASKS))

    def rows(self, lines):
        """What each line lets you select that stands for a run or a PR, cards on the Backlog included."""
        return [ref for line in lines for _, ref in refs(line) if ref[0] not in ("#file", "#sweep", "#work-item")]

    def done_lately(self, board, tab):
        """The rows behind Done lately, opened with s where the tab keeps them shut."""
        lines = self.listing(board, tab)
        if not self.section(lines, "Done lately") and any(re.match(r"^[\W]*Done lately\b", line.text.strip()) for line in lines):
            board.press(ord("s"), WIDTH)
            lines = self.listing(board, tab)
            found = [line.ref for line in self.section(lines, "Done lately") if line.ref]
            board.press(ord("s"), WIDTH)
            return found
        return [line.ref for line in self.section(lines, "Done lately") if line.ref]

    def live_rows(self, board, tab):
        """Every row on a tab outside Done lately."""
        lines = self.listing(board, tab)
        done = {id(line) for line in self.section(lines, "Done lately")}
        return self.rows([line for line in lines if id(line) not in done])

    def who(self, ref):
        """What a row stands for: a PR, or a run with no PR."""
        if ref[0] == "#pr":
            return ref[1]
        if self.store.exists(*ref):
            run = self.store.load(*ref)
            return run.pr or f"{run.repo}/{run.key}"
        return f"{ref[0]}/{ref[1]}"

    def thing(self, key):
        run = self.store.load("r", key)
        return run.pr or f"r/{key}"

    def reminded(self):
        """Who each notification so far named, as what the row stands for."""
        found = set()
        for body in getattr(self.tools, "bodies", []):
            for part in body.split(", "):
                name = part.split(" ")[0]
                if "#" in name:
                    found.add(url(name.rpartition("#")[2]))
                elif "/" in name and self.store.exists(*name.split("/", 1)):
                    found.add(self.thing(name.split("/", 1)[1]))
                else:
                    found.add(name)
        return found

    def sidebar(self, key):
        return self.tools.marked.get(f"w{key}:p1", "")

    # Snoozing, as a person does it

    def snooze(self, board, tab, ref, choice):
        """Selects the row, presses z and picks the choice whose label matches."""
        lines = self.listing(board, tab)
        self.assertIn(ref, [line.ref for line in lines], f"{ref} isn't a row on {TABS[tab]}")
        board.picked = ref
        board.framed = None
        board.press(ord("z"), WIDTH)
        self.assertIsNotNone(board.asking, "z on a row under Needs you opens no card of choices")
        labels = [option[0] for option in board.asking.options]
        for kind in (AN_HOUR, NEXT_DAY, CHANGES):
            self.assertTrue(any(re.search(kind, label, re.I) for label in labels), f"no choice like {kind}: {labels}")
        wanted = next((n for n, label in enumerate(labels) if re.search(choice, label, re.I)), None)
        self.assertIsNotNone(wanted, f"no choice matches {choice}: {labels}")
        while board.choice > wanted:
            board.press(curses.KEY_UP, WIDTH)
        while board.choice < wanted:
            board.press(curses.KEY_DOWN, WIDTH)
        board.press(10, WIDTH)
        self.finish(board)

    def finish(self, board):
        """Waits for any command the board sent, then reads the files again."""
        for _ in range(500):
            if not board.refreshing and not board.pending:
                break
            time.sleep(0.01)
        self.assertFalse(board.failed, board.message)
        board.reload()
