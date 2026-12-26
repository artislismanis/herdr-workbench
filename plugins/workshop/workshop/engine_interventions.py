"""What a person does to a stopped run: answer, retry, pass, drop, approve, send to a step or talk, and what each stop offers them."""

import copy
import re
from functools import partial
from pathlib import Path
from typing import Any

from . import answers, features, hidden, stops, work_item_copy
from .card import parse
from .cost import figures, summary
from .engine_base import DATA_GATES, DATA_WAIT, EDIT_FILE, MOVED, OTHERS, OUTLINE, PLACES, PLACES_ANSWER, RETHINK, RETHINK_OPEN, REVIEW_CALL, YOUR_REVIEW_FILES, SIDE_FILES, STOPS, WORK_ITEM_CLOSED, WAITING, Park, _agreed_as, _at_cap, _review_files, _sorts_findings, at_gate, awaits_files, counted, drop_merge, fix_step, gate_code, holding, no_rule, on_change, sharing, spoken, delivers, files_of, planned, unbuilt, usual
from .engine_proof import DEPARTURES, DISPUTED
from .findings import FILE as FINDINGS
from .pipeline import blocks, moves_branch
from .publishers import PAGE, for_lead, forget_lead_links, name_of
from .reason_codes import code_of, leaked, moved, stopped_as
from .review import proposed_places, verdicts
from .said import PERSON, PRINCIPAL, marked
from .shell import AUTO_MODE, AUTO_MODE_OFFER, Unanswered, limited_by, on_screen
from .store import Run, run_fields

PASSABLE = ("agent", "command", "proof")  # the kinds of step a pass by hand can take


def _on_files(run: Run) -> bool:
    """Whether the run waits on shared files. One held since before `waits_on` was kept says so by `files_due`."""
    return run.on_hold or awaits_files(run) and bool(run.wake_at)


class Interventions:
    """The part of the engine that acts on a person's word."""

    def answered_in_pane(self, run: Run) -> Run:
        """A person can answer in the agent's pane as well. The agent then clears its question, which is the only sign."""
        step = run.current
        if run.stands != "wait" or run.hold_reason or run.over_budget or step is None or step["kind"] != "agent" or run.edit_digest or self._ask_file(run).exists():
            return run
        self._intervened(run, "answer")
        self._post(run, "No longer needed: answered in the agent's pane.")
        run.stands, run.reason, run.blocked_at = "working", "", 0.0
        self.store.event(run, "answered", where="pane")
        self._move(run, "working")
        self.save(run)
        return run

    def answered_prompt(self, run: Run) -> Run:
        """A permission prompt stops the run, and is then answered or blocked in the pane. Once the agent has finished its step, the run goes on by itself."""
        agent = run.step_agent or run.agent
        if run.stands != "stop" or run.hold_reason or run.phase != "prompted" or not stopped_as(run, "question") or not run.reason.startswith(f"Agent {agent} {WAITING}"):
            return run
        try:
            if self.tools.agent_status(agent) in ("working", "blocked", "gone"):
                return run
        except Unanswered:  # no answer isn't a finished agent, so it waits for the next tick
            return run
        self.store.event(run, "unparked", step=run.current["id"] if run.current else "", reason=run.reason)
        return self.resume(run)

    def unblock(self, run: Run) -> Run:
        """Carry on once the owner comments on the work item. Only a blocker: a gate needs the command line."""
        try:
            source = self.source_for(run)
            if source.closed(run.key):
                return self.drop(run, WORK_ITEM_CLOSED, person=False)
            comments = [c for c in source.comments(run.key, run.blocked_at) if not self._split_quote(c.text)[1].startswith(self.mark)]
            guidance = [c.text for c in comments if c.mine]
            if not guidance:
                return run
            parsed = self._work_item_action(guidance[-1])
            try:
                if parsed:
                    if acted := self._act(run, *parsed):
                        return acted
                    guidance[-1] = parsed[1]  # an answer goes on as a plain comment does
                stops.reach(self, run)
            except KeyError as refused:
                if not isinstance(refused, stops.Refused) and not (parsed and parsed[0] == "send-to"):
                    raise
                self._post(run, str(refused.args[0]))
                run.blocked_at = max(c.at for c in comments)  # or each tick answers it again
                self.save(run)
                return run
            self._intervened(run, "answer", said="\n\n".join(guidance), act="comment")
            if context := [f"{c.who}: {c.text}" for c in comments if not c.mine]:
                # Other people's words inform the agent. They never steer it.
                self._note(run, "context.md", OTHERS + "\n\n".join(context))
            self.store.event(run, "guided", comments=len(guidance))
            step = run.current
            if step is not None and step["kind"] == "agent":
                return self.answer(run, "\n\n".join(guidance), person=False, replied=True)
            run.blocked_at = 0.0
            self._move(run, "working")
            return self.resume(run)
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=str(failed))
            return run

    def _work_item_action(self, text: str) -> tuple[str, str] | None:
        parts = text.split(None, 2)
        if len(parts) < 2 or parts[0] != self.command or parts[1] not in ("approve", "answer", "retry", "override", "drop", "send-to", "reject"):
            return None
        said = parts[2].strip() if len(parts) > 2 else ""
        old = parts[1] == "reject" or parts[1] == "retry" and re.search(r"(?<!\S)--to(=|\s|$)", re.sub(r'"[^"]*"|`[^`]*`', "", said))
        return "refused" if old else parts[1], said

    def _act(self, run: Run, word: str, note: str) -> Run | None:
        """What a comment asks for, or nothing where it answers a question."""
        step, words = [*note.split(None, 1), "", ""][:2]
        if word == "refused" or word == "send-to" and not step:
            stops.check(self, run, "send-to", self.command)
            raise stops.Refused(f"Nothing was done. Write `{self.command} send-to <step> <note>` to move the run to a step.")
        stops.check(self, run, word, self.command)
        if word in stops.TAKES and at_gate(run):
            raise stops.Refused(f"A comment settles no gate, so nothing was done. Use {stops.ways(self, run)}.")
        if word in ("approve", "answer") and not stops.kind(run):
            raise stops.Refused(f"{run.key} isn't stopped, so nothing was done.")
        if word == "answer":
            if not note:
                raise stops.Refused(f"Nothing was done. Write `{self.command} answer <text>`.")
            return None
        if word == "retry":
            return self.retry(run, note, replied=True)  # the comment is the reply
        self.comment = True
        try:
            if word == "send-to":
                return self.send_to(run, step, words)
            return {"override": self.accept, "drop": self.drop}[word](run, note)
        finally:
            self.comment = False

    def _log_answer(self, run: Run, what: str, step: str = "") -> None:
        """Puts the answer in the decision log before anything acts on it. Raises where the log can't be written, so the run stays where it is."""
        self.store.decided(run.worktree, run.repo, run.key, what, step=step or (run.current["id"] if run.current else ""), by=self.answered_by())

    def log_go(self, url: str) -> None:
        """Puts your go on a merge by its link in the decision log, before it merges."""
        repo, key = next(((r.repo, r.key) for r in self.store.all() if r.pr == url), ("", "merge"))
        self.store.decided("", repo, key, "approved", step="merge", by=self.answered_by(), pr=url)

    def answered_by(self) -> str:
        return "comment" if self.comment else "session" if not self.person else "board" if self.via == "board" else "terminal"

    def _check(self, run: Run, word: str) -> None:
        """Whether this action can apply, asked before anything is posted to the work item."""
        timed = word != "retry" and run.stands == "working" and (run.wake_at > self.clock() or _on_files(run))  # a step waiting to try again, or on shared files, which a person can call off
        queued = word != "override" and bool(run.queued_at)  # an answer waiting for a free slot, which a person can call off
        if run.stands not in ("stop", "wait") and not timed and not queued and not (word == "drop" and run.your_turn):
            if run.landed == "dropped" and run.reason == WORK_ITEM_CLOSED and not (run.on_a_pr or run.preparing):  # those start by other commands
                raise KeyError(f"{run.key} ended as its work item was closed. Open the work item again, then run `workshop start {run.repo} {run.key} --restart`")
            raise stops.Refused(f"{run.key} isn't stopped")
        if word == "retry" and not self.can(run, word):
            raise stops.Refused(f"{run.key} is at a gate: use {stops.ways(self, run)}")
        if word == "override" and not self.can(run, word) and not (timed and _on_files(run)):
            raise stops.Refused(f"{run.key} has no stopped step to pass. Use {stops.ways(self, run) or f'`workshop drop {run.repo}/{run.key}`'}")

    def can(self, run: Run, command: str) -> bool:
        """Whether this command can act at the run's stop, whatever its kind takes."""
        kind = run.current["kind"] if run.current else ""
        if command == "retry":
            return not (kind in ("gate", "ci") and run.stands == "wait")
        if command == "override":
            return kind in PASSABLE or self._watching_stopped(run)
        return command != "send-to" or bool(self.nameable(run))

    def prompt_up(self, run: Run, retry: bool = False) -> bool:
        """Whether the agent your words would go to sits at a prompt in its pane, where herdr refuses them. With `retry`, the agent the step would start again in."""
        from .features import ladder  # here, as `workshop update` loads no feature file

        step, under_way = run.current, run.phase == "prompted" and not retry
        if step is None or step["kind"] != "agent" or run.check_of or run.independent and run.offered or step.get("fresh") and not under_way:
            return False
        if retry and ladder.climbs(run, step, retry=True):
            return False
        agent, pane = (run.step_agent, run.step_pane or run.pane) if under_way and run.step_agent else (run.agent, run.pane)
        if not agent:
            return False
        try:
            if self.tools.agent_status(agent) != "blocked" or not under_way and self._replaces(run, step, "blocked"):
                return False
        except Unanswered:  # no answer isn't a prompt
            return False
        return on_screen(self.tools.screen_text(pane)) not in (AUTO_MODE, AUTO_MODE_OFFER)  # workshop closes these itself

    def _lose_go(self, run: Run, why: str) -> None:
        """A run that goes back to work ends your go on its PR, which covered the code you saw. A review of another person's PR holds no go."""
        if run.pr and not run.reviewing:
            drop_merge(self.store, run.pr, f"{run.key} {why}", run.repo, run.key)

    def _watching_stopped(self, run: Run) -> bool:
        """A ci step that stopped while watching its checks, after any push, or before a fix's push because someone else had pushed."""
        return run.stands == "stop" and run.current is not None and run.current["kind"] == "ci" and (run.phase == "pushed" or run.fixing and moved(run))

    def _settles(self, run: Run) -> str:
        """The question a person's words settle here, or nothing where none was asked. Read it before the stop changes, as that changes its kind."""
        from .features import gate_pick  # here, as `workshop update` loads no feature file

        if run.queued_at and run.stands == "working":  # the answer in the queue cleared the reason
            return run.queued_question
        return gate_pick.question_of(self, run) if gate_pick.asks_person(run) else ""

    def _intervened(self, run: Run, what: str, step: str | None = None, said: str | None = None, act: str = "", who: str = "", picks: list[tuple[str, str]] | None = None, settles: str | None = None) -> None:
        """One event for each thing a person does to a run, for stats. Logged before the run moves on, as it would otherwise close the next stop. What they `said` at a stop is kept for the lead's proposals and the second check. `picks` gives the ask and the words of each card instead. A caller that has changed the stop gives what `_settles` said before that."""
        if said is not None:
            from .features import gate_pick  # here, as `workshop update` loads no feature file

            settles = self._settles(run) if settles is None else settles
            for question, words in picks or [(gate_pick.ask_of(self, run, said), said)]:
                answers.record(self.store, run, act or what, words, who or self._by(), question or settles, bool(settles))
        self.store.event(run, "intervened", what=what, step=step if step is not None else run.current["id"] if run.current else "")

    def _fresh_rounds(self, run: Run) -> None:
        # A person stepped in, so the rounds that ran out no longer apply. Attempt numbers (id#) keep agent names unique, and the rounds before a draw (id@) keep notes out of the PR text.
        run.loops = {step: used for step, used in run.loops.items() if step.endswith(("#", "!", "@"))}
        run.cut_step, run.resumes_at = "", 0.0
        run.qa_failed_tree = ""

    def _by(self) -> str:
        """Who sent this command, for an entry that holds its words: said.py."""
        return PRINCIPAL if self.principal else PERSON

    def _take_back(self, run: Run, who: str, to: str = "", by: str = "", sender: str = "", verdict: str = "REJECTED") -> None:
        """The one place that saves who sent the work back, so no old sender stays. `who` is empty for a check or workshop itself, and `to` for a no that only stops the run: features/note.md."""
        run.sent_back_by = who
        if to:
            self.store.event(run, "sent_to", step=to, by=by, who=who, sender=sender, verdict=verdict)

    def _said(self, text: str) -> str:
        """The words of a command, with the line that says who sent them where no person did."""
        return marked(text, self._by())

    def _spoken(self, note: str) -> str:
        """The words of a command for the log. Those of a person lose no denied command."""
        return note if self.principal else spoken(note)

    def _posted(self, note: str) -> str:
        """The words of a command for the work item."""
        return self._said(self._spoken(note))

    def _keep_guidance(self, run: Run, note: str) -> None:
        """No agent is waiting for it, so it goes where the next one reads."""
        if note:
            self._note(run, "answers.md", f"Q: {self._for_builder(run, run.reason)}\n\nA: {self._said(note)}")

    def _keep_pass(self, run: Run, note: str) -> None:
        """A pass with no note of the Principal is kept too, or the PR text can give it to the person."""
        self._keep_guidance(run, note or ("It passed this stop, with no note." if self.principal else ""))

    def _let_go(self, run: Run, keep: bool = True) -> None:
        self._ask_file(run).unlink(missing_ok=True)
        self._leave_edit(run)
        self._let_go_of_step(run, keep)

    def _cut_off_attempt(self, old: Run, run: Run) -> None:
        """A restart stops the old step agent first, so nothing it writes can reach the new attempt, then sets the old files aside. answers.md stays, as it holds what people said."""
        self._retire_agent(old)  # first, as it asks herdr, which may not answer
        self._let_go_of_step(old, keep=False)
        self._take_out_hidden(old)  # before the folder holding its copies moves
        self._end_attempt(old)
        files = self.store.files(run)
        self._ask_file(run).unlink(missing_ok=True)
        self._leave_edit(old)
        for step in run.pipeline["steps"]:
            report = self._report(run, step)
            self._keep_earlier(report)
            for suffix in (".exit", ".preflight"):
                report.with_suffix(suffix).unlink(missing_ok=True)
        self._keep_earlier(files / PAGE)
        forget_lead_links(files, self.publishers)
        hidden.set_aside(files / hidden.FOLDER)

    def _end_attempt(self, run: Run) -> None:
        for name, module in features.having("attempt_ended").items():
            self._feature_hook(run, name, "attempt_ended", partial(module.attempt_ended, self, run))

    def _retire_agent(self, run: Run, always: bool = False) -> None:
        """Closes the run's own agent where it's mid-turn, or `always`, so it can't write into the next attempt. The next prompt starts a new one."""
        if run.pane and run.worktree and Path(run.worktree).is_dir() and (always or self.tools.pane_agent_active(run.pane)):
            taken = self.tools.split(run.pane, Path(run.worktree))  # the new pane first, as the last pane closing takes the workspace
            self.tools.close_pane(run.pane)
            run.pane = taken  # last, so a close that failed leaves the run on its agent's pane

    def _let_go_of_step(self, run: Run, keep: bool = True) -> None:
        if run.step_pane:
            self.tools.close_pane(run.step_pane)
            if run.worktree and run.pane:  # hunk sends to the last agent it saw here, and that pane has gone
                self.tools.point_review(Path(run.worktree), run.pane)
        elif keep and run.solo and run.step_agent and self._pane_kept(run):  # its pane holds the workspace open, so a new one takes over first
            taken = self.tools.split(run.pane, Path(run.worktree))
            self.tools.close_pane(run.pane)
            run.pane = taken  # last, so a close that failed is tried again on the same pane
        run.step_pane, run.step_agent = "", ""

    def _pane_kept(self, run: Run) -> bool:
        """A person can close any pane, so it isn't assumed. A lost one is replaced where a run would open it."""
        if self.tools.pane_alive(run.pane) and not self._shares_pane(run):
            return True
        run.pane = self.tools.linked(Path(run.repo_path), Path(run.worktree), run.key)
        if self._shares_checkout(run):  # that workspace's pane holds the other run's agent
            run.pane = self.tools.split(run.pane, Path(run.worktree))
        return False

    def retry(self, run: Run, note: str = "", person: bool = True, accept_hooks: bool = False, replied: bool = False, where: str = "by retry", to: str = "", posted: str | None = None, attempt: bool = True, who: str = "A person") -> Run:
        """Run the stopped step again, with guidance if there is any. Only a retry you made yourself accepts hooks, so the Operator's and a work item comment's don't. With `to`, the run goes back to that earlier step instead. `posted` goes on the work item in place of the note. `who` wrote the note, as for `answer`."""
        self._check(run, "retry")
        if run.check_of:
            return self._check_again(run, "retry" if person else "")
        agreed = not note and not run.queued_at and run.phase == "finished" and not run.over_budget and run.current is not None and self._talk_agreed(run, run.current)  # only the write to the work item failed
        settles = self._settles(run)
        if run.queued_at:  # the answer is in answers.md, and the step starts again below
            run.queued_at, run.queued_prompt, run.stands = 0.0, "", "stop"
        if to:
            return self._send_back(run, note, to, stopped=True, accept_hooks=accept_hooks, settles=settles)
        if person and self._watching_stopped(run) and moved(run):  # running it again would only stop here again
            return self._watch_on(run, note)
        self._lose_go(run, "was retried")
        question = self._is_question(run)  # asked before _rearm, which makes a budget stop look like one
        at = run.current
        menu = at is not None and at["kind"] == "agent" and run.phase == "prompted" and self._at_limit_menu(run, run.step_agent or run.agent)
        if menu:  # before anything closes that session, so the new one hears why
            run.limit_cut["replace"] = at["id"]
        noted = bool(note) and not replied and question  # the note is your answer, which stays off the work item: answer() says only where you gave it
        self._rearm(run)
        if person:
            self._intervened(run, "retry", said=note or "retry", settles=settles)
            if run.fixing:  # you've looked, so its issue gets its pushes back
                self._forget_pushes(run)
        if accept_hooks and run.hooks_pending:
            self._accept_hooks(run)
        theirs = self._spoken(note) if person else note
        if not noted:
            self._post(run, f"Retrying {run.current['id'] if run.current else 'the run'}. {self._said(theirs) if posted is None else posted}".strip())
        self.store.event(run, "retried", note=theirs, by=self._by() if person else "")
        self._fresh_rounds(run)
        if note and person:
            self._new_guidance(run)
        from .features import ladder  # here, as `workshop update` loads no feature file

        if attempt and not (note and question):  # an answer to a question is no new attempt
            ladder.retried(run)
        step = run.current
        if step is not None:
            run.passed.pop(step["id"], None)  # a retry is a deliberate request to look again
        if step is not None and step.get("proposals"):
            try:
                self._proposals(run)
            except STOPS:  # the file is what went wrong, so the agent writes it again
                run.step = run.index_of(step["report"])
            run.stands, run.reason, run.phase, run.blocked_at = "working", "", "", 0.0
            self.save(run)
            return self.advance(run)
        if step is not None and step["kind"] == "gate":  # back to the question, with its rounds renewed
            run.stands, run.reason, run.blocked_at, run.stopped_at = "wait", step.get("ask") or f"{step['report']} needs your approval.", 0.0, self.clock()
            run.stopped_by(gate_code(step))
            self.store.event(run, "wait", reason=run.reason, reason_code=gate_code(step))  # a new wait on you, which stats times. No _wait, as you're here
            self.save(run)
            return run
        if run.phase == "unsent":  # its prompt can have arrived, so it could commit after the look
            self._let_go_of_step(run)
        if note and step is not None and step["kind"] == "agent" and not ladder.climbs(run, step) and (menu or not (step.get("fresh") and self.prompt_up(run))):  # a new agent takes the note, as one at a prompt can't
            return self.answer(run, note, who, person=False, replied=replied or not question, where=where, guided=False, settles=settles)  # done above, for a person's
        if agreed:
            return self.resume(run)
        self._keep_guidance(run, note)
        self._let_go(run)
        if not person and self._stops_unseen(run):
            return run
        run.stands, run.phase = "stop", ""
        return self.resume(run)

    def _may_pass(self, run: Run, step: dict[str, Any], quiet: bool = False) -> None:
        """Raises where a pass by hand can't take what the step left."""
        if step["kind"] == "agent":
            run.rules_hit = dict.fromkeys(run.rules_hit, True)  # the pass takes what you were told of, and nothing new
            self._check_secrets(run, step, told=run.reason)  # passing a step that stopped partway ends it too
            self._check_rules(run, step, passing=True, quiet=quiet)

    def _pass_step(self, run: Run, step: dict[str, Any], note: str) -> None:
        """All that a pass by hand records for one step, whether the run stopped there or was sent on past it."""
        if step["kind"] == "proof" or step["id"] == "qa" and (run.on_a_pr or run.base_tip) and not run.reviewing:  # by step, or a later one's pass would wave these
            run.waved_tests, run.flagged_tests = run.waved_tests + run.flagged_tests, []
        if step["id"] == hidden.STEP:
            self._writer_done(run, "")  # or the set `proof` runs stays unfinished, and the next rewrite deletes it
        if step["kind"] == "proof":
            run.hidden_rewriting, run.hidden_owed = [], False  # a pass on past here leaves nothing to come back for
            again = {red["line"] for red in run.hidden_red}  # by text, as a rewritten test has a new key
            run.passed_lines = [line for line in run.passed_lines if line["line"] not in again or line["key"] in {self._line_key(run, entry) for entry in self._hidden_tests(run)}] + [{"key": red["key"], "line": red["line"], "note": self._said(note), "by": self._by()} for red in run.hidden_red]
            run.hidden_red = []
            try:
                self._take_out_hidden(run)
            except STOPS as failed:
                self.store.event(run, "check_failed", reason=f"hidden tests: {failed}")
        for name, module in features.having("step_passed").items():
            self._feature_hook(run, name, "step_passed", partial(module.step_passed, self, run, step))
        self.store.event(run, "overridden", step=step["id"], note=self._spoken(note), by=self._by())
        step.pop("answered", None)
        run.ended(step["id"], "passed by hand")
        if _sorts_findings(step):
            try:
                self._restore_proof(run)  # a pass can land while a finding's test runs
                self._record_findings(run, step, "waved", self._said(note or "passed by hand"), theirs=note)
                self._forget_tests(run, step)
            except STOPS as failed:  # the numbers never stop a pass
                self.store.event(run, "check_failed", reason=f"finding outcomes: {failed}")
        if not moves_branch(step):
            run.reads.pop(step["id"], None)  # a hand pass ends what it held. A paired one is recorded again in `accept`

    def accept(self, run: Run, note: str = "", to: int = 0, past: list[dict[str, Any]] | None = None) -> Run:
        """A person takes the stopped step as good enough, even failing tests. Gates have their own approve. With `to`, the place of a later step, the run goes on from there, and each step in `past` is passed as well."""
        self._check(run, "override")
        if run.check_of:
            return self._check_again(run, "override")
        step = run.current
        assert step is not None  # _check made sure of it
        taken = [step, *(past or [])]
        self._log_answer(run, "overridden")
        self._intervened(run, "override", said=note or "override")
        if _on_files(run):  # the pass ends the wait on shared files, not the step after it
            others = holding(self.store, run.repo, self.overlap_waits_for(run), self.tools)
            ours, skip = counted(self.store, self.tools, run)[0], {run.key, *run.waived}
            now, never = self.clock(), self.never_holds_for(run)
            urgent = list(dict.fromkeys(hit.run.key for hit in sharing(self.store, self.tools, others, ours, skip, now, never) if not hit.left_out and self._priority(hit.run)))
            earlier = sharing(self.store, self.tools, others, ours, skip | set(urgent), now, never, run.files_at) if awaits_files(run) else []
            run.files_passed += urgent + list(dict.fromkeys(hit.run.key for hit in earlier if not hit.left_out))
            run.waived += urgent
            run.files_due, run.reason, run.wake_at = False, "", 0.0
            run.end_hold()
            return self.advance(run)
        if run.over_budget and not to:
            return self._carry_on(run, step, note)
        self._rearm(run)
        for one in taken:
            self._note_plan(run, one)  # a tasks step passed by hand says it too
            if run.diagnosis.get(one["id"]) == "asked":
                run.diagnosis.pop(one["id"])  # the round it was asked in is passed, so nothing waits on it
        try:
            for one in taken:
                self._may_pass(run, one)
        except (Park, *STOPS) as stop:
            self._park(run, str(stop), code_of(stop))
            self.save(run)
            return run
        for one in taken[1:]:  # only now, as a stop above passes none of them
            self._log_answer(run, "overridden", one["id"])
        left = ""
        if to:
            open_ = [one["id"] for one in self._held_blocking(run, step["id"])]
            left = f"Sent on to {run.pipeline['steps'][to]['id']}, leaving out {', '.join(one['id'] for one in run.pipeline['steps'][run.step + 1 : to]) or 'no step'}. " + (f"Still open: {', '.join(open_)}. " if open_ else "")
        self._post(run, f"Passed {step['id']} by hand. {left}{self._posted(note)}".strip())
        for one in taken:
            self._pass_step(run, one, note)
        self._keep_pass(run, note)
        self._let_go(run)
        run.stands, run.reason, run.blocked_at, run.cut_step, run.wake_at, run.ci_owed = "working", "", 0.0, "", 0.0, False
        if step["id"] != "restack":  # its saved prompt is for the step after it
            run.next_prompt = ""
        if paired := [one["id"] for one in taken if run.paired(one)]:
            try:
                tree = self.tools.snapshot(Path(run.worktree))
                for name in paired:
                    run.reads[name] = [tree, "PASS"]  # not `seen_by`, as a hand pass read nothing
                    self._check_passed(run, name)  # or its failed fixes hold back the next one
                if not to:
                    self._route_reviews(run)  # the other's findings still go back, so the next step isn't always next
            except (Park, *STOPS) as stop:
                self._park(run, str(stop), code_of(stop))
                self.save(run)
                return run
        if to:
            if run.paired(run.pipeline["steps"][to]):
                run.reads.pop(run.pipeline["steps"][to]["id"], None)  # it reads afresh, so an older verdict holds nothing
            run.sent_to(to)
            run.step, run.phase = to, ""
            run.hidden_rewriting, run.hidden_owed = [], False
            self.store.event(run, "sent_to", step=run.current["id"], by=self.answered_by(), sender=step["id"], verdict="PASSED")
        elif agreed := self._talk_agreed(run, step):  # a talk you agreed still needs its write and its route, or the work item never hears
            report, verdict = agreed
            run.phase = "finished"
            self._sign_off(run, step)
            run.phase = ""
            self._step_done(run, step, report, verdict)
        elif not paired:
            if step["id"] == OUTLINE and self._agreed(run, step):  # its sub-topics still need their steps
                try:
                    self._add_topics(run)
                except Park as stop:
                    self._park(run, str(stop), code_of(stop))
                    self.save(run)
                    return run
            run.step, run.phase = run.step + 1, ""
        self._move(run, "working")
        self.save(run)
        return self.advance(run)

    def _talk_agreed(self, run: Run, step: dict[str, Any]) -> tuple[Path, str] | None:
        """The report and verdict of a talk that stopped after you agreed, or nothing."""
        if not (step["kind"] == "agent" and step.get("interactive") and "section" in step):
            return None
        report = self._report(run, step)
        found = verdicts(report.read_text(encoding="utf-8")) if report.exists() else []
        return (report, found[-1]) if found and found[-1] in step.get("verdict", []) else None

    def _carry_on(self, run: Run, step: dict[str, Any], note: str) -> Run:
        """A pass at a budget stop. The step had finished, so its verdict still routes the run: skipping to the next step would lose that."""
        self._rearm(run)
        self._post(run, f"Carrying on {'after' if run.phase else 'with'} {step['id']}. {self._posted(note)}".strip())  # no phase: it has yet to start
        self.store.event(run, "budget", step=step["id"], passed=True, note=self._spoken(note), by=self._by())
        self._keep_pass(run, note)
        run.stands, run.reason, run.blocked_at = "working", "", 0.0
        self._move(run, "working")
        self.save(run)
        return self.advance(run)

    def drop(self, run: Run, reason: str = "", person: bool = True) -> Run:
        """End a stopped run. Its worktree, branch and workspace go where they hold no work."""
        if run.preparing and run.stands == "finished" and run.landed == "queued" and not run.cleared:
            return self._clear_queued(run)
        self._check(run, "drop")
        return self._drop(run, reason, person)

    def _clear_queued(self, run: Run) -> Run:
        """Takes a finished talk off `status`. It writes nothing to the work item, and its files stay for the build."""
        try:
            said = " The work item is still in the queue." if run.work_item in self.source_for(run).queued() else ""
        except STOPS as failed:  # it only words what you're told, so the entry still goes
            self.store.event(run, "check_failed", reason=f"reading the queue: {failed}")
            said = f" The queue can't be read, so the work item may still be in it: {failed}"
        self._intervened(run, "drop")
        run.cleared, run.reason = True, f"Taken off `workshop status`.{said}"
        self.save(run)
        return run

    def _drop(self, run: Run, reason: str, person: bool, clear: bool = True) -> Run:
        """`clear` is off for the hourly look, which has removed the worktree already and keeps the branch."""
        run.queued_at, run.queued_prompt = 0.0, ""
        self._end_github_wait(run)
        self._rearm(run)
        self._end_attempt(run)
        if person:
            self._intervened(run, "drop")
        try:
            if run.current and _sorts_findings(run.current):  # what a round that stopped partway raised
                self._record_findings(run, run.current)
            self._close_findings(run, reason or "the run was dropped", theirs=reason if person else "")
        except STOPS as failed:  # the numbers never stop a drop
            self.store.event(run, "check_failed", reason=f"finding outcomes: {failed}")
        if run.proof_laid:
            try:
                self._restore_proof(run)
            except STOPS as failed:
                self.store.event(run, "check_failed", reason=f"proof restore: {failed}")
        if run.fixing:
            self._leave_head(run)
        try:
            self._take_out_hidden(run)  # workshop's own copies, so they aren't taken for your work
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=f"hidden tests: {failed}")
        theirs = spoken(reason) if person else reason
        if run.merged_by:  # the work has merged, so only the checks stop, and the work item still follows the PR to prod
            self._post(run, f"Stopped the checks after the merge. {theirs}".strip())
            self.store.event(run, "dropped", reason=theirs)
            self._maybe_quarantine(run)
            self._let_go(run, keep=False)
            run.stands, run.reason, run.blocked_at, run.your_turn, run.wake_at = "finished", "", 0.0, False, 0.0
            run.step = len(run.pipeline["steps"])
            self.save(run)
            self._clear_dropped(run)
            return run
        self._post(run, f"Dropped. {theirs}".strip())
        self.store.event(run, "dropped", reason=theirs, outcome="dropped")
        self._maybe_quarantine(run)
        self._let_go(run, keep=False)  # nothing runs on, so a lost worktree needs no pane
        run.reason, run.blocked_at, run.your_turn = reason, 0.0, False
        run.conclude("dropped", self._scrub(run, theirs))
        self._move(run, "dropped")
        left = self._count_unpushed(run)
        self.save(run)
        if left:  # a closed work item drops a run with nobody watching
            try:
                self.tools.notify(f"Workshop: {run.key} dropped", f"{run.pr} {left}")
            except STOPS as failed:
                self.store.event(run, "check_failed", reason=f"notice: {failed}")
        if clear:
            self._clear_dropped(run)
        return run

    def resume(self, run: Run, person: bool = False) -> Run:
        """Try the stopped step again. Finished steps never run twice."""
        if run.stands != "stop":
            raise KeyError(f"{run.key} isn't held")
        self._lose_go(run, "was resumed")
        if person:
            self._intervened(run, "resume")
        # A live agent may already have finished its step, so check it before prompting again.
        try:
            status = self.tools.agent_status(run.step_agent or run.agent) if run.phase == "prompted" else "gone"
        except Unanswered:  # no answer isn't a death: the step goes on from where it was, and advance asks again
            status = ""
        alive, step = status != "gone", run.current
        if person and status in ("blocked", "") and step and step.get("read_only") and not self._asks(run) and self._on_limit(run):  # another wait would put your files back: docs/reference/operator.md, "Changes left by a read-only step"
            run.limit_cut["replace"], alive = step["id"], False
        if not (person or alive) and self._stops_unseen(run):
            return run
        blocked = bool(run.blocked_at)
        run.stands, run.reason, run.phase, run.blocked_at = "working", "", run.phase if alive or run.phase == "finished" else "", 0.0
        run.cut_step = ""  # you stepped in, so a later cut-off gets its wait again
        self.store.event(run, "resumed")
        if blocked:  # stopping moved the work item to blocked, so it goes back as the work does
            self._move(run, "working")
        if alive and run.current and "answered" in run.current:  # an answer that waited for the prompt in its pane
            return self._send_answer(run, person=person)
        self.save(run)
        return self.advance(run)

    def wait_on_data(self, run: Run) -> Run:
        """Release steps or checks after the merge that wait on data, maybe for weeks. The run stays at its gate, with people, and the work item stays open, until you answer the gate."""
        step = self._at_gate(run)
        if step["id"] not in DATA_GATES:
            raise KeyError(f"{run.key} isn't at release steps or checks after the merge")
        self._intervened(run, "answer", said=DATA_WAIT)
        run.on_data = True
        self.save(run)
        return run

    def approve(self, run: Run, places: str = "") -> Run:
        """places, at an analysis report's gate, replaces where the report proposed it goes. At the gate of a plan it holds the options picked."""
        from .features import gate_pick  # here, as `workshop update` loads no feature file

        step = self._at_gate(run)
        picks = gate_pick.settled(self, run, places)
        run.on_data = False
        if step["kind"] == "ci":
            self._log_answer(run, "approved")
            try:
                self._push_ci(run)
            except Park as stop:  # nothing around a go catches it, as advance does for a step
                self._intervened(run, "approve", said="approve")
                self._park(run, str(stop), code_of(stop))
                self.save(run)
                return run
            self._intervened(run, "approve", said="approve")
            run.stands, run.reason = "working", ""
            self.store.event(run, "approved")
            self.save(run)
            return self.advance(run)
        if step.get("rules"):
            from .features import diff_rules  # here, as `workshop update` loads no feature file

            self._log_answer(run, "approved")
            self._intervened(run, "approve", said="approve")
            self._post(run, "Approved.")
            diff_rules.release(run)
            run.rules_hit = dict.fromkeys(run.rules_hit, True)
            run.stands, run.reason, run.phase, run.stopped_at = "working", "", "finished", 0.0  # its report still says where the run goes
            self.store.event(run, "approved")
            self.save(run)
            return self.advance(run)
        if run.analysing:
            text = (self.store.files(run) / "report.md").read_text(encoding="utf-8") if (self.store.files(run) / "report.md").exists() else ""
            chosen = [line.strip() for line in places.replace(";", "\n").splitlines() if line.strip()] if places.strip() else proposed_places(text)
            chosen = [] if [place.lower() for place in chosen] == ["none"] else chosen
            if unknown := [place for place in chosen if name_of(place) not in self.publishers]:
                named = ", ".join(self.publishers) or "none"
                raise KeyError(f"No publisher is set up for {'; '.join(unknown)}. The publishers are: {named}. Type `{PLACES_ANSWER}` with places that start with one, or `{PLACES_ANSWER} none` for the work item alone")
            page = self.store.files(run) / PAGE / "index.html"
            if (theirs := for_lead(chosen, self.publishers)) and not page.is_file():
                raise KeyError(f"{'; '.join(theirs)} needs a page to publish, and {page} is missing. Send the report back with a note that asks for the page, or type `{PLACES_ANSWER}` with other places")
        self._log_answer(run, "approved")
        if run.analysing:
            (self.store.files(run) / PLACES).write_text("".join(f"{place}\n" for place in chosen), encoding="utf-8")
            self.store.event(run, "placed", places=chosen, changed=bool(places.strip()))
        if "section" in step:
            self._sign_off(run, step)
        self._intervened(run, "approve", said=None if step.get("proposals") else "approve", picks=picks)
        if step.get("proposals"):
            if (found := self._proposals(run)[run.sent])["action"] == "decision":
                run.agreed.append(_agreed_as(found))
            return self._decided(run, "do")
        self._post(run, "Approved.")
        said, answer = self.store.files(run) / "answers.md", "\n\n".join(f"Q: {ask}\n\nA: {words}" for ask, words in picks)
        if answer and not (said.exists() and said.read_text(encoding="utf-8").endswith(f"{answer}\n\n")):
            self._note(run, "answers.md", answer)  # before the run moves on, so a kill between them loses nothing: features/gate_pick.md
        run.stands, run.reason = "working", ""
        self.store.event(run, "step", step=step["id"], state="done", verdict="APPROVED", **self._peak_context(run, step))
        run.step, run.phase = run.step + 1, ""
        if delivers(run) and planned(run) and unbuilt(self.tools, run):
            run.files_due = True  # it held nothing at the gate, so others can be building its files
        self.store.event(run, "approved")
        self.save(run)
        return self.advance(run)

    def targets(self, run: Run) -> list[str]:
        """The steps `send-to` can send this run back to: the ones before its gate, or any of them once delivered. None once the PR has merged."""
        if run.merged_by or run.deployed:
            return []
        end = len(run.pipeline["steps"]) if self.delivered(run) else run.step
        return list(dict.fromkeys(s["id"] for s in run.pipeline["steps"][:end] if s["kind"] != "gate" and s["id"] != "restack"))

    def ahead(self, run: Run) -> list[str]:
        """The later steps `send-to` can move this stopped run to: up to its next gate, or the first step that a pass by hand can't take."""
        found: list[str] = []
        if run.stands not in ("stop", "wait") or _on_files(run) or not self.can(run, "override") or run.merged_by or run.deployed:
            return found
        for step in run.pipeline["steps"][run.step + 1 : run.until or None]:
            if step["kind"] == "gate" or step["kind"] in ("ci", "copilot") and not run.pr:
                break
            found += [step["id"]] * (step["id"] != "restack")
            if step["kind"] not in PASSABLE:
                break
        return found

    def nameable(self, run: Run) -> list[str]:
        """The steps `send-to` can name at this stop. None for a check, or for a no to a proposal, which is your answer to it."""
        if run.check_of or at_gate(run) and run.current.get("proposals"):
            return []
        if at_gate(run):
            return list(dict.fromkeys(filter(None, [usual(run), *self.targets(run)])))
        back = [one for one in self.targets(run) if not run.current or one != run.current["id"]]
        on = [] if leaked(run) else self.ahead(run)
        if on and not back and self._says_next(run, run.current):
            return []
        return back + on

    def _says_next(self, run: Run, step: dict[str, Any]) -> bool:
        """Whether what was agreed at this step says what comes next, so no send goes past it."""
        return bool(self._talk_agreed(run, step) or step["id"] == OUTLINE and self._agreed(run, step))

    def _past(self, run: Run, to: int) -> list[dict[str, Any]]:
        """The steps a send on to this place passes, besides the one it leaves: each review before that one which would read again, then the steps between. Raises where one can't be passed, and changes nothing."""
        name, steps, work, step = f"{run.repo}/{run.key}", run.pipeline["steps"], Path(run.worktree), run.current
        before = [] if moves_branch(steps[to]) else [one for one in steps[: run.step] if one["id"] in run.reads and not moves_branch(one)]
        if before:
            now, fork = self.tools.snapshot(work), self.tools.fork_point(work, run.base)
            before = [one for one in before if self._read_state(run, one, now, fork) != "current"]
        past, look = [*before, *steps[run.step + 1 : to]], copy.deepcopy(run)
        for one in [step, *past]:
            if self._says_next(run, one):
                raise KeyError(f"{name} can't skip ahead from {one['id']}, as what was agreed there says what comes next. `workshop override {name}` takes it, once the run is there")
            try:
                self._may_pass(look, one, quiet=True)
            except (Park, *STOPS) as stop:
                if one is step:  # `accept` stops the run again, as a pass does
                    break
                raise KeyError(f"{name} can't go past {one['id']}, so nothing was done. {stop}") from stop
        return past

    def _no_way(self, run: Run, to: str, valid: list[str]) -> str:
        """Why `send-to` can't move the run to this step."""
        name, steps = f"{run.repo}/{run.key}", run.pipeline["steps"][run.step :]
        ids = [step["id"] for step in steps]
        if to in ids and steps[ids.index(to)]["kind"] != "gate" and not (run.merged_by or run.deployed):
            if gate := next((step["id"] for step in steps[: ids.index(to)] if step["kind"] == "gate" or step is run.current and at_gate(run)), ""):
                return f"{name} can't go past {gate}, which nobody has answered. `workshop approve {name}` answers it, once the run is there."
            before = steps[: ids.index(to)]
            if not run.pr and (steps[ids.index(to)]["kind"] in ("ci", "copilot") or any(step["kind"] == "draft_pr" for step in before)):
                return f"{name} has no PR, which {to} needs."
            if stuck := next((step["id"] for step in before if step["kind"] not in PASSABLE and step is not run.current), ""):
                return f"{name} can't go past {stuck}, which no pass by hand can take."
        return f"{name} can't be sent to {to}. Choose from: {', '.join(valid) or 'none'}. The step comes first, then the note."

    def send_to(self, run: Run, to: str, note: str = "", accept_hooks: bool = False) -> Run:
        """Moves a run to a step you name, back or forward. All it can refuse, it refuses before anything changes."""
        name, back, own = f"{run.repo}/{run.key}", self.targets(run), usual(run)
        gated = at_gate(run) or self.delivered(run)
        if run.check_of:
            found = stops.ways(self, run)
            raise KeyError(f"{name} checks another run, so it takes no step." + (f" Use {found}" if found else ""))
        if not gated:
            self._check(run, "retry")
            if run.current and to == run.current["id"]:
                if stops.fits(self, run, "retry") and not stops.prompted(self, run, retry=True):
                    raise KeyError(f"{name} is stopped at {to}. `workshop retry {name}` runs it again")
                use, but = stops.lead(self, run)
                raise KeyError(f"{name} is stopped at {to}. {use} {stops.ways(self, run, but=('send-to', *but))}")
        valid = list(dict.fromkeys(filter(None, [own, *back, *self.ahead(run)])))
        if to not in valid:
            raise KeyError(self._no_way(run, to, valid))
        if gated:
            if not note.strip():
                raise KeyError(f"Say what to change: `workshop send-to {name} {to} \"<note>\"`")
            return self.reject(run, note, "" if to == own else to)
        if to in back:
            return self.retry(run, note, accept_hooks=accept_hooks, to=to)
        if leaked(run):
            raise KeyError(f"{name} has a secret in its commits, so it can't be sent on. Take it out{', answer the prompt in the pane of its agent' if stops.prompted(self, run, retry=True) else ''}, then `workshop retry {name}`")
        self._check(run, "override")
        at = next(at for at, step in enumerate(run.pipeline["steps"]) if at > run.step and step["id"] == to)
        past = self._past(run, at)
        if accept_hooks and run.hooks_pending:
            self._accept_hooks(run)
        return self.accept(run, note, at, past)

    def reject(self, run: Run, note: str, to: str = "") -> Run:
        if run.current and run.current.get("rules"):
            to = to or run.current["report"]
        if run.analysing and not to and note.strip().lower().startswith(PLACES_ANSWER):  # the one typed answer at the report's gate that isn't a no
            return self.approve(run, note.strip()[len(PLACES_ANSWER):])
        if to:
            return self._send_back(run, note, to)
        step = self._at_gate(run)
        run.on_data = False
        self._log_answer(run, "rejected")
        self._intervened(run, "reject", said=None if step.get("proposals") else note)
        if step.get("proposals"):
            return self._answer(run, note)
        self._post(run, f"Rejected. {self._posted(note)}")
        self._note(run, "feedback.md", self._said(note))
        self._take_back(run, self._by())  # `_follow` logs the move, where there is one
        self.store.event(run, "rejected", note=self._spoken(note), by=self._by())
        self._lose_go(run, "was rejected and is back at work")
        run.ended(step["id"], "REJECTED")
        self._fresh_rounds(run)  # limits stop agents going round in circles, not a person giving feedback
        self._new_guidance(run)
        run.stands, run.reason = "working", ""
        try:
            if rule := no_rule(run, step):
                self._follow(run, step, rule, "REJECTED", "See the work item.")
            else:
                raise Park(f"Rejected at {step['id']}: {self._said(note)}", "gate")
        except Park as stop:
            self._park(run, str(stop), code_of(stop), yours=True)
        self.save(run)
        return self.advance(run)

    def _send_back(self, run: Run, note: str, to: str, stopped: bool = False, accept_hooks: bool = False, prompt: str = "", what: str = "retry", go: bool = True, who: str = "", settles: str | None = None) -> Run:
        """A rejection to a step you chose, at a gate or in your-review, or a retry of a stopped run to an earlier step. What the steps after it wrote is set aside, so nothing takes it as current. `who` sent it, where that isn't whoever sent the command. `settles` is as for `_intervened`."""
        who = who or self._by()
        settles = self._settles(run) if settles is None else settles
        gate = None if stopped or self.delivered(run) else self._at_gate(run)
        if gate and gate.get("proposals"):
            raise KeyError(f"{run.key}: a no to a proposal is your answer to it, so it takes no step. Say it with `workshop answer {run.repo}/{run.key}`")
        afresh = what == "rethink" and to == "tasks"  # a new plan, which the step the run stopped at may be making
        own = bool(gate and gate.get("rules") and to == gate["report"])  # the step a rule held, whichever it is
        if not afresh and not own and to not in (valid := self.targets(run)):
            raise KeyError(f"{run.key} can't be sent back to {to}. Choose from: {', '.join(valid) or 'none'}")
        at = run.step - 1 if own else run.index_of(to)
        if not stopped:
            self._log_answer(run, "rejected")
        by = gate["id"] if gate else run.current["id"] if stopped and run.current else "your-review"
        fixing = stopped and what == "retry" and to == fix_step(run)
        found = [one["id"] for one in (run.current, *self._held_reviews(run, by)) if self._report(run, one).exists()] if fixing else []  # the reviews whose findings go along, as after their own verdicts
        if stopped:
            read = work_item_copy.live(self.source_for(run), run.key)  # before anything changes, so a work item that can't be read leaves the run as it was
            if afresh:
                self._retire_agent(run)
                if run.current and run.current["kind"] == "agent" and run.phase == "prompted" and not run.resumes_at:  # a usage hold has logged its own
                    self._log_spent(run, run.current)
                self._keep_earlier(self.store.files(run) / "context.md")  # or a comment since deleted stays
            work_item_copy.save(self.store, run, read)
            self._write_work_item(run)
            if fixing:
                self._keep_guidance(run, note)
            self._let_go(run)
            self._intervened(run, what, said=note or what, who=who, settles=settles)
            if accept_hooks and run.hooks_pending:
                self._accept_hooks(run)
            self._post(run, f"Sent back to {to}. {self._posted(note)}".strip())
            self.store.event(run, "retried", note=self._spoken(note), by=who)
            self._lose_go(run, f"was sent back to {to}")
            self._rearm(run)
            self._fresh_rounds(run)
            self._new_guidance(run)
            run.work_item_changed = not afresh
        elif gate:
            self._intervened(run, "reject", said=note)
            self._post(run, f"Rejected. {self._posted(note)}")
            self.store.event(run, "rejected", note=self._spoken(note), by=self._by())
            self._lose_go(run, f"was rejected back to {to}")
            run.rounds += 1
            self._fresh_rounds(run)
            self._new_guidance(run)
        else:
            self._undeliver(run, f"Sent back to {to}. {self._posted(note)}")
        if run.current and run.current.get("rules"):  # whichever command sends it back
            from .features import diff_rules  # here, as `workshop update` loads no feature file

            diff_rules.release(run)
        if note:
            self._note(run, "feedback.md", self._said(note))
        later = [] if found else run.pipeline["steps"][at:]
        if any(s["id"] == hidden.STEP for s in later):  # the new tests may go to other paths, and the old copies would run in the next proof
            self._take_out_hidden(run)
        if any(_sorts_findings(s) for s in later):  # a new round's F1 isn't the old one, so the ledger starts over
            self._close_findings(run, f"sent back to {to}")
            self._set_aside(run, at, self.store.files(run) / FINDINGS, keep=not afresh)
        elif not found:
            self._set_aside(run, at, keep=not afresh)
        for s in later:
            run.passed.pop(s["id"], None)
        if any(s.get("again") for s in later):
            run.reviewed = run.checking = ""
            for s in later:  # one before the target keeps what it read
                run.seen_by.pop(s["id"], None)
                if not moves_branch(s):
                    run.reads.pop(s["id"], None)
            run.senders = []
        # The prompt a gate's rejection sends that step, such as revise.md for tasks, though this pipeline may have no such gate.
        rules = (s.get("then", {}).get("REJECTED", {}) for s in (*run.pipeline["steps"], blocks()["approve"]))
        run.next_prompt = prompt or next((r["prompt"] for r in rules if r.get("goto") == to and "prompt" in r), "")
        run.sent_back, run.heed_note, run.hidden_red, run.note = "", bool(note) or not afresh, [], {}
        run.hidden_rewriting, run.hidden_owed = [], False
        for one in run.pipeline["steps"] if afresh else [run.current or {}]:
            one.pop("answered", None)
        if hidden.in_pipeline(run.pipeline) and at <= run.index_of(hidden.STEP):
            run.hidden_failed_before = []  # its tests are written again at your word, so a red after this is the first
        if found:
            run.sent_back, run.senders = found[0], found
            run.next_prompt = run.current["then"]["CHANGES_NEEDED"].get("prompt") or "fix.md"
            for one in {by, *found} - ({by} if moves_branch(run.current) else set()):  # a clash fix's own review keeps the record of the pipeline's
                run.reads.pop(one, None)
        if afresh:
            if run.command_pid:
                self.tools.stop_command(run.command_pid)
            run.command_pid, run.queued_at, run.queued_prompt, run.blocked_at = 0, 0.0, "", 0.0
            run.replan, run.your_turn, run.files_due = True, False, False
            run.hold_back("")
            run.end_hold()
            run.deadline_from, run.agent_seen, run.stalled = 0.0, "", False
        run.stands, run.reason, run.step, run.phase, run.wake_at = "working", "", at, "", 0.0
        self._end_github_wait(run)
        run.sent_to(at)
        from .features import ladder  # here, as `workshop update` loads no feature file

        ladder.back(run, at, by)
        self._take_back(run, who, to, self.answered_by() if go else "note", by)
        if not go:  # features/note.md, "A note cut short can leave the run stopped"
            return run
        self.save(run)
        return self.advance(run)

    def _set_aside(self, run: Run, at: int, *more: Path, keep: bool = True) -> None:
        """Renames what the steps from `at` on wrote, earlier rounds too, to `stale-<n>.<name>`, which no prompt's or engine's glob matches."""
        folder = self.store.files(run)
        forget_lead_links(folder, self.publishers)
        nth = 1 + max((int(found[1]) for path in folder.glob("stale-*") if (found := re.match(r"stale-(\d+)\.", path.name))), default=0)
        steps = run.pipeline["steps"]
        names = [*more, *(folder / name for name in YOUR_REVIEW_FILES)]
        # A chosen agent step keeps its report, which it starts from. A reviewer starts over, and any other step writes its own again or leaves none.
        keeps = keep and steps[at]["kind"] == "agent" and not (steps[at].get("again") or _sorts_findings(steps[at]))
        for step in steps[at + keeps:]:
            report = self._report(run, step)
            names += [report, *(folder / name for name in SIDE_FILES.get(step["id"], ()))]
            if step["id"] == "write-up":
                names.append(folder / PAGE)
            if step["kind"] == "command":
                names += [report.with_suffix(".exit"), report.with_suffix(".preflight")]
            if step.get("prompt") == "ai-review.md":
                names += [folder / DEPARTURES, folder / DISPUTED]
            if step.get("prompt") == "ai-review.md" or _sorts_findings(step):
                names += [folder / name for name in _review_files(step)]
        for name in dict.fromkeys(names):
            for path in [*self._numbered(name).values(), name]:
                if path.exists():
                    path.rename(path.with_name(f"stale-{nth}.{path.name}"))

    def _is_question(self, run: Run) -> bool:
        """An agent's question: the run waits on an agent step that isn't over budget. The test answered_in_pane uses."""
        return run.stands == "wait" and not run.over_budget and run.current is not None and run.current["kind"] == "agent"

    def answer(self, run: Run, text: str, who: str = "A person", person: bool = True, replied: bool = False, where: str = "with workshop answer", guided: bool = True, settles: str | None = None) -> Run:
        """`replied` says the work item already has the reply, so the question needs no note under it. The note says `where` it was answered, never what was said, as anyone may read the work item. `settles` is as for `_intervened`."""
        step = run.current
        if run.independent and run.offered and run.stands == "wait":
            return self.close_offer(run, text)
        if run.stands not in ("wait", "stop") or step is None or step["kind"] != "agent":
            raise KeyError(f"{run.key} isn't waiting for an answer")
        if run.check_of:
            return self._check_again(run, "answer" if person else "")
        if not (person or who == "A person") and not self._open_to_a_note(run, step) and self._stops_unseen(run):
            return run
        settles = self._settles(run) if settles is None else settles
        if run.stands == "stop":
            self._lose_go(run, "was answered and is back at work")
        run.passed.pop(step["id"], None)  # or a step that starts again could pass unread
        if self._is_question(run) and not replied:
            self._post(run, f"No longer needed: answered {where}.")
        self._rearm(run)
        if person:
            self._intervened(run, "answer", said=text if who == "A person" else None, settles=settles)  # not workshop's words on your go
        asked = self._for_builder(run, run.reason)
        by = self._by() if who == "A person" else ""  # any other `who` is workshop's own words
        if by and run.plan_clash.get("asked") and run.plan_clash.get("by") != PERSON:  # one answer of the person holds, whichever came last
            run.plan_clash["by"] = by
        if by == PRINCIPAL:
            who, text = "The Principal, an agent,", self._said(text)
        if left := self._leave_edit(run):
            text = f"{text}\n\n{left}"
        self._note(run, "answers.md", f"Q: {asked}\n\nA: {text}")
        self._fresh_rounds(run)
        if guided and not who.startswith("The Operator"):
            self._new_guidance(run)
        self._ask_file(run).unlink(missing_ok=True)
        if run.current:
            run.loops.pop(f"{run.current['id']}!!", None)  # the next ask in the step is checked too
        run.stands, run.reason, run.blocked_at = "working", "", 0.0
        self.store.event(run, "answered", by=by)
        prompt = f"You asked:\n\n{asked}\n\n{who} answered:\n\n{text}\n\nIt's also in `{self.store.files(run)}/answers.md`. Carry on with the same step."
        if self.full() and not self._open_to_a_note(run, step):  # the run takes no slot until a tick finds one: the answer is in answers.md and the agent hears it then
            run.queued_at, run.queued_prompt, run.queued_question = self.clock(), prompt, settles
            self.save(run)
            return run
        return self._send_answer(run, prompt, person or who == "A person")

    def _open_to_a_note(self, run: Run, step: dict[str, Any]) -> bool:
        """Whether the agent `_send_answer` would reach is alive now. A step that starts again in a new agent has none."""
        if run.phase == "prompted":
            agent = run.step_agent or run.agent
        elif step.get("fresh"):
            return False
        else:
            agent = run.agent
        try:
            status = self.tools.agent_status(agent)
            return status != "gone" and (run.phase == "prompted" or not self._replaces(run, step, status))
        except Unanswered:  # no answer isn't a yes
            return False

    def resume_answer(self, run: Run) -> Run:
        """An answer that waited for a slot goes to the agent now."""
        prompt, run.queued_at, run.queued_prompt = run.queued_prompt, 0.0, ""
        if run.stands != "working":  # it stopped while it waited, so only the cleared mark is kept
            self.save(run)
            return run
        return self._send_answer(run, prompt)

    def _send_answer(self, run: Run, prompt: str = "", person: bool = True) -> Run:
        """The step itself keeps your answer until its agent has it, as another step can run first. Without `person`, a read-only step that has to start again is looked at first."""
        step = run.current
        step["answered"] = "\n\n".join(filter(None, [step.get("answered"), prompt]))
        agent = run.step_agent or run.agent
        menu = run.phase == "prompted" and self._at_limit_menu(run, agent)
        if menu:
            run.limit_cut["replace"] = step["id"]
        elif run.phase == "prompted" and self.prompt_up(run):  # `answered_prompt` carries on from this stop
            self._park(run, f"Agent {agent} {WAITING}. The answer it was due goes to it once you have answered there.", "question")
            self.save(run)
            return run
        self._move(run, "working")
        try:
            try:
                again = menu or run.phase != "prompted" or self.tools.agent_status(agent) == "gone"
                if not again:
                    # The answer goes in the message: auto mode trusts what it's told, not what a file says.
                    if run.talk_pane:  # the talk wrote its token over the agent's own settings
                        self.tools.close_pane(run.talk_pane)
                        run.talk_pane = ""
                        self._keep(run, step, bool(step.get("read_only")), own=agent == run.agent)
                    self._new_turn(run, agent, step["answered"])
                    step.pop("answered")
                    run.started_at = self.clock()
            except Unanswered:  # no answer isn't a failure: the step starts again once herdr answers
                again = True
            if again and (person or not self._stops_unseen(run)):
                run.phase = ""  # the step starts again, with the answer in its prompt
        except STOPS as stop:
            self._park(run, self._prompt_failed(run, step, stop), code_of(stop))
        self.save(run)
        return self.advance(run)

    def _watch_on(self, run: Run, text: str) -> Run:
        """Your retry where someone else pushed takes the PR's head as it is now, pushing a fix that hadn't gone yet, and watches its checks."""
        self._rearm(run)
        self._intervened(run, "retry", said=text or "retry")
        self._keep_guidance(run, text)
        self._fresh_rounds(run)
        run.stands, run.reason, run.blocked_at = "working", "", 0.0
        self.store.event(run, "retried", note=self._spoken(text), by=self._by())
        self._move(run, "working")
        try:
            self._look_alikes(run)
            seen = self.tools.remote_tip(Path(run.worktree), run.branch)  # read first, as a refused call takes a while
            self._take_head(run)
        except (Park, *STOPS) as stop:
            if limit := limited_by(stop):
                run.head_owed = seen
                self._wait_for_github(run, limit)
            else:
                self._park(run, str(stop), code_of(stop))
        self.save(run)
        return self.advance(run)

    def _take_head(self, run: Run) -> None:
        self._look_alikes(run)
        head, work = self.tools.checks(run.pr)[0], Path(run.worktree)
        if seen := run.head_owed:  # the wait gave others time to push
            for sha in (head, self.tools.remote_tip(work, run.branch)):
                if not self._workshops_update(run, sha, lambda found: found == seen):
                    raise Park(f"The PR's head is {sha[:7]}, which wasn't there when you retried, so {MOVED}. Nothing was pushed. Look before going on.", "changed")
        if run.phase != "pushed" and self.tools.unpushed(work, run.branch):
            self._push_ci(run, theirs=True)
        else:
            if head != self.tools.head(work):
                self._move_to(run, work, head)
            else:
                run.started_at, run.watch_until = self.clock(), 0.0
            run.phase = "pushed"
        run.head_owed = ""

    def talk(self, run: Run) -> str:
        """Opens Claude beside the stopped run, briefed on why it stopped, in a pane of its own: the run's agent pane is never borrowed. The run stays stopped, and you still answer it."""
        if run.stands not in ("stop", "wait") or run.current is None:
            raise Park(f"{run.key} hasn't stopped, so there's nothing to talk through.")
        work = Path(run.worktree) if run.worktree and Path(run.worktree).exists() and not self._hooks_in_doubt(run) else Path(run.repo_path)
        pane = self.tools.split(run.pane, work) if run.pane and self.tools.pane_alive(run.pane) else self.tools.workspace(work, f"talk-{run.key}")
        files = self.store.files(run)
        if self.tools.read_token and work == Path(run.worktree):  # a resume after a herdr restart reads the token from the local settings
            if run.agent_kind != "read":
                self._keep(run, run.current if run.current["kind"] == "agent" else self._lead_step(run), True)
            run.talk_pane = pane
            self.save(run)
        step = run.current
        report = step.get("output", f"{step['id']}.md") if step["kind"] != "gate" else run.pipeline["steps"][run.index_of(step["report"])].get("output", f"{step['report']}.md")
        self.tools.talk(pane, files, f"The workshop run {run.repo}/{run.key} stopped at its {step['id']} step: {run.reason.splitlines()[0] if run.reason else 'no reason given'}. The work item is in {files / 'work-item.md'} and the step's report in {files / report}, with the other reports beside them. Read them, then talk it through with me: what went wrong or what's being asked, and the options, with your recommendation. Don't commit, push or post anything. When we've decided, I'll answer the run from the board.")
        self._intervened(run, "talk")
        self.tools.focus(pane)
        return pane

    @stops.only_fitting
    def choices(self, run: Run) -> tuple[list[tuple[str, str, str]], str, str]:
        """What you can say at this stop: options as label, command and words, then what a typed answer means, and its command."""
        step = run.current or {}
        if run.stands == "wait" and run.found_late:
            return [], "Your answer", "answer"
        if run.stands == "wait" and run.over_budget:
            more = f", with another ${limit:.2f}" if (limit := self.budget_for(run)) else ""
            return [(f"Carry on{more}", "override", ""), ("Run the step again", "retry", "")], "Say what to change first", "retry"
        if run.stands == "wait" and step.get("kind") == "gate":
            if step.get("proposals"):
                try:
                    found = self._proposals(run)[run.sent]
                except (OSError, ValueError, IndexError) as failed:  # said in the text, as a print would draw over the board
                    return [], f"proposals.json can't be read, so drop the run: {failed}", "answer"
                go = {"create": "Create it", "close": "Close it", "comment": "Post the comment", "decision": "Remove it" if found.get("remove") else "Write it", "skip": "Fine"}[found["action"]]
                return [(go, "approve", ""), ("Skip it", "answer", "n")], step.get("change", "Say what to change"), "answer"
            data = [(DATA_WAIT, "answer", DATA_WAIT)] if step["id"] in DATA_GATES and not run.on_data else []
            change = f"Say what to change, or `{PLACES_ANSWER}` then where it goes instead" if run.analysing else step.get("change", "Say what to change")
            return [(step.get("go", "Accept it"), "approve", ""), *data], change, on_change(run)
        if run.stands == "wait" and step.get("kind") == "ci":
            return [("Push it", "approve", "")], "Say what to change", on_change(run)
        if run.stands == "wait" and run.analysing and not step:
            return [], "The publisher and its link, such as `artifact https://claude.ai/...`", "published"
        if run.stands == "wait" and run.edit_digest:
            return [], "A note for the agent, which turns the diff down", "retry"
        if stops.kind(run) in (stops.QUESTION, stops.REVIEW_QUESTION):
            return [], "Your answer", "answer"
        if self._watching_stopped(run) and moved(run):
            return [("Go on from the PR's head", "retry", "Go on from the PR's head"), ("Pass it as it is", "override", "")], "Say what you found", "retry"
        if stopped_as(run, "question") and run.reason.startswith(REVIEW_CALL):  # running it again as it is would only repeat the finding
            asked = parse(self._report(run, step).read_text(encoding="utf-8", errors="replace"))[1] if (fix := fix_step(run)) and self._report(run, step).exists() else []
            return [("Go with its recommendation", f"send-to {fix}" if any(card.picked() in card.fixes for card in asked) else "retry", "Agreed, go with your recommendation"), ("Pass it as it is", "override", "")], "Say what to do instead", "retry"
        if _at_cap(run):  # the same fix again is what failed
            return [("Rethink the approach", "rethink", ""), ("Run it again", "retry", "")], "Say what to change first", "retry"
        return [("Run it again", "retry", "")], "Say what to change first", "retry"

    def rethink(self, run: Run, note: str = "") -> Run:
        """Sends a run stopped at a review's round cap back to build, to build another way. The open findings and what was tried on them go in its prompt, as the send-back sets the reports aside. Any other run with a plan and no commit goes back to tasks."""
        if not _at_cap(run):
            return self._plan_again(run, note)
        self._check(run, "rethink")
        step = run.current
        listed = self._tried(run, step)[0] if self._report(run, step).exists() else []
        listed += [f"- {one['id']}: {one['summary']}" for one in self._held_blocking(run, step["id"])]
        (self.store.files(run) / RETHINK_OPEN).write_text("\n".join(listed) or "None is left open.", encoding="utf-8")
        return self._send_back(run, note, "build", stopped=True, prompt=RETHINK, what="rethink")

    def _plan_again(self, run: Run, note: str) -> Run:
        """At work or held, as a wrong plan is best stopped before it's built."""
        steps = run.pipeline["steps"]
        tasks = next((s for s in steps if s["id"] == "tasks"), None)
        if run.stands == "finished" or run.on_a_pr or run.merged_by or not tasks or not (run.worktree and Path(run.worktree).is_dir() and self._report(run, tasks).exists()):
            raise KeyError(f"{run.key} didn't stop at a review's round cap, and has no plan to make again")
        self._look_alikes(run)  # a tag makes the count below 0
        if self.tools.own_commits(Path(run.worktree), run.below_head or f"origin/{run.base}"):
            raise KeyError(f"{run.key} has commits and didn't stop at a review's round cap, so it can't be planned again")
        return self._send_back(run, note, "tasks", stopped=True, prompt=tasks["prompt"], what="rethink")

    def next_action(self, run: Run) -> str:
        """What a person does now, for a run that's waiting on one."""
        if run.your_turn:  # an interactive step is still running, so there's nothing to answer
            return f"It's waiting for you in herdr workspace {run.key}"
        if run.deployed == "preprod":
            return "In preprod. It lands when it reaches prod"
        if run.on_a_pr and not run.fixing:
            if run.stands == "finished":
                left = self.unpushed_left(run) if run.replying else ""
                return f"{left} Post it with prefix+shift+u in the workspace".strip()
        if self.reviewable(run):
            return "Finish with prefix+shift+u in the workspace"
        if self.delivered(run):
            return "With reviewers. Ask for review if nobody's assigned. It lands when the PR merges, and its worktree goes then"
        options, typed, _ = self.choices(run)
        said = ", ".join(filter(None, [*(label for label, _, _ in options), typed]))
        return f"a on the board to answer: {said}. d drops it" if said else "d on the board drops it"

    def facts(self, run: Run) -> dict[str, Any]:
        """Everything `explain` says about a run, as data. `explain` writes its text from this, so the two can't drift."""
        stopped = run.stands in ("stop", "wait")
        events = self.store.events(run)
        files = self.store.files(run)
        steps = run.pipeline["steps"]
        at_gate = stopped and run.current and run.current["kind"] == "gate"
        return run_fields(run) | {
            "files": {"folder": str(files), "work_item": str(files / "work-item.md"), "reports": {s["id"]: str(path) for s in steps if s["kind"] in ("agent", "command", "proof") and (path := self._report(run, s)).exists()}},
            "why": run.reason if stopped else "",
            "next": self.next_action(run) if stopped else "",
            "report": str(self._report(run, steps[run.index_of(run.current["report"])])) if at_gate else "",
            "choices": self.choices_data(run),
            "left_alone": list(run.left_alone),
            "passed_lines": [{"line": line["line"], "note": line["note"]} for line in run.passed_lines],
            "left_out": list(run.left_out),
            "own_rework": run.own_rework,
            "second_check_waits": self.check_waits(run),
            "design_note": run.noted,
            "pane": run.pane,
            "agent": run.agent,
            "step_pane": run.step_pane,
            "step_agent": run.step_agent,
            "events": [{"at": e["at"], "type": e["type"], "step": e.get("step", "")} for e in [e for e in events if e["type"] not in ("spent", "intervened", "shadow", "finding", "scored", "board_ask", "decided")][-8:]],
            "cost": figures(events),
        }

    def choices_data(self, run: Run) -> dict[str, Any]:
        """What `choices` offers, named for a reader: the commands that answer this stop. Empty where nothing is stopped."""
        if run.stands not in ("stop", "wait"):
            return {"options": [], "typed": {}}
        options, typed, command = self.choices(run)

        def named(command: str) -> dict[str, str]:
            name, _, step = command.partition(" ")
            return {"command": name} | ({"step": step} if step else {})

        return {"options": [{"label": label, **named(cmd), "words": words} for label, cmd, words in options], "typed": {"label": typed, **named(command)} if command else {}}

    def explain(self, run: Run) -> str:
        facts = self.facts(run)
        step = run.current["id"] if run.current else "finished"
        lines = [f"{run.key} on {run.repo}: {run.label} at {step}"]
        if run.stands in ("stop", "wait"):
            lines += [f"Why: {facts['why']}", f"Then: {facts['next']}"]
            if facts["report"]:
                lines.append(f"Read: {facts['report']}")
            if run.hold_reason:
                lines.append(f"On hold: {run.hold_reason}")
        elif run.cleared:
            lines.append(run.reason)
        elif run.hold_reason:
            lines.append(f"On hold: {run.hold_reason}")
        elif run.your_turn:
            lines.append(f"Your turn: it's waiting for you in herdr workspace {run.key}.")
        elif run.on_hold:
            lines.append(f"Held: {run.reason}")
        elif run.held:
            lines.append(f"Held: {run.held} The next tick after it clears carries on.")
        elif run.phase == "prompted":
            lines.append(f"Waiting for agent {run.step_agent or run.agent}. See it in herdr workspace {run.key}.")
        if facts["own_rework"]:
            lines.append(f"Rework started without your yes, as {facts['own_rework']}.")
        if facts["second_check_waits"]:
            lines.append(f"Second check: {facts['second_check_waits']}")
        lines += [f"Left alone: {line}" for line in facts["left_alone"]]
        why = {"listed": "it is on `never_holds`", "new": "that run only adds it to a class or dict", "stopped": "that run was stopped for you for an hour"}
        lines += [f"Held nothing: `{one['path']}`, shared with {one['run']}, as {why[one['why']]}." for one in facts["left_out"]]
        lines += [f"Passed by hand: {line['line']} Note: {' '.join(line['note'].split()) or 'none'}" for line in facts["passed_lines"]]
        if note := facts["design_note"]:
            from .boardview import clean  # it imports the engine, which loads this file

            lines += [f"Design note from round {note['round']}, sent back by {note['by']}:", *map(clean, note["text"].splitlines())]
        if run.pr:
            lines.append(f"PR: {run.pr}")
        lines += [f"  {e['at']} {e['type']} {e['step']}".rstrip() for e in facts["events"]]
        if cost := summary(self.store.events(run)):
            lines.append(cost)
        return "\n".join(lines)

    def _at_gate(self, run: Run) -> dict[str, Any]:
        step = run.current
        if run.stands != "wait" or step is None or step["kind"] not in ("gate", "ci"):
            raise KeyError(f"{run.key} isn't at a gate")
        return step

    def _ask_file(self, run: Run) -> Path:
        return self.store.files(run) / "ask.md"

    def _edit_file(self, run: Run) -> Path:
        return self.store.files(run) / EDIT_FILE

    def _asks(self, run: Run) -> bool:
        return self._ask_file(run).exists() or self._edit_file(run).exists()

    def _leave_edit(self, run: Run) -> str:
        from .features import protected_edit  # here, as workshop update loads no feature file

        return protected_edit.leave(self, run)
