# /// script
# requires-python = ">=3.12"
# dependencies = ["pyyaml==6.0.3"]
# ///
# Vendored unchanged from repo-docs 0.3.0 (skills/docs/scripts/docs_tool.py).
"""Lint, sweep and index a docs folder laid out by the repo-docs standard.

Usage:
    docs_tool.py lint  [--root docs]   exit 1 on any fault the standard forbids
    docs_tool.py sweep [--root docs]   report the pages that need a person
    docs_tool.py index [--root docs]   rewrite each folder index.md from the pages
    docs_tool.py verify PAGE --by human:ID [--root docs]
                                       record a person's check and its review date
"""

import argparse
import datetime as dt
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

TYPES = {
    "Tutorial",
    "How-to",
    "Reference",
    "Explanation",
    "Decision",
    "Update",
    "Glossary",
}
STATUSES = {"draft", "stable", "deprecated"}
REQUIRED = ("type", "title", "description", "status")
# Months after a check until a page of the type is due for review.
REVIEW_MONTHS = {"How-to": 6, "Reference": 6, "Explanation": 12, "Tutorial": 12}
NO_REVIEW = {"Decision", "Update", "Glossary"}
RESERVED = {"index.md", "log.md"}
HEADINGS = {
    "tutorials": "Tutorials",
    "how-to": "How-to guides",
    "reference": "Reference",
    "explanation": "Explanation",
    "adr": "Decision records",
}
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
FENCE = re.compile(r"^(```|~~~).*?^\1", re.DOTALL | re.MULTILINE)
ADR_NUMBER = re.compile(r"^(\d{4})-")
STALE_DRAFT_DAYS = 30


@dataclass
class Page:
    path: Path
    meta: dict | None
    body: str
    error: str = ""
    faults: list[str] = field(default_factory=list)


def _time(value: object) -> dt.datetime | None:
    if isinstance(value, dt.datetime):
        return value if value.tzinfo else value.replace(tzinfo=dt.UTC)
    if isinstance(value, dt.date):
        return dt.datetime(value.year, value.month, value.day, tzinfo=dt.UTC)
    if isinstance(value, str):
        try:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.UTC)
    return None


class _UniqueKeys(yaml.SafeLoader):
    pass


def _no_duplicates(loader, node, deep=False):
    keys = [loader.construct_object(k, deep=deep) for k, _ in node.value]
    twice = {k for k in keys if keys.count(k) > 1}
    if twice:
        raise yaml.YAMLError(f"key given twice: {', '.join(map(str, sorted(twice)))}")
    return loader.construct_mapping(node, deep)


_UniqueKeys.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _no_duplicates
)


def read(path: Path) -> Page:
    """Split a page into its frontmatter and body.

    Returns:
        The page, with `error` set where the frontmatter is missing or bad.

    """
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return Page(path, None, text, "no frontmatter")
    end = text.find("\n---", 4)
    if end < 0:
        return Page(path, None, text, "frontmatter never closes")
    try:
        meta = yaml.load(text[4:end], Loader=_UniqueKeys)
    except yaml.YAMLError as error:
        return Page(
            path,
            None,
            text,
            f"frontmatter does not parse: {str(error).splitlines()[0]}",
        )
    if not isinstance(meta, dict):
        return Page(path, None, text, "frontmatter is not a mapping")
    return Page(path, meta, text[end + 4 :])


def pages(root: Path) -> list[Page]:
    """Read every page under the docs root.

    Returns:
        The pages, in path order.

    """
    return [read(p) for p in sorted(root.rglob("*.md")) if p.name not in RESERVED]


def _verifications(meta: dict) -> list[tuple[str, dt.datetime]]:
    events = meta.get("verified") or []
    if isinstance(events, dict):
        events = [events]
    found = []
    for event in events if isinstance(events, list) else []:
        if isinstance(event, dict) and event.get("by") and _time(event.get("at")):
            found.append((str(event["by"]), _time(event["at"])))
    return found


def _links(body: str) -> list[str]:
    return LINK.findall(FENCE.sub("", body))


def _resolve(target: str, page: Path, root: Path) -> Path | None:
    target = target.split("#", 1)[0]
    if not target or re.match(r"^[a-z][a-z0-9+.-]*:", target):
        return None
    return (
        (root / target.lstrip("/"))
        if target.startswith("/")
        else (page.parent / target)
    )


def lint_page(page: Page, root: Path) -> list[str]:
    """Check one page against the frontmatter rules.

    Returns:
        One line per fault.

    """
    if page.error:
        return [page.error]
    meta, faults = page.meta, []
    for key in REQUIRED:
        if not meta.get(key):
            faults.append(f"missing `{key}`")
    if meta.get("type") and meta["type"] not in TYPES:
        faults.append(f"unknown type `{meta['type']}`")
    if meta.get("status") and meta["status"] not in STATUSES:
        faults.append(f"unknown status `{meta['status']}`")
    tags = meta.get("tags") or []
    if not isinstance(tags, list) or len(tags) > 5:
        faults.append("`tags` must be a list of five at most")
    generated = meta.get("generated")
    if generated is not None and (
        not isinstance(generated, dict)
        or not generated.get("by")
        or not _time(generated.get("at"))
    ):
        faults.append("`generated` needs `by` and an RFC 3339 `at`")
    raw = meta.get("verified")
    events = [raw] if isinstance(raw, dict) else raw or []
    if raw is not None and len(_verifications(meta)) != len(events):
        faults.append("each `verified` entry needs `by` and an RFC 3339 `at`")
    if (
        "stale_after" in meta
        and meta["stale_after"] not in (None, "")
        and not _time(meta["stale_after"])
    ):
        faults.append("`stale_after` is not an RFC 3339 time")
    if (
        _verifications(meta)
        and meta.get("type") in REVIEW_MONTHS
        and not meta.get("stale_after")
    ):
        faults.append("`verified` without `stale_after`")
    if meta.get("superseded_by"):
        if meta.get("status") != "deprecated":
            faults.append("`superseded_by` without `status: deprecated`")
        target = _resolve(str(meta["superseded_by"]), page.path, root)
        if target is not None and not target.is_file():
            faults.append(
                f"`superseded_by` points at a missing page: {meta['superseded_by']}"
            )
    return faults


def _index_targets(folder: Path) -> dict[Path, str]:
    index = folder / "index.md"
    if not index.is_file():
        return {}
    found = {}
    for line in index.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\s*[*-]\s+\[[^\]]*\]\(([^)]+)\)\s*(?:-\s*(.*))?$", line)
        if match:
            found[(folder / match.group(1)).resolve()] = (match.group(2) or "").strip()
    return found


def lint(root: Path) -> list[str]:
    """Check the whole bundle.

    Returns:
        One line per fault, each led by the path.

    """
    out = []
    numbers: dict[str, list[str]] = {}
    for page in pages(root):
        name = page.path.relative_to(root.parent).as_posix()
        out += [f"{name}: {fault}" for fault in lint_page(page, root)]
        if page.path.resolve() not in _index_targets(page.path.parent):
            out.append(
                f"{name}: missing from {page.path.parent.relative_to(root.parent).as_posix()}/index.md"
            )
        if page.path.parent.name == "adr":
            match = ADR_NUMBER.match(page.path.name)
            if match:
                numbers.setdefault(match.group(1), []).append(name)
    for number, names in sorted(numbers.items()):
        if len(names) > 1:
            out.append(
                f"ADR number {number} is taken by {len(names)} files: {', '.join(names)}. Renumber the newer one."
            )
    if not (root / "index.md").is_file():
        out.append(f"{root.name}/index.md: missing")
    return out


def _review_months(root: Path) -> dict[str, int]:
    months = dict(REVIEW_MONTHS)
    index = root / "index.md"
    if index.is_file():
        page = read(index)
        override = (page.meta or {}).get("x-repo-docs-review-months")
        if isinstance(override, dict):
            months.update(
                {str(k): int(v) for k, v in override.items() if str(v).isdigit()}
            )
    return months


def _last_change(path: Path) -> dt.datetime | None:
    try:
        done = subprocess.run(
            ["git", "log", "-1", "--format=%cI", "--", path.name],
            cwd=path.parent,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return _time(done.stdout.strip()) if done.stdout.strip() else None


def sweep(root: Path, now: dt.datetime | None = None) -> dict[str, list[str]]:
    """Find the pages that need a person.

    Returns:
        Findings by kind, worst kind first, each a path and the fix.

    """
    now = now or dt.datetime.now(dt.UTC)
    found: dict[str, list[str]] = {
        "Broken frontmatter": [],
        "Changed since verified": [],
        "Past review": [],
        "Stable, unverified": [],
        "Stale draft": [],
        "Missing from the index": [],
        "Index text differs from description": [],
        "Broken link": [],
        "Decision without paths": [],
        "Generated page to rebuild": [],
    }
    for fault in lint(root):
        kind = (
            "Missing from the index"
            if "missing from" in fault
            else "Broken frontmatter"
        )
        found[kind].append(fault)
    for page in pages(root):
        name = page.path.relative_to(root.parent).as_posix()
        for target in _links(page.body):
            path = _resolve(target, page.path, root)
            if path is not None and not path.exists():
                found["Broken link"].append(
                    f"{name}: links to {target}, which does not exist"
                )
        if page.meta is None:
            continue
        meta = page.meta
        listed = _index_targets(page.path.parent).get(page.path.resolve())
        if (
            listed
            and meta.get("description")
            and listed != str(meta["description"]).strip()
        ):
            found["Index text differs from description"].append(
                f"{name}: rewrite the index line from `description`"
            )
        if meta.get("type") == "Decision" and not any(
            str(k).startswith("x-") and str(k).endswith("-paths") for k in meta
        ):
            found["Decision without paths"].append(f"{name}: add `x-repo-docs-paths`")
        generator = meta.get("x-repo-docs-generator")
        if generator:
            found["Generated page to rebuild"].append(
                f"{name}: run `{generator}` and commit any change"
            )
        checks = _verifications(meta)
        human = [at for by, at in checks if by.startswith("human:")]
        made = (
            _time((meta.get("generated") or {}).get("at"))
            if isinstance(meta.get("generated"), dict)
            else None
        )
        stale = _time(meta.get("stale_after"))
        if human and made and max(human) < made:
            found["Changed since verified"].append(
                f"{name}: a person checks it again, then add a `verified` entry"
            )
        elif stale and now >= stale:
            found["Past review"].append(
                f"{name}: review it, then add a `verified` entry and a new `stale_after`"
            )
        elif (
            meta.get("status") == "stable"
            and not human
            and meta.get("type") not in NO_REVIEW
            and not generator
        ):
            found["Stable, unverified"].append(
                f"{name}: a person checks it, or set `status: draft`"
            )
        if meta.get("status") == "draft":
            changed = _last_change(page.path)
            if changed and (now - changed).days > STALE_DRAFT_DAYS:
                found["Stale draft"].append(
                    f"{name}: a draft since {changed.date()}. Finish it or drop it"
                )
    return {kind: items for kind, items in found.items() if items}


def _entry(page: Page, folder: Path) -> str:
    meta = page.meta or {}
    title = meta.get("title") or page.path.stem
    rel = page.path.relative_to(folder).as_posix()
    description = str(meta.get("description") or "").strip()
    return f"* [{title}]({rel})" + (f" - {description}" if description else "")


def index(root: Path) -> list[Path]:
    """Rewrite each folder `index.md` from the frontmatter of its pages.

    The root index keeps its frontmatter and gets one section per folder.

    Returns:
        The index files written.

    """
    written = []
    folders = sorted({p.path.parent for p in pages(root)} | {root})
    for folder in folders:
        own = [p for p in pages(root) if p.path.parent == folder and p.meta is not None]
        subs = sorted(f for f in folders if f.parent == folder)
        if folder == root:
            head = ""
            current = root / "index.md"
            if current.is_file() and current.read_text(encoding="utf-8").startswith(
                "---\n"
            ):
                text = current.read_text(encoding="utf-8")
                head = text[: text.find("\n---", 4) + 4] + "\n\n"
            sections = []
            if own:
                sections.append(
                    "# Pages\n\n" + "\n".join(_entry(p, folder) for p in own)
                )
            for sub in subs:
                inner = [
                    p
                    for p in pages(root)
                    if sub in p.path.parents or p.path.parent == sub
                ]
                lines = [_entry(p, folder) for p in inner if p.meta is not None]
                if lines:
                    sections.append(
                        f"# {HEADINGS.get(sub.name, sub.name.replace('-', ' ').capitalize())}\n\n"
                        + "\n".join(lines)
                    )
            body = head + "\n\n".join(sections) + "\n"
        else:
            heading = HEADINGS.get(
                folder.name, folder.name.replace("-", " ").capitalize()
            )
            lines = [_entry(p, folder) for p in own]
            lines += [
                f"* [{HEADINGS.get(s.name, s.name)}]({s.name}/index.md)" for s in subs
            ]
            body = f"# {heading}\n\n" + "\n".join(lines) + "\n"
        target = folder / "index.md"
        if not target.is_file() or target.read_text(encoding="utf-8") != body:
            target.write_text(body, encoding="utf-8")
            written.append(target)
    return written


def verify(path: Path, by: str, root: Path, now: dt.datetime | None = None) -> str:
    """Add a `verified` entry and set `stale_after` from the review period.

    Edits the frontmatter text in place, so keys and layout the tool does not
    know stay as they are.

    Returns:
        The new `stale_after`, or empty for a type with no review.

    """
    if not by.startswith("human:") or len(by) <= len("human:"):
        raise ValueError("a check is recorded as human:<id>")
    page = read(path)
    if page.error:
        raise ValueError(f"{path}: {page.error}")
    now = (now or dt.datetime.now(dt.UTC)).replace(microsecond=0)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    text = path.read_text(encoding="utf-8")
    end = text.find("\n---", 4)
    head, rest = text[4:end], text[end:]
    lines = head.splitlines()
    entry = f'  - {{ by: "{by}", at: "{stamp}" }}'
    at = next((i for i, line in enumerate(lines) if line.startswith("verified:")), None)
    if at is None:
        lines.append("verified:")
        lines.append(entry)
    else:
        current = lines[at][len("verified:") :].strip()
        block = [f"  - {current}"] if current.startswith("{") else []
        tail = at + 1
        while tail < len(lines) and lines[tail].startswith((" ", "-")):
            tail += 1
        lines[at:tail] = ["verified:", *block, *lines[at + 1 : tail], entry]
    months = _review_months(root).get(str(page.meta.get("type")))
    lines = [line for line in lines if not line.startswith("stale_after:")]
    due = ""
    if months:
        year, month = divmod(now.month - 1 + months, 12)
        due_date = now.replace(
            year=now.year + year, month=month + 1, day=min(now.day, 28)
        )
        due = due_date.strftime("%Y-%m-%dT%H:%M:%SZ")
        lines.append(f'stale_after: "{due}"')
    path.write_text("---\n" + "\n".join(lines) + rest, encoding="utf-8")
    return due


def main(argv: list[str] | None = None) -> int:
    """Run one command.

    Returns:
        1 where `lint` finds a fault, else 0.

    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["lint", "sweep", "index", "verify"])
    parser.add_argument("page", nargs="?", type=Path)
    parser.add_argument("--root", default="docs", type=Path)
    parser.add_argument("--by", default="")
    args = parser.parse_args(argv)
    root = args.root
    if not root.is_dir():
        print(f"{root}: no such folder", file=sys.stderr)
        return 1
    if args.command == "lint":
        faults = lint(root)
        print("\n".join(faults) if faults else "No faults.")
        return 1 if faults else 0
    if args.command == "verify":
        if args.page is None:
            print("verify needs a page", file=sys.stderr)
            return 1
        try:
            due = verify(args.page, args.by, root)
        except ValueError as error:
            print(error, file=sys.stderr)
            return 1
        print(f"verified {args.page}" + (f", due for review {due}" if due else ""))
        return 0
    if args.command == "index":
        for path in index(root):
            print(f"wrote {path}")
        return 0
    findings = sweep(root)
    if not findings:
        print("Nothing needs a person.")
        return 0
    for kind, items in findings.items():
        print(f"{kind}: {len(items)}")
    for kind, items in findings.items():
        print(f"\n## {kind}\n")
        print("\n".join(f"- {item}" for item in items))
    return 0


if __name__ == "__main__":
    sys.exit(main())
