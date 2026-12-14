"""Writes the prompt a step's first round gets, from the checkout's prompts, as Engine._prompt_agent does.
Usage: render.py <step> <run folder> <base commit> [run branch] [pipeline]"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import commit_rules  # noqa: E402
from workshop.pipeline import contract_text, load, prompt_text, standards, write_standards  # noqa: E402
from workshop.store import Run  # noqa: E402


def render(name: str, run: Path, since: str, branch: str = "main", pipeline: str = "ticket") -> str:
    with tempfile.TemporaryDirectory() as empty:
        # Your own pipelines, prompts and workflow.md would otherwise be what gets tested.
        kept = dict(os.environ)
        os.environ.update({variable: empty for variable in ("WORKSHOP_PIPELINES", "WORKSHOP_PROMPTS", "WORKSHOP_REPOS")})
        try:
            step = next(step for step in load(pipeline)["steps"] if step["id"] == name)
            text = prompt_text(step["prompt"]) + contract_text("decision.md" if step.get("read_only") else "asking.md")
        finally:
            os.environ.clear()
            os.environ.update(kept)
    ticket = Run(repo="", key="", repo_path="", base="main", pipeline={}, branch=branch)
    for mark, value in {"{commits}": commit_rules(ticket, step), "{from}": since, "{run}": str(run), "{standards}": str(run / "standards.md")}.items():
        text = text.replace(mark, value)
    return text.strip() + "\n"


if __name__ == "__main__":
    name, folder, since, *rest = sys.argv[1:]
    run = Path(folder)
    text = render(name, run, since, *rest)
    if str(run / "standards.md") in text:  # workshop's default, as the eval's repo has none of its own
        write_standards(run / "standards.md", *standards("", None, "", lambda *_: None))
    (run / f"prompt-{name}-1.md").write_text(text, encoding="utf-8")
