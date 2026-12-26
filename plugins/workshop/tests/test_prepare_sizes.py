import isolation  # noqa: F401
import contextlib
import io
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import __main__ as cli  # noqa: E402
from workshop.doctor import Result, _repo  # noqa: E402
from workshop.engine import Engine, Park  # noqa: E402
from workshop.pipeline import PipelineError, load  # noqa: E402
from workshop.profiles import CELLS, build, cell_for, shipped  # noqa: E402
from workshop.sources import PrepareSource  # noqa: E402
from workshop.store import Store  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import FakeThrottle, FakeWorkItems, FakeTools  # noqa: E402
from test_launch import Sized  # noqa: E402

NEW = {"prepare": "large", "prepare-medium": "medium"}
ONE, DRAFT = [("interview-work-item", "sonnet", "medium")], [("write-work-item", "sonnet", "medium")]
TWO = [("interview-work-item-requirements", "opus", "medium"), ("interview-work-item-design", "opus", "medium")]
STAGED = [("outline", "sonnet", "medium"), ("join", "opus", "medium")]
QUEUE = [("queue", "opus", "medium")]
DELIVERY = 'steps = ["build", "qa", "open-pr"]\n'
# What a new work item's run lists before `queue`, for S, M and L at low, medium and high risk. None is no run.
TODAY = (
    ({}, (None, None, ONE, ONE, ONE, TWO, TWO, TWO, TWO)),
    ({"pipeline": "ticket"}, (None, None, None, ONE, ONE, ONE, TWO, TWO, TWO)),
    ({"medium_pipeline": "prepare-draft"}, (None, None, DRAFT, DRAFT, DRAFT, TWO, TWO, TWO, TWO)),
    ({"prepare_pipeline": "prepare-staged"}, (None, None, ONE, ONE, ONE, STAGED, STAGED, STAGED, STAGED)),
)

def old_stand_in(repo, name, mine):
    """`stand_in` while each old name shipped a file of its own, for the test that compares the two. `mine` holds the names you have a file of."""
    for new, old, key in (("medium", "prepare-medium", "medium_pipeline"), ("large", "prepare", "prepare_pipeline")):
        if name in (new, old) and key in repo:
            return repo[key]
        if name == new and new not in mine and old in mine:
            return old
    return name


def old_preparing(repo, size, risk, mine):
    """`preparing` as it went with `old_stand_in`."""
    name = shipped()[cell_for(size)]["prepare"]
    if "pipeline" not in repo:
        cell = cell_for(size, risk)
        name = repo.get("profiles", {}).get(cell, {}).get("prepare", shipped()[cell]["prepare"])
    return old_stand_in(repo, name, mine)


def own_folder(case):
    """An empty folder for the repo's own pipelines, with none of the person's in reach."""
    root = Path(tempfile.mkdtemp())
    env = mock.patch.dict(os.environ, {"WORKSHOP_REPOS": str(root), "WORKSHOP_PIPELINES": str(root / "none"), "WORKSHOP_PROMPTS": str(root / "none")})
    env.start()
    case.addCleanup(env.stop)
    folder = root / "r" / "pipelines"
    folder.mkdir(parents=True)
    return folder


def listed(steps):
    return [(step["id"], step["model"], step["effort"]) for step in steps]


class BySize(Sized):
    """What `begin_prepare` starts, with the engine faked."""

    def setUp(self):
        super().setUp()
        self.own = own_folder(self)

    def begun(self, repo, size="", risk="", labels=()):
        """The pipeline and the steps of it that start, or None for no run."""
        self.engine.start.reset_mock()
        self.inner.labels.return_value = list(labels)
        with contextlib.redirect_stdout(io.StringIO()):
            cli.begin_prepare(self.engine, {"repos": {"r": {"path": "/x"} | repo}}, "r/7", size, risk)
        if not (call := self.engine.start.call_args):
            return None
        pipeline = call.args[4]
        return pipeline, pipeline["steps"][call.kwargs["at"] : call.kwargs["until"]]

    def test_each_size_risk_and_config_gets_the_steps_it_got_before(self):
        for repo, wanted in TODAY:
            for cell, steps in zip(CELLS, wanted, strict=True):
                with self.subTest(repo=repo, cell=cell):
                    found = self.begun(repo, *cell.split("-"))
                    if steps is None:
                        self.assertIsNone(found)
                        continue
                    self.assertEqual(listed(found[0]["steps"]), steps + QUEUE)
                    self.assertEqual(listed(found[1]), TWO[:1] if steps == TWO else steps)

    def test_a_work_item_past_new_goes_on_as_it_did_before(self):
        for repo, _ in TODAY:
            staged = "prepare_pipeline" in repo
            for labels, steps in ((["planned", "size-s"], STAGED if staged else TWO[1:]), (["designed", "size-m"], QUEUE)):
                with self.subTest(repo=repo, labels=labels):
                    pipeline, started = self.begun(repo, labels=labels)
                    self.assertEqual(listed(pipeline["steps"]), (STAGED if staged else TWO) + QUEUE)
                    self.assertEqual(listed(started), steps)

    def test_old_and_new_code_agree_on_generated_configs(self):
        pick = random.Random(1209)
        names = ("none", "medium", "large", "prepare", "prepare-medium", "prepare-draft", "prepare-staged")
        files = {
            "prepare": 'steps = ["write-work-item", "queue"]\n',
            "prepare-medium": 'steps = ["interview-work-item", "queue"]\n\n[step.queue]\nminutes = 7\n',
            "large": 'steps = ["outline", "join", "queue"]\n',
            "medium": 'steps = ["write-work-item", "queue"]\n\n[step.queue]\nminutes = 8\n',
        }
        for _ in range(300):
            mine = {name for name in files if pick.random() < 0.2}
            for name, text in files.items():
                (self.own / f"{name}.toml").unlink(missing_ok=True)
                if name in mine:
                    (self.own / f"{name}.toml").write_text(text)
            repo = {key: pick.choice(names) for key in ("medium_pipeline", "prepare_pipeline") if pick.random() < 0.4}
            repo |= {"pipeline": "ticket"} if pick.random() < 0.2 else {}
            repo |= {"profiles": {cell: pick.choice([{"rounds": 1}, {"prepare": pick.choice(names)}]) for cell in pick.sample(CELLS, pick.randint(0, 5))}}
            past = pick.choice([(), (), (), ("planned",), ("planned", "designed")])
            size, risk = ("", "") if past else (pick.choice(("", "S", "M", "L")), pick.choice(("", "low", "medium", "high")))
            with self.subTest(mine=mine, repo=repo, size=size, risk=risk, past=past):
                name = old_stand_in(repo, "large", mine) if past else old_preparing(repo, size or "L", risk or "low", mine)
                if name not in mine:
                    name = NEW.get(name, name)  # an old name with no file of yours loads its new one, yours first
                found = self.begun(repo, size, risk, past)
                if name in ("none", "small"):
                    self.assertIsNone(found)
                    continue
                self.assertEqual((found[0]["name"], found[0]["steps"]), (name, load(name, repo="r")["steps"]))

    def test_every_shipped_cell_names_one_of_the_three(self):
        self.assertEqual({cell: settings["prepare"] for cell, settings in shipped().items()}, dict(zip(CELLS, ["small"] * 2 + ["medium"] * 3 + ["large"] * 4, strict=True)))

    def test_an_old_name_in_the_config_starts_a_run_saved_under_the_new_one(self):
        for old, new in NEW.items():
            for repo, size in (({"prepare_pipeline": old}, "L"), ({"medium_pipeline": old}, "M"), ({"profiles": {"M-low": {"prepare": old}}}, "M")):
                with self.subTest(repo=repo):
                    pipeline = self.begun(repo, size)[0]
                    self.assertEqual((pipeline["name"], pipeline), (new, load(new)))

    def test_an_old_name_as_a_cells_delivery_pipeline_loads_the_new_one(self):
        for old, new in NEW.items():
            with self.subTest(old):
                built = build("S-low", {"pipeline": old})
                self.assertEqual((built["name"], built["steps"]), (new, load(new)["steps"]))

    def test_your_own_file_under_the_new_name_runs_where_the_config_has_the_old_one(self):
        for old, new in NEW.items():
            with self.subTest(old):
                (self.own / f"{new}.toml").write_text('steps = ["outline", "join", "queue"]\n')
                self.assertEqual(listed(self.begun({"profiles": {"M-low": {"prepare": old}}}, "M")[1]), STAGED)

    def test_your_own_delivery_pipeline_reached_by_an_old_name_is_refused_before_any_label(self):
        for old, new in NEW.items():
            for repo in ({"medium_pipeline": old}, {"profiles": {"M-low": {"prepare": old}}}):
                with self.subTest(repo=repo):
                    (self.own / f"{new}.toml").write_text(DELIVERY)
                    with self.assertRaisesRegex(PipelineError, f"^{new}.toml from yours for this repo can't prepare a work item"):
                        self.begun(repo, "M")
                    self.assertEqual(self.tagged(), [])
                    self.engine.start.assert_not_called()

    def test_a_cell_gives_way_to_the_repos_key_under_either_name(self):
        for key, names in (("medium_pipeline", ("medium", "prepare-medium")), ("prepare_pipeline", ("large", "prepare"))):
            for name in names:
                with self.subTest(name):
                    self.assertEqual(self.begun({key: "prepare-draft", "profiles": {"S-low": {"prepare": name}}}, "S")[0]["name"], "prepare-draft")

    def test_your_own_file_under_an_older_name_runs_until_one_has_the_new_name(self):
        for new, old, size in (("medium", "prepare-medium", "M"), ("large", "prepare", "L")):
            with self.subTest(new):
                (self.own / f"{old}.toml").write_text('steps = ["write-work-item", "queue"]\n')
                self.assertEqual(listed(self.begun({}, size)[1]), DRAFT)
                (self.own / f"{new}.toml").write_text('steps = ["outline", "join", "queue"]\n')
                self.assertEqual(listed(self.begun({}, size)[1]), STAGED)
        (self.own / "large.toml").unlink()
        self.assertEqual(listed(self.begun({}, labels=["planned"])[1]), DRAFT)

    def test_a_small_of_your_own_with_a_talk_runs_it(self):
        (self.own / "small.toml").write_text('steps = ["interview-work-item", "queue"]\n')
        self.assertEqual(listed(self.begun({}, "S")[1]), ONE)

    def test_a_small_work_item_the_lead_cant_queue_is_refused_before_any_label(self):
        self.engine.person = False
        with self.assertRaisesRegex(Park, "waits for you"):
            self.begun({"without_me": {"queue": ["M-low"]}}, "S", "low")
        self.assertEqual(self.tagged(), [])

    def test_your_own_delivery_pipeline_under_one_of_the_three_names_is_refused_before_any_label(self):
        for name, size, labels in (("small", "S", ()), ("medium", "M", ()), ("large", "L", ()), ("large", "", ("planned",))):
            with self.subTest(name, labels=labels):
                (self.own / f"{name}.toml").write_text(DELIVERY)
                self.inner.reset_mock()
                with self.assertRaisesRegex(PipelineError, f"^{name}.toml from yours for this repo can't prepare a work item"):
                    self.begun({}, size, labels=labels)
                self.assertEqual(self.tagged(), [])
                self.engine.start.assert_not_called()

    def test_your_own_delivery_pipeline_under_another_name_is_left_alone(self):
        (self.own / "quick.toml").write_text(DELIVERY)
        self.assertEqual(self.begun({"medium_pipeline": "quick"}, "M")[0]["name"], "quick")

    def test_a_cell_that_names_no_pipeline_is_refused_before_any_label(self):
        with self.assertRaisesRegex(PipelineError, "no pipeline called smal"):
            self.begun({"profiles": {"S-low": {"prepare": "smal"}}}, "S")
        self.assertEqual(self.tagged(), [])


class Doctor(unittest.TestCase):
    def setUp(self):
        self.own, self.path = own_folder(self), Path(tempfile.mkdtemp())
        (self.path / ".git").mkdir()

    def found(self, **repo):
        with mock.patch("workshop.doctor.source_check", return_value=Result("s", True)):
            return {result.name: result for result in _repo("r", {"path": str(self.path)} | repo, {}, [])}

    def test_it_lists_your_own_file_in_use(self):
        (self.own / "prepare-medium.toml").write_text('steps = ["write-work-item", "queue"]\n')
        self.assertEqual(self.found()["r pipelines"].note, "prepare-medium from yours for this repo")
        (self.own / "medium.toml").write_text('steps = ["write-work-item", "queue"]\nskips = ["interview-work-item"]\n')
        found = self.found()
        self.assertEqual((found["r pipelines"].note, found["r pipeline steps"].note), ("medium from yours for this repo", ""))

    def test_it_fails_your_own_delivery_pipeline_only_where_it_would_prepare_a_work_item(self):
        for name in ("small", "medium", "large"):
            with self.subTest(name):
                (self.own / f"{name}.toml").write_text(DELIVERY)
                found = self.found()["r pipelines"]
                self.assertFalse(found.ok)
                self.assertRegex(found.detail, f"^{name}.toml from yours for this repo can't prepare a work item")
                (self.own / f"{name}.toml").unlink()
        (self.own / "small.toml").write_text(DELIVERY)
        none = {cell: {"pipeline": "small", "steps": ["build", "qa", "open-pr"], "prepare": "none"} for cell in ("S-low", "S-medium")}
        self.assertTrue(self.found(profiles=none)["r pipelines"].ok)

    def test_it_names_the_cell_whose_prepare_is_no_pipeline(self):
        found = self.found(profiles={"S-low": {"prepare": "smal"}})["r profiles"]
        self.assertEqual((found.ok, found.detail), (False, "profiles.S-low: no pipeline called smal"))

    def test_it_warns_of_each_setting_that_names_an_old_pipeline(self):
        for old, new in NEW.items():
            with self.subTest(old):
                found = self.found(prepare_pipeline=old, medium_pipeline=old, review_pipeline=old, profiles={"M-low": {"prepare": old}, "S-low": {"pipeline": old}}, sources=[{"provider": "github", "pipeline": old}])["r old pipeline names"]
                self.assertTrue(found.ok)
                self.assertTrue(found.note.startswith("warning: "), found.note)
                for place in ("prepare_pipeline", "medium_pipeline", "review_pipeline", "profiles.M-low.prepare", "profiles.S-low.pipeline", "sources[0].pipeline"):
                    self.assertIn(f"`repos.r.{place}` from `{old}` to `{new}`", found.note)

    def test_it_says_nothing_where_no_setting_or_file_has_an_old_name(self):
        self.assertNotIn("r old pipeline names", self.found(medium_pipeline="prepare-draft", prepare_pipeline="large", commands={"qa": "prepare"}))

    def test_it_warns_of_your_own_file_under_an_old_name_with_the_new_file_name(self):
        for old, new in NEW.items():
            with self.subTest(old):
                file = self.own / f"{old}.toml"
                file.write_text('steps = ["write-work-item", "queue"]\n')
                note = self.found()["r old pipeline names"].note
                self.assertTrue(note.startswith("warning: "), note)
                self.assertIn(f"`{file}` to `{new}.toml`", note)
                file.unlink()

    def test_it_lists_your_own_file_that_an_old_name_reaches(self):
        (self.own / "large.toml").write_text('steps = ["outline", "join", "queue"]\n')
        self.assertEqual(self.found(conflict_pipeline="prepare")["r pipelines"].note, "large from yours for this repo")

    def test_a_profiles_or_sources_of_the_wrong_type_is_still_reported(self):
        for repo, said in (({"profiles": "prepare"}, "profiles is a table"), ({"profiles": {"S-low": ["prepare"]}}, "a cell takes only"), ({"sources": "prepare"}, "must be a list of tables")):
            with self.subTest(repo=repo):
                found = self.found(**repo)
                self.assertTrue(any(not result.ok and said in result.detail for result in found.values()), found)
                self.assertNotIn("r old pipeline names", found)


class WorkItems(FakeWorkItems):
    """A work item whose labels are the ones workshop has put on it."""

    def __init__(self):
        super().__init__()
        self.label = "ai"

    def labels(self, key):
        return list(self.tags)


class EndToEnd(unittest.TestCase):
    """Each pipeline on a real engine, from `workshop prepare` to its end."""

    REPORT = "### What\n\nA thing.\n\nQUEUE: hold\nVERDICT: READY\n"

    def setUp(self):
        self.own, self.root = own_folder(self), Path(tempfile.mkdtemp())
        self.tools, self.work_item = FakeTools(self.root), WorkItems()
        patch = cli_patch("make_source", return_value=self.work_item)
        patch.start()
        self.addCleanup(patch.stop)
        self.cfg = {"repos": {"r": {"path": str(self.root)}}}
        self.engine = self.restarted()

    def restarted(self):
        """An engine that knows only what was saved."""
        return Engine(self.tools, Store(self.root / "state"), lambda run: PrepareSource(self.work_item, {}) if run.preparing else self.work_item, FakeThrottle(), clock=lambda: 1000.0)

    def prepare(self, size="", risk=""):
        with contextlib.redirect_stdout(io.StringIO()):
            return cli.begin_prepare(self.engine, self.cfg, "r/7", size, risk)

    def agree(self, run):
        (self.engine.store.files(run) / run.current.get("output", f"{run.current['id']}.md")).write_text(self.REPORT)
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def test_small_queues_the_work_item_with_no_run_and_delivery_starts_at_tasks(self):
        self.cfg["repos"]["r"]["without_me"] = {"queue": ["S-low"]}
        self.assertIsNone(self.prepare("S", "low"))
        self.assertEqual((self.work_item.tags, self.engine.store.all()), (["size-s", "risk-low", "ai", "designed"], []))
        self.assertEqual(cli.begin(self.engine, self.cfg, "r", "7").current["id"], "tasks")

    def test_small_runs_the_queue_step_on_a_designed_work_item_and_ends(self):
        self.cfg["repos"]["r"]["prepare_pipeline"] = "small"
        self.work_item.tags = ["designed"]
        run = self.prepare()
        self.assertEqual((run.pipeline["name"], run.current["id"]), ("small", "queue"))
        self.assertEqual(self.agree(run).stands, "finished")

    def test_medium_signs_off_the_design_from_a_talk_or_a_draft(self):
        for step in ("interview-work-item", "write-work-item"):
            with self.subTest(step):
                self.setUp()
                if step == "write-work-item":
                    (self.own / "medium.toml").write_text('steps = ["write-work-item", "queue"]\nskips = ["interview-work-item"]\n')
                run = self.prepare("M", "low")
                self.assertEqual((run.pipeline["name"], run.current["id"]), ("medium", step))
                self.assertEqual(self.agree(run).stands, "finished")
                self.assertTrue(self.work_item.text.startswith("## Design\n"))
                self.assertEqual(self.work_item.tags, ["size-m", "risk-low", "designed"])

    def test_large_signs_off_the_requirements_then_the_design(self):
        for step, section, label in (("interview-work-item-requirements", "Requirements", "planned"), ("interview-work-item-design", "Design", "designed")):
            run = self.prepare(*(() if self.work_item.tags else ("L", "low")))
            self.assertEqual((run.pipeline["name"], run.current["id"]), ("large", step))
            self.assertEqual(self.agree(run).stands, "finished")
            self.assertIn(f"## {section}\n", self.work_item.text)
            self.assertEqual(self.work_item.tags[-1], label)

    def test_a_saved_run_on_an_older_pipeline_loads_and_moves_on(self):
        for name, label in (("prepare", "planned"), ("prepare-medium", "designed"), ("prepare-draft", "designed")):
            with self.subTest(name):
                self.setUp()
                pipeline = load(NEW.get(name, name)) | {"name": name}  # as saved while the name had its file
                saved = self.engine.start("r", "prep-7", self.root, "main", pipeline, PrepareSource(self.work_item, {}), preparing=True, until=1)
                self.engine = self.restarted()
                run = self.engine.store.load("r", "prep-7")
                self.assertEqual((run.pipeline, run.current["id"]), (pipeline, saved.current["id"]))
                run = self.agree(run)
                self.assertEqual((run.stands, run.landed, self.work_item.tags), ("finished", label, [label]))
                self.assertEqual(self.prepare().current["id"], "interview-work-item-design" if label == "planned" else "queue")


if __name__ == "__main__":
    unittest.main()
