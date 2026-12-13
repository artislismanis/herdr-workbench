"""The proof step: holds the builder to its acceptance criteria table, and gives the reviewer the evidence without the builder's verdicts."""

from typing import Any

from .engine_base import Park
from .proof import criteria, table_problems
from .review import section, with_needs_you
from .store import Run

EVIDENCE = "evidence.md"  # what the reviewer judges from: never the builder's own pass or fail
DISPUTED = "disputed.md"  # what a re-review weighs of the builder's report, without the rest of it


class Proof:
    """The part of the engine that checks the builder's table, which takes one look."""

    def _proof(self, run: Run, step: dict[str, Any]) -> None:
        self._keep_earlier(self._report(run, step))
        (self.store.files(run) / EVIDENCE).unlink(missing_ok=True)
        self._proof_done(run, step, table_problems(criteria(self._built(run))))

    def _keep_disputed(self, run: Run) -> None:
        """Copies out the findings the builder thinks are wrong."""
        kept = self.store.files(run) / DISPUTED
        kept.unlink(missing_ok=True)
        if disputed := "\n".join(section(self._built(run), "disputed")).strip():
            kept.write_text(f"## Disputed\n\n{disputed}\n", encoding="utf-8")

    def _built(self, run: Run) -> str:
        """The builder's report."""
        step = next((s for s in run.pipeline["steps"] if s["id"] == "implement"), {"id": "implement"})
        report = self._report(run, step)
        return report.read_text(encoding="utf-8", errors="replace") if report.exists() else ""

    def _proof_done(self, run: Run, step: dict[str, Any], problems: list[str]) -> None:
        report = self._report(run, step)
        verdict = "FAILED" if problems else "PASS"
        result = f"Result: {'the proof did not stand.' if problems else 'the acceptance criteria table stands.'}"
        listed = ["\n".join(f"- {problem}" for problem in problems)] if problems else []
        report.write_text("\n\n".join(["# Proof", result, *listed, f"VERDICT: {verdict}"]) + "\n", encoding="utf-8")
        rows = criteria(self._built(run)) or []
        if rows:
            table = "\n".join(f"| {row['criterion']} | {row['evidence'] or 'none given'} |" for row in rows)
            evidence = ["# Evidence", "The builder's acceptance criteria and the evidence it gave for each. Judge each one yourself.", f"| Criterion | Evidence |\n|---|---|\n{table}"]
            (self.store.files(run) / EVIDENCE).write_text("\n\n".join(evidence) + "\n", encoding="utf-8")
        self.store.event(run, "proof", unverified=sum(row["status"] == "unverified" for row in rows))
        self.store.event(run, "step", step=step["id"], state="done", verdict=verdict)
        if not problems:
            run.step += 1
        elif rule := step.get("then", {}).get("FAILED"):
            self._follow(run, step, rule, verdict, f"See {report}.")
        else:
            raise Park(f"{step['id']} failed. See {report}.")

    def _unverified(self, run: Run) -> list[str]:
        """A line for each criterion the builder couldn't check."""
        return [f"- Unverified: {row['criterion']}" for row in criteria(self._built(run)) or [] if row["status"] == "unverified"]

    def _say_unverified(self, run: Run, step: dict[str, Any]) -> None:
        """Adds what nobody checked to the review you're shown. It sends nothing back."""
        report = self._report(run, step)
        if step.get("prompt") != "ai-review.md" or not report.exists():
            return
        text = report.read_text(encoding="utf-8", errors="replace")
        said = section(text, "needs you")
        if added := [line for line in self._unverified(run) if line not in said]:
            report.write_text(with_needs_you(text, added), encoding="utf-8")
