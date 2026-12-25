"""Writes the prompt a step's round gets, from the checkout's prompts, as Engine._prompt_agent does.
Usage: render.py [--pr <link>] <step> <run folder> <base commit> [run branch] [pipeline]
       render.py --again <since> <now> <step> <run folder> <base commit> [run branch] [pipeline]
The second is a later round's, which judges <since> to <now>. The run folder holds the earlier rounds' reports.
--pr <link> renders a CI fix's, a run on the PR at that link: it may not push, and it gets no closing contract."""

import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import pack  # noqa: E402
from workshop.engine_base import NOTHING_QUEUED, PACKED, commit_rules, estimating, own_tests, pack_note, step_prompt  # noqa: E402
from workshop.pipeline import expand, load, prompt_text, standards, write_standards  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tools import Tools  # noqa: E402

PIPELINES = {"interview-work-item-requirements": "prepare", "interview-work-item": "prepare-medium"}  # the steps the ticket pipeline has none of


def render(name: str, run: Path, since: str, branch: str = "main", pipeline: str | dict = "", fixing: bool = False, **gathered) -> str:
    """`gathered` takes `packed`, the file name of the run's review pack, among the rest."""
    return filled("prompt", {}, name, run, since, branch, pipeline, fixing, **gathered)


def render_again(name: str, run: Path, base: str, since: str, now: str, branch: str = "main", pipeline: str | dict = "", packed: str = "") -> str:
    """A later round's, from the step's `again` prompt: `since` is what the last round judged, and `now` what this one does."""
    return filled("again", {"{since}": since, "{now}": now}, name, run, base, branch, pipeline, packed=packed)


def rounds(run: Path, name: str) -> int:
    """How many earlier rounds left a report in a run folder, under the names the engine gives them."""
    return sum(bool(re.fullmatch(rf"{re.escape(name)}-\d+\.md", path.name)) for path in run.glob(f"{name}-*.md"))


def filled(prompt: str, marks: dict[str, str], name: str, run: Path, base: str, branch: str, pipeline: str | dict, fixing: bool = False,
           values: dict[str, str] | None = None, notes: str = "", told: str = "", records: str = "", packed: str = "") -> str:
    """`pipeline` is a shipped one's name or one already built. `values` fills the marks only a run has, such as `{pr}`.
    `notes`, `told` and `records` are what the engine gathers from a run's state."""
    with tempfile.TemporaryDirectory() as empty:
        # Your own pipelines, prompts and workflow.md would otherwise be what gets tested.
        kept = dict(os.environ)
        os.environ.update({variable: empty for variable in ("WORKSHOP_PIPELINES", "WORKSHOP_PROMPTS", "WORKSHOP_REPOS")})
        try:
            loaded = pipeline if isinstance(pipeline, dict) else load(pipeline or PIPELINES.get(name, "ticket"))
            # security is in the profile table's cells and no pipeline, so it's taken as steps.toml has it.
            step = next((step for step in loaded["steps"] if step["id"] == name), None) or expand({"steps": [name]}, name)["steps"][0]
            work_item = Run(repo="", key="", repo_path="", base="main", pipeline=loaded, branch=branch, fixing=fixing)
            fills = {"{commits}": commit_rules(work_item, step), "{from}": base, "{run}": str(run), "{standards}": str(run / "standards.md"), "{rubric}": str(run / "rubric.md"),
                     "{out}": str(run / step.get("output", f"{name}.md")), "{queued}": NOTHING_QUEUED if step.get("queues") else "",
                     "{named-test}": "", "{own-tests}": own_tests({}), **(values or {}), **marks}
            # As for an empty queue, and a source with no sizes to agree.
            sizes = estimating([]) if step.get("queues") and "section" in step else ""
            if packed and step[prompt] in PACKED:
                records += pack_note(str(run / packed))
            text = step_prompt(work_item, step, prompt_text(step[prompt], parts=step.get("parts")), fills, notes=sizes + notes, tests="", told=told, after=records)
        finally:
            os.environ.clear()
            os.environ.update(kept)
    return text.strip() + "\n"


if __name__ == "__main__":
    args = sys.argv[1:]
    link = ""
    if args[0] == "--pr":
        _, link, *args = args
    since = now = ""
    if args[0] == "--again":
        since, now, *args = args[1:]
    name, folder, base, *rest = args
    run = Path(folder)
    packed = ""
    if name in ("ai-review", "security") and Path(".git").exists():  # a walk case has no repo
        # The checkout the script is run in, as the engine packs the run's worktree.
        work, tools = Path.cwd(), Tools()
        before, after = (tools.tree_id(work, ref) for ref in ((since, now) if since else (base, tools.snapshot(work))))
        packed = f"pack-{before[:12]}-{after[:12]}.txt"
        (run / packed).write_text(pack.build(work, before, after), encoding="utf-8")
    text = render_again(name, run, base, since, now, *rest, packed=packed) if since else render(name, run, base, *rest, fixing=bool(link), values={"{pr}": link} if link else None, packed=packed)
    if str(run / "standards.md") in text:  # workshop's default, as the eval's repo has none of its own
        write_standards(run / "standards.md", *standards("", None, "", lambda *_: None))
    number = rounds(run, name) + 1 if since else 1
    (run / f"prompt-{name}-{number}.md").write_text(text, encoding="utf-8")
