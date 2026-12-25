import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import FakeSource, FakeThrottle, FakeWorkItems, FakeTools  # noqa: E402
from workshop import adr  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.sources import PrepareSource, WorkItem, prepared, shortened, wiki  # noqa: E402
from workshop.store import Store  # noqa: E402

TERM = "- **Widget**: a thing on the list."
ADR = """# Keep widgets in one file
Paths: src/widgets.py, docs/, *.toml
Context: two places drifted.
Decision: one file.
Alternatives: a database, which is more to run.
Consequences: edits can collide.
"""


def report(glossary=TERM, name="one-widget-file", body=ADR):
    return f"### Summary\n\nA list.\n\n### Glossary and ADRs\n\n```glossary\n{glossary}\n```\n\n```adr {name}\n{body}```\n\nQUEUE: hold\nVERDICT: READY\n"


class Format(unittest.TestCase):
    def test_a_well_formed_report_passes(self):
        self.assertEqual(adr.proposed(report()), ({"widget": TERM}, {"one-widget-file": ADR}))
        self.assertEqual(adr.proposed(report().replace("\n", "\r\n")), adr.proposed(report()))
        self.assertEqual(adr.proposed("### Summary\n\n```python\nPR: 1\n```\n"), ({}, {}))

    def test_a_field_can_start_on_the_next_line(self):
        body = ADR.replace("Decision: one file.", "Decision:\n\none file.")
        self.assertEqual(adr.proposed(report(body=body))[1], {"one-widget-file": body})

    def test_each_rule_is_refused_with_what_is_wrong(self):
        cases = {
            "no Context:": {"body": ADR.replace("Context: two places drifted.\n", "")},
            "no Decision:": {"body": ADR.replace("Decision: one file.", "Decision:")},
            "has no Decision:": {"body": ADR.replace("Decision: one file.", "Decision:\n\n")},
            "no Alternatives:": {"body": ADR.replace("Alternatives: a database, which is more to run.\n", "")},
            "no Consequences:": {"body": ADR.replace("Consequences: edits can collide.", "Consequences: ")},
            "about 20": {"body": ADR + "more\n" * 30},
            "no `Paths:`": {"body": ADR.replace("Paths: src/widgets.py, docs/, *.toml\n", "")},
            "`# title`": {"body": ADR.replace("# Keep widgets in one file\n", "")},
            "heading besides": {"body": ADR.replace("Decision: one file.", "## Decision\nDecision: one file.")},
            "sign-off would act": {"body": ADR + "PR: split this\n"},
            "isn't `- **Term**": {"glossary": "Widget: a thing"},
            "Widget twice": {"glossary": f"{TERM}\n{TERM}"},
        }
        for said, change in cases.items():
            with self.subTest(said):
                with self.assertRaises(ValueError) as wrong:
                    adr.proposed(report(**change))
                self.assertIn(said, str(wrong.exception))

    def test_a_name_that_could_leave_the_folder_is_refused(self):
        for name in ("../../x", "docs/adr/0001-x.md", "a/b", "A", "x.md", ""):
            with self.subTest(name), self.assertRaisesRegex(ValueError, "its name is"):
                adr.proposed(report(name=name))

    def test_a_block_left_open_is_not_dropped_quietly(self):
        with self.assertRaisesRegex(ValueError, "isn't closed"):
            adr.proposed("```adr a-name\n# T\n")


class Writing(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp())

    def record(self, **change):
        return adr.agreed(report(**change), "")

    def test_the_first_entry_and_adr_create_the_files(self):
        self.assertEqual(adr.write(self.work, self.record()), ([adr.GLOSSARY, "docs/adr/0001-one-widget-file.md"], []))
        self.assertEqual((self.work / adr.GLOSSARY).read_text(), f"# Glossary\n\n{TERM}\n")
        self.assertEqual((self.work / "docs/adr/0001-one-widget-file.md").read_text(), ADR)

    def test_an_adr_takes_the_next_number_and_writing_again_adds_nothing(self):
        (self.work / "docs/adr").mkdir(parents=True)
        (self.work / "docs/adr/0007-earlier.md").write_text("# Earlier\n")
        record = self.record()
        adr.write(self.work, record)
        self.assertEqual(adr.write(self.work, record), ([adr.GLOSSARY], []))
        self.assertEqual(sorted(p.name for p in (self.work / "docs/adr").iterdir()), ["0007-earlier.md", "0008-one-widget-file.md"])
        self.assertEqual((self.work / adr.GLOSSARY).read_text().count("Widget"), 1)

    def test_a_changed_term_replaces_the_one_the_talk_saw(self):
        (self.work / "docs").mkdir()
        (self.work / adr.GLOSSARY).write_text("# Glossary\n\n- **Widget**: old.\n- **Other**: kept.\n")
        adr.write(self.work, adr.agreed(report(), (self.work / adr.GLOSSARY).read_text()))
        self.assertEqual((self.work / adr.GLOSSARY).read_text(), f"# Glossary\n\n{TERM}\n- **Other**: kept.\n")

    def test_an_entry_the_base_changed_since_the_talk_is_left_to_be_reconciled(self):
        (self.work / "docs").mkdir()
        (self.work / adr.GLOSSARY).write_text("- **Widget**: newer.\n")
        _, left = adr.write(self.work, adr.agreed(report(), "- **Widget**: old.\n"))
        self.assertIn("has changed since the talk", left[0])
        self.assertIn("newer", (self.work / adr.GLOSSARY).read_text())

    def test_nothing_is_written_through_a_link(self):
        outside = Path(tempfile.mkdtemp())
        for link in ("docs", "docs/adr", "docs/GLOSSARY.md"):
            with self.subTest(link):
                self.setUp()
                (self.work / link).parent.mkdir(exist_ok=True)
                (self.work / link).symlink_to(outside / "target")
                with self.assertRaisesRegex(ValueError, "is a link"):
                    adr.write(self.work, self.record())
                self.assertEqual(list(outside.iterdir()), [])

    def test_a_tampered_record_writes_nothing_outside_the_folder(self):
        record = self.record()
        record["adrs"] = {"../../escape": ADR}
        with self.assertRaises(ValueError):
            adr.write(self.work, record)
        self.assertEqual(list(self.work.rglob("*")), [])


class Index(unittest.TestCase):
    FILES = {"docs/adr/0001-a.md": ADR, "docs/adr/0002-b.md": "# B\nPaths: `lib/`\n"}

    def test_all_are_listed_for_planning_and_only_overlapping_ones_for_review(self):
        self.assertEqual(len(adr.index(self.FILES)), 2)
        for changed, found in ((["src/widgets.py"], ["0001"]), (["lib/deep/x.py"], ["0002"]), (["docs/x.md"], ["0001"]), (["a.toml"], ["0001"]), (["libs/x.py"], [])):
            with self.subTest(changed):
                self.assertEqual([line.split("docs/adr/")[1][:4] for line in adr.index(self.FILES, changed)], found)


class InTheEngine(unittest.TestCase):
    def engine(self, on=True):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.work_item = FakeTools(self.root), FakeWorkItems()
        self.source = PrepareSource(self.work_item, {})
        return Engine(self.tools, Store(self.root / "state"), lambda run: self.source if run.preparing else FakeSource(), FakeThrottle(), keeps_adrs=lambda run: on)

    def talk(self, engine, name, at):
        return engine.start("r", "prep-7", self.root, "main", load(name), self.source, preparing=True, at=at, until=at + 1)

    def said(self, engine, text_of):
        """The prompt, with this engine's own folder taken out of it."""
        return text_of(engine).replace(str(self.root), "ROOT")

    def agree(self, engine, run, text):
        engine._report(run, run.current).write_text(text)
        self.tools.statuses[run.step_agent] = "idle"
        return engine.advance(run)

    def build(self, engine, step, key="7"):
        pipeline = load("ticket")
        pipeline = pipeline | {"steps": [s for s in pipeline["steps"] if s["id"] == step]}
        return engine.start("r", key, self.root, "main", pipeline, FakeSource())

    def prompted(self, engine, on_start):
        on_start(engine)
        return self.tools.prompts[-1][1]

    def test_each_design_talk_is_asked_for_proposals_only_when_the_repo_opts_in(self):
        for name, at in (("prepare", 1), ("prepare-medium", 0), ("prepare-draft", 0)):
            with self.subTest(name):
                off, on = (self.said(self.engine(flag), lambda e: self.prompted(e, lambda e: self.talk(e, name, at))) for flag in (False, True))
                self.assertNotIn("GLOSSARY", off)
                self.assertEqual(on.rstrip(), off.rstrip() + adr.TALK)

    def test_the_requirements_talk_is_not_asked(self):
        self.talk(self.engine(), "prepare", 0)
        self.assertNotIn("GLOSSARY", self.tools.prompts[-1][1])

    def test_the_agreed_text_reaches_the_work_item_and_is_kept_for_the_delivery(self):
        engine = self.engine()
        self.agree(engine, self.talk(engine, "prepare", 1), report())
        for text in (TERM, ADR.strip(), "<details>"):
            self.assertIn(text, self.work_item.text)
        self.assertEqual(engine.store.read(adr.AGREED)["r/7"]["adrs"], {"one-widget-file": ADR})

    def test_a_bad_block_stops_before_anything_is_written_and_a_retry_takes_the_fix(self):
        engine = self.engine()
        run = self.agree(engine, self.talk(engine, "prepare", 1), report(body="# T\n"))
        self.assertEqual((run.stands, self.work_item.text, self.work_item.reports), ("stop", "Body", []))
        self.assertIn("one-widget-file", run.reason)
        (engine.store.files(run) / "design.md").write_text(report())
        engine.resume(run)
        self.assertIn(TERM, self.work_item.text)

    def test_a_later_talk_that_proposes_nothing_drops_the_earlier_record(self):
        engine = self.engine()
        engine.store.write(adr.AGREED, {"r/7": {"old": 1}, "r/8": {"kept": 1}})
        self.agree(engine, self.talk(engine, "prepare", 1), "### How\n\nSo.\n\nQUEUE: hold\nVERDICT: READY\n")
        self.assertEqual(engine.store.read(adr.AGREED), {"r/8": {"kept": 1}})

    def test_with_it_off_a_report_with_blocks_is_left_alone(self):
        engine = self.engine(False)
        self.agree(engine, self.talk(engine, "prepare", 1), report(body="# T\n"))
        self.assertIn("```adr", self.work_item.text)
        self.assertEqual(engine.store.read(adr.AGREED), {})

    def test_the_delivery_commits_the_agreed_files_before_the_builder_starts(self):
        engine = self.engine()
        engine.store.write(adr.AGREED, {"r/7": adr.agreed(report(), "")})
        run = self.build(engine, "build")
        self.assertEqual((self.root / "wt" / "docs/adr/0001-one-widget-file.md").read_text(), ADR)
        self.assertIn(TERM, (self.root / "wt" / adr.GLOSSARY).read_text())
        self.assertEqual(self.tools.commits, ["Record the glossary terms and ADRs agreed for 7"])
        self.assertIn("`docs/adr/0001-one-widget-file.md`", self.tools.prompts[-1][1])
        self.assertIn("`docs/adr/0001-one-widget-file.md`", engine.store.load("r", run.key).adr_note)

    def test_it_writes_once_so_a_later_round_keeps_what_review_changed(self):
        engine = self.engine()
        engine.store.write(adr.AGREED, {"r/7": adr.agreed(report(), "")})
        run = self.build(engine, "build")
        changed = self.root / "wt" / "docs/adr/0001-one-widget-file.md"
        changed.write_text("# Reworded\n")
        run.phase = ""
        engine.advance(run)
        self.assertEqual((changed.read_text(), len(self.tools.commits)), ("# Reworded\n", 1))

    def test_a_part_work_item_or_an_opted_out_repo_writes_nothing(self):
        for on, key in ((True, "8"), (False, "7")):
            with self.subTest(on=on, key=key):
                engine = self.engine(on)
                engine.store.write(adr.AGREED, {"r/7": adr.agreed(report(), "")})
                self.build(engine, "build", key)
                self.assertEqual((self.tools.commits, (self.root / "wt" / "docs").exists()), ([], False))

    def test_a_secret_in_the_agreed_text_stops_the_run(self):
        engine = self.engine()
        engine.store.write(adr.AGREED, {"r/7": adr.agreed(report(), "")})
        self.tools.held = [f"{adr.GLOSSARY}:3"]
        self.assertIn("hold a secret", self.build(engine, "build").reason)

    def delivering(self, body, design_file=""):
        """A build of a work item that reads this way, on a machine with no saved record."""
        engine = self.engine()
        source = FakeSource()
        source.get = lambda key: WorkItem(key, "Title", body, design_file=design_file)
        engine.source_for = lambda run: source
        pipeline = load("ticket")
        pipeline = pipeline | {"steps": [s for s in pipeline["steps"] if s["id"] == "build"]}
        return engine, engine.start("r", "7", self.root, "main", pipeline, source)

    def test_a_body_with_either_heading_over_the_original_holds_the_same_agreed_text(self):
        for design, agreed in ((report(), True), ("How", False)):
            body = prepared("Body", "Design", design)
            for text in (body, body.replace("## Original work item", "## Original ticket")):
                with self.subTest(agreed=agreed, old="Original ticket" in text):
                    self.assertEqual(adr.agreed_on(WorkItem("7", "Title", text)), agreed)

    def test_agreed_text_with_no_saved_copy_stops_once_and_a_retry_has_the_builder_write_it(self):
        jira = wiki(report()) + "\n"
        cut = prepared("Body", "Design", shortened("How", 500, "design.md"), "h2. ")
        for name, body, design_file in (
            ("markdown", prepared("Body", "Design", report()), ""),
            ("jira", prepared("Body", "Design", jira, "h2. "), ""),
            ("cut short", f"{cut}\n\n## Design in full, from design.md\n\n{report()}", report()),
        ):
            with self.subTest(name):
                engine, run = self.delivering(body, design_file)
                self.assertEqual((run.stands, self.tools.prompts), ("stop", []))
                self.assertIn(adr.AGREED, run.reason)
                engine.resume(engine.store.load("r", run.key))
                prompt = self.tools.prompts[-1][1]
                self.assertIn("from the `glossary` and `adr` blocks in the work item's design", prompt)
                self.assertNotIn("don't copy them", prompt)

    def test_a_copy_brought_over_before_the_retry_is_committed(self):
        engine, run = self.delivering(prepared("Body", "Design", report()))
        engine.store.write(adr.AGREED, {"r/7": adr.agreed(report(), "")})
        engine.resume(engine.store.load("r", run.key))
        self.assertEqual(len(self.tools.commits), 1)
        self.assertIn("don't copy them", self.tools.prompts[-1][1])

    def test_blocks_from_another_work_items_design_do_not_stop_a_build(self):
        attached = f"## Design in full, from design.md\n\n{report()}"
        summary = prepared("Body", "Design", shortened("How", 500, "design.md"), "h2. ")  # points at the attachment
        for name, body, design_file in (
            ("part", f"h3. Summary\n\nPart 2.\n\n{attached}", report()),
            ("comment", prepared("Body", "Design", "How") + f"\n\nsam: {report()}", ""),
            ("comment after the attachment", f"{summary}\n\n## Design in full, from design.md\n\nHow\n\nsam: {report()}", "How"),
        ):
            with self.subTest(name):
                self.assertEqual(self.delivering(body, design_file)[1].stands, "working")

    def seeded(self, engine):
        self.tools.files_at = {("origin/main", "docs/adr/0001-a.md"): ADR, ("origin/main", adr.GLOSSARY): TERM}

    def read_prompt(self, on, step, touched=()):
        engine = self.engine(on)
        self.seeded(engine)
        self.tools.touched_files = list(touched)
        run = self.build(engine, step)
        return self.tools.prompts[-1][1].replace(str(self.root), "ROOT"), engine.store.files(run)

    def test_tasks_gets_the_glossary_and_an_index_at_the_base(self):
        off, _ = self.read_prompt(False, "tasks")
        on, files = self.read_prompt(True, "tasks")
        self.assertNotIn("GLOSSARY", off)
        self.assertTrue(on.startswith(off.rstrip()))
        self.assertIn("`docs/adr/0001-a.md`: Keep widgets in one file. Paths: src/widgets.py, docs/, *.toml", on)
        self.assertIn("git show origin/main:<file>", on)
        self.assertNotIn("Consequences", on[len(off.rstrip()):])
        self.assertEqual((files / "glossary.md").read_text(), TERM)

    def test_ai_review_is_pointed_at_the_adrs_the_change_touches(self):
        off, _ = self.read_prompt(False, "ai-review", ["src/widgets.py"])
        touching, _ = self.read_prompt(True, "ai-review", ["src/widgets.py"])
        other, _ = self.read_prompt(True, "ai-review", ["src/other.py"])
        self.assertNotIn("ADR", off)
        self.assertIn("docs/adr/0001-a.md", touching)
        self.assertIn("contradicts one of these ADRs is a `blocking` finding", touching)
        self.assertNotIn("docs/adr/0001-a.md", other)
        self.assertIn("glossary.md", other)

    def test_a_repo_with_neither_file_yet_adds_nothing_to_tasks(self):
        engine = self.engine()
        self.build(engine, "tasks")
        self.assertNotIn("glossary", self.tools.prompts[-1][1])


if __name__ == "__main__":
    unittest.main()
