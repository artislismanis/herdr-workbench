"""Reviews: of other people's PRs, your review of a delivery and its handover, replies to comments, and the shadow verdict."""

import json
from pathlib import Path
from typing import Any

from . import app_evidence, autoapprove, causes, hidden, shadow
from .engine_base import MERGE_HEADS, MERGES, MERGING, PR_BODY, Park, SECOND_CHECK, SECOND_VERDICTS, STOPS, _review_files, _risk_line, commit_key, hidden_notes, last_verdict, second_verdicts, verdict_key
from .engine_landing import unpushed_line
from .pipeline import approvals_source, is_security as _is_security
from .review import as_notes, check_verdict, finding_blocks, findings, load_notes, load_replies, place, read_agent_file, review_report, risk_view, section, verdicts
from .said import PERSON
from .store import Run
from .tools import LOCAL_SETTINGS, sets_checks


BLOCKS = ("blocking", "needs you")  # the kinds of finding that no clean verdict holds


def blocking_ids(report: str) -> list[str]:
    return [f["id"] for f in findings(report) or [] if f["kind"] in BLOCKS]


class Reviews:
    """The part of the engine that handles reviews and replies."""

    def _catch_up(self, run: Run, reviewed: str) -> None:
        """Moves the review checkout to the PR's head. Only what the last review left there, so nothing of yours goes."""
        work = Path(run.worktree)
        if self.tools.tracked_changes(work) or self.tools.head(work) != reviewed:
            raise Park(f"{work} has changed since the last review, so it can't follow the PR. Put it back, or remove it and the run.")
        self._park_look_alikes(run)
        self.tools.follow_pr(work, run.branch, run.base)
        if self.tools.head(work) == reviewed:
            raise Park(f"{run.key} has no new commits since the last review.")
        # After a force-push the old commit says nothing about what changed, so it's a full review again.
        run.reviewed = reviewed if self.tools.contains(work, reviewed) else ""

    def claim(self, run: Run) -> Run:
        """Your go on showing this review as yours."""
        if not run.reviewing:
            raise KeyError(f"{run.key} isn't a review")
        if not run.claimed:
            self.source_for(run).claim(run.key)
            run.claimed = True
            self.store.event(run, "claimed_review")
            self.save(run)
        return run

    def watch(self, run: Run) -> Run:
        """Tells you once when someone gets to a PR you're reviewing silently. The draft stays for you to drop or post."""
        try:
            new = [seen for seen in self.source_for(run).activity(run.key, run.begun) if seen not in run.noticed]
            if new:
                run.noticed += new
                self.store.event(run, "noticed", what=new)
                self.save(run)
                self.tools.notify(f"Workshop: {run.key} moved on", "; ".join(new))
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=str(failed))
        return run

    def review(self, run: Run, fresh: bool = False) -> str:
        """Opens the change in hunk with the reviewer's notes on it."""
        if not run.pr and run.stands not in ("stop", "wait"):  # a stopped run's card opens its diff
            raise KeyError(f"{run.key} has no PR to review yet")
        self._look_alikes(run)
        work, kept = Path(run.worktree), self.store.files(run)
        if self.tools.review_open(work) and not fresh:  # reloading would drop what's been added since
            return "Already open in hunk."
        # A PR shows what GitHub shows: against where it branched, not against wherever its base has got to.
        files = self.tools.open_review(run.pane, work, self.tools.fork_point(work, run.base), fresh)
        self.tools.point_review(work, run.step_pane or run.pane)  # your comments go to whoever answers for the change
        written = []
        for name, mark in (("notes.json", ""), ("security-notes.json", "security: ")):
            notes = kept / name
            if not notes.exists() and not run.on_a_pr:  # a re-review that stopped leaves only the earlier rounds'. A PR's could be posted again.
                notes = max(self._numbered(notes).items(), default=(0, notes))[1]
            written += [n | {"note": n["note"] if str(n["note"]).startswith(mark) else f"{mark}{n['note']}"} for n in load_notes(notes)]
        cleaned = self._cleaned(run.worktree or run.tidied_from, {i: n["note"] for i, n in enumerate(written)})
        placed, outside = place([n | {"note": cleaned[i]} for i, n in enumerate(written)], files)
        self.tools.replace_notes(work, placed)
        if run.on_a_pr:
            self.tools.load_threads(work)
        self.store.event(run, "review", notes=len(placed), outside=len(outside))
        lines = [f"Loaded {len(placed)} note(s) into hunk. Full report: {self._last_report(run)}"]
        return "\n".join(lines + [f"  {n['file']}:{n['line']} {n['note']}" for n in outside])

    def reviewer_report(self, run: Run) -> tuple[str, str]:
        """The report of a second AI review or a second check, or why it gives no verdict: features/second_check.md. A verdict comes from no other read."""
        report = self._report(run, run.pipeline["steps"][-1])
        text = report.read_text(encoding="utf-8", errors="replace") if report.exists() else ""
        if run.judged_at or run.landed:  # the verdict is taken, and its checkout can be gone
            moved = run.judged_at and (not report.exists() or report.lstat().st_ctime_ns != run.judged_at)
            why = "it changed after the verdict was taken." if moved else ""
        else:
            why = self._late_change(run, report) if report.exists() else ""
        return "" if why else text, why

    def _late_change(self, run: Run, report: Path) -> str:
        """Why a report, already read, gives no verdict, or nothing: features/second_check.md."""
        if report.parent.is_symlink() or report.is_symlink():
            return "it or its folder is a link."
        if report.parent.lstat().st_ino != run.folder_ino:
            return "its folder isn't the one the run started with."
        changed = report.lstat().st_ctime if report.exists() else 0.0  # before the transcripts, which take time to read
        if not (ended := self.tools.turn_end(Path(run.worktree), self.store.files(run), run.begun)):  # not `started_at`, which moves on once a turn's cost is logged
            return "the end of its agent's turn can't be read."
        return "it changed after its agent ended the turn." if changed > ended else ""

    def _suite(self, run: Run) -> str:
        """What a second AI review is told to run: less where CI passed on the very files it reads."""
        full = "Run the test files that cover the change yourself." if run.commands.get("touched") else "Run the repo's own checks yourself."
        if not run.pr or run.baseline:
            return full
        try:
            head, checks = self.tools.checks(run.pr)
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=f"CI before the second AI review: {failed}")
            return full
        tests = [c for c in checks if c["name"] == "test"]
        if head != run.read_head or not tests or not all(c["state"] == "SUCCESS" and c["link"] for c in tests):
            return full
        links = " and ".join(c["link"] for c in tests)
        return f"CI passed on `{head}`, the commit you're reading: {links}. Don't run the repo's checks or its full test suite. Name that CI run under \"What you checked\". Still run the tests the diff touches, and whatever a suspected fault needs."

    def _finish_independent(self, run: Run) -> None:
        """A clean verdict is offered for merge at the commit the reviewer read. A blocking one waits for the tick to start a reply run. Nothing here approves or merges."""
        if run.check_of:
            self._finish_check(run)
            return
        report = self._report(run, run.pipeline["steps"][-1])
        stamp = report.lstat().st_ctime_ns if report.exists() else 0  # ahead of the read, so a later write shows
        text, why = self.reviewer_report(run)
        if why:
            run.step, run.phase = 0, ""  # a retry runs the review afresh, which sets this report aside
            raise Park(f"{report} gave no valid verdict: {why}", "report")
        found, said = findings(text), (verdicts(text) or [""])[-1]
        if found is None or not run.read_head:
            raise Park(f"{report} has no readable `## Findings` section, so its verdict isn't acted on.", "report")
        blocking = blocking_ids(text)
        if said != "PASS" and not blocking:
            raise Park(f"{report} says {said or 'nothing'} with no blocking finding.", "report")
        run.judged_at = stamp
        late = bool(blocking) and self._pr_merged(run)
        ends = {"outcome": "reviewed"} if blocking and not late else {}  # the run itself ends once its checkout is let go
        self.store.event(run, "independent_verdict", verdict="CHANGES_NEEDED" if blocking else "PASS", blocking=blocking, head=run.read_head, **ends)
        self._release(run)
        if late:
            self.card_late(run, text)
            return
        if blocking:
            run.conclude("reviewed", "The second AI review asked for changes.")
            self.save(run)
            return
        notes = [f"{f['id']}: {f['summary']}" for f in found if f["kind"] not in BLOCKS]
        folder = self.store.files(run)
        (folder / MERGES).write_text(f"{run.pr}\n", encoding="utf-8")
        (folder / MERGE_HEADS).write_text(json.dumps({run.pr: run.read_head}, indent=2), encoding="utf-8")
        run.offered = True
        self.ask_again(run, "\n".join([
            f"Ask: Approve and merge {run.pr} at {run.read_head[:7]}?",
            f"Why now: A second AI review read {run.read_head[:7]} and found nothing blocking.",
            f"Why now: {'Notes: ' + '; '.join(notes) + '.' if notes else 'It has no notes.'} A push after that ends this offer.",
            f"Option 1: Approve and merge it at {run.read_head[:7]}.",
            "Option 2: Leave it unmerged, and say what to change.",
            "Recommendation: 1, as the review is clean.",
        ]), "gate")

    def _pr_merged(self, run: Run) -> bool:
        """A failed read says no, so nothing ends on it."""
        try:
            return bool(self.tools.pr_state(run.pr)["state"] == "MERGED")
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=f"reading whether {run.pr} merged: {failed}")
            return False

    def end_if_merged(self, run: Run) -> Run:
        """Ends a second AI review whose PR has merged. One that found something blocking, or owes a verdict, goes to you instead."""
        # A go that waits on this run's offer closes the offer itself, once it has said how the merge went.
        if not run.ends_on_merge or self.store.read(MERGING).get(run.pr, {}).get("run") == f"{run.repo}/{run.key}" or not self._pr_merged(run):
            return run
        try:
            if run.stands == "working" and self._mid_turn(run):
                return run  # its report is read once the turn ends
            run.queued_at, run.queued_prompt, run.wake_at = 0.0, "", 0.0
            report = self._report(run, run.pipeline["steps"][-1])
            text, why = "", ""
            if report.exists():
                if report.stat().st_mtime_ns not in run.old_reports:
                    text, why = self.reviewer_report(run)
            elif kept := [path for _, path in sorted(self._numbered(report).items()) if path.stat().st_mtime_ns not in run.old_reports]:
                report, why = kept[-1], "workshop set it aside and no new one came."
            blocking = blocking_ids(text)
            # `folder_ino` is noted as an agent gets work. One that got some and gave no verdict is never silent.
            if not why and not blocking and not verdicts(text) and run.folder_ino:
                why = "its reviewer gave none."
            if not why and not blocking and verdicts(text)[-1:] != ["CHANGES_NEEDED"]:
                self._end_with_pr(run, "merged")
                for name in (MERGES, MERGE_HEADS):
                    (self.store.files(run) / name).unlink(missing_ok=True)
                return run
            self._let_go(run, keep=False)
            self._end_wait(run)
            self._end_github_wait(run)
            run.blocked_at, run.phase = 0.0, ""
            self._release(run)
            if why:
                self.store.event(run, "check_failed", reason=f"{report} gave no valid verdict: {why}")
            else:
                self.store.event(run, "independent_verdict", verdict="CHANGES_NEEDED", blocking=blocking, head=run.read_head)
            self.card_late(run, text, why, report)
        except STOPS as failed:  # the next tick tries again
            self.store.event(run, "check_failed", reason=str(failed))
        return run

    def _mid_turn(self, run: Run) -> bool:
        status = self.tools.agent_status(run.step_agent or run.agent)
        return status in ("working", "blocked") or self._in_background(run, run.pipeline["steps"][-1], status)

    def card_late(self, run: Run, text: str, why: str = "", report: Path | None = None) -> None:
        """Puts what a second AI review found to you, or `why` it gives no verdict, as no reply run can start on a merged PR."""
        report = report or self._report(run, run.pipeline["steps"][-1])
        blocking = blocking_ids(text)
        found = [f"{f['id']}: {f['summary']}" for f in findings(text) or [] if f["id"] in blocking]
        run.reopen()
        run.offered, run.found_late = True, True
        self.ask_again(run, "\n".join([
            f"Ask: {run.pr} merged, and its review gives no verdict. Will you check it?" if why else f"Ask: {run.pr} merged with a fault its review found. Will you fix it?",
            f"Why now: No verdict, as {why}" if why else f"Why now: {'; '.join(found) or 'The review asks for changes'}.",
            f"Why now: {f'The full report is in {report}. ' if report.exists() else ''}No reply can start on a merged PR.",
            "Option 1: Yes. You read what merged, as workshop can't judge it." if why else "Option 1: Yes. You open a work item for the fix, as workshop opens none.",
            "Option 2: No. The code stays as it merged.",
            "Recommendation: 1, as no review stands behind the merge." if why else "Recommendation: 1, as the review calls it blocking.",
        ]), "question")

    def _finish_check(self, run: Run) -> None:
        """Writes what the second check said into the folder of the run it read, and records it, as only that lands the PR. The tick sends a not safe back."""
        from .features import blocking_lines, second_check  # here, as `workshop update` loads no feature file

        step = run.pipeline["steps"][-1]
        report = self._report(run, step)
        text, late = self.reviewer_report(run)
        said, untested = check_verdict(text), "\n".join(section(text, "not tested")).strip()
        weighed = said == "NOT_SAFE" and blocking_lines.asked(self, run, step)  # a SAFE with a blocking finding stays unclear
        lacks = blocking_lines.lacking(text) if weighed else {}
        text = as_notes(text, lacks) if lacks else text  # never in the report itself, as one that changed gives no verdict
        found, blocks_of = findings(text) or [], finding_blocks(text)
        blocking = {f["id"]: blocks_of[f["id"]] for f in found if f["kind"] in BLOCKS}
        safe = said == "SAFE" or bool(weighed and found and all(f["kind"] == "note" for f in found))
        why = "" if said else "it needs one verdict line outside code, and a `## Findings` section that holds findings alone."
        if safe and (not untested or blocking):
            why = "a SAFE needs nothing blocking, no `needs you` and a `## Not tested` section."
        why = late or why  # a refused report has no words, so what they lack says nothing
        if run.read_head != run.start:  # moved before the agent was first prompted
            why = "its checkout had moved to another commit."
        if why:
            run.step, run.phase = 0, ""  # the stop is at the check's step, where retry, answer and pass apply
            raise Park(f"{report} gave no valid verdict: {why}", "report")
        if lacks:
            self.store.event(run, "downgraded", step=step["id"], ids=list(lacks), delivery=run.check_of)
        fault = "" if safe else "\n\n".join(blocking.values()) or "\n".join(section(text, "findings")).strip()
        delivery = self.store.load(run.repo, run.check_of) if self.store.exists(run.repo, run.check_of) else None
        if delivery and delivery.begun <= run.begun:
            verdict = "safe" if safe else "not safe"
            faults = f"## Findings\n\n{fault}\n\n" if fault else ""
            if lacks:
                faults += "## Turned into notes\n\n" + "\n\n".join(blocks_of[id] for id in lacks) + "\n\n"
            notes = "\n".join(self._cleaned(run.worktree, {f["id"]: f["summary"] for f in found if f["id"] in lacks}).values())
            (self.store.files(delivery) / SECOND_CHECK).write_text(f"Verdict: {verdict}\nCommit: {run.start}\n\n{faults}## Not tested\n\n{untested or 'The check did not say.'}\n", encoding="utf-8")
            # In one write with the verdict, as the tick can merge on that.
            said_of = {"url": delivery.pr, "head": run.start, "verdict": verdict, "findings": fault} | second_check.kept_notes(last_verdict(self.store, delivery), notes)
            records = second_verdicts(self.store) | {verdict_key(delivery): said_of, commit_key(run.start): {"verdict": verdict}}
            if safe:  # lifts an earlier not safe of this commit, under any PR
                del records[commit_key(run.start)]
            self.store.write(SECOND_VERDICTS, records)
        self.store.event(run, "independent_verdict", verdict="PASS" if safe else "CHANGES_NEEDED", blocking=list(blocking), head=run.start, delivery=run.check_of, outcome="reviewed")
        self._release(run)
        run.conclude("reviewed", f"The second check said {'safe' if safe else 'not safe'}.")
        self.save(run)
        if lacks and delivery and delivery.begun <= run.begun:
            second_check.list_notes(self, delivery)

    def _check_again(self, run: Run, what: str = "") -> Run:
        """Ends a stopped check, so the tick starts a new one in a fresh checkout. `what` is what a person did to it."""
        if what:
            self._intervened(run, what)
        if self.store.exists(run.repo, run.check_of):
            delivery = self.store.load(run.repo, run.check_of)
            delivery.check_tried = ""
            self.save(delivery)
        return self._drop(run, "A stopped check never carries on, so a new one starts.", person=False)

    def _scope(self, run: Run) -> str:
        """What a second check is told to read: the lines added since the last one, or the whole change."""
        work, last = Path(run.worktree), last_verdict(self.store, self.store.load(run.repo, run.check_of))
        checked = last.get("head", "")
        tree = self.tools.since_checked(work, run.base, checked) if checked not in ("", run.start) else ""  # from the commit itself, the diff is empty
        read = (
            f"An earlier check read `{last['head']}`. Read only the lines added since: `git diff {tree} HEAD`, which leaves out what came in from `{run.base}`."
            if tree
            else f"The change is `git diff {self.tools.fork_point(work, run.base)} HEAD`."
        )
        return f"{read}\n\nThat check found the faults below. Say whether each still holds.\n\n{last['findings']}" if last.get("findings") else read

    def forget_offer(self, run: Run) -> None:
        for name in ("ask.md", MERGES, MERGE_HEADS):
            (self.store.files(run) / name).unlink(missing_ok=True)

    def close_offer(self, run: Run, text: str) -> Run:
        """The merge was settled, or ended unmerged. This run has nothing else to do, so its reviewer is not asked again."""
        self.forget_offer(run)
        run.reason, run.blocked_at = "", 0.0
        self.store.event(run, "answered", **run.conclude("reviewed", "You settled what the second AI review asked."))
        self.save(run)
        if "Not merged" in text:
            self.tools.notify(f"Workshop: {run.key} wasn't merged", f"{run.pr} was not merged. {text}")
        return run

    def your_review(self, run: Run) -> None:
        """Your look at a delivery counts once each time it's handed to you, however often you reopen it."""
        if self.delivered(run) and not run.self_reviewed:
            self._intervened(run, "your-review")
            run.self_reviewed = True
            self.save(run)

    def posted(self, run: Run) -> None:
        run.posted = run.reviewed
        self.store.event(run, "posted", **run.conclude())
        self.save(run)

    def leave(self, run: Run) -> None:
        """It went out, so nothing of the run's own is needed whatever the verdict. New commits get a fresh checkout on the next review."""
        if not run.worktree:
            return
        work, other = Path(run.worktree), self._sharing(run)
        if other and other.pane:  # hunk sends to the last agent it saw here. Ahead of the closes, as this can be running in a pane that goes
            self.tools.point_review(work, other.pane)
        self._release(run, self.tools.head(work))

    def push_fixes(self, run: Run) -> None:
        """Your go on what review changed: what's committed, and anything left over, reaches the PR."""
        if not self.delivered(run):
            raise KeyError(f"{run.key} has no open PR to push to")
        self._look_alikes(run)
        work = Path(run.worktree)
        self._commit(run, work, f"{run.key}: Address review comments")
        self._push(run, work)
        self.store.event(run, "pushed")
        from .features import protected_edit  # here, as `workshop update` loads no feature file

        protected_edit.list_files(self, run)
        self.your_review(run)

    def ready(self, run: Run) -> Run:
        """Your go on a finished draft: any fixes go first, then the PR opens to reviewers."""
        if not self.reviewable(run):
            raise KeyError(f"{run.key} has no draft PR to mark ready")
        self.push_fixes(run)
        self.tools.mark_ready(Path(run.worktree), run.pr)
        run.opened = True
        self.store.event(run, "ready")
        self._post(run, "Marked ready for review.")
        return self.land(run)

    def _split_quote(self, text: str) -> tuple[str, str]:
        """A quote at the top, and what follows it."""
        lines = text.split("\n")
        count = next((i for i, line in enumerate(lines) if not line.startswith(">")), len(lines))
        return "\n".join(lines[:count]), "\n".join(lines[count:]).lstrip()

    def _marked(self, text: str) -> str:
        """The mark goes on our words: in front of a quote it stops being a quote."""
        quote, words = self._split_quote(text)
        return f"{quote}\n\n{self.mark}{words}" if quote else self.mark + words

    def replies(self, run: Run) -> list[dict[str, Any]]:
        """The agent's draft replies. It writes this file by hand, so a bad one means none, not a stop."""
        return load_replies(self.store.files(run) / "replies.json")

    def _level(self, run: Run) -> bool:
        """Whether a reply starts from a worktree that holds only what GitHub has, so all it ends with is its own."""
        work = Path(run.worktree)
        try:
            return not self.tools.changes(work) and self.tools.head(work) == self.tools.remote_tip(work, run.branch)
        except STOPS:
            return False

    def _reply_waits(self, run: Run) -> str:
        """Why a reply's fixes wait for your go, or nothing on a draft, which is yours alone."""
        if not run.began_level:
            return "The worktree wasn't known to be clean and level with GitHub when the run began."
        pr = self.tools.pr_state(run.pr, fresh=True)
        return "" if pr["state"] == "OPEN" and pr["isDraft"] else "The PR isn't a draft."

    def _push_reply(self, run: Run, work: Path) -> None:
        """Pushes a reply's fixes before it ends, where nothing has them wait for your go. Always a plain push, so git refuses one that would lose a commit."""
        run.push_waits = ""
        self._park_look_alikes(run)  # ahead of the count below, which a tag makes 0
        try:
            changed = bool(self.tools.changes(work) or self.tools.unpushed(work, run.branch))
        except STOPS:  # not known, which must not read as none
            changed = True
        try:
            if not changed or (waits := self._reply_waits(run)):
                run.push_waits = waits if changed else ""
                try:
                    self._note_commits(run, work, [])
                except STOPS as failed:
                    self.store.event(run, "check_failed", reason=str(failed))
                return
            if self.tools.merging(work):  # committing now would stage the conflict markers
                raise Park("A merge is still in progress", "changed")
            self._commit(run, work, f"Address review comments on {run.key.removeprefix('reply-')}")
            if self._fix_checks(run, work) or self.tools.branch_secrets(work, run.base):
                run.push_waits = "They change check config, or a commit looks like it holds a secret."
                return
            self._hold_reply_approvals(run)
            if waits := self._reply_waits(run):  # again, as the commit's hooks can take minutes
                run.push_waits = waits
                return
            self.tools.push(work, run.branch)
            self.store.event(run, "pushed", commit=(head := self.tools.head(work)))  # ahead of the read back, as a retry has nothing left to log
            if (tip := self.tools.remote_tip(work, run.branch)) != head:
                raise Park(f"GitHub has {tip[:7] or 'no such branch'}, not {head[:7]}", "changed")
        except (Park, *STOPS) as failed:
            raise Park(f"The fixes in {work} may not be on GitHub: {str(failed).rstrip('.')}. Settle that there, then run workshop retry {run.repo}/{run.key}.", "changed") from failed
        from .features import protected_edit  # here, as `workshop update` loads no feature file

        protected_edit.list_files(self, run)

    def _hold_reply_approvals(self, run: Run) -> None:
        """Under the delivery's key where there is one, as the layers above sit on it."""
        owner = next((r.key for r in self.store.all() if r.repo == run.repo and r.pr == run.pr and not r.on_a_pr and not r.landed), run.key)
        self._hold_approvals(run.repo, owner, run.pr)

    def send_replies(self, run: Run) -> Run:
        """Your go: fixes first, so a reply that says fixed is true when it lands. Sent ones are recorded, so a retry doesn't repeat them."""
        if not run.replying or run.stands != "finished":
            raise KeyError(f"{run.key} has no replies waiting")
        self._look_alikes(run)  # or the count below is 0, and a reply says fixed for a commit that never left
        work = Path(run.worktree)
        self._commit(run, work, f"Address review comments on {run.key.removeprefix('reply-')}")
        if self.tools.unpushed(work, run.branch):
            self._hold_reply_approvals(run)
            self.tools.push(work, run.branch)
            self.store.event(run, "pushed", commit=self.tools.head(work))
        run.left_unpushed = 0
        from .features import protected_edit  # here, as `workshop update` loads no feature file

        if (text := read_agent_file(body := self.store.files(run) / PR_BODY)) is not None:
            self.tools.edit_pr_body(work, run.pr, protected_edit.with_files(self, run, text))
            self.store.event(run, "pr_body_updated")
            self._keep_earlier(body)  # sent once, so a retry or a later round doesn't send it again
        else:
            protected_edit.list_files(self, run)
        source = self.source_for(run)
        fix = self.tools.head(work)[:7]
        for reply in self.replies(run)[run.sent:]:
            source.reply(run.key, reply["comment"], self._marked(reply["reply"]) + (f"\n\nFixed in {fix}." if reply.get("fixed") else ""))
            run.sent += 1
            self.save(run)
        run.replied = True
        self.store.event(run, "replied", replies=run.sent, **run.conclude())
        self.save(run)
        try:
            self.tools.rerequest(Path(run.repo_path), run.pr.rsplit("/", 1)[-1])
            self.store.event(run, "rerequested")
        except STOPS as failed:  # the replies are out either way, and the board offers it
            self.store.event(run, "rerequest_failed", reason=str(failed))
        return run

    def handover(self, run: Run, events: list[dict[str, Any]] | None = None) -> str:
        """What the last report to write one tells the person taking over. The board passes the events it holds, as reading the log again on each redraw is slow."""
        said: list[str] = []
        for step in reversed(run.pipeline["steps"]):
            report = self._report(run, step)
            if step["kind"] == "agent" and report.exists() and (said := section(report.read_text(encoding="utf-8", errors="replace"), "handover")):
                break
        if run.replying and run.left_unpushed:
            said = [f"- When it ended: {unpushed_line(run.left_unpushed, run.branch)} {run.push_waits} prefix+shift+u pushes what's left with the replies.", *said]
        from .features import pre_existing  # here, as feature files are imported late
        from .features.big_diff import flag

        said = [*said, *(f"- {line}" for line in [flag(run)] if line)]
        said = [*said, *self._security_handover(run)]
        said = [*said, *(f"- {line}" for lines in run.left_red.values() for line in lines)]
        events = self.store.events(run) if events is None else events
        said = [*said, *(f"- {line}" for line in pre_existing.handover(self, run, events))]
        # From what workshop saw, as an agent's report can leave it out.
        if self.unread_fix([run], events):
            said = [*said, "- An agent worked on a conflict, and no `ai-review` of this run has passed since."]
        if restored := next((e for e in reversed(events) if e["type"] == "settings_restored"), None):
            said = [*said, f"- {LOCAL_SETTINGS} changed during the run, so workshop put its own back. The changed one: {restored['copy'] or 'deleted'}"]
        said = [*said, *(f"- {note}" for note in hidden_notes(events))]
        files = self.store.files(run)
        if hidden.in_pipeline(run.pipeline) and (tasks := files / "tasks.md").exists():
            said = [*said, *(f"- {line}" for line in hidden.changes(files / hidden.FOLDER, tasks.read_text(encoding="utf-8", errors="replace")))]
        said = [*said, *self._unverified(run, events)]  # a passed run shows you this, not the review's Needs you
        said = [*said, *self._shown_in_app(run)]
        # This round's only, and never its verdict: seeing that would colour yours, and the two are compared.
        rated = next((e for e in reversed(events) if e["type"] in ("claimed", "rework") or e["type"] == "shadow" and e["step"] == "handover"), None)
        if rated and rated.get("percentile") is not None:  # none until there are enough past runs
            said = [*said, _risk_line(rated)]
        if found := next((e for e in reversed(events) if e["type"] == "committed"), None):
            labels = (("rules", "Sets rules"), ("checks", "Changes checks"), ("held", "Not committed, looks like a secret"), ("secrets", "In the branch's commits, looks like a secret"))
            said += [f"- {label}: {', '.join(found[name])}" for name, label in labels if found.get(name)]
        return "\n".join(said)

    def unread_fix(self, runs: list[Run], events: list[dict[str, Any]]) -> bool:
        """Whether an agent worked on a conflict in these runs, and no `ai-review` has passed since. A fix or a reply reviews only its own commits, so its pass reads only its own work."""
        keys = {r.key for r in runs}
        whole = {r.key for r in runs if not (r.replying or r.fixing)}
        unread: set[str] = set()
        for e in events:
            if e["type"] != "step" or e["key"] not in keys:
                continue
            if e.get("conflict") or e["step"] in ("restack", "fix-conflict"):
                unread.add(e["key"])
            elif e["step"] == "ai-review" and e.get("verdict") == "PASS":
                unread = set() if e["key"] in whole else unread - {e["key"]}
        return bool(unread)

    def _shown_in_app(self, run: Run) -> list[str]:
        """Where the evidence step's captures are, and each criterion it had nothing to see for."""
        step = next((s for s in run.pipeline["steps"] if s["id"] == app_evidence.STEP), None)
        if not step or not (report := self._report(run, step)).exists():
            return []
        captures, wanted = self.store.files(run) / app_evidence.CAPTURES, self._criteria(run)
        unseen = app_evidence.not_visible(report.read_text(encoding="utf-8", errors="replace"))
        return [f"- Captures from the app: {app_evidence.tally(captures)} in {captures}", *(f"- Not visible in the app: {wanted[n - 1]}" for n in unseen if 0 < n <= len(wanted))]

    def _security_handover(self, run: Run) -> list[str]:
        """What security found and sent nothing back for. It writes no `## Handover`, as only one report's is shown."""
        from .features import pre_existing  # here, as feature files are imported late

        found = []
        for step in run.pipeline["steps"]:
            report = self._report(run, step)
            if _is_security(step) and report.exists():
                listed = review_report(report.read_text(encoding="utf-8", errors="replace"))["findings"] or []
                said = {"pre-existing": "pre-existing (candidate follow-up)", "note": "note"}
                filed = pre_existing.work_items(self, run, step)
                found += [f"- security {f['id']} {filed.get(f['id']) if f['kind'] == 'pre-existing' and f['id'] in filed else said[f['kind']]}: {f['summary']}" for f in listed if f["kind"] in said]
        return found

    def _source_kind(self, run: Run) -> str:
        """The sweep that filed the work item, from the log, as a work item's text can be edited to claim one."""
        for e in self.store.history():
            if e["type"] == "created" and e["repo"] == run.repo and e.get("work_item") == run.key and e["key"].startswith("sweep-"):
                return e["key"].removeprefix("sweep-").rpartition("-")[0]
        return "ticket"

    def _size(self, run: Run) -> str:
        return self.store.sized(run.repo, run.key)

    def _auto_approves(self, run: Run, verdict: str) -> str:
        """The source, where workshop marks this draft ready for you: the first handover of a claim, in cell `S-low` with size and risk you chose at prepare, passed by its own verdict, with no red check left by `ci`, with nothing in the branch that looks like a secret, and in the whole run no restack conflict given to an agent, no clash fix at `ci`, no rework and no warning that an agent changed its settings or reached the hidden tests, from a source you switched on that is eligible now."""
        if verdict != "passes" or run.on_a_pr or run.clashes or run.left_red:  # an agent wrote code to get past a conflict
            return ""
        events = self.store.events(run)
        claimed = max((n for n, e in enumerate(events) if e["type"] == "claimed"), default=0)
        profiled = next((e for e in reversed(events) if e["type"] == "profiled"), {})
        judged = profiled.get("sized_by") == profiled.get("rated_by") == "prepare" and self.store.judged(run.repo, run.key)
        handovers = [e for e in events[claimed:] if e["type"] == "shadow" and e["step"] == "handover"]
        found = next((e for e in reversed(events) if e["type"] == "committed"), {})
        warned = any(e["type"] in ("settings_restored", "rework") or e["type"] == "hidden_touched" and e["reached"] for e in events)
        source = self._source_kind(run)
        if profiled.get("cell") != "S-low" or not judged or len(handovers) != 1 or warned or found.get("secrets") or found.get("held") or source not in self.auto_approve_for(run):
            return ""
        return "" if autoapprove.eligibility(self.store.history(), run.repo, source, self.clock())[2] else source

    def _auto_ready(self, run: Run, source: str) -> bool:
        """Marks the draft ready in place of your review. It never merges. Where GitHub refuses, the draft comes to you as usual."""
        try:
            self.tools.mark_ready(Path(run.worktree), run.pr)
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=f"auto-approve: {failed}")
            return False
        run.opened, run.handed_at = True, 0.0  # no your-review of yours to cost
        self.store.event(run, "auto_approved", source=source, pr=run.pr)
        self.save(run)
        self._post(run, "Marked ready for review, as auto-approve passed it.")
        self._notify(run, "ready", f"{run.pr} Workshop marked it ready for review for you, as {source} is eligible for auto-approve.")
        return True

    def _shadow(self, run: Run, step: str) -> str:
        """Logs what an automatic approval would decide here, and gives the verdict, or nothing where the check failed. A failure never stops the run."""
        try:
            source, size = self._source_kind(run), self._size(run)
            if step != "handover":
                verdict, why = shadow.at_gate(source)
                self.store.event(run, "shadow", step=step, verdict=verdict, why=why, source=source, size=size)
                return verdict
            work = Path(run.worktree)
            files = self.tools.changed_lines(work, run.base)
            policy = shadow.load_policy(approvals_source(Path(run.repo_path), run.repo))  # the main checkout's, never the run's own
            policy = policy.with_checks([path for path in self.tools.check_changes(work, run.base) if not sets_checks(path)])  # sectioned files, which a path can't judge
            past = shadow.past_scores(self.store.history(), run.repo, run.key)
            score = shadow.score(files, policy)
            percentile = shadow.percentile(score, past)
            report = next((self._report(run, s) for s in run.pipeline["steps"] if s["id"] == "ai-review"), None)
            reviewer = risk_view(report.read_text(encoding="utf-8", errors="replace")) if report and report.exists() else None
            verdict, why = shadow.decide(policy, files, percentile, source, reviewer, size)
            self.store.event(
                run, "shadow", step=step, verdict=verdict, why=why, source=source, size=size, score=score, percentile=percentile, past=len(past), files=len(files),
                lines=sum((added or 0) + (deleted or 0) for _, added, deleted in files), never_auto=[path for path, _, _ in files if policy.never_auto(path)], reviewer=reviewer, head=self.tools.head(work),
            )
            return verdict
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=f"shadow verdict: {failed}")
            return ""

    def rework(self, run: Run) -> Run:
        """The plan you agreed in your-review is built, checked and reviewed again before the draft comes back to you."""
        plan = self.store.files(run) / "rework.md"
        if not self.delivered(run) or not plan.exists() or "build" not in [s["id"] for s in run.pipeline["steps"]]:
            return run
        try:
            self._undeliver(run, "Building the changes agreed in your-review.")
        except STOPS as failed:  # such as a PR merged or closed since: the tick goes on to check_work_items, which lands it
            self.store.event(run, "check_failed", reason=f"rework: {failed}")
            return run
        kept = self.store.files(run) / "rework-plan.md"
        self._keep_earlier(kept)
        plan.rename(kept)
        for name in ("notes.json", *(_review_files(s)[0] for s in run.pipeline["steps"] if _is_security(s))):
            notes = self.store.files(run) / name
            self._keep_earlier(notes)
            notes.write_text("[]\n", encoding="utf-8")  # you've kept or dropped them in hunk, so the next review mustn't bring them back
        from .features import ladder  # here, as `workshop update` loads no feature file

        run.stands, run.reason, run.step, run.phase = "working", "", run.index_of("build"), ""
        ladder.back(run, run.step, "your-review")
        self._take_back(run, PERSON, "build", self.answered_by(), "your-review")
        run.next_prompt, run.sent_back = "rework.md", ""
        self.save(run)
        return self.advance(run)

    def cause(self, run: Run, words: str) -> None:
        """The causes you chose for your latest your-review send-back that has none yet. It adds to the log only, so a send-back never waits on it."""
        sent = self.store.events(run)
        if sum(e["type"] == "rework" for e in sent) <= sum(e["type"] == "send_back_cause" and e["source"] == "your-review" for e in sent):
            raise KeyError(f"{run.key} has no send-back from your review that lacks a cause")
        self.store.event(run, "send_back_cause", source="your-review", causes=causes.chosen(words) or ["other"])

    def _cost_your_review(self, run: Run) -> None:
        if not run.handed_at:
            return
        spent = self.tools.spent(Path(run.worktree), run.handed_at, self.clock())
        run.handed_at = 0.0
        if spent["turns"]:
            self.store.event(run, "spent", step="your-review", **spent)

    def _undeliver(self, run: Run, said: str) -> None:
        """A delivery goes back into the pipeline on your word in your-review."""
        self._end_review(run.repo, run.pr, run)
        self._cost_your_review(run)
        self._end_github_wait(run)
        self._lose_go(run, "went back to work after your-review")
        if run.opened:  # back to a draft, so reviewers wait and the result comes back to you before it reopens
            self.tools.mark_draft(Path(run.worktree), run.pr)
            run.opened = False
        self.your_review(run)  # it came out of your review, however you opened it
        self._fresh_rounds(run)
        self._forget_tests(run)
        self._new_guidance(run)
        run.loops["rework#"] = run.loops.get("rework#", 0) + 1
        run.reworked = True
        run.send_backs, run.note = {}, {}
        run.rounds += 1
        self.store.event(run, "rework")
        self._post(run, said)
        self._move(run, "working")
