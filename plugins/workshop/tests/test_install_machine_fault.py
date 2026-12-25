import isolation  # noqa: F401
import contextlib
import io
import random
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_tick_install import Ticking  # noqa: E402
from test_updates import GREEN  # noqa: E402
from workshop import updates  # noqa: E402
from workshop.features import focus, install  # noqa: E402
from workshop.features.hide_tokens import HIDDEN  # noqa: E402

TOKEN = "FAIL web agent token: Bad credentials (HTTP 401)"
JIRA = "FAIL api jira: no answer after 3 tries, request AB12:9F"
RED = [{"name": "ci", "state": "FAILURE", "link": ""}]


class Machine(Ticking):
    """The doctor is a stub that holds its lines in memory. No test writes a made-up token to a file."""

    def setUp(self):
        super().setUp()
        self.machine, self.alone, self.really_run = (), {}, updates._run_bounded
        self.enterContext(mock.patch.object(updates, "_run_bounded", self.run_or_doctor))

    def run_or_doctor(self, argv, cwd, *rest):
        if "doctor" not in argv:
            return self.really_run(argv, cwd, *rest)
        commit = self.head(cwd)
        with self.log.open("a") as log:
            log.write(f"doctor {commit[:7]} {' '.join(argv[1:])}\n")
        said = [*self.machine, *self.alone.get(commit, ())]
        return subprocess.CompletedProcess(argv, int(bool(said)), "\n".join([*said, "ok   fine"]), "")

    def broken(self, *lines):
        """Every commit's doctor fails on these."""
        self.machine = lines

    def well(self):
        self.machine = ()

    def own(self, commit, *lines):
        """Only this commit's doctor fails on these."""
        self.alone[commit] = lines

    def ran(self):
        """What the stand-in scripts did since the last call."""
        lines = self.lines()
        self.log.unlink(missing_ok=True)
        return lines

    def doctored(self, commit):
        return f"doctor {commit[:7]} doctor --no-launch"

    def tried(self, new, old):
        """The log of an install that went back."""
        return [f"install {new[:7]} main", self.doctored(new), f"install {old[:7]} main", self.doctored(old)]

    def saved(self):
        return self.store.read(install.STATE)

    def left(self):
        return self.head(self.clone), self.saved(), self.told(), self.store.history()

    def line(self):
        return list(focus.not_installed(SimpleNamespace(engine=self.engine, cfg={"lead": {"act": ["install"]}})))


class Wait(Machine):
    def test_a_fault_both_versions_fail_on_leaves_the_commit_waiting(self):
        self.broken(TOKEN)
        new = self.merge()
        self.tick()
        self.assertEqual(self.ran(), self.tried(new, self.first))
        self.assertEqual((self.head(self.clone), self.saved()), (self.first, {"waits": new, "faults": [TOKEN]}))
        ((title, body),) = self.told()
        self.assertIn(f"{new[:7]} wasn't installed", title)
        for said in ("machine is at fault", TOKEN, "try again"):
            self.assertIn(said, body)

    def test_a_waiting_commit_runs_only_the_doctor_and_is_told_once(self):
        self.broken("Traceback: no such file")  # with no `FAIL` line, the two doctors match on all they said
        self.merge()
        self.tick()
        self.ran()
        before = self.left()
        for title in ("Third", "Fourth"):  # a newer commit waits too
            self.merge(title)
            self.tick()
            self.assertEqual(self.left(), before)
            self.assertEqual(self.ran(), [self.doctored(self.first)])
        self.assertEqual((len(self.told()), len(self.failures())), (1, 1))
        self.well()
        self.tick()
        self.assertEqual(self.head(self.clone), self.head(self.origin))

    def test_the_tick_that_finds_the_machine_well_installs_the_commit(self):
        self.broken(TOKEN)
        new = self.merge()
        self.tick()
        head, _, *told = self.left()
        self.well()
        self.fake.commit_checks.return_value = RED
        self.tick()
        now, _, *since = self.left()
        self.assertEqual((now, since), (head, told))
        self.fake.commit_checks.return_value = GREEN
        self.ran()
        self.tick()
        self.assertEqual(self.ran(), [self.doctored(self.first), f"install {new[:7]} main", self.doctored(new)])
        self.assertEqual((self.head(self.clone), self.saved()), (new, {}))

    def test_a_fault_back_after_a_red_check_is_given_again_with_no_second_notice(self):
        self.broken(TOKEN)
        new = self.merge()
        self.tick()
        before = self.left()
        self.well()
        self.fake.commit_checks.return_value = RED
        for _ in range(2):
            self.tick()
            self.assertEqual(self.saved(), {"waits": new, "faults": []})
            self.assertEqual(self.line(), ["1 merged commits of workshop aren't installed: `workshop update`"])
        self.broken(TOKEN)
        self.tick()
        self.assertEqual((self.left(), self.saved()["waits"]), (before, new))
        self.assertIn(TOKEN, self.line()[0])

    def test_a_fault_that_changes_or_comes_back_has_one_notice(self):
        self.broken(TOKEN)
        new = self.merge()
        self.tick()
        self.broken(JIRA)
        self.tick()
        self.assertEqual(self.saved(), {"waits": new, "faults": [JIRA]})
        self.assertIn(JIRA, self.line()[0])
        self.well()
        real = updates.doctor_faults

        def passes_once(checkout):
            found = real(checkout)
            self.broken(TOKEN)  # the fault is back before the doctor of the new commit
            return found

        self.ran()
        with mock.patch.object(updates, "doctor_faults", side_effect=passes_once):
            self.tick()
        self.assertEqual(self.ran(), [self.doctored(self.first), *self.tried(new, self.first)])
        self.assertEqual((self.saved(), len(self.told()), len(self.failures())), ({"waits": new, "faults": [TOKEN]}, 1, 1))

    def test_another_order_and_other_numbers_are_the_same_lines(self):
        new = self.merge()
        self.own(new, JIRA.replace("AB12:9F", "CD34:7A").replace("3 tries", "4 tries"), TOKEN)
        self.own(self.first, TOKEN, JIRA)
        self.tick()
        self.assertEqual(self.saved()["waits"], new)
        before = self.left()
        self.own(self.first, JIRA.replace("AB12:9F", "EF56:1B"), TOKEN)
        self.tick()
        self.assertEqual(self.left(), before)


class Marked(Machine):
    def marked(self, new):
        self.assertEqual((self.head(self.clone), self.saved()["failed"]), (self.first, new))
        self.assertNotIn("waits", self.saved())
        self.assertNotIn("machine is at fault", self.told()[-1][1])
        self.ran()
        before = self.left()
        self.tick()
        self.assertEqual((self.left(), self.ran()), (before, []))

    def test_a_commit_that_alone_fails_is_marked_with_one_notice(self):
        cases = {
            "the commit alone": ((), ("FAIL thing: bad",)),
            "a line of its own beside the machine's": ((TOKEN,), ("FAIL thing: bad",)),
            "a crash of the commit alone": ((), ("Traceback: boom",)),
            "a crash beside a fault of the machine": ((TOKEN,), ("Traceback: boom",)),
        }
        for told, (name, (machine, own)) in enumerate(cases.items(), 1):
            with self.subTest(name):
                self.well()
                if machine:
                    self.broken(*machine)
                new = self.merge(name)
                if name == "a crash beside a fault of the machine":
                    self.well()
                    self.own(self.first, TOKEN)
                self.own(new, *own)
                self.tick()
                self.marked(new)
                self.assertEqual((len(self.told()), len(self.failures())), (told, told))

    def test_a_waiting_commit_that_then_fails_alone_gets_its_own_notice(self):
        new = self.merge()
        self.own(new, TOKEN)
        self.own(self.first, TOKEN)
        self.tick()
        self.assertEqual(self.saved()["waits"], new)
        self.own(self.first)
        self.tick()
        self.assertEqual(len(self.told()), 2)
        self.marked(new)

    def test_where_going_back_fails_no_second_doctor_runs(self):
        self.broken(TOKEN)
        new = self.merge()
        (self.root / f"log.fail-install-{self.first[:7]}").write_text("")
        self.tick()
        self.assertEqual(self.ran(), self.tried(new, self.first)[:3])
        self.assertEqual(self.saved()["failed"], new)
        self.assertNotIn("waits", self.saved())

    def test_a_tick_killed_in_the_second_doctor_leaves_the_commit_marked(self):
        self.broken(TOKEN)
        new = self.merge()
        real = updates.doctor_faults

        def killed(checkout):
            if self.head(self.clone) == self.first:
                raise KeyboardInterrupt
            return real(checkout)

        with mock.patch.object(updates, "doctor_faults", killed), self.assertRaises(KeyboardInterrupt):
            self.tick()
        self.assertEqual(self.saved(), {"failed": new})
        self.ran()
        self.well()
        self.tick()
        self.assertEqual((self.head(self.clone), self.ran(), self.told()), (self.first, [], []))


class Saved(Machine):
    def test_a_state_file_with_failed_alone_marks_the_commit_and_gives_no_reason(self):
        new = self.merge()
        self.store.write(install.STATE, {"failed": new})
        self.tick()
        self.assertEqual((self.head(self.clone), self.ran(), self.told()), (self.first, [], []))
        self.assertEqual(self.line(), ["1 merged commits of workshop aren't installed: `workshop update`"])

    def test_focus_gives_the_reason_on_one_line_without_a_token(self):
        secret = "ghp_" + "a1" * 18
        self.broken(TOKEN, f"FAIL web probe: {secret}")
        self.merge()
        self.tick()
        (line,) = self.line()
        self.assertIn(TOKEN, line)
        self.assertNotIn("\n", line)
        self.assertNotIn(secret, line)

    def test_no_token_in_a_fail_line_reaches_the_state_the_event_or_the_notice(self):
        made_up = "ghp_" + "a1B2" * 9  # in parts, so no scanner reads it as real
        leaky = f"FAIL web probe: {made_up}"
        written, write = [], self.store.write
        self.enterContext(mock.patch.object(self.store, "write", side_effect=lambda name, value: written.append((name, value)) or write(name, value)))

        def hidden(told):
            """What the ticks since the last call saved, and the last of `told` notices and events."""
            saves = [str(value) for name, value in written if name == install.STATE]
            written.clear()
            for said in ("".join(saves), self.failures()[-1], self.told()[-1][1]):
                self.assertIn(HIDDEN, said)
                self.assertNotIn(made_up, said)
            self.assertEqual((len(self.told()), len(self.failures())), (told, told))

        self.broken(leaky)
        self.merge()
        self.tick()
        self.assertIn("waits", self.saved())
        hidden(told=1)
        self.broken(TOKEN, leaky)
        self.tick()  # the doctor of a waiting commit finds another fault, and saves it
        self.assertEqual(len(self.saved()["faults"]), 2)
        hidden(told=1)
        self.well()
        self.own(self.head(self.origin), leaky)
        self.tick()
        self.assertIn("failed", self.saved())
        hidden(told=2)

    def test_lines_that_differ_in_a_hidden_part_alone_are_the_same_fault(self):
        line = "FAIL web remote: https://bot:{}@example.test/web refused"
        new = self.merge()
        self.own(new, line.format("first-made-up"))
        self.own(self.first, line.format("second-made-up"))
        self.tick()
        self.assertEqual(self.saved(), {"waits": new, "faults": [line.format(HIDDEN)]})
        before = self.left()
        self.own(self.first, line.format("third-made-up"))
        self.tick()
        self.assertEqual(self.left(), before)

    def test_what_a_command_moves_during_the_doctor_ends_the_tick(self):
        self.broken(TOKEN)
        new = self.merge()
        self.tick()
        self.well()
        real = updates.doctor_faults
        record = {"commit": self.first, "trying": new}
        moves = {
            "a record another update wrote": lambda: self.store.write(updates.INSTALLED_STATE, record),
            "a pull by hand": lambda: self.git(self.clone, "pull", "-q", "--ff-only"),
        }
        for name, move in moves.items():
            with self.subTest(name):
                self.store.write(updates.INSTALLED_STATE, {"commit": self.first})
                self.ran()

                def moved(checkout):
                    found = real(checkout)
                    move()
                    return found

                with mock.patch.object(updates, "doctor_faults", moved):
                    self.tick()
                self.assertEqual((self.ran(), self.saved()["waits"], len(self.told())), ([self.doctored(self.first)], new, 1))

    def test_a_wait_that_began_after_the_look_moves_nothing(self):
        new = self.merge()
        self.store.write(install.STATE, {"waits": new, "faults": [TOKEN]})
        self.git(self.clone, "fetch", "-q")
        install.install(self.engine)
        self.assertEqual((self.head(self.clone), self.ran()), (self.first, []))

    def test_a_reason_for_a_commit_installed_by_hand_counts_for_nothing(self):
        self.broken(TOKEN)
        self.merge()
        self.tick()
        self.well()
        with contextlib.redirect_stdout(io.StringIO()):
            updates.update(self.store, self.fake, self.clone, self.link)
        installed = self.head(self.clone)
        newer = self.merge("Third")
        self.git(self.clone, "fetch", "-q")
        self.assertEqual(self.line(), ["1 merged commits of workshop aren't installed: `workshop update`"])
        self.broken(TOKEN)
        self.ran()
        self.tick()
        self.assertEqual(self.ran(), self.tried(newer, installed))
        self.assertEqual((self.saved()["waits"], len(self.told())), (newer, 2))


class Properties(Machine):
    def test_a_waiting_commit_never_moves_the_clone_before_the_installed_version_passes(self):
        rng = random.Random(1228)
        lock = self.clone / ".git/index.lock"
        steps = {
            "break": lambda: self.broken(*rng.sample([TOKEN, JIRA], rng.randint(1, 2))),
            "well": self.well,
            "merge": lambda: self.merge(f"Commit {rng.random()}"),
            "bad": lambda: self.own(self.merge(f"Bad {rng.random()}"), "FAIL thing: bad"),
            "red": lambda: setattr(self.fake.commit_checks, "return_value", RED),
            "green": lambda: setattr(self.fake.commit_checks, "return_value", GREEN),
            "lock": lambda: lock.write_text(""),
            "unlock": lambda: lock.unlink(missing_ok=True),
        }
        held = moved = 0
        for number in range(120):
            name = rng.choice(["break", "merge", *steps])
            steps[name]()
            waits, head, told = "waits" in install.saved(self.store), self.head(self.clone), len(self.told())
            broken = bool(self.machine)
            self.ran()
            self.tick()
            ran, now = self.ran(), self.head(self.clone)
            if not waits:
                continue
            with self.subTest(number=number, step=name):
                if broken:
                    held += 1
                    self.assertEqual((now, len(self.told())), (head, told))
                    self.assertLessEqual(set(ran), {self.doctored(head)})
                elif now != head:
                    moved += 1
                    self.assertEqual(ran[0], self.doctored(head))
        self.assertGreater(min(held, moved), 0)

    def test_a_second_tick_during_the_same_fault_changes_nothing(self):
        rng = random.Random(8221)
        parts = ["Bad credentials (HTTP 401)", "no answer after {} tries", "request {}:{} failed", "host does not resolve", "sha {} refused"]

        def fault(shapes):
            """The same lines each time, in another order and with other words that hold digits."""
            lines = [f"FAIL {name}: {part.format(rng.randrange(10**6), rng.randrange(10**6))}" for name, part in shapes]
            return rng.sample(lines, len(lines))

        for number in range(25):
            shapes = [(rng.choice(["web", "api", "docs"]), rng.choice(parts)) for _ in range(rng.randint(1, 4))]
            with self.subTest(number=number, shapes=shapes):
                self.well()
                new = self.merge(f"Commit {number}")
                old = self.head(self.clone)
                self.own(new, *fault(shapes))
                self.own(old, *fault(shapes))
                self.tick()
                before = self.left()
                self.assertEqual(before[1]["waits"], new)
                self.ran()
                self.own(old, *fault(shapes))
                self.tick()
                self.assertEqual((self.left(), self.ran()), (before, [self.doctored(old)]))
                for commit in (new, old):
                    self.own(commit)
                self.tick()
                self.assertEqual(self.head(self.clone), new)


if __name__ == "__main__":
    unittest.main()
