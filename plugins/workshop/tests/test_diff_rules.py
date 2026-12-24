"""The diff rules: what a step changed and ran, held to the rules of its repo as it ends."""

import isolation  # noqa: F401
import json
import os
import random
import re
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from fakes import Case
from workshop.engine_base import COMMITTED_SECRET
from workshop.features import diff_rules
from workshop.lead import PERSON
from workshop.shell import Limited, ToolError
from workshop.sources import Comment
from workshop.spacing import forms
from workshop.store import Run
from workshop.tools import Tools
from workshop.transcripts import ran, transcripts

SQL = "migrations/001.sql"
BASE = ("origin/main", ".workshop/diff-rules.toml")


def rule(action="gate", purpose="the schema", **what):
    what = what or {"paths": ["migrations/**"]}
    return f"[[rules]]\npurpose = {json.dumps(purpose)}\naction = {json.dumps(action)}\n" + "".join(f"{key} = {json.dumps(value)}\n" for key, value in what.items())


PUSH = rule("refuse", "no forced push", commands=["git push *+*"])


class Rules(Case):
    def building(self, *rules):
        self.tools.files_at[BASE] = "\n".join(rules)
        return self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")

    def built(self, *rules, changed=(SQL,)):
        run = self.building(*rules)
        self.tools.touched_files = list(changed)
        return self.finish(run)

    def finish(self, run):
        return self.finish_agent(run, run.step_agent or run.agent, run.current["id"])

    def hits(self):
        return [(e["step"], e["purpose"], e["action"], e["paths"]) for e in self.engine.store.history() if e["type"] == "rule_hit"]

    def logged(self, kind):
        return [e for line in (self.engine.store.root / "audit.jsonl").read_text().splitlines() if (e := json.loads(line))["type"] == kind]

    def steps(self, run):
        return [s["id"] for s in run.pipeline["steps"]]

    def assert_goes_on(self, run):
        self.assertEqual((run.status, run.current["id"]), ("running", "ai-review"), run.reason)  # `qa` is skipped, as the repo names no command

    def test_with_no_rules_file_a_step_goes_on_and_its_verdict_is_logged(self):
        run = self.building()
        del self.tools.files_at[BASE]
        self.tools.touched_files = [SQL, ".github/workflows/ci.yml"]
        self.assert_goes_on(self.finish(run))
        self.assertEqual(self.hits(), [])
        self.assertIn("implement", [e["step"] for e in self.logged("step")])

    def test_a_gate_waits_before_the_next_step_and_a_yes_goes_on(self):
        run = self.built(rule())
        self.assertEqual((run.status, run.phase), ("waiting", ""))
        self.assertNotIn("qa", [e["step"] for e in self.engine.store.history() if e["type"] == "step"])
        self.assertIn(f"- gate: the schema: `{SQL}`", run.reason)
        self.assertEqual(self.hits(), [("implement", "the schema", "gate", [SQL])])
        self.assertEqual(len(self.logged("rule_hit")), 1)
        before = len(run.pipeline["steps"])
        run = self.engine.approve(self.engine.store.load("repo", "DE-1"))
        self.assert_goes_on(run)
        self.assertEqual((len(run.pipeline["steps"]), len(self.hits()), len(self.logged("approved"))), (before - 1, 1, 1))

    def test_a_comment_on_the_ticket_never_answers_the_gate(self):
        run = self.built(rule())
        self.source.said = [Comment(self.now + 1, True, "me", "workshop pass")]
        self.now += 600
        self.assertEqual(run.blocked_at, 0.0)
        self.assertEqual(self.engine.advance(run).status, "waiting")

    def test_a_no_goes_back_with_the_note_and_a_later_round_with_no_hit_goes_on(self):
        for left in (True, False):
            self.setUp()
            run = self.engine.reject(self.built(rule()), "Not this table")
            self.assertEqual((run.status, run.current["id"], run.phase), ("running", "implement", "prompted"))
            self.assertNotIn("implement-rules", self.steps(run))
            self.assertIn("Not this table", (self.kept() / "feedback.md").read_text())
            self.assertIn("feedback.md", max(self.kept().glob("prompt-implement-*.md")).read_text())
            self.tools.touched_files = [SQL] * left
            run = self.finish(run)
            self.assertEqual((run.status, len(self.hits())), ("waiting", 1)) if left else self.assert_goes_on(run)

    def test_a_no_can_name_an_earlier_step(self):
        run = self.engine.reject(self.built(rule()), "Plan it again", to="tasks")
        self.assertEqual((run.current["id"], "implement-rules" in self.steps(run)), ("tasks", False))

    def test_after_a_yes_only_a_changed_file_asks_again(self):
        for text in ("new", "changed"):
            self.setUp()
            run = self.engine.approve(self.built(rule()))
            run = self.engine._send_back(run, "", "implement", stopped=True)
            self.tools.contents = {SQL: text}
            run = self.finish(run)
            self.assert_goes_on(run) if text == "new" else self.assertEqual((run.status, len(self.hits())), ("waiting", 2))

    def test_a_refusal_parks_until_the_change_is_undone_or_passed(self):
        run = self.built(rule("refuse"), rule(purpose="also a gate"))
        self.assertEqual((run.status, run.current["id"]), ("parked", "implement"))
        self.assertIn(f"- refuse: the schema: `{SQL}`", run.reason)
        self.assertTrue(any(word in run.reason for word in PERSON))
        run = self.finish(self.engine.retry(run))
        self.assertEqual((run.status, len(self.hits())), ("parked", 2))
        passed = self.engine.accept(self.engine.store.load("repo", "DE-1"))
        self.assert_goes_on(passed)
        self.assertEqual(self.logged("passed")[0]["step"], "implement")
        self.setUp()
        run = self.engine.retry(self.built(rule("refuse")))
        self.tools.touched_files = []
        self.assert_goes_on(self.finish(run))

    def test_a_yes_never_covers_a_change_that_was_undone_before_it(self):
        run = self.engine.retry(self.built(rule("refuse", "prod", paths=["prod/**"]), rule(), changed=["prod/x"]))
        self.tools.touched_files = [SQL]
        run = self.engine.approve(self.finish(run))
        run = self.engine._send_back(run, "", "implement", stopped=True)
        self.tools.touched_files = ["prod/x"]
        self.assertEqual(self.finish(run).status, "parked")

    def test_a_read_only_step_is_not_blamed_and_the_change_is_still_found(self):
        self.assertEqual(self.building(rule()).rules_from[2], "implement")  # `tasks` ended, so the next step has a start of its own
        self.setUp()
        run = self.engine.retry(self.built(rule("refuse")), to="tasks")
        self.assertTrue(run.current["read_only"])
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks", "VERDICT: READY\n")
        self.assertEqual((run.status, run.current["id"]), ("running", "implement"))
        self.assertEqual(self.finish(run).status, "parked")

    def test_a_no_reaches_a_step_that_no_send_back_can_name(self):
        run = self.built(rule())
        with mock.patch.object(self.engine, "targets", return_value=[]):
            run = self.engine.reject(run, "Not this")
        self.assertEqual((run.status, run.current["id"]), ("running", "implement"))

    def test_the_branch_never_moves_while_the_gate_waits(self):
        run = self.built(rule())
        run.below = "DE-0"
        with mock.patch.object(self.engine, "other_run") as asked:
            self.engine.restack(run)
        asked.assert_not_called()

    def stack(self, run):
        """Puts the run, with its PR open, on a branch that has new commits."""
        self.engine.store.save(Run(repo=run.repo, key="DE-0", repo_path=run.repo_path, base="main", pipeline=run.pipeline, branch="workshop/de-0"))
        run.below, run.below_head, run.base, run.pr = "DE-0", "abc123", "workshop/de-0", "https://github.com/o/r/pull/7"
        self.tools.tips, self.tools.ancestor = {"workshop/de-0": "new"}, False
        self.engine.save(run)
        return run

    def assert_unmoved(self, run):
        self.engine.restack(run)
        self.assertEqual((getattr(self.tools, "moved", []), getattr(self.tools, "forced", [])), ([], []))

    def assert_unmoved_until_cleared(self, run):
        self.assertEqual(run.status, "parked")
        self.assert_unmoved(run)
        run = self.engine.retry(run)  # nothing is put right yet as the step starts again
        self.assertEqual((run.status, run.phase), ("running", "prompted"), run.reason)
        self.assert_unmoved(run)
        self.tools.touched_files, self.tools.secrets, self.tools.files_at[BASE] = [], [], rule()
        self.assert_goes_on(self.finish(run))
        self.assertEqual((len(self.tools.moved), self.tools.forced), (1, [run.branch]))

    def test_a_run_stopped_for_a_refused_change_never_moves(self):
        self.assert_unmoved_until_cleared(self.stack(self.built(rule("refuse"))))

    def test_a_run_stopped_for_a_secret_never_moves(self):
        run = self.building()
        self.tools.secrets = [".env"]
        run = self.stack(self.finish(run))
        self.assertIn(COMMITTED_SECRET, run.reason)
        self.assert_unmoved_until_cleared(run)

    def test_a_run_stopped_as_its_rules_cannot_be_checked_never_moves(self):
        for began in (rule(), ""):  # with rules as the step began, and with none
            self.setUp()
            run = self.building(began)
            self.tools.files_at[BASE] = "nonsense"
            run = self.stack(self.finish(run))
            self.assertIn("can't be checked", run.reason)
            self.assert_unmoved_until_cleared(run)

    def test_a_stopped_change_never_moves_past_a_read_only_step_or_a_no(self):
        run = self.engine.retry(self.stack(self.built(rule("refuse"))), to="tasks")
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks", "VERDICT: READY\n")
        self.assertEqual((run.status, run.current["id"]), ("running", "implement"))
        self.assert_unmoved(run)
        self.setUp()
        self.assert_unmoved(self.engine.reject(self.stack(self.built(rule())), "Not this table"))

    def test_a_pass_or_a_yes_lets_the_branch_move(self):
        for action, answer in (("refuse", "accept"), ("gate", "approve")):
            self.setUp()
            self.assert_goes_on(getattr(self.engine, answer)(self.stack(self.built(rule(action)))))
            self.assertEqual(len(self.tools.forced), 1)

    def reviewer_commits(self):
        run = self.finish(self.stack(self.building(rule())))
        self.assert_goes_on(run)
        self.tools.moved, self.tools.forced, self.tools.tips = [], [], {"workshop/de-0": "newer"}
        self.start_head, self.tools.heads = self.tools.heads[0], ["its own commit"]
        run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
        self.assertIn("read-only but changed files", run.reason)
        return run

    def test_a_commit_of_a_read_only_step_never_moves_until_it_is_read(self):
        run = self.reviewer_commits()
        self.assert_unmoved(run)
        self.tools.secret_checks, self.tools.secrets = [], [".env"]
        run = self.engine.retry(run)
        run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
        self.assertIn(COMMITTED_SECRET, run.reason)
        self.assertEqual(self.tools.secret_checks, [(self.start_head, run.base)])
        self.assert_unmoved(run)

    def test_a_read_only_step_that_ends_clean_or_is_passed_lets_the_branch_move(self):
        for again in (True, False):
            self.setUp()
            run = self.reviewer_commits()
            if again:
                run = self.engine.retry(run)
                run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
            else:
                run = self.engine.accept(run)
            self.assertNotEqual(run.status, "parked", run.reason)
            self.engine.restack(run)
            self.assertEqual((run.unvetted == "ai-review", len(self.tools.moved)), (False, 1))

    def test_a_retry_after_a_failed_look_at_a_pass_reads_every_commit(self):
        run = self.stack(self.building(rule()))
        began = self.tools.heads[0]
        with mock.patch.object(self.tools, "secrets_committed", side_effect=ToolError("git log timed out")):
            run = self.engine.accept(self.finish(run))
            self.assertEqual((run.status, run.reason), ("parked", "git log timed out"))
        self.tools.heads, self.tools.secrets, self.tools.secret_checks = ["later"], [".env"], []
        run = self.finish(self.engine.retry(run))
        self.assertEqual(self.tools.secret_checks, [(began, run.base)])
        self.assert_unmoved(run)

    def test_a_second_pass_goes_on_where_the_look_still_fails(self):
        run = self.building(rule())
        with mock.patch.object(self.tools, "secrets_committed", side_effect=ToolError("git log timed out")):
            run = self.engine.accept(self.engine.accept(self.finish(run)))
        self.assert_goes_on(run)

    def test_a_pass_of_another_stop_tells_of_a_hit_once(self):
        run = self.building(rule())
        self.tools.touched_files = [SQL]
        run = self.engine.accept(self.park_gone(run))
        self.assertEqual(run.status, "parked")
        self.assertIn(SQL, run.reason)
        self.assert_goes_on(self.engine.accept(run))

    def test_a_command_rule_stops_the_run_and_never_shows_the_command(self):
        run = self.building(PUSH)
        self.tools.ran = {"a": "cd x && sudo git  push origin +secret-branch"}
        run = self.finish(run)
        self.assertEqual((run.status, self.hits()), ("parked", [("implement", "no forced push", "refuse", [])]))
        self.assertIn("no forced push: a command it ran", run.reason)
        said = json.dumps([run.reason, run.rules_hit, self.source.sent, self.engine.store.history(), self.logged("rule_hit")])
        self.assertNotIn("secret-branch", said)
        self.assert_goes_on(self.finish(self.engine.retry(run)))  # what ran can't be undone, so it's told once

    def test_a_command_nobody_can_check_stops_the_run(self):
        for calls in ({"a": "(" * 60 + "ls" + ")" * 60}, None):
            for rules, status in ((PUSH, "parked"), (rule(), "running")):
                self.setUp()
                run = self.building(rules)
                self.tools.ran = calls
                self.assertEqual(self.finish(run).status, status)

    def test_a_command_with_a_quote_or_bracket_left_open_stops_the_run(self):
        for command in ("echo 'one", 'echo "one', "echo $(ls", "echo `ls", "(ls", "echo ${one", "cat <(ls"):
            self.setUp()
            run = self.building(PUSH)
            self.tools.ran = {"a": command}
            run = self.finish(run)
            self.assertEqual(run.status, "parked", command)
            self.assertIn("a command workshop can't take apart", run.reason)
            self.assertNotIn(command, run.reason)

    def test_a_quote_or_bracket_that_only_looks_open_stops_nothing(self):
        run = self.building(PUSH)
        whole = ("ls # it's", 'echo "a \\" b"', 'echo "it\'s ("', "echo it\\'s", "case a in a) ls ;; esac", "cat <<'EOF'\nit's (\nEOF", "git commit -m \"$(cat <<'EOF'\nit's (a \"test\nEOF\n)\"")
        self.tools.ran = dict(enumerate(whole))
        self.assert_goes_on(self.finish(run))

    def test_a_sum_is_read_only_where_it_holds_nothing_but_names_digits_and_signs(self):
        run = self.building(PUSH)
        plain = ("echo $(( (1 + 2) << 2 ))\nls", '(( i > 0 )) && echo "$((i))"', "echo $((((((1))))))", "for ((i = 0; i < n; i++)); do ls; done", "echo $[ x[1] << 2 ] ${x:1<<2} ${s[0]} ${s[@]:0:2}", "s[1]=2", "cat <<EOF\r\nit's\r\nEOF\r\nls")
        self.tools.ran = dict(enumerate(plain))
        self.assert_goes_on(self.finish(run))
        for command in ("echo $(( $(date +%s) - 5 ))", "echo $((`ls`))", 'echo "$(( 1 + \"1\" ))"', "(( 16#ff ))", "echo $[ $(ls) ]", "s['a']=1", 'echo "${s["a"]}"', "echo ${x:$(ls)}"):
            with self.subTest(command):
                self.setUp()
                run = self.building(PUSH)
                self.tools.ran = {"a": command}
                run = self.finish(run)
                self.assertEqual(run.status, "parked")
                self.assertIn("a command workshop can't take apart", run.reason)

    def test_a_log_that_fails_partway_leaves_every_hit_to_be_told(self):
        run = self.building(PUSH, rule("refuse"))
        self.tools.touched_files, self.tools.ran = [SQL], {"a": "git push origin +x"}
        write = self.engine.store.event

        def failing(run, kind, /, **fields):
            if fields.get("purpose") == "the schema":
                raise ToolError("audit.jsonl can't be written")
            write(run, kind, **fields)

        with mock.patch.object(self.engine.store, "event", side_effect=failing):
            run = self.finish(run)
        self.assertEqual(run.status, "parked")
        self.assertNotIn("no forced push", run.reason)
        self.tools.touched_files = []
        run = self.finish(self.engine.retry(run))
        self.assertEqual(run.status, "parked")
        self.assertIn("no forced push: a command it ran", run.reason)

    def test_a_yes_to_a_second_check_lets_it_go_on(self):
        run = self.built(rule())
        run.check_of = "DE-9"  # a stopped check ends, and a yes is no stop
        self.assert_goes_on(self.engine.approve(run))

    def test_a_bad_rules_file_or_an_unread_base_parks_and_names_it(self):
        bad = ("nonsense", rule(paths=["a"], extra=1), rule("stop"), rule(paths=["/a"]), rule(paths=[]), rule(commands="git"), "[[rules]]\naction = 'gate'\npaths = ['a']", rule(purpose="x", commands=["Bash(ls)"]), "other = 1")
        for text in bad:
            self.setUp()
            run = self.building(rule())
            self.tools.files_at[BASE] = text
            run = self.finish(run)
            self.assertEqual(run.status, "parked", text)
            self.assertIn(".workshop/diff-rules.toml on origin/main didn't load", run.reason)
            self.assert_goes_on(self.engine.accept(run))
        for broken in ({"fork_point": mock.Mock(side_effect=ToolError("no ref"))}, {"listed_at": mock.Mock(side_effect=ToolError("no ref"))}, {"file_at": lambda *_: None}):
            self.setUp()
            run = self.building(rule())
            self.tools.touched_files = [SQL]
            with mock.patch.multiple(self.tools, **broken):
                run = self.finish(run)
                self.assertEqual(run.status, "parked")
                self.assertIn("can't be checked", run.reason)
                self.assertEqual(self.engine.accept(run).current["id"], "ai-review")

    def test_your_own_rules_add_to_those_of_the_repo(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, WORKSHOP_REPOS=folder):
            own = Path(folder) / "repo" / "diff-rules.toml"
            own.parent.mkdir()
            own.write_text(rule("refuse", "mine"))
            self.assertEqual(self.built(rule()).status, "parked")
            own.write_bytes(b"\xff")
            self.setUp()
            self.assertIn(str(own), self.built(rule()).reason)
            self.assertEqual([r.ok for r in diff_rules.doctor({"repos": {"repo": {}}})], [False])

    def test_a_step_end_that_runs_again_logs_and_asks_once(self):
        run = self.built(rule())
        with mock.patch.object(self.engine, "_step_done", side_effect=Limited("limit", self.now + 60)):
            run = self.engine.approve(run)
        self.assertEqual((run.status, run.phase), ("running", "finished"))
        self.now += 4000
        self.engine = self.fresh_engine()
        self.assert_goes_on(self.engine.advance(self.engine.store.load("repo", "DE-1")))
        self.assertEqual(len(self.hits()), 1)

    def test_a_run_saved_before_the_rules_finishes_its_step(self):
        run = self.building(rule())
        path = next(p for p in (self.engine.store.root / "runs").glob("*.json") if "DE-1" in p.name)
        path.write_text(json.dumps({k: v for k, v in json.loads(path.read_text()).items() if not k.startswith("rules_")}))
        self.tools.touched_files = [SQL]
        self.assert_goes_on(self.finish(self.engine.store.load("repo", run.key)))


class Shapes(unittest.TestCase):
    """Bash runs the push in each command here that has one."""

    push = "git push origin +x"

    def test_a_command_is_found_wherever_one_can_start(self):
        P = self.push
        for command in (
            f"case a in (a) {P};; esac", f"case a in a|b) {P};; esac", f"function f {{ {P}; }}; f", f"function f() {{ {P}; }}; f", f"a.b() {{ {P}; }}; a.b", f"f ( ) {{ {P}; }}; f", f"coproc {P}", f"coproc X {{ {P}; }}",
            f"for x do {P}; done", f"for ((i=0;i<1;i++)) do {P}; done", f"if (true) then {P}; fi", f"if [[ a ]] then {P}; fi", f"if {{ ls; }} then {P}; fi", f"if if ls; then ls; fi then {P}; fi",
            f"x=\\' {P}", f"x=\\  {P}", f"x=$'\\'' {P}", f"x=$(echo a) {P}", f'x="$(echo "a b")" {P}', f'x="${{y:-"a b"}}" {P}', f"x=$[ 1 + 1 ] {P}", f"x=(1 2) {P}", f"s[1]=2 {P}", f"echo $[ 1 << 2 ]\n{P}\n2",
            f"function f {{\n{P}\n}}\nf", f"function f () {{ {P}; }}; f", f"function f {{ function g {{ {P}; }}; g; }}; f", f"if coproc X {{ {P}; }} then ls; fi",
            "x=" + "$(echo " * 9 + "a" + ")" * 9 + f" {P}", f"x=$( (echo $((1 + (2 * 3)))) ) {P}", f"x=${{y// /{{}} {P}", f'x="${{y:-{{"a b"}}" {P}', f"x='a\u2003b' {P}", f"s[1 + 1]=2 {P}", f"if x=$(echo 'a b') sudo {P}; then ls; fi",
        ):
            with self.subTest(command):
                self.assertIn(P, forms(command))

    def test_a_shape_bash_can_read_in_another_way_is_refused(self):
        P = self.push
        for command in (
            f"x=$(case a in a) {P};; esac)", f"(case a in a) {P};; esac)", f"cat <(case a in a) {P};; esac)", f'echo "$(case a in a) {P};; esac)"', f"((echo '('; {P}; echo ')' '))' \\'); ls)", f"echo \"$(( '$({P})' ))\"",
            f"cat <<'a\\b'\nx\na\\b\n{P}\nab", f"cat <<$'E'\nx\nE\n{P}\n$E", f"cat <<A \"$(echo\n{P}\n)\"\nA\ncase a in a) ls;; esac # \"", f"x=$(cat <<EOF\nhi\nEOF)\n{P}\nEOF\n)", f"cat <\\\n<EOF\nhi\nEOF\n{P}",
            f"a=(['$({P})']=3)", f"s[ 1 #$({P})\n]=3", f"a=( [ 1<<2 ]=3\n[4]=$({P})\n2\n)", f"s[1<<2 ]=3\n{P}\n2", f"echo s[a\n{P}\n]", f"echo \"${{s['$({P})']}}\"", f"echo $[ '$({P})' ]", f"echo \"$[ '$({P})' ]\"",
            f"echo ${{x: 1 #$({P})\n}}", f"echo ${{ {P}; }}", f'echo "${{ {P}; }}"', f"echo ${{x:-a #$({P})\n}}", f"echo ${{x:-a <<b }}\n{P}\nb", f"echo \"${{x#'\"'}}\"; {P}; echo \"'}}\"; echo '}}\"' \\'", f'echo "$\\\n({P})"',
            f"echo \\ #$({P})", f"echo $(ls)#$({P})", f"echo a\r#$({P})", f"echo $$'a\\'; {P}; echo 'b'\\'", f"echo @(a #$({P})\n)", f"[[ a =~ (a #$({P})\n) ]]", f"echo `ls # x`; {P}; echo `ls`", f"echo `echo \\`{P}\\``", f"echo `echo '`; {P}; echo `'`",
        ):
            with self.subTest(command), self.assertRaises(ValueError):
                forms(command)

    def test_a_function_or_coproc_in_no_plain_shape_is_refused(self):
        P = self.push
        shapes = [f"{word} if {P}; then :; fi" for word in ("function f", "coproc X")] + [f"{word} {loop} {P}; do break; done" for word in ("function f", "coproc X") for loop in ("while", "until")]
        for command in (
            *shapes, f"function f for x do {P}; done; f a", f"function f() if {P}; then :; fi; f", f"function f ( {P} ); f", f"function f\n{{ {P}; }}; f", f"coproc X for x do {P}; done", f"coproc X ( {P} )", f"coproc X [[ a ]] && {P}",
            f"coproc if {P}; then :; fi", f"ls; if coproc X \\\n while {P}; do break; done; then ls; fi", f"function f {{ coproc X until {P}; do break; done; }}; f", f"echo $(coproc X if {P}; then :; fi)",
        ):
            with self.subTest(command), self.assertRaisesRegex(ValueError, "function or coproc"):
                forms(command)
        for command in ("grep -n function a.sh", "echo coproc X if", "function f() {\n  ls\n}", "coproc cat"):
            forms(command)

    def test_no_script_of_the_repo_is_refused(self):
        root = Path(__file__).resolve().parents[3]
        scripts = [root / "install.sh", *root.glob("bin/*"), *root.glob(".github/*.sh"), *root.glob("lib/*.sh"), *root.glob("tests/*.bats"), *root.glob("plugins/workshop/evals/*.sh")]
        texts = {path.name: text for path in scripts if path.is_file() and (text := path.read_text()) and (path.suffix in (".sh", ".bats") or re.match("#!.*sh\\b", text))}
        self.assertLessEqual({"install.sh", "ci-part.sh", "common.sh", "run.sh", "wt-open"}, set(texts))
        for name, text in texts.items():
            with self.subTest(name):
                forms(text)


class Strictness(unittest.TestCase):
    def test_one_more_rule_never_weakens_the_outcome(self):
        rng, rank = random.Random(695), {"": 0, "gate": 1, "refuse": 2}
        globs, paths = ["**", "a/*", "a/**", "**/b.sql", "a/b.sql", "c*"], ["a/b.sql", "a/x/b.sql", "c.py", "d/e.py"]
        for _ in range(500):
            rules = [diff_rules.Rule(f"r{n}", rng.choice(["refuse", "gate"]), tuple(rng.sample(globs, rng.randrange(3))), ("git push *+*",) * rng.randrange(2)) for n in range(rng.randrange(1, 6))]
            touched, calls = rng.sample(paths, rng.randrange(4)), {"a": {rng.choice(["git push origin +x", "ls"])}}
            before, after = (diff_rules.outcome(one for one, *_ in diff_rules.match(some, touched, calls)) for some in (rules[:-1], rules))
            self.assertGreaterEqual(rank[after], rank[before], rules)


class Real(unittest.TestCase):
    """Real git and real transcripts, which the stand-ins above take as read."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def git(self, *words):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *words], cwd=self.root, check=True, capture_output=True, text=True).stdout.strip()

    def put(self, name, text):
        (self.root / name).parent.mkdir(exist_ok=True)
        (self.root / name).write_text(text)

    def commit(self, name, text):
        self.put(name, text)
        self.git("add", "-A", "-f")
        self.git("commit", "-qm", name)

    def paths(self, start, *commit):
        engine = mock.Mock(tools=Tools(), clock=lambda: 9.0, _root_base=lambda run: "root")
        run = mock.Mock(repo="r", repo_path=str(self.root), worktree=str(self.root), base="main", rules_from=[start, 0.0, "implement", *commit], rules_hit={})
        return sorted(path for hit in diff_rules.find(engine, run, {"id": "implement"}) for path in hit.paths)

    def test_only_what_the_step_changed_counts_by_the_rules_of_the_base(self):
        self.git("init", "-qb", "main")
        self.commit(".workshop/diff-rules.toml", rule(paths=["m/**"]))
        self.git("checkout", "-qb", "work")
        self.commit("m/held before.sql", "1")
        self.git("checkout", "-q", "main")
        self.commit("m/base.sql", "1")
        self.git("update-ref", "refs/remotes/origin/main", "work")  # the branch below, as the base of a stack has moved on
        self.git("update-ref", "refs/remotes/origin/root", "main")
        self.git("checkout", "-q", "work")
        self.put("m/left over.sql", "1")
        start, commit = Tools().proof_snapshot(self.root), self.git("rev-parse", "HEAD")
        self.git("merge", "-q", "--no-edit", "main")
        self.assertEqual((self.paths(start), self.paths(start, commit)), ([], []))  # the first is a run saved with no commit
        self.commit(".workshop/diff-rules.toml", "")
        self.put(".gitignore", "*.log\n")
        self.commit("m/ignored.log", "1")
        self.put("m/new é\n.sql", "1")
        self.assertEqual(self.paths(start), ["m/ignored.log", "m/new é\n.sql"])
        self.git("update-ref", "-d", "refs/remotes/origin/root")
        with self.assertRaisesRegex(Exception, "can't be checked"):
            self.paths(start)

    def test_the_commands_are_those_of_the_step_and_its_subagents_but_not_denied_ones(self):
        with mock.patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.root)):
            folder = transcripts(Path("/w"))
            self.assertIsNone(ran(folder, 100, 200))
            (folder / "s" / "subagents").mkdir(parents=True)

            def line(at, kind, **block):
                return json.dumps({"type": kind, "timestamp": datetime.fromtimestamp(at, timezone.utc).isoformat(), "message": {"content": [block]}}) + "\n"

            def call(at, name):
                return line(at, "assistant", type="tool_use", id=name, name="Bash", input={"command": f"run {name}"})

            no = line(131, "user", type="tool_result", tool_use_id="denied", is_error=True, content="Permission to use Bash with command run denied has been denied.")
            (folder / "s.jsonl").write_text(call(50, "before") + call(110, "first") + call(130, "denied") + no + call(150, "after a nudge") + call(250, "late"))
            (folder / "s" / "subagents" / "agent-1.jsonl").write_text(call(140, "helper"))
            self.assertEqual(ran(folder, 100, 200), {name: f"run {name}" for name in ("first", "after a nudge", "helper")})
            self.assertIsNone(ran(folder, 160, 200))
