"""Before delivery: talks and their sign-off, splitting a design into work items, the queue, and a sweep's proposals and standing decisions."""

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

from . import adr, leaks, learn, workstreams
from .engine_base import AFTER_BRANCH, AGENT_NAME, NOTHING_QUEUED, OUTLINE, PROPOSAL_FIELDS, Park, QUEUE, STOPS, SWEEPS, _agreed_as, blocked_by, check_overlap, estimating, owned_files, part, size_named
from .outcomes import merged_prs
from .pipeline import OLD_STEPS, RISKS, SIZES, blocks, workflow_source
from .review import decisions
from .shell import ToolError
from .sources import MultiSource, Source, filing
from .store import SNAPSHOT, Run
from .tools import slug

AGREED_RATING = re.compile(r"\b(size|risk)\s*[=:]\s*([^,]*?)\s*(?=,|$|\s(?:size|risk)\s*[=:])", re.IGNORECASE)  # on a `HANDOFF: new` line


TOPIC = re.compile(r"^TOPIC:(.*)$", re.MULTILINE)
TOPIC_STEP = re.compile(r"(light|explore)-(\d+)")  # a sub-topic's step, by its depth and its place in the outline
DEPTHS = ("settled", "light", "explore")


def _listed(paths: list[str]) -> str:
    return ", ".join(f"`{path}`" for path in paths)


class Planning:
    """The part of the engine that prepares and queues work."""

    def _queued_at(self, repo: str, key: str, source: Source) -> float | None:
        """When the work item joined the queue, where its source can say. Only a measure, so a failure never stops the start."""
        ask = getattr(source, "queued_at", None)
        try:
            queued = ask(key) if ask else None
        except STOPS as failed:
            self.store.note(repo, key, "check_failed", reason=f"queued time: {failed}")
            return None
        if queued is None:
            return None
        # A label from before the work item's last merge queued that delivery, not this one.
        last = max((m.at for m in merged_prs(self.store.history()) if (m.repo, m.key) == (repo, key)), default=0)
        return queued if queued > last else None

    def _topics(self, run: Run) -> list[tuple[str, str, str]]:
        """The depth, title and open question of each sub-topic, in the outline's order."""
        report = self.store.files(run) / f"{OUTLINE}.md"
        found = []
        for line in TOPIC.findall(report.read_text(encoding="utf-8") if report.exists() else ""):
            depth, _, rest = line.strip().partition(" | ")
            title, _, question = rest.partition(" | ")
            if depth not in DEPTHS or not title.strip() or not question.strip():
                raise Park(f"This TOPIC line in {report} can't be used: `TOPIC:{line}`. Write it as `TOPIC: <settled, light or explore> | <title> | <open question>`, then retry.", "report")
            found.append((depth, title.strip(), question.strip()))
        if not found:
            raise Park(f"{report} lists no sub-topics. Add a `TOPIC:` line for each, then retry.", "report")
        return found

    def _add_topics(self, run: Run) -> None:
        """A step for each sub-topic not settled, after the outline in its order, with the stage's end moved past them."""
        steps = run.pipeline["steps"]
        added = [{"id": f"{depth}-{n}"} | blocks()[depth] for n, (depth, _, _) in enumerate(self._topics(run), 1) if depth != "settled"]
        old = [step for step in steps if TOPIC_STEP.fullmatch(step["id"])]
        if [step["id"] for step in old] == [step["id"] for step in added]:  # added before a stop
            return
        steps[:] = [step for step in steps if step not in old]  # an outline made again drops the steps of the last one
        at = run.index_of(OUTLINE) + 1
        steps[at:at] = added
        if run.until:
            run.until += len(added) - len(old)

    def _topic_fills(self, run: Run, step: dict[str, Any]) -> dict[str, str]:
        """Each sub-topic for the join, with the report its step wrote, and a sub-topic step's own."""
        files, listed = self.store.files(run), self._topics(run)
        fills = {"{topics}": "\n".join(f"{n}. {title} ({depth}): {question}" + ("" if depth == "settled" else f" Its report: `{files}/{depth}-{n}.md`.") for n, (depth, title, question) in enumerate(listed, 1))}
        if found := TOPIC_STEP.fullmatch(step["id"]):
            _, title, question = listed[int(found[2]) - 1]
            fills |= {"{topic}": f"{title}. Its open question: {question}", "{draft}": f"{files}/{step['id']}-draft.md"}
        return fills

    def _estimating(self, run: Run) -> str:
        return estimating(getattr(self.source_for(run), "estimate_choices", lambda key: [])(run.key))

    def _sign_off(self, run: Run, step: dict[str, Any]) -> None:
        """Your go: only now does what you agreed reach the work item. A failed write stops here, so nothing is lost."""
        report = self._report(run, run.pipeline["steps"][run.index_of(step.get("report", step["id"]))])
        text = re.sub(r"^## Decision\n.*?(?=^#|^VERDICT|\Z)", "", report.read_text(encoding="utf-8"), flags=re.MULTILINE | re.DOTALL)  # it's for you, not the work item
        text = re.sub(r"^(VERDICT|QUEUE): \w+\s*$", "", text, flags=re.MULTILINE)
        source = self.source_for(run)
        parts = [part(line) for line in re.findall(r"^PR: (.+?)\s*$", text, re.MULTILINE)]
        text = re.sub(r"^PR: .*$", "", text, flags=re.MULTILINE)
        owns = re.findall(r"^OWNS:(.*)$", text, re.MULTILINE)
        text = re.sub(r"^OWNS:.*$", "", text, flags=re.MULTILINE)
        owned = owned_files(owns, max(len(parts), 1))
        check_overlap(parts, owned)  # before any write, so a split that's refused leaves nothing behind
        records = step["section"] == "Design" and self.keeps_adrs(run)
        record = self._agreed_adrs(run, report) if records else {}  # before any write too
        estimate = re.findall(r"^ESTIMATE: (.+?)\s*$", text, re.MULTILINE)
        text = re.sub(r"^ESTIMATE: .*$", "", text, flags=re.MULTILINE)
        # A field with no choices on this work item was never asked about, so a `PR:` size there only picks the label.
        offered = any(size for _, size, _ in parts) and bool(getattr(source, "estimate_choices", lambda key: [])(run.key))
        if offered and parts[0][1]:
            estimate = [parts[0][1]]  # this work item builds the first PR
        if estimate:
            getattr(source, "set_estimate", lambda key, value: None)(run.key, estimate[-1])  # before the write, so a size Jira refuses stops it whole
        handed = re.findall(r"^HANDOFF: (.+?)\s*$", text, re.MULTILINE)
        text = re.sub(r"^HANDOFF: .*$", "", text, flags=re.MULTILINE)
        if handed:
            text = text.rstrip() + "\n\n### Handed on\n\n" + "".join(f"- {key}: {what}\n" for key, what in self._hand_on(run, source, handed))
        if len(parts) > 1 and 1 in owned:
            text = text.rstrip() + f"\n\n### Files for PR 1\n\nThe plan for this work item's own PR, not a limit: {_listed(owned[1])}.\n"
        source.publish(run.key, step["section"], text, step["label"])
        names = [step["id"], *(old for old, (new, _, _) in OLD_STEPS.items() if new == step["id"])]  # docs/reference/run-files.md, An old step in a saved run
        said, *before = [hashlib.sha256(f"{name}{report.read_text(encoding='utf-8')}".encode()).hexdigest() for name in names]
        if run.signed not in (said, *before):  # a wait part way through this signs off again
            source.signed(run.key, f"{self.mark}Signed off the {step['section'].lower()}.")
            run.signed = said
        self.store.event(run, "signed_off", step=step["id"], section=step["section"])
        if records:
            self._keep_agreed(run, record)
        if step["label"] == "designed":
            self._move(run, "designed")
        if len(parts) > 1:
            self._split(run, source, parts, owned, offered, text)
        elif step.get("queues") and "section" in step:  # only a talk asked for `PR:` lines can replace an earlier split's lists
            try:
                workstreams.drop_owns(self.store, run.repo, run.key.removeprefix("prep-"))  # a talk that ends in one PR replaces the lists an earlier one kept
            except STOPS as failed:  # only a measure, and the work item is written
                self.store.event(run, "check_failed", reason=f"files planned: {failed}")
        if step.get("queues") and "section" in step:
            workstreams.keep_one(self.store, run.repo, run.key.removeprefix("prep-"), [] if len(parts) > 1 else owned.get(1, []))

    def _agreed_adrs(self, run: Run, report: Path) -> dict[str, Any]:
        glossary = Path(run.worktree) / adr.GLOSSARY
        try:
            return adr.agreed(report.read_text(encoding="utf-8"), glossary.read_text(encoding="utf-8", errors="replace") if glossary.is_file() else "")
        except ValueError as wrong:
            raise Park(f"The report's glossary or ADR proposals can't be used: {wrong}. Fix it in {report}, then retry.", "report") from wrong

    def _keep_agreed(self, run: Run, record: dict[str, Any]) -> None:
        """In workshop's own state, as the work item's text can be changed by others after your yes. A later talk replaces it."""
        work_item = f"{run.repo}/{run.key.removeprefix('prep-')}"
        kept = {key: found for key, found in self.store.read(adr.AGREED).items() if key != work_item}
        self.store.write(adr.AGREED, kept | {work_item: record} if record else kept)

    def _commit_adrs(self, run: Run) -> None:
        """What this work item's talk agreed, committed before the builder starts. Once, as a review can then change it."""
        record = self.store.read(adr.AGREED).get(f"{run.repo}/{run.key}")
        if run.adr_note not in ("", adr.UNSAVED):
            return
        work = Path(run.worktree)
        if not record:
            if not run.adr_note and adr.agreed_on(self._work_item(run)[0]):
                run.adr_note = adr.UNSAVED  # so a retry goes on, and stops here only once
                raise Park(f"The work item's design has a glossary or ADRs, but workshop has no saved copy of them in {adr.AGREED}, so it can't commit them. Copy the entry from the machine that had the talk and retry. Or check the design's text and retry, and the builder writes them from it.", "broken")
            return
        try:
            written, left = adr.write(work, record)
        except (OSError, ValueError) as wrong:
            raise Park(f"The agreed glossary and ADRs weren't written: {wrong}. Fix that in {work}, then retry.", "broken") from wrong
        if held := self.tools.commit_all(work, f"Record the glossary terms and ADRs agreed for {run.key}"):
            raise Park(f"The agreed glossary and ADRs look like they hold a secret: {', '.join(held)}. Take it out in {work}, then retry.", "rule")
        run.adr_note = adr.builder_note(written, left)
        self.store.event(run, "adrs_written", paths=written)

    def _adr_notes(self, run: Run, step: dict[str, Any], prompt: str) -> str:
        """What a delivery's steps are told about the glossary and ADRs. The standards' base, so a change can't rewrite what it's judged by."""
        if not self.keeps_adrs(run) or run.on_a_pr or run.preparing or run.sweeping:
            return ""
        if step.get("publish") == "pr":
            return run.adr_note or adr.builder_note([], [])
        reviewing = step.get("prompt") == "ai-review.md"
        if not reviewing and prompt not in ("tasks.md", "revise.md"):
            return ""
        work, ref = Path(run.worktree), f"origin/{self._root_base(run)}"
        files = {path: self.tools.file_at(work, ref, path) or "" for path in self.tools.listed_at(work, ref, adr.ADRS) if path.endswith(".md")}
        glossary = self.tools.file_at(work, ref, adr.GLOSSARY)
        copy = self.store.files(run) / "glossary.md"
        if glossary:
            copy.write_text(glossary, encoding="utf-8")
        changed = self.tools.touched(work, self.tools.fork_point(work, run.base), run.seen or self.tools.snapshot(work)) if reviewing else None
        return adr.reading(str(copy) if glossary else "", adr.index(files, changed), ref, reviewing, self._on_trial_prompt(run, step))

    def _hand_on(self, run: Run, source: Source, lines: list[str]) -> list[tuple[str, str]]:
        """Work this work item gave away lands on the work item that takes it, so its build sees it. Each one done is noted at once, so a resume writes nothing twice."""
        noted = self.store.files(run) / "handoffs.json"
        done = json.loads(noted.read_text(encoding="utf-8")) if noted.exists() else {}
        handed = []
        # Only a repo with several sources has keys with a prefix.
        prefix = r"(?:[a-z][a-z0-9]*:)?" if isinstance(getattr(source, "work_item", None), MultiSource) else ""
        for line in lines:
            target, *rest = [piece.strip() for piece in line.split("|")]
            words = target.replace(",", " ").split()  # an agent writes "new, repo" as often as "new repo"
            fresh = words[:1] == ["new"]
            if fresh:
                words = AGREED_RATING.sub("", target).replace(",", " ").split()
            if not fresh and not re.fullmatch(prefix + r"(?:#?[A-Za-z][\w]*-\d+|#?\d+)", target) and not source.names_file(run.key, target):
                raise Park(f"A HANDOFF line names {target!r}, which is neither a work item key nor new. Fix that line in the report, then retry.", "report")
            what = " | ".join(rest[1:] if fresh else rest)
            if line not in done:
                if fresh:
                    done[line] = self._file_handed_on(run, source, words[1] if len(words) > 1 else "", rest[0], what, {name.lower(): value for name, value in AGREED_RATING.findall(target)})
                else:
                    source.hand_on(run.key, target, what)
                    done[line] = target
                noted.write_text(json.dumps(done), encoding="utf-8")
            handed.append((done[line], what))
        return handed

    def _file_handed_on(self, run: Run, source: Source, repo: str, title: str, what: str, agreed: dict[str, str]) -> str:
        """Filed with the size and risk the talk agreed. Where the repo needs one it lacks, the work item's text says so."""
        named, risk = agreed.get("size", ""), agreed.get("risk", "").lower()
        size = size_named(named)
        fields: dict[str, Any] = {"labels": source.rating(size, risk)}
        if named and named in getattr(source, "estimate_choices", lambda key: [])(run.key):
            fields["size"] = named  # sets Jira's estimate field too
        missing = [f"a {kind} label ({', '.join(f'`{label}`' for choice in choices for label in source.rating(*pair(choice)))})" for kind, value, choices, pair in (("size", size, SIZES, lambda c: (c, "")), ("risk", risk, RISKS, lambda c: ("", c))) if value not in choices]
        if missing and self.needs_labels_for(run):
            what = f"{what}\n\nBefore work can start, this work item still needs {' and '.join(missing)}."
        return source.hand_on_new(run.key, repo, title, what, **fields)

    def _split(self, run: Run, source: Source, parts: list[tuple[str, str, bool]], owned: dict[int, list[str]], offered: bool, design: str) -> None:
        """One work item per PR. Each one filed is noted at once, so a write that fails part way resumes without filing it twice, and sizes each again."""
        work_item = run.key.removeprefix("prep-")
        filed = self.store.parts(run.repo, work_item)
        title = source.get(run.key).title
        keys = [work_item, *filed]

        def noted(key: str) -> None:
            """A part is on record as soon as its issue exists, and owed its links until `add_part` returns."""
            if run.unlinked != key:
                self.store.event(run, "part_filed", part=key)
                run.unlinked = key
                self.save(run)

        for n, (name, size, alone) in list(enumerate(parts, 1))[1:]:
            blocker = keys[before - 1] if (before := blocked_by(parts, n)) else ""
            if n <= len(keys):
                if keys[n - 1] == run.unlinked:
                    getattr(source, "link_part", lambda *args: None)(run.key, blocker, run.unlinked)
                    run.unlinked = ""
                self._size_part(source, n, keys[n - 1], size, offered)
                continue
            body = (
                f"### Summary\n\nPart {n} of {len(parts)} of {work_item}, {title}. Build only PR {n}, \"{name}\", from the design of {work_item}. "
                + ("It needs none of the other parts, so it starts from the base branch. " if alone else f"It builds on {blocker}, and workshop gives it the branch to start from. ")
                + "This work item builds one PR, so leave out the other parts the design describes."
                + (f" It plans to change {_listed(owned[n])}, and may find it needs other files." if n in owned else "")
                + "\n"
            )
            with filing(noted):
                key = source.add_part(run.key, blocker, name, body)
            noted(key)  # for a source that doesn't say as it files
            run.unlinked = ""
            keys.append(key)
            self._size_part(source, n, key, size, offered)
        blockers = [keys[before - 1] if (before := blocked_by(parts, n)) else "" for n in range(1, len(parts) + 1)]
        if kind := workstreams.split(self.store, run.repo, list(zip(keys, blockers, strict=False)), design, {key: owned[n] for n, key in enumerate(keys, 1) if n in owned}):
            self.store.event(run, "check_failed", reason=f"workstream record: the design holds what looks like {kind}, so the record leaves it out")
        getattr(source, "retitle", lambda key, title: None)(run.key, parts[0][0])  # the work item now builds PR 1 alone, so it takes that name
        rest = ", ".join(f"PR {n} is {key}" for n, key in enumerate(keys[1:], 2))
        alone = [key for key, (_, _, by_itself) in zip(keys[1:], parts[1:]) if by_itself]
        free = f" {', '.join(alone)} {'needs' if len(alone) == 1 else 'need'} none of the others, so {'it starts' if len(alone) == 1 else 'they start'} at once." if alone else ""
        source.signed(run.key, f"{self.mark}Split into one work item per PR. This work item builds PR 1 only, \"{parts[0][0]}\". {rest}. Each is blocked by the one before.{free}")
        self.store.event(run, "split", parts=keys[1:])

    def _size_part(self, source: Source, n: int, key: str, size: str, offered: bool) -> None:
        """The size label, which picks the part's profile, takes a size that reads as S, M or L. The estimate, where its field offers choices, takes it word for word."""
        if named := size_named(size):
            source.set_size(key, named)  # first, so an estimate that's refused doesn't cost the part its profile
        if size and offered:
            try:
                getattr(source, "set_estimate", lambda key, value: None)(key, size)
            except ValueError as refused:
                raise Park(f"PR {n}'s size wasn't set on {key}: {refused}. Fix that `PR:` line in the report, then retry.", "report") from refused

    def in_order(self, repo: str, keys: list[str]) -> list[str]:
        return sorted(keys, key=lambda key: self.queue_place(repo, key))

    def queue_place(self, repo: str, key: str) -> int:
        saved = self.store.read(QUEUE).get(repo, [])
        return saved.index(key) if key in saved else len(saved)

    def _queue_list(self, run: Run) -> str:
        titles = {item["key"]: item["title"] for item in self.store.read(SNAPSHOT).get("repos", {}).get(run.repo, {}).get("items", [])}
        keys = self.in_order(run.repo, self.source_for(run).queued())
        return "\n".join(f"{place}. {key}: {titles.get(key, '')}" for place, key in enumerate(keys, 1)) or NOTHING_QUEUED

    def takes(self, source: Source, repo: str, work_item: str) -> tuple[list[str], list[str]]:
        """The work items a queueing takes: this one and its split parts that are open and have no run. Then those of them with no delivery label, which it labels and takes back off after a failed move."""
        queued = source.queued()
        taken = [one for one in (work_item, *self.store.parts(repo, work_item)) if not source.closed(f"prep-{one}") and not self.store.exists(repo, one)]
        return taken, [one for one in taken if one not in queued and not source.in_queue(f"prep-{one}")]

    def queue_by(self, source: Source, repo: str, work_item: str, refused: list[str], card: str) -> str:
        """What a person uses to queue the refused work items. Only a designed card takes Q."""
        if all("designed" in source.stages(f"prep-{one}") for one in refused):
            return f"Q on {card} card on the Backlog"
        return f"workshop queue {repo}/{work_item}"

    def put_in_queue(self, source: Source, taken: list[str], new: list[str]) -> None:
        tried = []
        try:
            for one in taken:
                tried.append(one)
                source.enqueue(f"prep-{one}")
        except Exception:
            for one in tried:
                if one in new:
                    source.dequeue(f"prep-{one}")  # it labels before it moves
            raise

    def _enqueue(self, run: Run, report: str) -> None:
        """A place in the queue, counted from 1, or out of it, back to designed. Hold leaves things as they are."""
        found = re.findall(r"^QUEUE: (\d+|out|hold)\s*$", report, re.MULTILINE)
        if not found or found[-1] == "hold":
            return
        work_item, source = run.key.removeprefix("prep-"), self.source_for(run)
        others = self.in_order(run.repo, [key for key in source.queued() if key != work_item])
        parts = self.store.parts(run.repo, work_item)  # they wait on this one, so they go with it
        others = [key for key in others if key not in parts]
        run.unqueued = ""
        if found[-1] == "out":
            for key in [run.key, *parts]:
                source.dequeue(key)
            run.landed_as = "designed"
        else:
            taken, new = self.takes(source, run.repo, work_item)
            if work_item not in taken:
                run.unqueued, run.landed_as = "It's designed, and wasn't queued, as it is closed or in delivery.", "designed"
                return
            if new and (why := self.off_list_for(run, new)):
                if work_item in new:
                    run.unqueued, run.landed_as = f"It's designed, and wasn't queued: {why}. {self.queue_by(source, run.repo, work_item, [work_item], 'its')} queues it.", "designed"
                    return
                run.unqueued = f"It's in the queue, but {', '.join(new)} {'was' if len(new) == 1 else 'were'} not: {why}. {self.queue_by(source, run.repo, work_item, new, 'a')} queues it."
                taken, new = [one for one in taken if one not in new], []
            self.put_in_queue(source, taken, new)
            place = max(int(found[-1]) - 1, 0)
            others[place:place] = taken
            run.landed_as = "queued"
        self.store.write(QUEUE, {**self.store.read(QUEUE), run.repo: others})
        self.store.event(run, "queued", place=found[-1])

    def _proposals(self, run: Run) -> list[dict[str, Any]]:
        """Agents write this by hand, so it's checked before anything is asked or done."""
        proposals = json.loads((self.store.files(run) / "proposals.json").read_text(encoding="utf-8"))
        if not isinstance(proposals, list):
            raise ValueError("proposals.json isn't a list")
        for number, found in enumerate(proposals, 1):
            needs = PROPOSAL_FIELDS.get(found.get("action")) if isinstance(found, dict) else None
            if needs is None:
                raise ValueError(f"proposal {number} isn't create, close, comment, decision or skip")
            if missing := [name for name in needs if not found.get(name)]:
                raise ValueError(f"proposal {number} has no {', '.join(missing)}")
            if found["action"] == "create" and (found["size"] not in SIZES or found["risk"] not in RISKS):
                raise ValueError(f"proposal {number}'s size isn't S, M or L, or its risk isn't low, medium or high")
            if found["action"] == "decision":
                # It goes into a file as one line, and a second could add anything unseen.
                if not isinstance(found["line"], str) or found["line"].splitlines() != [found["line"]] or not learn.bare(found["line"]):
                    raise ValueError(f"proposal {number}'s line isn't one line of text")
                if not isinstance(found.get("remove", False), bool):
                    raise ValueError(f"proposal {number}'s remove isn't true or false")
        return proposals

    def _question(self, run: Run) -> str:
        """Asked one at a time, so there's nothing to remember and no list to mark up."""
        proposals = self._proposals(run)
        found = proposals[run.sent]
        return f"{run.sent + 1} of {len(proposals)}: {self._what(run, found)}?"

    def _what(self, run: Run, found: dict[str, Any]) -> str:
        name = self._work_item_name(run, str(found.get("key", "")))
        line = found.get("line", "")
        if not found.get("remove"):  # asked about and noted, so never shown
            line = learn.masked(str(line))
        decision = f"{'Remove' if found.get('remove') else 'Add'} the standing decision: {line}"  # in full, as it's what your yes writes
        return {"create": f"Create a work item: {found.get('title', '')}", "close": f"Close {name}", "comment": f"Comment on {name}", "decision": decision, "skip": "Skip this"}[found["action"]]

    def _work_item_name(self, run: Run, key: str) -> str:
        """A number alone means nothing to decide on, and `work-item.md` lists the title of each one."""
        found = re.search(rf"^- {re.escape(key)}: (.+?)(?: \(queued\))?$", (self.store.files(run) / "work-item.md").read_text(encoding="utf-8"), re.MULTILINE)
        return f"{key}, {found[1]}" if found else key

    def proposal(self, run: Run) -> str:
        """The one being asked about, in full."""
        found = self._proposals(run)[run.sent]
        overview = decisions(self._last_report(run).read_text(encoding="utf-8", errors="replace"))[0]
        lines = [(label, found.get(name)) for label, name in (("Why", "why"), ("Background", "background"), ("Bottom line", "bottom_line"))]
        lines.append(("From", learn.cited(self.store, run, found)))
        lines.append(("Into", self._into(run) if found["action"] == "decision" else ""))
        return "\n".join([*([f"Overview: {overview}"] if overview else []), *(f"{label}: {text}" for label, text in lines if text)])

    def _into(self, run: Run) -> str:
        """Where this sweep's decision would go."""
        repo = Path(run.repo_path)
        workflow = workflow_source(repo, run.repo)
        if workflow is None:
            return "no workflow.md, so you'd add it by hand"
        return learn.into(workflow, learn.shared_workflow(repo, run.repo))

    def _decide(self, run: Run, found: dict[str, Any]) -> None:
        """Written to the workflow.md in use, and only a line you've said yes to: after your guidance the agent rewrites items you aren't shown. No file is made for the repo, as it would hide the shared one."""
        workflow = workflow_source(Path(run.repo_path), run.repo)
        line, remove = learn.bare(found["line"]), bool(found.get("remove"))
        by_hand = f"{'delete' if remove else 'add'} `- {line}` under {learn.DECISIONS} in {workflow or 'a workflow.md'} by hand"
        if not remove and (kind := leaks.kind_of(line)):  # first, as the other reasons quote the line
            why = leaks.refusal(kind)
        elif workflow is None:
            why = f"there's no workflow.md, so {by_hand}"
        elif _agreed_as(found) not in run.agreed:
            why = f"you haven't said yes to this line, so if you want it, {by_hand}"
        elif remove and not learn.remove_decision(workflow, line):
            why = f"it isn't one of the standing decisions in {workflow}"
        else:
            if not remove:
                learn.add_decision(workflow, line)
            self.store.event(run, "decision_kept")
            return
        run.left_alone.append(f"{self._what(run, found)}: {why}.")
        self.store.event(run, "left_alone", work_item="", why=why)

    def _do(self, run: Run, found: dict[str, Any]) -> None:
        """A work item with a run that's still going, or that's out of the sweep's reach, is left alone, and the sweep says so."""
        source = self.source_for(run)
        key = found.get("key", "")
        if found["action"] == "decision":  # before the checks on its work item, as it has none
            self._decide(run, found)
        elif found["action"] == "create":
            body, one = found["body"], learn.correction(self.store, run, found)
            if one:  # written here, as is what it was seen in, so a learn sweep's work item can't leave them out
                body += (
                    f"\n\n## Done when\n\n- A test that fails on the mistake and passes once the guard is in: {found['test']}\n"
                    f"- The guard ({found['guard']}): {found['check']}\n\nCorrection: {one['key']}, seen on {len(one['prs'])} PRs"
                )
            seen = learn.cited(self.store, run, found)
            work_item = source.create(found["title"], body + (f"\n\nSeen in: {seen}" if seen else ""), found.get("size", ""), found.get("risk", ""))
            self.store.event(run, "created", work_item=work_item, title=found["title"])
            if one:
                for key in learn.asked_with(self.store, run, one["key"]):
                    self.store.event(run, "correction", correction=key, state="approved", work_item=work_item, guard=found["guard"], asked=one["key"])
        elif found["action"] == "skip":
            pass
        elif why := self._blocked(run.repo, key) or source.out_of_reach(key):  # the run first, as a running work item is claimed, so it's left the backlog
            run.left_alone.append(f"{self._what(run, found)}: {why}.")
            self.store.event(run, "left_alone", work_item=key, why=why)
        elif found["action"] == "close":
            source.close_work_item(key, self.mark + found["why"])
        else:
            source.comment(key, self.mark + found["text"])

    def _blocked(self, repo: str, key: str) -> str:
        """A finished run, dropped or not, is no longer working on its work item."""
        if not self.store.exists(repo, key):
            return ""
        found = self.store.load(repo, key)
        return "" if found.stands == "finished" else f"it has a run, {found.state}"

    def _settle(self, run: Run, step: dict[str, Any]) -> None:
        """Your answers are collected first. Guidance is a decision, not a draft, so the agent acts on it and nothing is asked again unless it has a real question."""
        proposals = self._proposals(run)
        if run.pipeline["steps"][run.index_of(step["report"])].get("learns"):
            proposals = self._backed(run, proposals)
            self._propose(run, proposals)
        if run.sent < len(proposals):
            self._tidy(run)  # its agent has finished, so there's nothing in the workspace for you
            self._wait(run, self._question(run), "gate")
            return
        if "guide" in run.decided.values() and not run.revised:
            files = self.store.files(run)
            shutil.copyfile(files / "proposals.json", files / "proposals-answered.json")  # what the rework is compared with
            run.revised = True
            run.ended(step["id"], "guided")
            run.reworking = [step["id"], step["report"], ""]
            run.step, run.phase = run.index_of(step["report"]), ""
            return
        for number, found in enumerate(proposals, 1):
            if run.decided.get(str(number)) != "skip" and number not in run.applied:
                self._do(run, found)
                run.applied.append(number)  # so a retry after a failure doesn't repeat it
                self.save(run)
        run.ended(step["id"], "settled")
        run.step, run.phase = run.step + 1, ""

    def _propose(self, run: Run, proposals: list[dict[str, Any]]) -> None:
        """Each correction is in the ledger before you're asked, so no other sweep asks too. This runs again on later ticks, and logs each once."""
        for found in proposals:
            if one := learn.correction(self.store, run, found):
                # The asked key goes last, so a tick killed here logs the rest next time.
                for key in reversed(learn.question(self.store, run, one["key"])):
                    self.store.event(run, "correction", correction=key, state="proposed", guard=found["guard"], asked=one["key"])

    def _release_keys(self, run: Run) -> None:
        """A work item closed before any run took it leaves no event, so the tracker is asked, and its key released. A run's own events decide for a work item that has one."""
        source = self.source_for(run)
        ask = getattr(source, "filed_closed", None)
        if ask is None:
            return
        for key, one in learn.ledger(self.store.history(), run.repo).items():
            if one["state"] != "approved" or self.store.exists(run.repo, one["work_item"]):
                continue
            try:
                if ask(one["work_item"]):
                    self.store.event(run, "correction", correction=key, state="released", work_item=one["work_item"])
            except STOPS as failed:  # the key stays held, and the next sweep asks again
                self.store.event(run, "check_failed", reason=str(failed))

    def _backed(self, run: Run, proposals: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """What the rounds don't back is never asked. Answers go by place in the list, so an item is only taken out before the first. After your guidance only what the agent changed or added is checked, and what fails becomes a skip. An approved one it added is listed as left alone, and one it changed stops the run."""
        if not run.revised and (run.sent or run.decided):
            return proposals
        why = {place: reason for place, reason in learn.unbacked(proposals, self.store, run, self.clock()).items() if run.decided.get(str(place + 1)) != "skip" and place + 1 not in run.applied}
        answered: list[dict[str, Any]] = []
        listed = False
        if run.revised:
            saved = self.store.files(run) / "proposals-answered.json"
            if listed := saved.exists():  # without it, everything counts as changed, and nothing as added
                answered = json.loads(saved.read_text(encoding="utf-8"))
            why = {place: reason for place, reason in why.items() if place >= len(answered) or proposals[place] != answered[place]}
        if not why:
            return proposals
        approved = [place for place in why if run.decided.get(str(place + 1)) == "do"]
        stops = [place for place in approved if not listed or place < len(answered)]  # one the rework added has no version of yours to put back
        for place in stops or why:  # a stop changes nothing, so only what stopped it is logged
            what = self._what(run, proposals[place])
            if answer := run.decided.get(str(place + 1)):
                self.store.event(run, "not_asked", what=what, why=why[place], decided=answer)
            else:
                self.store.event(run, "not_asked", what=what, why=why[place])
        if stops:
            was = answered or proposals  # named as you saw it
            named = " ".join(f"You approved proposal {place + 1}, {self._what(run, was[place])}, but its rework isn't backed: {why[place]}." for place in stops)
            raise Park(f"{named} Drop the sweep, or put the version you approved back in {self.store.files(run) / 'proposals.json'} and retry.", "changed")
        for place in approved:  # added by the rework, or it would have stopped above
            run.left_alone.append(f"{self._what(run, proposals[place])}: you approved it, but it isn't backed: {why[place]}.")
        if approved:
            self.save(run)  # filing the rest can fail, and a skip isn't checked again
        if run.revised:
            kept = [{"action": "skip"} if place in why else found for place, found in enumerate(proposals)]
        else:
            kept = [found for place, found in enumerate(proposals) if place not in why]
        (self.store.files(run) / "proposals.json").write_text(json.dumps(kept, indent=2), encoding="utf-8")
        return kept

    def _decided(self, run: Run, choice: str) -> Run:
        run.decided[str(run.sent + 1)] = choice
        run.sent += 1
        if run.sent < len(self._proposals(run)):
            run.reason = self._question(run)
            self.save(run)
            return run
        run.stands, run.reason = "working", ""
        self.save(run)
        return self.advance(run)

    def _answer(self, run: Run, note: str) -> Run:
        """n says no, and it's remembered so the next sweep doesn't ask again. Anything else is guidance for the agent."""
        if note.strip().lower() != "n":
            self._note(run, "feedback.md", f"Proposal {run.sent + 1}: {self._said(note)}")
            self.store.event(run, "guided", proposal=run.sent + 1)
            return self._decided(run, "guide")
        found = self._proposals(run)[run.sent]
        seen = self.store.read(SWEEPS)
        entry = seen.setdefault(f"{run.repo}/{run.sweeping}", {})
        line = f"{'Removing: ' if found.get('remove') else ''}{found['line']}" if found["action"] == "decision" else ""
        entry["declined"] = list(dict.fromkeys([*entry.get("declined", []), found.get("title") or line or found.get("why", "")]))
        self.store.write(SWEEPS, seen)
        if one := learn.correction(self.store, run, found):
            for key in learn.asked_with(self.store, run, one["key"]):
                self.store.event(run, "correction", correction=key, state="rejected", guard=found["guard"], asked=one["key"])
        self.store.event(run, "skipped", proposal=run.sent + 1)
        return self._decided(run, "skip")

    def _clear_branch(self, old: Run, base: str, below: str) -> None:
        """A run that ended can leave its branch with no worktree: features/leftovers.md. One with no commits of its own goes, so the start makes it afresh on the base."""
        repo = Path(old.repo_path)
        if old.landed != "dropped" or old.worktree or old.on_a_pr or not old.branch or not self.tools.has_branch(repo, old.branch):
            return
        self.tools.look_alikes(repo, old.base)  # a tag counts 0 commits here
        at = self.tools.head(repo, f"refs/heads/{old.branch}")
        if not self.tools.own_commits(repo, old.below_head or f"origin/{old.base}", at):
            try:
                self.tools.delete_branch(repo, old.branch, at)
            except ToolError as failed:
                raise Park(f"{old.branch} holds no work, and workshop can't make it afresh: {failed}") from failed
        elif below != old.below:  # it holds the commits of the PR it sat on too
            onto = f"{base} for {below}" if below else f"{base}, with no PR below it"
            raise Park(f"{old.branch} has commits of its own on {old.base}, so it can't move onto {onto}. Rename the branch to keep them, or delete it. Then start the work item again.")

    def _onto_new_base(self, old: Run, base: str, below: str) -> str:
        """Where a restarted branch sits on the PR below it. A restart that brings a new PR below moves the branch onto it, but only while the branch holds no commits of its own."""
        if below == old.below or not old.worktree or not Path(old.worktree).is_dir():
            return old.below_head if below == old.below else ""
        work = Path(old.worktree)
        self.tools.look_alikes(Path(old.repo_path), old.base, base)  # a tag counts 0 commits here, and the reset drops them
        if not self.tools.contains(work, self.tools.tip(work, base)):  # moved by hand already, or by a restart that stopped part way
            if self.tools.own_commits(work, old.below_head or f"origin/{old.base}"):
                raise Park(f"{old.branch} has commits of its own on {old.base}, so it can't move onto {base} for {below}. Move it by hand, or drop the run and start it again.")
            self.tools.reset_onto(work, base)
        return self.tools.fork_point(work, base)

    def _prepare(self, run: Run) -> None:
        if not run.command_pid:  # a command under way is left to end, and the next step looks
            try:
                self._park_look_alikes(run)
            except Park:
                if run.phase == "prompted":
                    run.phase = ""  # or a resume would take the report written while the name was there
                raise
        # Each part records what it made, so a resume skips what already exists.
        if run.worktree and not Path(run.worktree).is_dir() and (run.on_a_pr or not self._shares_checkout(run)):
            self._regrow(run)
        if not run.worktree:
            if run.check_of:  # a checkout of its own at one commit, so nothing the builder writes reaches it
                path = self.store.files(run) / "checkout"
                self.tools.checkout_at(Path(run.repo_path), path, run.start, run.base, self.store.load(run.repo, run.check_of).branch)
            elif run.on_a_pr:
                path, run.branch = self._pr_checkout(run)
                run.start = ""  # a checkout made again holds whatever the PR has now
            else:
                run.branch = f"workshop/{slug(run.key)}" + (AFTER_BRANCH if run.merged_by else "")  # the PR's branch has merged
                path = self.tools.worktree(Path(run.repo_path), run.branch, run.base)
            self._keep_earlier(self.store.files(run) / "work-item.md")
            self._park_look_alikes(run)  # the branch is known now, and ahead of the save so a retry comes back here
            run.worktree = str(path)
            if self.tools.local_settings(path) is None:  # a new checkout, even where an earlier one had this path
                self._forget_settings(run.worktree)
            if run.below and not run.below_head:
                run.below_head = self.tools.fork_point(path, run.base)
            if run.reviewed and not run.merged_by:  # back for new commits: its branch may be an old local one. After the merge it's a new branch from the base
                self.tools.follow_pr(path, run.branch, run.base)
                run.reviewed = run.reviewed if self.tools.contains(path, run.reviewed) else ""
            self._write_work_item(run)
            self.store.event(run, "worktree", path=run.worktree)
        if not (self.store.files(run) / "work-item.md").exists():  # the work item read above can be refused after the worktree is noted
            self._write_work_item(run)
        if run.resolving and not run.start:
            self._checked_out(run, Path(run.worktree))
        elif run.on_a_pr and not run.start:  # what a drop counts this run's commits from
            run.start = self.tools.head(Path(run.worktree))
            run.began_level = run.replying and self._level(run)
        if not run.pane:
            # A fix in the delivery's checkout opens the delivery's workspace, and herdr would relabel it after the fix.
            owner = next((r.key for r in self.store.all() if r.repo == run.repo and r.key != run.key and r.worktree == run.worktree), run.key)
            run.pane = self.tools.workspace(Path(run.worktree), run.key) if run.check_of else self.tools.linked(Path(run.repo_path), Path(run.worktree), owner)
            if self._shares_checkout(run):  # that's the delivery's workspace, and its pane holds the delivery's agent
                run.pane = self.tools.split(run.pane, Path(run.worktree))
        if not run.agent:
            mark = hashlib.sha256(f"{run.repo}/{run.key}".encode()).hexdigest()[:6]  # ahead of the key, as herdr's names are unique across repos and get cut at the end
            run.agent = f"ws-{mark}-{slug(run.key)}"[:AGENT_NAME]
