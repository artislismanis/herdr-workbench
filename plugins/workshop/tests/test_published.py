"""A page of an analysis report that the Principal publishes as an artifact: features/published.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cli_patch import cli_patch  # noqa: E402
from test_analysis import REPORT, Analysing, FakeJira  # noqa: E402
from test_own_folders import refused  # noqa: E402
from workshop import __main__ as cli  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.doctor import doctor  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.features.published import published  # noqa: E402
from workshop.pipeline import prompt_text  # noqa: E402
from workshop.publishers import publishers  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Store  # noqa: E402
from workshop.tools import agent_settings  # noqa: E402
from workshop.where import text as where_text  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]
SPEND, OTHER = "artifact: Spend by workload", "artifact: Spend by team"
LINK = "https://claude.ai/artifact/1"


class Paged(Analysing):
    def setUp(self):
        super().setUp()
        self.engine.publishers["artifact"] = {"name": "artifact", "lead": True}

    def fresh_engine(self):
        return Engine(self.tools, Store(self.root / "workshop"), lambda run: self.source, self.throttle, lambda: self.now)  # where the command line looks

    def page(self, run, text="<p>Spend</p>"):
        folder = self.engine.store.files(run) / "page"
        folder.mkdir(exist_ok=True)
        (folder / "index.html").write_text(text, encoding="utf-8")
        return folder / "index.html"

    def waiting(self, places=SPEND, key="DE-1"):
        run = self.to_gate(self.start_as(key))
        self.page(run)
        return self.engine.approve(run, places)

    def links(self, run):
        path = self.engine.store.files(run) / "links.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []

    def give(self, link=LINK, publisher="artifact", key="repo/DE-1"):
        published(self.engine, ["published", key, publisher, link])
        return self.engine.store.find(key)

    def comments(self):
        """The comments that hold the report, whatever else workshop said on the work item."""
        return [said for said in self.source.reports if "The whole report" in said or "The whole report is in the attachment" in said]

    def events(self, run, kind):
        return [e for e in self.engine.store.events(run) if e.get("held_as", e["type"]) == kind]


class Config(unittest.TestCase):
    def test_a_lead_publisher_takes_a_name_and_lead_alone(self):
        found, bad = publishers({"publishers": [
            {"name": "artifact", "lead": True},
            {"name": "ran", "lead": True, "command": ["/bin/x"]},
            {"name": "asked", "lead": True, "agent": "Post it.", "tools": ["x"]},
            {"name": "off", "lead": False},
            {"name": "none"},
        ]})
        self.assertEqual(list(found), ["artifact"])
        self.assertEqual(set(bad), {"ran", "asked", "off", "none"})
        self.assertIn("only one", bad["ran"])
        self.assertIn("lead is true", bad["off"])


class Doctor(Paged):
    def result(self):
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root)}):
            found = doctor({"repos": {}, "publishers": [{"name": "artifact", "lead": True}]}, launch=False, runs=self.root / "workshop" / "runs")
        return next(r for r in found if r.name == "publisher artifact")

    def test_it_warns_until_the_lead_tab_has_been_opened(self):
        lead = self.root / "workshop" / "lead"
        (lead / "web").mkdir(parents=True)  # the lead of a workstream has its folder in there
        said = self.result()
        self.assertTrue(said.ok and said.note.startswith("warning: artifact"), said)
        (lead / "CLAUDE.md").write_text("brief", encoding="utf-8")
        said = self.result()
        self.assertEqual((said.ok, said.note), (True, ""))


class Gate(Paged):
    def test_a_go_with_no_page_is_refused_and_posts_nothing(self):
        for key, places in (("DE-1", ""), ("DE-2", "places"), ("DE-3", "typed")):
            with self.subTest(places):
                run = self.to_gate(self.start_as(key), REPORT.replace("slite: Data/Caching, for the team", SPEND))
                with self.assertRaisesRegex(KeyError, r"page/index\.html is missing"):
                    if places == "typed":
                        self.engine.approve(run, f"places: wiki: Eng; {SPEND}")
                    else:
                        self.engine.approve(run, places and f"wiki: Eng;{SPEND}")
                run = self.engine.store.find(key)
                self.assertEqual((run.stands, run.current["id"], self.links(run), self.comments()), ("wait", "approve", [], []))

    def test_a_report_with_no_place_for_the_lead_never_waits(self):
        for key, paged in (("DE-1", True), ("DE-2", False)):
            run = self.to_gate(self.start_as(key))
            if paged:
                self.page(run)
            self.assertEqual(self.engine.approve(run, "wiki: Eng").landed, "done")

    def test_a_changed_page_is_read_again_and_the_same_one_is_not(self):
        self.tools.tree = "same"  # the checkout never changes, so only the report and page can
        for key, changed, at in (("DE-1", False, "approve"), ("DE-2", True, "report-review")):
            with self.subTest(changed=changed):
                run = self.start_as(key)
                self.page(run)
                run = self.engine.reject(self.to_gate(run), "Look again")
                if changed:
                    (self.engine.store.files(run) / "page" / "data.json").write_text("[1]", encoding="utf-8")
                self.assertEqual(self.step(run, "write-up", REPORT).current["id"], at)


class Wait(Paged):
    def test_the_other_places_go_first_in_either_order_and_the_log_names_the_one_left(self):
        for key, places in (("DE-1", f"{SPEND};wiki: Eng"), ("DE-2", f"wiki: Eng;{SPEND}")):
            with self.subTest(places):
                run = self.waiting(places, key)
                self.assertEqual((run.stands, run.current), ("wait", None))
                self.assertEqual([found["place"] for found in self.links(run)], ["wiki: Eng"])
                self.assertIn(SPEND, self.events(run, "wait")[-1]["reason"])
                self.assertEqual(self.engine.store.find(key).stands, "wait")  # saved, so the next command sees it

    def test_nothing_but_the_link_reaches_the_work_item(self):
        run = self.waiting()
        self.engine.advance(run)
        self.engine.retry(run)
        with self.assertRaises(KeyError):
            self.engine.approve(run)
        self.assertEqual((run.stands, self.comments(), self.source.finished), ("wait", [], []))
        self.assertNotIn("done", self.source.moves)
        run = self.give()
        self.assertEqual((run.stands, run.landed, self.source.moves[-1]), ("finished", "done", "done"))
        self.assertIn(f"- {SPEND}: {LINK}", self.comments()[0])

    def test_two_places_take_a_call_each_in_order(self):
        run = self.waiting(f"{SPEND};{OTHER}")
        run = self.give()
        self.assertEqual((run.stands, [found["place"] for found in self.links(run)]), ("wait", [SPEND]))
        self.assertIn(OTHER, run.reason)
        with self.assertRaisesRegex(ToolError, "already has that link"):
            self.give()
        self.assertEqual(self.give(LINK + "2").landed, "done")

    def test_a_refused_attachment_needs_only_a_retry(self):
        self.source = FakeJira(fails=True)
        run = self.waiting(f"wiki: Eng;{SPEND}")
        run = self.give()
        self.assertEqual(run.stands, "stop")
        links = self.links(run)
        with self.assertRaisesRegex(ToolError, "isn't waiting"):
            self.give(LINK + "2")
        self.source.fails = False
        run = self.engine.retry(run)
        self.assertEqual((run.landed, self.links(run), len(self.comments())), ("done", links, 1))
        self.assertEqual([e["place"] for e in self.events(run, "published")], ["wiki: Eng", SPEND])

    def test_a_restart_asks_for_a_new_page_and_a_new_link(self):
        run = self.waiting(f"wiki: Eng;{SPEND};{OTHER}")
        self.give()
        run = self.engine.start("repo", "DE-1", self.root, "main", run.pipeline, self.source, restart=True)
        self.assertEqual([found["place"] for found in self.links(run)], ["wiki: Eng"])
        run = self.to_gate(run)
        with self.assertRaisesRegex(KeyError, "is missing"):
            self.engine.approve(run, SPEND)
        self.page(run)
        self.assertEqual(self.engine.approve(run, SPEND).stands, "wait")

    def test_a_report_sent_back_from_the_wait_needs_a_new_link(self):
        run = self.waiting(f"{SPEND};{OTHER}")
        run = self.give()
        run = self.engine.retry(run, "Chart it by month", to="write-up")
        self.assertEqual((run.stands, run.current["id"], self.links(run)), ("working", "write-up", []))
        self.assertTrue((self.engine.store.files(run) / "page" / "index.html").exists())  # write-up starts from it

    def test_a_report_planned_again_loses_its_page(self):
        run = self.engine.retry(self.waiting(), "Ask again", to="tasks")
        self.assertFalse((self.engine.store.files(run) / "page").exists())

    def test_where_md_says_it_waits(self):
        run = self.waiting()
        said = where_text(run, self.engine.store.files(run))
        self.assertIn("waiting for a person", said)
        self.assertIn(SPEND, said)

    def test_the_board_takes_the_publisher_and_link_as_one_answer(self):
        run = self.waiting()
        [card] = Board(self.engine, {"repos": {}}, lambda: 500.0).cards(run)
        self.assertIn(SPEND, card.question)
        self.assertEqual((card.command, card.options), ("published", ()))
        published(self.engine, [card.command, card.key, f"artifact {LINK}"])
        self.assertEqual(self.engine.store.find("DE-1").landed, "done")


class Always(Paged):
    """Rules that hold for any order of places and acts, on inputs from a fixed seed."""

    def setUp(self):
        super().setUp()
        self.random = random.Random(688)

    def act(self, run, what):
        with contextlib.suppress(KeyError, ToolError):  # a refusal changes nothing, which the caller checks
            if what == "tick":
                self.engine.advance(run)
            elif what in ("retry", "approve", "accept", "resume"):
                getattr(self.engine, what)(run)
            elif what == "bad link":
                self.give("ftp://x", key=run.key)
            else:
                self.give(what, key=run.key)
        return self.engine.store.find(run.key)

    def rounds(self, count=40):
        for number in range(count):
            self.source = FakeJira(fails=self.random.random() < 0.5)
            self.engine.store = Store(self.root / f"state-{number}")  # each command reads every run, so one folder for all is slow
            places = self.random.sample([SPEND, OTHER, "wiki: Eng", "confluence: Eng", "slite: Data"], self.random.randint(1, 5))
            with self.subTest(number=number, places=places):
                yield self.waiting(";".join(places), f"DE-{number}"), places

    def test_the_work_item_hears_nothing_while_a_place_for_the_lead_has_no_link(self):
        for run, places in self.rounds():
            for _ in range(8):
                run = self.act(run, self.random.choice(["tick", "retry", "approve", "accept", "resume", "bad link", LINK, LINK + "2"]))
                self.source.fails = self.random.random() < 0.5
                left = {place for place in places if place.startswith("artifact")} - {found["place"] for found in self.links(run)}
                if left:
                    self.assertEqual((self.comments(), self.source.attached, run.landed), ([], [], ""))
                    self.assertNotIn("done", self.source.moves)

    def test_an_act_done_twice_posts_nothing_twice_and_keeps_each_link(self):
        for run, places in self.rounds():
            for what in self.random.choices(["tick", "retry", LINK, LINK + "2", LINK + "3"], k=6):
                run = self.act(run, what)
                once = self.links(run)
                run = self.act(run, what)
                self.assertEqual(self.links(run), once)
                self.source.fails = self.random.random() < 0.5
            posted = [e["place"] for e in self.events(run, "published")]
            self.assertEqual(len(posted), len(set(posted)))
            self.assertLessEqual(len(self.comments()), 1)


class CommandLine(Paged):
    def setUp(self):
        super().setUp()
        config = self.root / "config.toml"
        config.write_text("[repos.repo]\npath = '/'\n", encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": str(self.root)})
        env.start()
        self.addCleanup(env.stop)

    def main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with cli_patch("Engine", lambda *args, **kwargs: self.engine), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_needs_you_names_the_place_the_page_and_the_command(self):
        run = self.waiting(f"wiki: Eng;{SPEND}")
        code, said, err = self.main("needs-you")
        self.assertEqual(code, 0, err)
        self.assertIn(SPEND, said)
        [entry] = json.loads(self.main("needs-you", "--json")[1])["decisions"]
        self.assertIn(SPEND, entry["ask"])
        self.assertIn(str(self.engine.store.files(run) / "page" / "index.html"), " ".join(entry["why_now"]))
        self.assertIn('workshop published repo/DE-1 artifact "<link>"', " ".join(entry["why_now"]))

    def test_the_command_logs_the_link_and_finishes_the_run(self):
        run = self.waiting(f"wiki: Eng;{SPEND}")
        code, _, err = self.main("published", "DE-1", "artifact", LINK)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.links(run)[-1], {"place": SPEND, "publisher": "artifact", "link": LINK})
        self.assertEqual(self.events(run, "published")[-1]["link"], LINK)
        self.assertEqual(len(self.events(run, "decided")), 1)
        self.assertIn(f"- wiki: Eng: https://wiki.test/Eng\n- {SPEND}: {LINK}", self.comments()[0])
        self.assertEqual((self.engine.store.find("DE-1").stands, self.source.moves[-1]), ("finished", "done"))

    def test_each_refusal_says_why_and_changes_nothing(self):
        run = self.waiting(f"wiki: Eng;{SPEND}")
        gate = self.to_gate(self.start_as("DE-2"))
        kept = self.links(run)
        for argv, why in (
            (("DE-1", "artifact", "ftp://x/1"), "isn't one"),
            (("DE-1", "artifact", f"{LINK} {LINK}2"), "isn't one"),
            (("DE-1", "artifact"), "isn't one"),
            (("DE-1", "wiki", LINK), "no place waiting for wiki"),
            ((gate.key, "artifact", LINK), "isn't waiting for the Principal"),
        ):
            with self.subTest(argv):
                code, _, err = self.main("published", *argv)
                self.assertEqual(code, 1)
                self.assertIn(why, err)
        self.assertEqual((self.links(run), self.engine.store.find("DE-1").stands, self.comments()), (kept, "wait", []))


class Told(unittest.TestCase):
    def test_a_run_agent_is_refused_the_command_and_the_lead_tab_is_not(self):
        command = f'workshop published r/5 artifact "{LINK}"'
        self.assertTrue(refused(agent_settings(Path("/w"), base="main")["permissions"]["deny"], "Bash", command))
        self.assertEqual(refused(agent_settings(prepare=False, acting=False, lead=True)["permissions"]["deny"], "Bash", command), [])

    def test_the_prompts_allow_the_page_and_its_reviewer_reads_it(self):
        for name in ("write-up.md", "revise-report.md"):
            with self.subTest(name):
                text = prompt_text(name)
                self.assertIn("except your report and the files in `{run}/page/`", text)
                self.assertIn("can't go out without `page/index.html`", text)
        self.assertIn("a page in `{run}/page/`", prompt_text("report-review.md"))

    def test_write_up_hears_which_publisher_needs_a_page(self):
        case = Paged("setUp")
        case.setUp()
        self.addCleanup(case.doCleanups)
        run = case.start()
        run = case.step(run, "tasks", "VERDICT: READY\n")
        case.step(run, "investigate", "VERDICT: DONE\n")
        self.assertIn("`slite`, `artifact` (needs a page)", case.tools.prompts[-1][1])

    def test_the_lead_asks_then_publishes_then_runs_the_command(self):
        text = (PLUGIN / "lead-chat.md").read_text(encoding="utf-8")
        line = next(line for line in text.splitlines() if "workshop published" in line)
        self.assertLess(line.index("Ask the person before you publish"), line.index("private artifact"))
        self.assertLess(line.index("private artifact"), line.index("workshop published"))

    def test_each_doc_gives_the_publisher_the_wait_and_the_command(self):
        docs = PLUGIN.parents[1] / "docs" / "reference"
        texts = {"published.md": (PLUGIN / "workshop" / "features" / "published.md").read_text(encoding="utf-8")}
        for name in ("pipelines.md", "workflow.md", "run-files.md"):
            lines = (docs / name).read_text(encoding="utf-8").splitlines()
            texts[name] = next(line for line in lines if "features/published.md" in line)
        example = (PLUGIN / "config.example.toml").read_text(encoding="utf-8")
        texts["config.example.toml"] = example.partition('name = "artifact"')[2].partition("\n\n")[0]
        for name, text in texts.items():
            for words in ("lead = true", "waits", "workshop published"):
                with self.subTest(name, words=words):
                    self.assertIn(words, text)


if __name__ == "__main__":
    unittest.main()
