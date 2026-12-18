"""Writes the prompt a step's round gets, from the checkout's prompts, as Engine._prompt_agent does.
Usage: render.py [--pr] <step> <run folder> <base commit> [run branch] [pipeline]
       render.py --again <since> <now> <step> <run folder> <base commit> [run branch] [pipeline]
The second is a later round's, which judges <since> to <now>. The run folder holds the earlier rounds' reports.
--pr renders a CI fix's, a run on a PR: it may not push, and it gets no closing contract."""

import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import NOTHING_QUEUED, closing, commit_rules, estimating  # noqa: E402
from workshop.pipeline import contract_text, expand, load, prompt_text, standards, write_standards  # noqa: E402
from workshop.store import Run  # noqa: E402

PIPELINES = {"requirements": "prepare", "grill-plan": "prepare-medium"}  # the steps the ticket pipeline has none of


def render(name: str, run: Path, since: str, branch: str = "main", pipeline: str = "", fixing: bool = False) -> str:
    return filled("prompt", {}, name, run, since, branch, pipeline, fixing)


def render_again(name: str, run: Path, base: str, since: str, now: str, branch: str = "main", pipeline: str = "") -> str:
    """A later round's, from the step's `again` prompt: `since` is what the last round judged, and `now` what this one does."""
    return filled("again", {"{since}": since, "{now}": now}, name, run, base, branch, pipeline)


def rounds(run: Path, name: str) -> int:
    """How many earlier rounds left a report in a run folder, under the names the engine gives them."""
    return sum(bool(re.fullmatch(rf"{re.escape(name)}-\d+\.md", path.name)) for path in run.glob(f"{name}-*.md"))


def filled(prompt: str, marks: dict[str, str], name: str, run: Path, base: str, branch: str, pipeline: str, fixing: bool = False) -> str:
    ticket = Run(repo="", key="", repo_path="", base="main", pipeline={}, branch=branch, fixing=fixing)
    with tempfile.TemporaryDirectory() as empty:
        # Your own pipelines, prompts and workflow.md would otherwise be what gets tested.
        kept = dict(os.environ)
        os.environ.update({variable: empty for variable in ("WORKSHOP_PIPELINES", "WORKSHOP_PROMPTS", "WORKSHOP_REPOS")})
        try:
            # security is in the profile table's cells and no pipeline, so it's taken as steps.toml has it.
            step = next((step for step in load(pipeline or PIPELINES.get(name, "ticket"))["steps"] if step["id"] == name), None) or expand({"steps": [name]}, name)["steps"][0]
            extra = "" if ticket.on_a_pr else closing(step)
            # As for an empty queue, and a source with no sizes to agree.
            text = prompt_text(step[prompt]) + (contract_text(extra) if extra else "") + (estimating([]) if step.get("queues") and "section" in step else "")
        finally:
            os.environ.clear()
            os.environ.update(kept)
    for mark, value in {"{commits}": commit_rules(ticket, step), "{from}": base, "{run}": str(run), "{standards}": str(run / "standards.md"), "{out}": str(run / f"{name}.md"), "{queued}": NOTHING_QUEUED if step.get("queues") else "", "{tests}": "", **marks}.items():
        text = text.replace(mark, value)
    return text.strip() + "\n"


if __name__ == "__main__":
    args = sys.argv[1:]
    fixing = args[0] == "--pr"
    args = args[fixing:]
    since = now = ""
    if args[0] == "--again":
        since, now, *args = args[1:]
    name, folder, base, *rest = args
    run = Path(folder)
    text = render_again(name, run, base, since, now, *rest) if since else render(name, run, base, *rest, fixing=fixing)
    if str(run / "standards.md") in text:  # workshop's default, as the eval's repo has none of its own
        write_standards(run / "standards.md", *standards("", None, "", lambda *_: None))
    number = rounds(run, name) + 1 if since else 1
    (run / f"prompt-{name}-{number}.md").write_text(text, encoding="utf-8")
