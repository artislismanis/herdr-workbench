"""Writes the prompt a first ai-review gets, from the live ai-review.md, as Engine._prompt_agent does for
a read-only step. Usage: render.py <run folder> <base commit>"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workshop.pipeline import contract_text, prompt_text  # noqa: E402


def render(run: Path, since: str) -> str:
    with tempfile.TemporaryDirectory() as empty:
        # Your own prompts and workflow.md would otherwise be what gets tested.
        kept = dict(os.environ)
        os.environ.update({name: empty for name in ("WORKSHOP_PIPELINES", "WORKSHOP_PROMPTS", "WORKSHOP_REPOS")})
        try:
            text = prompt_text("ai-review.md") + contract_text("decision.md")
        finally:
            os.environ.clear()
            os.environ.update(kept)
    for mark, value in {"{from}": since, "{run}": str(run)}.items():
        text = text.replace(mark, value)
    return text.strip() + "\n"


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    (folder / "prompt-ai-review-1.md").write_text(render(folder, sys.argv[2]), encoding="utf-8")
