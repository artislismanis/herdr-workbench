"""One record for each split design or stack, so a part's build sees the design it comes from. Only the engine writes it: agents are denied its folder."""

from typing import Any

from . import leaks
from .store import Run, Store, read_state

FOLDER = "workstreams"
ONE_PR = "planned.json"  # the files each design of one PR plans to change, by work item, kept out of the records so the work item joins no workstream
KINDS = ("interface", "order", "scope")  # what a log entry can say changed
# Added to a build's prompt only when its work item is in a record, so no other run's prompt changes.
OTHERS_RELY = "\n\nThis work item is one part of a workstream. In `{run}/build.md`, add a `## Others rely on` section: the names, shapes and behaviours of what you built that a sibling work item could rely on, or that differ from the design. Write `None` where there are none."
WORK_ITEM_CHANGED = "\n\nThe work item in `{run}/work-item.md` changed since you last read it, as another part of this workstream changed. Read it again before you carry on."


def _ref(repo: str, key: str) -> str:
    return f"{repo}/{key}"


def find(store: Store, ref: str) -> tuple[str, dict[str, Any]]:
    """The record that lists a work item, the one named for it first, as its name and what it holds, or nothing."""
    own = ref.replace("/", "--")
    for name in sorted((path.parent.name for path in (store.root / FOLDER).glob("*/record.json")), key=lambda name: (name != own, name)):
        record = store.read(f"{FOLDER}/{name}/record.json")
        if any(t.get("work_item") == ref for t in record.get("work_items", [])):
            return name, record
    return "", {}


def after(store: Store) -> dict[str, list[str]]:
    """Each work item, with those the records put after it."""
    found: dict[str, list[str]] = {}
    for path in sorted((store.root / FOLDER).glob("*/record.json")):
        for one in read_state(store, f"{FOLDER}/{path.parent.name}/record.json").get("work_items", []):
            if one.get("after") and one.get("work_item"):
                found.setdefault(one["after"], []).append(one["work_item"])
    return found


def _write(store: Store, name: str, work_items: list[tuple[str, str]], owns: dict[str, list[str]] | None = None, **changes: Any) -> None:
    """Adds to what the record holds: its log, any other field and every work item already listed stay. A work item in `owns` keeps that list of files it plans to change. Where `owns` is given, a work item it leaves out loses any list it had."""
    record = store.read(f"{FOLDER}/{name}/record.json")
    listed = {t.get("work_item"): t for t in record.get("work_items", [])}
    for work_item, after in work_items:
        kept = {k: v for k, v in listed.get(work_item, {}).items() if owns is None or k != "owns"}  # a sign-off's lists replace the earlier talk's
        listed[work_item] = {**kept, "work_item": work_item, "after": after, **({"owns": owns[work_item]} if owns and work_item in owns else {})}
    (store.root / FOLDER / name).mkdir(parents=True, exist_ok=True)
    store.write(f"{FOLDER}/{name}/record.json", {"log": [], "design": "", **record, **changes, "work_items": list(listed.values())})


def split(store: Store, repo: str, work_items: list[tuple[str, str]], design: str, owns: dict[str, list[str]] | None = None) -> str:
    """Records a split, from each part's key and the key it's blocked by, the original work item first, and the files each key plans to change. A design that looks to hold a secret is left out, and the kind of secret returned. The design a new one replaces goes to `older`."""
    kind = next((found for line in design.splitlines() if (found := leaks.kind_of(line))), "")
    name = f"{repo}--{work_items[0][0]}"
    record = store.read(f"{FOLDER}/{name}/record.json")
    old = record.get("design", "").strip()
    older = [*record.get("older", []), *([old] if old and old != design.strip() else [])]  # a second sign-off replaces the design, and a part's brief may still hold the first
    _write(store, name, [(_ref(repo, key), _ref(repo, after) if after else "") for key, after in work_items], {_ref(repo, key): files for key, files in (owns or {}).items()}, design="" if kind else design.strip(), withheld=bool(kind), older=list(dict.fromkeys(older)))
    return kind


def planned(store: Store, repo: str, key: str) -> list[str] | None:
    """The files a work item's part planned to change, as its split's sign-off kept them, or None where it has no list."""
    return next((t["owns"] for t in find(store, _ref(repo, key))[1].get("work_items", []) if t.get("work_item") == _ref(repo, key) and t.get("owns")), None)


def keep_one(store: Store, repo: str, key: str, files: list[str]) -> None:
    """Keeps the files a design of one PR plans to change, or forgets them with none."""
    kept = {ref: found for ref, found in store.read(ONE_PR).items() if ref != _ref(repo, key)}
    store.write(ONE_PR, kept | ({_ref(repo, key): files} if files else {}))


def talked(store: Store, repo: str, key: str) -> list[str]:
    """The files a work item's design talk planned, from its split's record or a design of one PR, or none."""
    return planned(store, repo, key) or store.read(ONE_PR).get(_ref(repo, key), [])


def drop_owns(store: Store, repo: str, key: str) -> None:
    """Forgets the files a later talk gave no split: every part's where the record is the work item's own, else only the work item's."""
    name, record = find(store, _ref(repo, key))
    ours = name == f"{repo}--{key}"
    if any(t.get("owns") for t in record.get("work_items", []) if ours or t.get("work_item") == _ref(repo, key)):
        _write(store, name, [(t["work_item"], t.get("after", "")) for t in record["work_items"]], {t["work_item"]: t["owns"] for t in record["work_items"] if t.get("owns") and not ours and t["work_item"] != _ref(repo, key)})


def append(store: Store, name: str, entries: list[dict[str, Any]]) -> int:
    """Adds entries after those a record's log holds, and returns the number of the first. No entry already there changes."""
    old = store.read(f"{FOLDER}/{name}/record.json").get("log", [])
    _write(store, name, [], log=[*old, *entries])
    return len(old)


def stacked(store: Store, run: Run) -> None:
    """Records a run started on top of another: it joins the record of a layer below, or starts one named for the bottom layer."""
    key = run.key.removeprefix("prep-")
    if find(store, _ref(run.repo, key))[0]:
        return
    layers = [layer.key for layer in store.stacked_on(run)] or [run.below]
    start, name, record = next(((n, *found) for n, layer in enumerate(layers) if (found := find(store, _ref(run.repo, layer)))[0]), (len(layers) - 1, f"{run.repo}--{layers[-1]}", {}))
    listed = {t.get("work_item") for t in record.get("work_items", [])}
    chain = [_ref(run.repo, layer) for layer in [*reversed(layers[: start + 1]), key]]  # nothing below a record's layer joins it
    _write(store, name, [(ref, chain[n - 1] if n else "") for n, ref in enumerate(chain) if ref not in listed])


def below(record: dict[str, Any], ref: str) -> list[str]:
    """The work items a work item comes after in its record, the nearest first, to the end of the `after` chain. The record keeps them where `run.below` has moved on, as a merge moves it."""
    after = {t.get("work_item"): t.get("after", "") for t in record.get("work_items", [])}
    found: list[str] = []
    while (ref := after.get(ref, "")) and ref not in found:
        found.append(ref)
    return found


def for_work_item(store: Store, repo: str, key: str, body: str, upstream: list[tuple[str, str]]) -> tuple[str, list[tuple[str, str]]]:
    """What a work item's workstream adds to its `work-item.md`, and what the work items before it agreed less what that already says. Neither changes outside a workstream."""
    name, record = find(store, _ref(repo, key))
    if not name:
        return "", upstream
    added = ""
    design = record.get("design", "").strip()
    original = name.removeprefix(f"{repo}--")
    if design and key != original:  # the original's own body holds it, as sign-off wrote it there
        members = {t.get("work_item") for t in record.get("work_items", [])}
        # Jira attaches a long design to each part, so the body or a blocker's text may hold it already.
        upstream = [(blocker, rest) for blocker, text in upstream if (rest := text.replace(design, "").strip() if _ref(repo, blocker) in members else text)]
        if design not in body:
            added = f"\n## The design this work item comes from\n\nThis work item builds one part of the design of {original}, as signed off.\n\n{design}\n"
    if entries := [e for e in record.get("log", []) if e.get("work_item") == _ref(repo, key)]:
        added += "\n## Changes since the design\n\n" + "".join(f"- {e.get('kind', '')}: {e.get('text', '')}" + (f" ({e['pr']})" if e.get("pr") else "") + "\n" for e in entries)
    lower = below(record, _ref(repo, key))
    if entries := [e for e in record.get("log", []) if e.get("work_item") in lower and e.get("kind") == "interface"]:  # an order or a scope entry of a layer below isn't this work item's to act on
        added += "\n## Changes below it\n\nA part this work item builds on changed what this work item may rely on.\n\n" + "".join(f"- {e['work_item']}, interface: {e.get('text', '')}" + (f" ({e['pr']})" if e.get("pr") else "") + "\n" for e in entries)
    return added, upstream


def set_lead(store: Store, name: str, **fields: Any) -> dict[str, Any]:
    """Changes what a record holds for its Lead: whether it's on, its cap, its pane and when its spend was last logged. The rest of the record stays."""
    lead = {**store.read(f"{FOLDER}/{name}/record.json").get("lead", {}), **fields}
    _write(store, name, [], lead=lead)
    return lead
