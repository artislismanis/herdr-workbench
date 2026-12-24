"""No third fix on a theory that has failed twice. Each fix states its premise, and after two failed ones that match, the next first runs a diagnostic that has to support a different one."""

import re
from pathlib import Path
from typing import Any

from .engine_base import CHECK_MODEL, CHECK_ROOM, CHECK_TIMEOUT, Park, STOPS, own_tests
from .pipeline import contract_text
from .store import Run

FIXES = ("fix-qa.md", "fix-ci.md", "fix.md", "fix-finding-test.md")  # the prompts that fix a failing check on a theory of why
PREMISE = "premise.md"
PREMISE_LINE = re.compile(r"^PREMISE:[ \t]*(\S.*?)[ \t]*$", re.MULTILINE)
DIAGNOSTIC = re.compile(r"^## Diagnostic[ \t]*$", re.MULTILINE)
JUDGE_LINE = re.compile(r"(SAME|DIFFERENT|SUPPORTED|UNSUPPORTED) \| (\S.*)")
SHOWN = 4000  # characters of the diagnostic's output in the report you're stopped with


def _premise_of(text: str) -> tuple[str, str]:
    """The premise a premise.md states, and what's under its `## Diagnostic`. Output quoted there may hold a PREMISE line of its own, so the one above wins."""
    parts = DIAGNOSTIC.split(text, maxsplit=1)
    stated = PREMISE_LINE.findall(parts[0]) or PREMISE_LINE.findall(parts[-1])
    return stated[-1] if stated else "", parts[1].strip() if len(parts) > 1 else ""


class Premise:
    """The part of the engine that keeps a loop of fixes from repeating a failed premise."""

    def _is_fix(self, run: Run, step: dict[str, Any], prompt: str, sender: str) -> bool:
        """A person's rejection at a gate sends work back too, and that's guidance, not a failed check."""
        if step.get("read_only") or prompt not in FIXES:
            return False
        return not sender or run.pipeline["steps"][run.index_of(sender)]["kind"] != "gate"

    def _fixing(self, run: Run, step: dict[str, Any]) -> bool:
        """Whether the round its agent was last prompted for is a fix attempt."""
        prompt, sender = (run.prompted_with[:2] + ["", ""])[:2]
        return self._is_fix(run, step, prompt or step.get("prompt", ""), sender)

    def _premise_file(self, run: Run) -> Path:
        return self.store.files(run) / PREMISE

    def _stated(self, run: Run) -> tuple[str, str]:
        path = self._premise_file(run)
        return _premise_of(path.read_text(encoding="utf-8", errors="replace") if path.exists() else "")

    def _held_back(self, run: Run, step: dict[str, Any]) -> None:
        """A step owing a diagnostic starts as that same fix round again, or a retry would send its own prompt and try blind."""
        if run.diagnosis.get(step["id"]) == "asked":
            run.next_prompt, run.sent_back = run.premise_round

    def _before_fix(self, run: Run, step: dict[str, Any], fix: str) -> str:
        """What a fix attempt is prompted with: its fix prompt, or only a diagnostic where the last two failed on one premise."""
        self._premise_file(run).unlink(missing_ok=True)  # the last round's says nothing about this one
        key, failed = step["id"], run.premises.get(step["id"], [])
        if run.diagnosis.get(key) != "asked":
            if key in run.diagnosis or len(failed) < 2 or not self._same_premise(run, step, failed[-2]["premise"], failed[-1]["premise"]):
                return fix
            run.diagnosis[key], run.premise_base, run.premise_round = "asked", [], [run.next_prompt, run.sent_back]
        held = self.store.files(run) / f"held-{key}.md"  # for once the diagnostic holds
        held.write_text(fix.strip() + "\n", encoding="utf-8")
        if not run.premise_base:  # not retaken on a rule's retry, which would hide an edit made before it
            work = Path(run.worktree)
            run.premise_base = [self.tools.head(work), self.tools.snapshot(work)]
        senders = self._senders(run)
        where = " and ".join(f"`{self._report(run, one)}`" for one in senders) if senders else f"the reports in `{self.store.files(run)}`"
        text = contract_text("premise-reset.md")
        for mark, value in {"{first}": failed[-2]["premise"], "{second}": failed[-1]["premise"]}.items():
            text = text.replace(mark, value or "(none given)")
        return text.replace("{where}", where).replace("{run}", str(self.store.files(run))).replace("{own-tests}", own_tests(run.commands))

    def _same_premise(self, run: Run, step: dict[str, Any], first: str, second: str) -> bool:
        """Anything but a clear DIFFERENT is a match, as a wrong match costs one diagnostic and a wrong difference a blind try."""
        same = not (first and second) or self._judge(run, step, "same-premise.md", first=first, second=second)[0] != "DIFFERENT"
        self.store.event(run, "premise_compared", step=step["id"], same=same)
        return same

    def _judge(self, run: Run, step: dict[str, Any], name: str, **fills: str) -> tuple[str, str]:
        """A call of its own, so no agent judges its own premise. Gives its word and reason, or an empty word."""
        try:
            # Not prompt_text: a prompt folder in the repo mustn't decide how its premises are judged.
            reply = self.tools.claude(contract_text(name).format(**fills), CHECK_MODEL, [], user_settings_only=True, timeout=CHECK_TIMEOUT, tags={"repo": run.repo, "ticket": run.key, "step": step["id"]})
            self.store.event(run, "spent", step=step["id"], check=True, **{k: v for k, v in reply.items() if k != "result"})
            found = [match for line in reply["result"].splitlines() if (match := JUDGE_LINE.fullmatch(line.strip()))]
        except (*STOPS, TypeError, AttributeError) as failed:
            self.store.event(run, "check_failed", reason=f"premise check: {failed}")
            return "", f"The judge's call failed: {failed}"
        return (found[0][1], found[0][2]) if len(found) == 1 else ("", "The judge gave no clear answer.")

    def _diagnosed(self, run: Run, step: dict[str, Any]) -> bool:
        """A diagnostic round writes no report, so its premise.md shows its turn ended."""
        path = self._premise_file(run)
        return run.diagnosis.get(step["id"]) == "asked" and path.exists() and path.stat().st_mtime >= run.started_at

    def _check_premise(self, run: Run, step: dict[str, Any]) -> bool:
        """Looked at before any fix lands. A supported premise sends the same agent on to fix it, in the same round. Anything else stops the run."""
        key = step["id"]
        if run.diagnosis.get(key) != "asked" or not self._fixing(run, step):
            return False
        work, report = Path(run.worktree), self._report(run, step)
        premise, output = self._stated(run)
        first, second = [attempt["premise"] or "(none given)" for attempt in run.premises[key][-2:]]
        base, run.premise_base = run.premise_base, []
        supported = False
        if not output:
            reason = "It wrote no `## Diagnostic` with the command and its output."
        elif not premise:
            reason = "It stated no new `PREMISE:`."
        elif [self.tools.head(work), self.tools.snapshot(work)] != base:
            reason = "It changed files, when it was only to diagnose."
        else:
            word, reason = self._judge(run, step, "check-premise.md", first=first, second=second, premise=premise, output=output[-CHECK_ROOM:])
            supported = word == "SUPPORTED"
        self.store.event(run, "premise_checked", step=key, supported=supported, reason=reason)
        if supported:
            run.diagnosis[key] = "passed"
            report.unlink(missing_ok=True)  # only the fix's own report ends the round
            run.started_at = self.clock()
            held = self.store.files(run) / f"held-{key}.md"
            self._new_turn(run, run.step_agent or run.agent, f"Workshop checked your premise against the output and it holds. Fix it on that premise, following `{held}`, and write `{report}`.")
            return True
        if len(output) > SHOWN:  # the command is at the start, and the failure at the end
            output = f"{output[:500]}\n[cut]\n{output[500 - SHOWN:]}"
        report.write_text(
            f"## Needs you\n\nTwo fixes failed on these premises:\n\n1. {first}\n2. {second}\n\nThe new premise: {premise or '(none given)'}\n\nWhy it wasn't accepted: {reason}\n\nThe diagnostic:\n\n{output or '(none)'}\n",
            encoding="utf-8",
        )
        run.phase = ""
        if not run.reviewing:
            self._let_go_of_step(run)
        raise Park(f"{key}'s fixes failed twice on one premise, and its diagnostic didn't support a different one. See {report}.", "rounds")

    def _record_attempt(self, run: Run, step: dict[str, Any]) -> None:
        """A finished fix, which counts as failed until the check that sent it passes."""
        if not self._fixing(run, step):
            return
        path, key = self._premise_file(run), step["id"]
        run.premises.setdefault(key, []).append({"sender": " ".join(run.sent_by((run.prompted_with[1:2] or [""])[0])), "premise": self._stated(run)[0]})
        if path.exists():
            earlier = len(list(path.parent.glob(f"premise-{key}-*.md")))
            path.rename(path.with_name(f"premise-{key}-{earlier + 1}.md"))

    def _check_passed(self, run: Run, step_id: str) -> None:
        """The fixes this step sent back for worked, so they no longer count as failed."""
        def left(attempt: dict[str, str]) -> list[dict[str, str]]:
            """An attempt that two steps sent back for counts until both have passed."""
            others = " ".join(name for name in attempt["sender"].split() if name != step_id)
            return [attempt | {"sender": others}] if others or not attempt["sender"] else []

        run.premises = {key: [kept for a in attempts for kept in left(a)] for key, attempts in run.premises.items()}

    def _new_guidance(self, run: Run) -> None:
        """A person's words are a new premise, so the loop starts again."""
        step = run.current
        if step and run.diagnosis.get(step["id"]) == "asked":
            self._held_back(run, step)
            run.phase = ""  # its agent was told only to diagnose, so it's prompted again, with the fix
        run.premises, run.diagnosis, run.premise_base = {}, {}, []
