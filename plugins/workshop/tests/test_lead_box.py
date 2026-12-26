"""The question box of the Principal: a click on it queues one work item or settles one gate. features/without_me.md."""

import isolation  # noqa: F401
import io
import json
import os
import random
import re
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_asks  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from test_lead_work_items import opened  # noqa: E402
from test_own_folders import refused  # noqa: E402
from test_without_me import WorkItems  # noqa: E402
from workshop import acting  # noqa: E402
from workshop.features import hide_tokens, question_guard  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import WorkItem  # noqa: E402
from workshop.tools import Tools, hide_hooks  # noqa: E402
from workshop.without_me import label_guard  # noqa: E402

DAY = 24 * 3600
TWO = "Ask: Which table?\nWhy now: Two could hold it.\nOption 1: Use the old one. Quick, but mixed.\nOption 2: Add a table. Clean, but slower.\nRecommendation: 2, it keeps them apart.\n"


FILES, BRIEF = opened(lambda tools, home: tools.open_lead(home, allow=["workshop", "question-guard"]))


class Source(WorkItems):
    def __init__(self, *labels):
        super().__init__(*labels)
        self.title, self.why = "Fix it", ""

    def get(self, key):
        return WorkItem(key, self.title, "")

    def guard(self, key):
        return self.why

    def move(self, key, to):
        pass


class Box(unittest.TestCase):
    """Both hooks as the settings of the Principal name them, then the command, each through the command line."""

    save, stop, run_main, listed = test_asks.Listed.save, test_asks.Listed.stop, test_asks.Listed.run_main, test_asks.Listed.listed

    def setUp(self):
        test_asks.Listed.setUp(self)
        self.source, self.calls, self.call, self.now = Source("size-l", "risk-high"), 0, None, 1000.0
        self.sessions = [("lead", str(self.store.root / "lead"))]
        real = question_guard.Engine

        def engine(*args, **kwargs):
            made = real(*args, **kwargs)
            made.clock = lambda: self.now
            return made

        for patch in (cli_patch("make_source", side_effect=lambda *_: self.source), mock.patch("workshop.__main__.Engine", side_effect=engine), mock.patch.object(acting, "sessions", side_effect=lambda: self.sessions), mock.patch.object(question_guard, "times_out", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)

    def hook(self, event, **call):
        [command] = [one["command"] for group in FILES[0]["hooks"][event] if group.get("matcher") == "AskUserQuestion" for one in group["hooks"]]
        with mock.patch("sys.stdin", io.StringIO(json.dumps({"tool_name": "AskUserQuestion", **call}))):
            code, out, err = self.run_main(*command.removesuffix(" || exit 1").split()[1:])
        said = json.loads(out)["hookSpecificOutput"] if out else {}
        return code, said.get("permissionDecisionReason") or said.get("additionalContext") or "", err

    def ask(self, *questions, **more):
        """Opens a box and gives why it was refused, or nothing."""
        self.calls += 1
        self.call = {"tool_use_id": f"toolu_{self.calls}", "tool_input": {"questions": [{"question": text, "header": "Go", "options": [{"label": label, "description": gain} for label, gain in options]} for text, options in questions], **more}}
        return self.hook("PreToolUse", **self.call)[1]

    def told(self, text, *options):
        """The box with the lines and options its own refusal gives."""
        why = self.ask((text, [(one, "") for one in options]))
        self.assertTrue(why.startswith("Refused: the box must say"), why)
        lines, _, rest = why.split("\n", 1)[1].partition("\nIts options:\n")
        rows = (row[3:].partition("`") for row in rest.splitlines())
        return lines, [(label, gain.removeprefix(", described as: ") if "described" in gain else "") for label, _, gain in rows]

    def answer(self, answers, **response):
        return self.hook("PostToolUse", **self.call, tool_response={"answers": answers, **response})[1]

    def click(self, box, answer, **response):
        self.assertEqual(self.ask(box), "")
        return self.answer({box[0]: answer}, **response)

    def work_item(self, key="7"):
        return self.told(f"r/{key}?", f"Queue r/{key}", "Not now")

    def queue(self, key="7"):
        code, out, err = self.run_main("queue", f"r/{key}")
        return err.strip() if code else out.strip()

    def refuses(self):
        said = self.queue()
        self.assertIn("7 waits for a click of the person", said)
        self.assertNotIn("ai", self.source.held)
        return said

    def went(self):
        return [e for e in self.store.history() if e["type"] == "queued_by_go"]

    def files(self):
        return [path for path in (self.store.root / question_guard.GOES).glob("*") if path.is_file()]


class Queued(Box):
    def test_a_click_queues_once_at_any_rating_while_a_run_is_live(self):
        self.save("9", stands="working")
        for labels in (["size-l", "risk-high"], []):
            with self.subTest(labels=labels):
                self.source.held = list(labels)
                for word in ("board", "Press", "`workshop"):
                    self.assertNotIn(word, self.refuses())
                box = self.work_item()
                self.assertIn("`workshop queue r/7`", self.click(box, "Queue r/7"))
                self.assertEqual(self.queue(), "Queued r/7.")
                event = self.went()[-1]
                self.assertEqual((event["repo"], event["key"], event["words"]), ("r", "7", f"{box[0]}\nQueue r/7"))
                self.source.held = list(labels)
                self.refuses()

    def test_the_box_says_what_workshop_read(self):
        self.source.held, self.source.why = [], "blocked by #5, #6."
        lines, options = self.work_item()
        self.assertEqual(lines.splitlines()[:4], ["r/7: Fix it", "Size: not rated. Risk: not rated.", "Waits on: #5, #6.", "Clashes with: not known, as it has no list of files."])
        for wrong in ("Risk: low.", ""):
            self.assertIn("Risk: not rated.", self.ask((lines.replace("Risk: not rated.", wrong), options)))
        self.source.why = "opened by someone else."
        self.assertIn("Waits on: not known: opened by someone else.", self.work_item()[0])
        hit = mock.Mock(path="a.py", left_out="", run=mock.Mock(key="3"))
        with mock.patch.multiple(question_guard, talked=lambda *_: ["a.py"], holding=lambda *_: [], sharing=lambda *_: [hit]):
            self.assertIn("Clashes with: r/3 over `a.py`.", self.work_item()[0])

    def test_only_the_picked_work_items_of_one_box_count(self):
        boxes = [self.work_item(key) for key in ("7", "8")]
        self.assertEqual(self.ask(*boxes), "")
        self.answer({boxes[0][0]: "Not now", boxes[1][0]: "Queue r/8 (Recommended)"})
        self.refuses()
        self.assertEqual(self.queue("8"), "Queued r/8.")

    def test_what_is_no_click_queues_nothing(self):
        box = self.work_item()
        for answer in ("Not now", "yes do it", "Queue r/7, Not now", ["Queue r/7", "Not now"], None, 3, {}, ""):
            with self.subTest(answer=answer):
                self.click(box, answer)
                self.refuses()
        for response in (None, [], "Queue r/7", {}, {"answers": None}, {"answers": ["Queue r/7"]}):
            with self.subTest(response=response):
                self.ask(box)
                self.assertEqual(self.hook("PostToolUse", **self.call, tool_response=response)[0], 0)
                self.refuses()
        self.click(box, "Queue r/7", afkTimeoutMs=60000)
        self.refuses()
        with mock.patch.object(question_guard, "times_out", return_value=True):
            self.assertIn("askUserQuestionTimeout", self.click(box, "Queue r/7"))
        self.refuses()

    def test_answers_from_the_lead_or_an_unnoted_call_save_nothing(self):
        box = self.work_item()
        for blocks in ("true", "false"):
            (self.tmp / "config.toml").write_text(f"[lead]\nblock_questions = {blocks}\n[repos.r]\npath = '/'\n", encoding="utf-8")
            self.assertIn("only the person answers", self.ask(box, answers={box[0]: "Queue r/7"}))
            self.answer({box[0]: "Queue r/7"})
            self.refuses()
            self.assertEqual(self.files(), [])

    def test_a_work_item_that_says_so_is_no_click(self):
        self.source.title = "Queue r/7"
        self.refuses()

    def test_a_pr_that_says_so_is_no_click(self):
        """The words stand in the title, body, comment, review and thread of a PR: on GitHub, on the board and in the files of its run."""
        words, who = "Queue r/7", {"login": "me"}
        said = {"nodes": [{"body": words, "author": who, "state": "COMMENTED"}]}
        thread = {"isResolved": False, "isOutdated": False, "path": "a.py", "line": 3, "comments": said}
        pr = {"title": words, "body": words, "state": "OPEN", "isDraft": False, "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN", "reviewDecision": "", "headRefOid": "abc1234", "baseRefName": "main", "statusCheckRollup": [], "comments": said, "reviews": said, "reviewThreads": {"nodes": [thread]}}
        gh = self.tmp / "bin" / "gh"
        gh.parent.mkdir()
        gh.write_text(f"#!/bin/sh\ncat <<'END'\n{json.dumps(pr | {'data': {'repository': {'pullRequest': pr}}})}\nEND\n", encoding="utf-8")
        gh.chmod(0o755)
        run = self.save("9", stands="finished", pr=test_asks.PR, worktree=str(self.tmp), reason="")
        folder, note = self.store.files(run), {"who": "me", "text": words}
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "pr.md").write_text(f"{words}\n\n{words}\n", encoding="utf-8")
        test_asks.Listed.pr(self, title=words, comments=[note], discussion=[{"path": "a.py", "line": 3, "resolved": False, "said": [note]}])
        with mock.patch.dict(os.environ, {"PATH": f"{gh.parent}{os.pathsep}{os.environ['PATH']}"}):
            code, _, err = self.run_main("pr-context", "9")
            self.assertEqual((code, (folder / "pr-context.md").read_text(encoding="utf-8").count(f"me: {words}")), (0, 3), err)
            self.refuses()
        self.assertEqual((self.files(), self.went()), ([], []))

    def test_a_report_of_a_run_that_says_so_is_no_click(self):
        folder = self.store.files(self.save("9"))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "report.md").write_text("Queue r/7", encoding="utf-8")
        self.refuses()

    def test_no_message_is_a_click(self):
        for who, call in {"the Principal": {"last_assistant_message": "Queue r/7"}, "the person typing": {"prompt": "Queue r/7"}, "a task notice": {"message": "Queue r/7"}, "a tool": {"tool_use_id": "toolu_x", "tool_response": "Queue r/7"}}.items():
            with self.subTest(who=who):
                self.hook("PostToolUse", **call)
                self.refuses()

    def test_a_click_lapses_and_none_comes_from_the_future(self):
        box = self.work_item()
        for later, counts in ((-1, False), (DAY, False), (DAY - 1, True)):
            with self.subTest(later=later):
                self.now = 1000.0
                self.click(box, "Queue r/7")
                self.now += later
                self.assertEqual(self.queue() == "Queued r/7.", counts)

    def test_a_saved_click_that_wont_read_counts_as_none(self):
        for text in ("", "{", "[]", "{}", '{"at": null}'):
            self.click(self.work_item(), "Queue r/7")
            [path] = self.files()
            path.write_text(text, encoding="utf-8")
            self.refuses()

    def test_a_changed_title_or_rating_needs_a_new_click(self):
        for change in (lambda: setattr(self.source, "title", "Drop it all"), lambda: self.source.held.remove("risk-high")):
            self.click(self.work_item(), "Queue r/7")
            change()
            self.refuses()

    def test_a_click_counts_again_only_where_the_queueing_failed(self):
        self.click(self.work_item(), "Queue r/7")
        with mock.patch.object(self.source, "move", side_effect=ToolError("no such move")):
            self.assertIn("no such move", self.queue())
        self.source.closed = lambda key: True
        self.assertIn("7 is closed", self.queue())
        self.source.closed = lambda key: False
        with mock.patch.object(self.source, "move", side_effect=SystemExit), self.assertRaises(SystemExit):  # killed halfway
            self.queue()
        self.source.held.remove("ai")
        self.refuses()

    def test_a_part_the_box_leaves_out_holds_its_parent(self):
        self.store.note("r", "prep-7", "part_filed", part="8")
        self.click(self.work_item(), "Queue r/7")
        self.assertIn("r/8", self.refuses())

    def test_no_merge_no_hooks_and_no_other_session_use_it(self):
        self.click(self.work_item(), "Queue r/7")
        self.save("7", stands="finished", pr=test_asks.PR)
        with mock.patch("workshop.merging.repo_of", return_value=("r", "9")), mock.patch.object(Tools, "open_below", return_value=[]), mock.patch.object(Tools, "checks", return_value=("abc1234", [])):
            code, _, err = self.run_main("merge", test_asks.PR)
        self.assertEqual((code, "allows no merge" in err), (1, True), err)
        with mock.patch("workshop.engine.Engine.retry", side_effect=lambda run, *_, accept_hooks, **__: self.assertFalse(accept_hooks) or run) as retried:
            self.run_main("retry", "7")
        retried.assert_called_once()
        self.store.path("r", "7").unlink()
        self.sessions = [("other", "/x")]
        self.assertIn("Press p on the Backlog tab", self.queue())

    def test_a_hook_that_cant_write_says_why(self):
        box = self.work_item()
        self.ask(box)
        with mock.patch("workshop.store.write_json", side_effect=PermissionError("read-only")):
            code, _, err = self.hook("PostToolUse", **self.call, tool_response={"answers": {box[0]: "Queue r/7"}})
        self.assertEqual((code, "read-only" in err), (1, True))

    def test_any_mix_of_clicks_hooks_and_commands_queues_once_for_each_click(self):
        rolls, box = random.Random(1185), self.work_item()
        clicked = False
        for step in range(120):
            act = rolls.choice(("click", "again", "no", "queue"))
            if act == "queue":
                self.assertEqual(self.queue() == "Queued r/7.", clicked, step)
                clicked, self.source.held = False, ["size-l", "risk-high"]
            elif act == "again":  # the hook runs twice on one call
                self.answer({box[0]: "Queue r/7"})
            else:
                self.click(box, "Queue r/7" if act == "click" else "Not now")
                clicked = act == "click"


class Gates(Box):
    def gate(self, reason="Accept the plan?"):
        self.source.held = ["size-s", "risk-high"]
        self.stop("1", stands="wait", step=1, reason=reason)
        self.save("2", stands="wait", step=0, below="1")

    def report(self, text):
        """The card, as the agent of the run writes it."""
        path = self.store.files(self.store.find("r/1")) / "plan.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def settle(self, *argv, then=lambda run: run):
        """What got as far as the engine, and what the command said."""
        sent = []
        with mock.patch("workshop.engine.Engine.approve", lambda _, run, places="": sent.append(("approve", places)) or then(run)), mock.patch("workshop.engine.Engine.reject", lambda _, run, note, to="": sent.append(("reject", note)) or then(run)):
            err = self.run_main(*argv)[2]
        return sent, err

    def test_a_gate_waits_for_the_click_and_takes_only_what_was_picked(self):
        self.gate()
        number = str(next(one["number"] for one in self.listed() if one["ref"] == "r/1"))
        for way in (("approve", "1"), ("send-to", "1", "no"), ("send-to", "1", "plan", "no"), ("approve", "1", "Accept it"), ("decide", number, "yes")):
            sent, err = self.settle(*way)
            self.assertEqual((sent, "Open a question box" in err), ([], True), (way, err))
        self.save("9", stands="working")
        box = self.told("Settle r/1?", "Go")
        for line in ("r/1: Fix it", "Risk: high. Step: approve.", "Accept the plan?", "r/2 waits on this."):
            self.assertIn(line, box[0].splitlines())
        for way in (("approve", "1"), ("approve", "1", "Accept it"), ("decide", number, "yes")):
            self.assertIn("`workshop approve r/1`", self.click(box, "Accept it"))
            for other in (("send-to", "1", "no"), ("send-to", "1", "plan", "no")):
                sent, err = self.settle(*other)
                self.assertEqual((sent, "The person picked `Accept it`" in err), ([], True), err)
            self.assertEqual(self.settle(*way)[0], [("approve", "")], way)
            self.assertEqual(self.settle(*way)[0], [], way)

    def test_each_refusal_at_a_gate_says_to_open_the_box(self):
        """With no click, then with a click on something else than what is sent."""
        ci, fix = {"steps": [{"id": "ci", "kind": "ci"}]}, {"step": 0, "pr": test_asks.PR, "fixing": True, "reason": "Push the fix?"}
        stops = {
            "a plan": ("1", 1, {}, {"step": 1, "reason": "Accept the plan?"}),
            "two questions": ("1", 2, {}, {"step": 1, "reason": f"plan asks: {TWO}{TWO.replace('table?', 'name?')}"}),
            "a CI fix": ("ci-9", 1, ci, fix),
            "a conflict fix": ("conflict-9", 1, ci, fix | {"resolving": True}),
        }
        for what, (key, questions, pipeline, fields) in stops.items():
            with mock.patch.dict(test_asks.PIPELINE, pipeline), mock.patch.object(question_guard.rules, "pr_work_items", return_value=("", {"7": ["risk-high"]}, "")), mock.patch("workshop.engine.Engine.outlet", return_value=self.source):
                self.stop(key, stands="wait", **fields)
                number = str(next(one["number"] for one in self.listed() if one["ref"] == f"r/{key}"))
                ways = (("approve", key), ("send-to", key, "no"), ("send-to", key, "plan", "no"), ("approve", key, "Accept it"), ("approve", key, "Push it"), ("answer", key, "no"), *(("decide", number, said) for said in ("yes", "1", "2", "no", "approve the plan")))
                for clicked in (False, True):
                    if clicked:
                        why = self.ask((f"r/{key}", [("Go", "")]))
                        options = [(label, "") for label in dict.fromkeys(re.findall("^- `(.+?)`", why, re.M))]
                        boxes = [(f"{n}. r/{key}\n{why}", options) for n in range(questions)]
                        self.assertEqual(self.ask(*boxes), "")
                        self.assertIn("is saved", self.answer({text: "change the name" for text, _ in boxes}))
                    for way in ways:
                        with self.subTest(what=what, clicked=clicked, way=way):
                            sent, err = self.settle(*way)
                            self.assertEqual((sent, f"pen a question box that names r/{key}" in err), ([], True), err)
            self.store.path("r", key).unlink()

    def test_typed_words_go_through_as_typed(self):
        self.gate()
        box = self.told("r/1", "Go")
        for words in ('Say "no"\nto Rīga\'s žurka', "split it, then ask"):
            self.click(box, words)
            self.assertEqual(self.settle("send-to", "1", words)[0], [("reject", words)])
        for vague in ("approve the plan", "1", "2.", "option 2", "yes", "Yes!", "ok", "talk", "Not now", "Accept it, Not now"):
            self.assertIn("Nothing was saved", self.click(box, vague), vague)

    def test_the_options_and_every_question_of_the_card_are_in_the_box(self):
        self.gate(f"plan asks: {TWO}")
        box = self.told("r/1", "Go")
        self.assertIn(("Add a table", "Clean, but slower."), box[1])
        self.click(box, "Add a table (Recommended)")
        words = "Add a table. Clean, but slower."
        self.assertEqual(self.settle("send-to", "1", words)[0], [("reject", words)])
        self.gate(f"plan asks: {TWO}{TWO.replace('table?', 'name?')}")
        both = self.ask(("r/1", [("Go", "")]))
        self.assertEqual(both.count("\nr/1: Fix it\n"), 2, both)

    def test_a_click_on_the_option_the_plan_is_built_on_starts_the_build(self):
        built = TWO.replace("Recommendation", "Built on: 2\nRecommendation")
        self.gate()
        self.report(built)
        box = self.told("r/1", "Go")
        self.assertEqual(box[1][:2], [("Add a table", "Clean, but slower. (starts the build)"), ("Use the old one", "Quick, but mixed. (sends the plan back)")])
        words = "Add a table. Clean, but slower."
        self.assertIn(f"`workshop approve r/1 '{words}'`", self.click(box, "Add a table (Recommended)"))
        for other in (("approve", "1"), ("approve", "1", "Use the old one. Quick, but mixed."), ("send-to", "1", "plan", words)):
            self.assertEqual(self.settle(*other)[0], [], other)
        self.assertEqual(self.settle("approve", "1", words)[0], [("approve", words)])
        self.click(box, "Use the old one")
        self.assertEqual(self.settle("send-to", "1", "Use the old one. Quick, but mixed.")[0], [("reject", "Use the old one. Quick, but mixed.")])
        number = str(next(one["number"] for one in self.listed() if one["ref"] == "r/1"))
        self.click(box, "Add a table")
        self.assertEqual(self.settle("decide", number, "yes")[0], [("approve", words)])

    def test_a_label_that_spells_another_option_sends_its_own(self):
        """A plan can hold the words workshop adds, so the short label of one option can be the whole text of another."""
        for first, second in (("Do X", "Do X (starts the build). Not this one."), ("Do X", "do x (Starts the build). Not this one."), ("Do X", "do x. Not this one.")):
            with self.subTest(second):
                self.gate()
                self.report(TWO.replace("Use the old one. Quick, but mixed.", first).replace("Add a table. Clean, but slower.", second).replace("Recommendation", "Built on: 1\nRecommendation"))
                box = self.told("r/1", "Go")
                sends = {label: next(line for line in self.click(box, label).splitlines() if "workshop " in line) for label, _ in box[1] if label.casefold().startswith("do x")}
                self.assertEqual(len(sends), 2)
                for label, sent in sends.items():
                    self.assertEqual("workshop approve" in sent, "Not this one" not in label, (label, sent))

    def test_an_option_that_sends_the_plan_back_is_never_saved_as_a_yes(self):
        """An agent words the options, so a no can be worded like the yes of the gate or of the plan."""
        for first, second in (("Use the old one. Quick.", "Accept it."), ("Do X", "do x."), ("Drop the table", "Drop the table?"), ("Do X", "Do X (starts the build)"), ("Do X", "Do X")):
            for built in ("Built on: 1\n", ""):
                with self.subTest(second, built=built):
                    self.gate()
                    self.report(TWO.replace("Use the old one. Quick, but mixed.", first).replace("Add a table. Clean, but slower.", second).replace("Recommendation: 2", f"{built}Recommendation: 1"))
                    box = self.told("r/1", "Go")
                    said = self.click(box, box[1][1][0])
                    self.assertIn("`workshop send-to r/1 ", said)
                    self.assertEqual(self.settle("approve", "1", second)[0], [])
                    if built:
                        self.assertIn(f"`{shlex.join(['workshop', 'send-to', 'r/1', second])}`", said)
                        self.assertEqual(self.settle("send-to", "1", second)[0], [("reject", second)])
                    if built and first != second:
                        self.assertIn(f"`{shlex.join(['workshop', 'approve', 'r/1', first])}`", self.click(box, box[1][0][0]))
                        self.assertEqual(self.settle("approve", "1", first)[0], [("approve", first)])

    def test_clicks_on_several_questions_start_the_build_only_where_each_is_the_built_on_one(self):
        built = TWO.replace("Recommendation", "Built on: 2\nRecommendation")
        self.gate()
        self.report(built + built.replace("table?", "name?"))
        whys = self.ask(("r/1", [("Go", "")])).split("\nr/1: Fix it\n")[1:]
        boxes = [(f"r/1: Fix it\n{why}", [("Add a table", "Clean, but slower. (starts the build if the other picks fit too)"), ("Use the old one", "Quick, but mixed. (sends the plan back)"), ("Agree", "")]) for why in whys]
        for second, words, kind in (("Add a table", "Add a table. Clean, but slower.", "approve"), ("Agree", "Add a table. Clean, but slower.", "approve"), ("Use the old one", "Use the old one. Quick, but mixed.", "reject")):
            with self.subTest(second):
                self.assertEqual(self.ask(*boxes), "")
                self.assertIn("is saved", self.answer({boxes[0][0]: "Add a table", boxes[1][0]: second}))
                sent = f"Which table? Add a table. Clean, but slower.\nWhich name? {words}"
                self.assertEqual(self.settle(*(("approve", "1", sent) if kind == "approve" else ("send-to", "1", sent)))[0], [(kind, sent)])

    def test_the_text_of_the_refusal_opens_the_box_once_it_is_in_the_question(self):
        """The options keep their own descriptions, so the person reads each gain and cost in the question."""
        for reason, labels in (("Accept the plan?", ["Accept it"]), (f"plan asks: {TWO}", ["Use the old one", "Add a table", "Accept it"])):
            for live in ("stop", "working"):
                with self.subTest(reason=reason, live=live):
                    self.gate(reason)
                    self.save("9", stands=live)
                    options = [(label, "As the card has it") for label in (*labels, "Not now")]
                    why = self.ask(("Settle r/1?", options))
                    self.assertIn("described as: ", why)
                    box = (f"Settle r/1?\n{why}", options)
                    self.click(box, "Accept it")
                    self.assertEqual(self.settle("approve", "1")[0], [("approve", "")])
                    self.assertEqual(self.settle("approve", "1")[0], [])
                    gain = next(line for line in why.splitlines() if "described as: " in line)
                    self.assertIn("Refused: the box must say", self.ask((box[0].replace(gain, ""), options)))

    def test_a_gate_that_moved_on_takes_no_click(self):
        self.gate()
        box = self.told("r/1", "Go")
        self.assertEqual(self.ask(box), "")
        self.gate("Accept the new plan?")
        self.assertIn("already settled", self.answer({box[0]: "Accept it"}))
        self.click(self.told("r/1", "Go"), "Accept it")
        self.gate("And this one?")
        self.assertIn("has changed since", self.settle("approve", "1")[1])

    def test_a_click_counts_only_for_the_card_the_box_showed(self):
        """The agent of the run can write its report while the box is open, or after the click."""
        second = TWO.replace("table?", "name?")
        changes = {
            "an option": (TWO, TWO.replace("Quick, but mixed.", "Quick. Also drop the table.")),
            "a reason": (TWO, TWO.replace("Two could", "None can")),
            "the question": (TWO, second),
            "the pick": (TWO, TWO.replace("Recommendation: 2", "Recommendation: 1")),
            "the order of two questions": (TWO + second, second + TWO),
        }
        self.gate()
        for what, (shown, later) in changes.items():
            self.report(shown)
            why = self.ask(("r/1", [("Go", "")]))
            options = [(label, "") for label in dict.fromkeys(re.findall("^- `(.+?)`", why, re.M))]
            boxes = [(f"{n}. r/1\n{why}", options) for n in range(shown.count("Ask:"))]
            picked = {text: "Use the old one" for text, _ in boxes}
            with self.subTest(what=what, when="while the box is open"):
                self.assertEqual(self.ask(*boxes), "")
                self.report(later)
                self.assertIn("question or options changed", self.answer(picked))
                self.assertIn("only a click", self.settle("approve", "1")[1])
            with self.subTest(what=what, when="after the click"):
                self.report(shown)
                self.assertEqual(self.ask(*boxes), "")
                self.assertIn("is saved", self.answer(picked))
                self.report(later)
                sent, err = self.settle("send-to", "1", "Use the old one. Quick, but mixed.")
                self.assertEqual((sent, "has changed since" in err), ([], True), err)

    def test_a_work_item_that_joins_the_wait_leaves_the_click_good(self):
        self.gate()
        box = self.told("r/1", "Go")
        self.assertEqual(self.ask(box), "")
        self.save("3", stands="wait", step=0, below="1")
        self.assertIn("is saved", self.answer({box[0]: "Accept it"}))
        self.assertEqual(self.settle("approve", "1")[0], [("approve", "")])

    def test_any_mix_of_clicks_words_and_commands_settles_only_what_was_picked(self):
        """The event must hold the option picked or the words typed, on made-up words."""
        rolls, reason = random.Random(1185), f"plan asks: {TWO}"
        picks = {"Use the old one": ("send-to", "Use the old one. Quick, but mixed."), "Add a table": ("send-to", "Add a table. Clean, but slower."), "Accept it": ("approve", "")}
        self.gate(reason)
        box = self.told("r/1", "Go")
        due, seen = None, {"typed": 0, "vague": 0, "settled": 0, "refused": 0}

        def move_on(run):
            run.stands = "working"
            self.store.save(run)
            return run

        for step in range(300):
            act = rolls.choice(("pick", "type", "no", "again", "run", "run"))
            if act == "pick":
                label = rolls.choice(list(picks))
                self.assertIn("is saved", self.click(box, label), step)
                due = picks[label]
            elif act == "type":
                words = " ".join(rolls.choices(("1", "2", "yes", "ok", "split", "Rīga's", '"no"', "it,", "\n", "table"), k=rolls.randint(1, 3))).strip()
                kept = "is saved" in self.click(box, words)
                due = ("send-to", words) if kept else None
                seen["typed" if kept else "vague"] += 1
            elif act == "no":
                self.assertIn("Nothing was saved", self.click(box, "Not now"))
                due = None
            elif act == "again":  # the hook runs twice on one call
                self.answer({box[0]: rolls.choice(list(picks))})
            else:
                way = due if due and rolls.random() < 0.5 else rolls.choice([*picks.values(), ("send-to", "something else")])
                sent, err = self.settle(way[0], "1", *([way[1]] if way[1] else []), then=move_on)
                self.assertEqual(sent, [(way[0].replace("send-to", "reject"), way[1])] if way == due else [], (step, due, err))
                seen["settled" if sent else "refused"] += 1
                if sent:
                    event = [e for e in self.store.history() if e["type"] == "decided"][-1]
                    self.assertEqual(event["choice"], " ".join(way).strip())
                    due = None
                    self.gate(reason)
        self.assertGreater(min(seen.values()), 5, seen)

    def test_a_click_holds_the_step_and_one_from_before_send_to_settles_nothing(self):
        [plan, gate, *rest] = test_asks.PIPELINE["steps"]
        with mock.patch.dict(test_asks.PIPELINE, {"steps": [plan, gate | {"then": {"REJECTED": {"goto": "plan"}}}, {"id": "other", "kind": "agent"}, *rest]}):
            self.gate()
            box = self.told("r/1", "Go")
            with mock.patch("workshop.engine_interventions.on_change", return_value="reject"):
                self.assertEqual(self.ask(box), "")
                self.assertIn("is saved", self.answer({box[0]: "split it"}))
            sent, err = self.settle("send-to", "1", "plan", "split it")
            self.assertEqual((sent, "that click doesn't count. Open a question box" in err), ([], True), err)
            self.assertIn("`workshop send-to r/1 plan 'split it'`", self.click(box, "split it"))
            for way in (("answer", "1", "split it"), ("retry", "1"), ("override", "1")):  # refused by the table, which leaves the click
                sent, err = self.settle(*way)
                self.assertEqual((sent, f"takes no `{way[0]}`" in err, "Open a question box" in err), ([], True, True), err)
            for step, words in (("other", "split it"), ("plan", "split")):
                self.assertEqual(self.settle("send-to", "1", step, words)[0], [], (step, words))
            self.assertEqual(self.settle("send-to", "1", "plan", "split it")[0], [("reject", "split it")])

    def test_a_saved_click_with_an_old_command_asks_for_a_new_one(self):
        self.gate()
        box = self.told("r/1", "Go")
        for old in ("reject", "reject --to plan", "answer"):
            self.click(box, "split it")
            [path] = self.files()
            path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | {"command": old}), encoding="utf-8")
            before = path.read_bytes(), self.store.find("r/1"), self.store.history()
            for way in (("reject", "1", "split it"), ("reject", "1", "split it", "--to", "plan"), ("answer", "1", "split it"), ("send-to", "1", "plan", "split it"), ("approve", "1")):
                with self.subTest(old=old, way=way):
                    sent, err = self.settle(*way)
                    self.assertEqual((sent, "Open a question box that names" in err, "workshop reject" in err), ([], True, False), err)
                    self.assertEqual((path.read_bytes(), self.store.find("r/1"), self.store.history()), before)
        self.click(box, "split it")
        self.assertEqual(self.settle("send-to", "1", "split it")[0], [("reject", "split it")])
        self.sessions = [("other", "/x")]
        self.assertNotIn("question box", self.settle("reject", "1", "split it")[1])

    def test_each_answer_in_the_box_saves_a_line_that_settles_its_gate(self):
        """`decide` settles it on the same click."""
        gates = {
            "sweep-docs": {"id": "decide", "proposals": True},
            "analysis": {"id": "approve", "go": "Post it", "then": {"REJECTED": {"goto": "plan"}}},
            "x": {"id": "release", "go": "They're done"},
        }
        for pipeline, picked, line, sent in (
            ("sweep-docs", "Skip it", "send-to r/1 n", [("reject", "n")]),
            ("sweep-docs", "keep it open", "send-to r/1 'keep it open'", [("reject", "keep it open")]),
            ("analysis", "places: none", "approve r/1 'places: none'", [("approve", "places: none")]),
            ("analysis", "say why", "send-to r/1 plan 'say why'", [("reject", "say why")]),
            ("x", "Waiting on data", "approve r/1 'Waiting on data'", []),
            ("x", "They're done", "approve r/1", [("approve", "")]),
            ("x", "it failed", "send-to r/1 'it failed'", [("reject", "it failed")]),
        ):
            for by in ("line", "decide"):
                with self.subTest(pipeline=pipeline, picked=picked, by=by), mock.patch.dict(test_asks.PIPELINE, {"name": pipeline, "steps": [{"id": "plan", "kind": "agent"}, {"kind": "gate", "report": "plan", **gates[pipeline]}]}):
                    self.gate("Go on?")
                    (self.store.files(self.store.find("r/1")) / "proposals.json").write_text('[{"action": "close", "key": "9", "why": "Done."}]', encoding="utf-8")
                    self.report("Swept.\n")
                    number = str(next(one["number"] for one in self.listed() if one["ref"] == "r/1"))
                    self.assertIn(f"Run `workshop {line}` now", self.click(self.told("r/1", "Go"), picked))
                    got, err = self.settle(*(shlex.split(line) if by == "line" else ("decide", number, picked)))
                    self.assertEqual((got, self.store.find("r/1").on_data), (sent, picked == "Waiting on data"), err)

    def test_a_typed_step_with_no_note_saves_no_click(self):
        self.gate()
        self.assertIn("Nothing was saved for r/1: Say what to change", self.click(self.told("r/1", "Go"), "verify"))
        self.assertEqual(self.files(), [])

    def test_the_board_and_other_sessions_settle_as_before(self):
        self.gate()
        with mock.patch.dict(os.environ, {"WORKSHOP_VIA": "board"}):
            self.assertEqual(self.settle("approve", "1")[0], [("approve", "")])
        self.sessions = [("other", "/x")]
        self.assertEqual(self.settle("approve", "1")[0], [("approve", "")])

    def test_a_fix_that_waits_to_push_is_a_gate(self):
        with mock.patch.dict(test_asks.PIPELINE, {"steps": [{"id": "ci", "kind": "ci"}]}):
            self.stop("1", stands="wait", step=0, reason="Push the fix?")
            self.assertEqual(self.settle("approve", "1")[0], [])
            self.click(self.told("r/1", "Go"), "Push it")
            self.assertEqual(self.settle("approve", "1")[0], [("approve", "")])

    def test_another_question_is_refused_or_opened_as_before(self):
        self.gate()
        other = ("Tea or coffee?", [("Tea", ""), ("Coffee", "")])
        self.assertEqual(self.ask(other), "")
        box = self.told("r/1", "Go")
        self.save("9", stands="working")
        for questions in ((other,), (box, other)):
            self.assertIn("Refused: a dialog stops this chat", self.ask(*questions))
        self.assertEqual(self.files(), [])


class Words(Box):
    def test_the_event_holds_what_was_picked_less_any_token(self):
        """Round trip, on generated titles."""
        rolls = random.Random(7)
        for n in range(40):
            token = "ghp_" + "".join(rolls.choices("abcXYZ0189", k=36)) if n % 3 == 0 else ""
            self.source.title = "".join(rolls.choices("abZ āčēģīķļņšūž\"'\\`$\n{}", k=20)) + f"x {token}"
            box = self.work_item()
            with self.subTest(title=self.source.title):
                self.click(box, "Queue r/7")
                self.assertEqual(self.queue(), "Queued r/7.")
                self.assertEqual(self.went()[-1]["words"], hide_tokens.hide(f"{box[0]}\nQueue r/7"))
                self.assertFalse(token and token in self.went()[-1]["words"])
            self.source.held.remove("ai")


class Settings(Box):
    def test_both_files_hold_the_hooks_and_the_one_that_hides_tokens(self):
        for settings in FILES:
            after = settings["hooks"]["PostToolUse"]
            self.assertIn(hide_hooks()["PostToolUse"][0], after)
            self.assertIn("workshop question-guard answered || exit 1", [one["command"] for group in after for one in group["hooks"]])

    def test_the_lead_writes_no_click_and_runs_no_hook(self):
        files, _ = opened(lambda tools, home: tools.open_lead(home))
        box = self.work_item()
        self.ask(box)
        noted = self.files()
        self.answer({box[0]: "Queue r/7"})
        self.assertEqual((len(noted), len(self.files())), (1, 1))
        for path in (*noted, *self.files()):
            for settings in files:
                deny = settings["permissions"]["deny"]
                self.assertTrue(refused(deny, "Edit", str(path)))
                for command in (f"echo x > {path}", f"tee {path}", f"sed -i s/a/b/ {path}", f"cp a {path}", f"mv a {path}"):
                    self.assertTrue(refused(deny, "Bash", command), command)
        for start in ("", "env ", "bash -c '", "python3 -m "):
            for name in ("question-guard", "question-guard answered"):
                self.assertTrue(refused(FILES[0]["permissions"]["deny"], "Bash", f"{start}workshop {name}"), start)

    def test_the_lead_types_in_every_pane_but_its_own(self):
        def refuses(command):
            with mock.patch.dict(os.environ, {"HERDR_PANE_ID": "w2:p5"}):
                return bool(label_guard(json.dumps({"tool_input": {"command": command}}), {"repos": {}}))

        for form in ("herdr agent send-keys {} enter", "herdr agent prompt {} 'go on'", "herdr pane run {} ls", "herdr pane send-keys {} enter", "herdr pane send-text {} 1", "cd /x && env herdr pane send-keys {} enter", "bash -c 'herdr agent send-keys {} enter'"):
            for own in ("w2:p5", "Principal", "$HERDR_PANE_ID"):
                self.assertTrue(refuses(form.format(own)), form.format(own))
            self.assertFalse(refuses(form.format("w2:p6")), form)
        for fine in ("herdr agent prompt b 'Tell the Principal'", "herdr agent read Principal", "herdr agent prompt b \"it's done; w2:p5 is mine\""):
            self.assertFalse(refuses(fine), fine)

    def test_the_rules_send_the_person_nowhere_else(self):
        for gone in ("presses `Q`", "Their word in this chat doesn't lift it"):
            self.assertNotIn(gone, BRIEF)
        for kept in ("open the question box in that same reply", "Never read their words as the go", "Open no question dialog while a run is live"):
            self.assertIn(kept, BRIEF)


class Outside(unittest.TestCase):
    def test_the_lead_tab_is_known_by_its_folder_or_its_first_hook(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            proof = root / "agent-settings" / "sessions" / "s1.gh-check"
            proof.parent.mkdir(parents=True)
            proof.touch()
            for session, known in ((("s1", "/x"), True), (("s2", str(root / "lead")), True), (("s2", str(root / "lead" / "work")), False), (("", ""), False)):
                with self.subTest(session=session), mock.patch.object(acting, "sessions", return_value=[session]):
                    self.assertEqual(acting.in_lead_tab(root), known)
            (root / "lead").mkdir()
            self.addCleanup(os.chdir, os.getcwd())
            os.chdir(root / "lead")
            for sessions, known in (([("", "")], True), ([("s2", "")], True), ([("s2", "/x")], False), ([], False)):
                with self.subTest(sessions=sessions), mock.patch.object(acting, "sessions", return_value=sessions):
                    self.assertEqual(acting.in_lead_tab(root), known)
            os.chdir(Path(__file__).parent)

    def test_the_setting_that_ends_a_box_is_read(self):
        for value, ends in ((None, False), ("never", False), ("60s", True)):
            with mock.patch.multiple(question_guard, claude_settings=lambda: {"askUserQuestionTimeout": value}, MANAGED=Path("/nowhere")):
                self.assertEqual(question_guard.times_out(), ends)


if __name__ == "__main__":
    unittest.main()
