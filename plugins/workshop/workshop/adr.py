"""A repo's glossary and ADRs, which it opts into with `decisions = true`: the shape a talk proposes them in, writing the agreed ones, and what later steps are told.

Not the standing decisions of workflow.md, which review.py and learn.py handle.
"""

import re
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from .sources import ORIGINAL_LINE, PREPARED, WorkItem

GLOSSARY = "docs/GLOSSARY.md"
ADRS = "docs/adr"
AGREED = "adrs.json"  # in workshop's state: what each work item's design talk was given a yes to
MAX_LINES = 25  # the talk is asked for about 20
FIELDS = ("Context", "Decision", "Alternatives", "Consequences")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
ENTRY = re.compile(r"- \*\*([^*]+)\*\*: \S.*")
OPENING = re.compile(r"^[ \t]*```(?:glossary|adr)\b", re.MULTILINE)
BLOCK = re.compile(r"^```(glossary|adr)\b[ \t]*(.*?)[ \t]*\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)
PROPOSALS = re.compile(r"^(?:### |h3\. )Glossary and ADRs[ \t]*$", re.MULTILINE)  # TALK's heading, as GitHub and Jira hold it
SIGN_OFF = re.compile(r"^(?:VERDICT|QUEUE|PR|OWNS|ESTIMATE|HANDOFF):")  # the sign-off acts on these, wherever they are in the report

TALK = f"""

This repo keeps a glossary in `{GLOSSARY}` and short architecture decision records (ADRs) in `{ADRS}/`. Read what's there before your first question, or your draft. Before you play the summary back, propose any new or changed glossary terms, and one ADR for each decision that will outlive this work item. Proposing none is fine. They're part of what they say yes to, so put them in your playback or draft, and leave out any they decline.

Write the agreed ones into your report under a `### Glossary and ADRs` heading, after the summary, as fenced blocks in exactly this shape. A block opened with three backticks and `glossary` holds one line for each term:

```glossary
- **Term**: what it means, in a sentence or two
```

One block for each ADR, opened with `adr` and a short name in lower case with hyphens, such as `adr keep-state-in-files`. Workshop numbers the file.

```adr short-name
# What was decided, as a title
Paths: the files, folders ending in `/`, or globs it applies to, separated by commas
Context: why it came up
Decision: what was chosen
Alternatives: what was dropped, and why
Consequences: what follows from it
```

Keep each ADR to about 20 lines, with no other heading in it. Leave the heading and blocks out where there's nothing."""


def _check_adr(slug: str, body: str) -> None:
    if not SLUG.fullmatch(slug):
        raise ValueError(f"an ADR is named {slug!r}, and its name is lower case words with hyphens, such as keep-state-in-files")
    lines = [line for line in body.splitlines() if line.strip()]
    if len(lines) > MAX_LINES:
        raise ValueError(f"the ADR {slug} has {len(lines)} lines, and about 20 is the most")
    if not lines or not re.fullmatch(r"# \S.*", lines[0]):
        raise ValueError(f"the ADR {slug} doesn't start with a `# title` line")
    if any(line.startswith("#") for line in lines[1:]):
        raise ValueError(f"the ADR {slug} has a heading besides its title")
    if len(lines) < 2 or not paths_of(lines[1]):
        raise ValueError(f"the ADR {slug} has no `Paths:` line under its title")
    parts = re.split(rf"^({'|'.join(FIELDS)}):", body, flags=re.MULTILINE)
    said = {field for field, text in zip(parts[1::2], parts[2::2]) if text.strip()}
    if missing := next((field for field in FIELDS if field not in said), ""):
        raise ValueError(f"the ADR {slug} has no {missing}: line with text")


def proposed(report: str) -> tuple[dict[str, str], dict[str, str]]:
    """The glossary entries by term and the ADRs by name that a report proposes, or a ValueError saying what's wrong with them."""
    report = report.replace("\r\n", "\n")
    blocks = BLOCK.findall(report)
    if len(blocks) != len(OPENING.findall(report)):
        raise ValueError("a glossary or adr block isn't closed, or its fence is indented")
    terms: dict[str, str] = {}
    adrs: dict[str, str] = {}
    for kind, name, body in blocks:
        if acted := next((line for line in body.splitlines() if SIGN_OFF.match(line)), ""):
            raise ValueError(f"the line {acted!r} is in a {kind} block, and the sign-off would act on it")
        if kind == "adr":
            _check_adr(name, body)
            if name in adrs:
                raise ValueError(f"two ADRs are named {name}")
            adrs[name] = body.strip() + "\n"
            continue
        for line in (line.rstrip() for line in body.splitlines() if line.strip()):
            if not (entry := ENTRY.fullmatch(line)):
                raise ValueError(f"the glossary line {line!r} isn't `- **Term**: what it means`")
            if entry[1].casefold() in terms:
                raise ValueError(f"the glossary has {entry[1]} twice")
            terms[entry[1].casefold()] = line
    return terms, adrs


def entries(glossary: str) -> dict[str, str]:
    """A glossary file's entry lines by term."""
    return {found[1].casefold(): line.rstrip() for line in glossary.splitlines() if (found := ENTRY.fullmatch(line.rstrip()))}


def agreed(report: str, glossary: str) -> dict[str, Any]:
    """What to keep of a signed-off report: its proposals, and each changed term's line as the talk saw it. Empty where it proposed nothing."""
    terms, adrs = proposed(report)
    if not terms and not adrs:
        return {}
    now = entries(glossary)
    return {"terms": terms, "adrs": adrs, "was": {term: now[term] for term in terms if term in now}}


def write(work: Path, record: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Writes the agreed text into the checkout: the glossary, and new files directly under docs/adr. Returns the files that hold it, and what was left for a person or the builder to settle."""
    # Checked again, as the record is a file on disk.
    terms, adrs = record["terms"], record["adrs"]
    for name, body in adrs.items():
        _check_adr(name, body)
    if not all(ENTRY.fullmatch(line) and "\n" not in line for line in terms.values()):
        raise ValueError("a glossary entry isn't in the agreed shape")
    glossary, folder = work / GLOSSARY, work / ADRS
    if linked := next((path for path in (work / "docs", folder, glossary) if path.is_symlink()), None):
        raise ValueError(f"{linked.relative_to(work)} is a link, so writing through it could leave the repo's docs")
    written, left = [], []
    if terms:
        lines = glossary.read_text(encoding="utf-8").splitlines() if glossary.exists() else ["# Glossary", ""]
        at = {found[1].casefold(): place for place, line in enumerate(lines) if (found := ENTRY.fullmatch(line.rstrip()))}
        for term, line in terms.items():
            if term not in at:
                lines.append(line)
            elif lines[at[term]].rstrip() in (line, record["was"].get(term)):
                lines[at[term]] = line
            else:
                left.append(f"`{GLOSSARY}` has changed since the talk, so this agreed entry isn't in it: `{line}`. Reconcile the two, and say so under `## Departures`.")
        glossary.parent.mkdir(exist_ok=True)
        glossary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        written.append(GLOSSARY)
    for name, body in adrs.items():
        folder.mkdir(parents=True, exist_ok=True)
        numbered = [(int(found[1]), found[2], path) for path in folder.iterdir() if (found := re.fullmatch(r"(\d+)-(.+)\.md", path.name))]
        if there := next((path for _, slug, path in numbered if slug == name), None):
            if there.read_text(encoding="utf-8", errors="replace") != body:
                left.append(f"`{ADRS}/{there.name}` is already there and differs from the agreed ADR {name}. Reconcile the two, and say so under `## Departures`.")
            continue
        path = folder / f"{max((number for number, _, _ in numbered), default=0) + 1:04}-{name}.md"
        with path.open("x", encoding="utf-8") as out:
            out.write(body)
        written.append(f"{ADRS}/{path.name}")
    return written, left


def agreed_on(work_item: WorkItem) -> bool:
    """Whether the work item's own Design section holds agreed text. A part work item and a later work item carry another's design outside theirs."""
    parts = ORIGINAL_LINE.split(work_item.body.replace("\r\n", "\n"), maxsplit=1)
    if len(parts) != 2:
        return False
    split = PREPARED.split(parts[0])
    design = next((text for name, text in zip(split[2::3], split[3::3]) if name == "Design"), "")
    # Jira may cut a long section short, and then only the attachment has the blocks.
    return bool(PROPOSALS.search(design) or ("in the attachment design.md" in design and OPENING.search(work_item.design_file)))


# What the builder is told where the talk ran but its saved copy isn't here, once a person has let the build go on.
UNSAVED = f"\n\nWorkshop has no saved copy of the glossary and ADRs agreed for this work item, so write them yourself from the `glossary` and `adr` blocks in the work item's design: each term as its line in `{GLOSSARY}`, and each ADR as `{ADRS}/NNNN-<its name>.md` with the next free number. Change no other ADR, and list what you wrote under `## Departures`."


def builder_note(written: list[str], left: list[str]) -> str:
    """What the builder is told, so it neither writes the design's blocks again nor drops them."""
    note = f"\n\nThe work item's design may hold `glossary` and `adr` blocks. Workshop alone turns those into `{GLOSSARY}` and files under `{ADRS}/`, in the PR of the work item whose talk agreed them, so don't copy them into files yourself."
    if written:
        note += f" It has committed this work item's in {', '.join(f'`{path}`' for path in written)}: keep them as agreed, unless a review finding says otherwise."
    return "\n\n".join([note, *left])


def paths_of(line: str) -> list[str]:
    found = re.match(r"Paths:(.*)", line)
    return [path for part in found[1].split(",") if (path := part.strip().strip("`"))] if found else []


def index(files: dict[str, str], changed: list[str] | None = None) -> list[str]:
    """A line for each ADR: its file, title and paths. With the change's files given, only those whose paths overlap them."""
    lines = []
    for path, text in sorted(files.items()):
        title = re.search(r"^# (.+?)\s*$", text, re.MULTILINE)
        applies = next((found for line in text.splitlines() if (found := paths_of(line))), [])
        if changed is None or any(fnmatchcase(file, one) or file.startswith(f"{one.rstrip('/')}/") for file in changed for one in applies):
            lines.append(f"- `{path}`: {title[1] if title else 'no title'}. Paths: {', '.join(applies) or 'none named'}")
    return lines


def reading(glossary: str, listed: list[str], ref: str, reviewing: bool, light: bool = False) -> str:
    """What `tasks` and `ai-review` are told to read, or nothing where the repo has neither yet."""
    if not glossary and not listed:
        return ""
    text = "\n\nThis repo keeps a glossary and architecture decision records (ADRs)."
    if glossary:
        text += f" The glossary is in `{glossary}`: read it, and use its terms."
    if listed:
        kept = "These ADRs name paths this change touches" if reviewing else "These are the ADRs and the paths each applies to"
        text += f" {kept}. Read {'each' if reviewing else 'those that touch what you plan to change'} with `git show {ref}:<file>`:\n\n" + "\n".join(listed)
        if reviewing:
            kind = "`note` on its own" if light else "`blocking` finding"
            text += f"\n\nA change that contradicts one of these ADRs is a {kind}, unless the work item's signed-off `## Design` agreed to replace that decision. The change's own edits to an ADR are part of the diff you review, and don't excuse it."
        else:
            text += "\n\nPlan within them, and name each one that applies in the task list."
    return text
