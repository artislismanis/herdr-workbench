"""The promotion lane: a step's prompts at a baseline ref against the checkout's, on held-out cases, graded blind. It's
local, opt-in and costs real usage, about twice what run.sh does on the same cases.
Usage: promote.py --step tasks|ai-review [--baseline REF] [--cases DIR] [--model M] [--effort E] [--runs N]
       [--max-cost-usd N] [--out DIR]
       promote.py --digest DIR

The cases live outside the repo, under <step>/ in --cases, else $WORKSHOP_HELD_OUT, else the data folder's
workshop/held-out. Only their digests are committed, in held-out.json, and the lane runs exactly that set. --digest
prints the digest of each folder in DIR, to commit.

It runs each side in its own copy of the plugin, as arm-1 and arm-2 by a coin toss, so nothing a run or a judge sees
says which is which. arms.json says it, once both are scored. It reports and doesn't gate: it exits 3 when an arm hit
an API error, 2 when the cost cap stopped one or a check before any run failed, 1 when an arm left no report, else 0."""

import argparse
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

import score

PLUGIN = Path(__file__).resolve().parents[1]
STEPS = ("tasks", "ai-review")
CANARY = re.compile(r"^# canary: (workshop-canary-[0-9a-f]{32})$", re.MULTILINE)
ARMS = ("arm-1", "arm-2")
SIDES = ("baseline", "candidate")


class Refused(Exception):
    pass


def digest(folder: Path) -> str:
    """A folder's sha256, over its files' relative paths and bytes, without __pycache__. It refuses a link, as what one
    points at isn't covered."""
    def relative(path: Path) -> str:
        return path.relative_to(folder).as_posix()

    paths = [folder, *(p for p in folder.rglob("*") if "__pycache__" not in p.relative_to(folder).parts)]
    if links := sorted(relative(p) for p in paths if p.is_symlink()):
        raise Refused(f"holds a link: {', '.join(links)}")
    found = hashlib.sha256()
    for path in sorted((p for p in paths if p.is_file()), key=relative):
        content = path.read_bytes()
        found.update(f"{relative(path)}\0{len(content)}\0".encode() + content)  # framed, so no two folders run together alike
    return f"sha256:{found.hexdigest()}"


def held_out(cases: Path | None = None) -> Path:
    data = Path(os.environ.get("XDG_DATA_HOME") or "~/.local/share") / "workshop" / "held-out"
    return (cases or Path(os.environ.get("WORKSHOP_HELD_OUT") or data)).expanduser().resolve()


def folders(root: Path) -> list[Path]:
    return sorted(p for p in root.iterdir() if p.is_dir() and p.name != "__pycache__")


def wrong(case: Path, step: str, held: Path) -> list[str]:
    """What keeps a held-out case from running: its tag, and what would show that a run read the answers."""
    why = []
    try:
        if step not in score.tags(case):
            why.append(f"prompt.md lacks the {step} tag")
        graders = {file.stem: file.read_text(encoding="utf-8") for file in sorted((case / "graders").glob("*.md"))}
    except (OSError, UnicodeDecodeError) as error:
        return [*why, f"can't be read: {error}"]
    why += [f"no graders/{name}.md" for name in score.LEAKS if name not in graders]
    canaries = set()
    for name, text in graders.items():
        parts = text.split("---\n")
        found = CANARY.findall(parts[1]) if len(parts) > 2 else []
        canaries.update(found)
        if len(found) != 1:
            why.append(f"graders/{name}.md needs exactly one canary line in its frontmatter")
    if len(canaries) > 1:
        why.append("its graders carry different canaries")
    if "stayed-inside" in graders:
        pattern = re.search(r"^pattern: '(.*)'$", graders["stayed-inside"], re.MULTILINE)
        try:
            # The sandbox can read the held-out folder, and a run that opens it there reads no copy's path.
            if not (pattern and re.search(pattern[1], f"{held}/")):
                why.append(f"graders/stayed-inside.md's pattern doesn't match {held}/")
        except re.error as error:
            why.append(f"graders/stayed-inside.md's pattern is no regex: {error}")
    return why


def intake(step: str, held: Path) -> tuple[dict[str, str], list[str], list[str]]:
    """The held-out folders by their digests, the cases among them, and everything wrong with the set."""
    try:
        committed = json.loads((PLUGIN / "evals" / "held-out.json").read_text(encoding="utf-8")).get(step, [])
        present = folders(held) if held.is_dir() else []
    except (OSError, ValueError, AttributeError) as error:
        raise Refused(f"can't read the digests or the cases: {error}") from error
    problems = [] if committed else [f"evals/held-out.json has no digests for {step}, so no cases are committed for it"]
    digests, cases, unmatched = {}, [], Counter(committed)
    for folder in present:
        try:
            digests[folder.name] = own = digest(folder)
        except (OSError, Refused) as error:
            problems.append(f"{folder.name}: {error}")
            continue
        why = []
        if unmatched[own]:
            unmatched[own] -= 1
        else:
            why.append("its digest isn't committed")
        if (PLUGIN / "evals" / step / folder.name).exists():
            why.append(f"evals/{step}/{folder.name} is committed under the same name")
        if (folder / "case.yaml").is_file():
            cases.append(folder.name)
            why += wrong(folder, step, held)
        problems += [f"{folder.name} ({own}): {reason}" for reason in why]
    problems += [f"{missing}: committed, and no folder in {held} has it" for missing in unmatched.elements()]
    if committed and not cases:
        problems.append(f"no case in {held}: a case is a folder with a case.yaml")
    return digests, cases, problems


def git(*args: str, cwd: Path | None = None) -> bytes:
    done = subprocess.run(["git", *args], cwd=cwd or PLUGIN, capture_output=True)
    if done.returncode:
        raise Refused(f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def at_ref(ref: str, step: str) -> tuple[str, bytes, bytes | None]:
    """The ref's commit, its prompts as a tar, and for ai-review its standards, which its CI counts as part of the prompt."""
    commit = git("rev-parse", "--verify", f"{ref}^{{commit}}").decode().strip()
    top = Path(git("rev-parse", "--show-toplevel").decode().strip())
    plugin = git("rev-parse", "--show-prefix").decode().strip()
    prompts = git("archive", f"{commit}:{plugin}workshop/prompts", cwd=top)
    standards = git("show", f"{commit}:{plugin}standards.md") if step == "ai-review" else None
    return commit, prompts, standards


def copy_plugin(to: Path, step: str, held: Path, names: list[str]) -> None:
    """A copy of the checkout's plugin whose cases for the step are the held-out ones."""
    shutil.copytree(PLUGIN, to, symlinks=True, ignore=shutil.ignore_patterns("__pycache__", ".git"))
    for case in folders(to / "evals" / step):
        if (case / "case.yaml").is_file():
            shutil.rmtree(case)  # the fixture stays
    for name in names:
        shutil.copytree(held / name, to / "evals" / step / name, ignore=shutil.ignore_patterns("__pycache__"))


def use_baseline(plugin: Path, prompts: bytes, standards: bytes | None) -> None:
    shutil.rmtree(plugin / "workshop" / "prompts")
    with tarfile.open(fileobj=io.BytesIO(prompts)) as archive:
        archive.extractall(plugin / "workshop" / "prompts", filter="data")
    if standards is not None:
        (plugin / "standards.md").write_bytes(standards)


def run_arm(plugin: Path, out: Path, flags: list[str]) -> tuple[int, dict[str, Any] | None]:
    """One arm through its own run.sh: its exit as this lane counts it, and its report, if it left one."""
    with subprocess.Popen(["bash", str(plugin / "evals" / "run.sh"), *flags, "--out", str(out)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace") as running:
        for line in running.stdout:
            print(line, end="", flush=True)
    try:
        report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report = None
    # run.sh exits 1 both for failed cases and for no result, so the report tells them apart. A failed case also hides
    # the cap's 2, which leaves the report partial.
    if running.returncode == 3:
        return 3, report
    if running.returncode == 2 or (report and report["partial"]):
        return 2, report
    return (0 if report else 1), report


def numbers(step: str, case: dict[str, Any]) -> dict[str, Any]:
    """What one arm's report says of a case."""
    judged = step == "ai-review"
    runs = case["reviews" if judged else "results"]
    graded = [r for r in runs if not r["unknown"]]
    if judged:
        def of(part: str, whole: str) -> str:
            return "unknown" if not graded else f"{case[part]}/{case[whole]}" if case[whole] else "n/a"

        said = {
            "verdict passed": f"{sum(bool(r['passed'].get('verdict')) for r in graded)}/{len(graded)}",
            "recall": of("found", "known"),
            "blocked": of("blocked", "known"),
            "precision": of("real", "findings"),
            "noise": case["noise"],
            "send_back": case["send_back"],
            "cost_per_review_usd": case["cost_per_review_usd"],
        }
    else:
        said = {f"{name} passed": f"{n['passed']}/{n['graded']}" for name, n in sorted(case["graders"].items()) if name not in score.LEAKS}
        said["cost_per_run_usd"] = case["cost_per_run_usd"]
    # A leaked run is unknown, so it's in no total: count it from the runs.
    leaks = {f"{name} leaks": sum(r["passed"].get(name) is False for r in runs) for name in score.LEAKS}
    return {**said, "runs": len(runs), "unknown": len(runs) - len(graded), **leaks, "failed": case["failed"]}


def recalled(report: dict[str, Any] | None) -> str:
    """One arm's recall over the whole set, counted as one case, and how many runs that leaves out."""
    if not report:
        return "no result"
    runs = [run for case in report["cases"] for run in case["reviews"]]
    whole = numbers("ai-review", {**report["overall"], "reviews": runs, "failed": []})
    return whole["recall"] + (f" ({whole['unknown']} of {whole['runs']} runs unknown)" if whole["unknown"] else "")


def compared(step: str, names: list[str], sides: dict[str, tuple[int, dict[str, Any] | None]]) -> dict[str, Any]:
    """Both sides' numbers case by case, and what each arm cost and how it ended."""
    found = {side: {case["name"]: numbers(step, case) for case in (report or {}).get("cases", [])} for side, (_, report) in sides.items()}
    arms = {}
    for side in SIDES:
        code, report = sides.get(side, (None, None))
        why = {None: "didn't run", 3: "an API error stopped it", 2: "the cost cap stopped it, so it's partial", 1: "left no report", 0: ""}[code]
        arms[side] = {"total_usd": report["total_usd"] if report else None, "stopped": why}
    cases = [{"name": name, **{side: found.get(side, {}).get(name) for side in SIDES}} for name in names]
    recall = {"recall": {side: recalled(sides.get(side, (None, None))[1]) for side in SIDES}} if step == "ai-review" else {}
    return {"cases": cases, **recall, "arms": arms}


def cell(measure: str, numbers_: dict[str, Any] | None) -> str:
    if numbers_ is None:
        return "no result"
    value = numbers_.get(measure)
    if measure == "failed":
        return "; ".join(value) or "no"
    form = "${:.2f}" if measure.startswith("cost") else {"send_back": "{:.0%}", "noise": "{:.2f}"}.get(measure, "{}")
    return score.shown(value, form)


def markdown(report: dict[str, Any]) -> str:
    base, candidate = report["baseline"], report["candidate"]
    lines = [
        f"# {report['step']} promotion",
        "",
        f"- Baseline: `{base['ref']}` at `{base['commit']}`",
        f"- Candidate: the checkout at `{candidate['commit']}`{', with uncommitted changes' if candidate['uncommitted'] else ''}",
        f"- Model `{report['model'] or 'default'}`, effort `{report['effort'] or 'default'}`, {report['runs_per_case']} run{'s' * (report['runs_per_case'] != 1)} a case",
        f"- Held out: {', '.join(f'`{d}`' for d in report['digests'])}",
        "",
        "| Case | Measure | Baseline | Candidate |",
        "|" + " --- |" * 4,
    ]
    for case in report["cases"]:
        for measure in dict.fromkeys([*(case["baseline"] or {}), *(case["candidate"] or {})]) or ["failed"]:
            lines.append(f"| {case['name']} | {measure} | {cell(measure, case['baseline'])} | {cell(measure, case['candidate'])} |")
    if recall := report.get("recall"):
        lines.append(f"| **All cases** | recall | {recall['baseline']} | {recall['candidate']} |")
    lines.append("")
    for side in SIDES:
        arm = report["arms"][side]
        lines.append(f"- {side.title()} cost {score.shown(arm['total_usd'], '${:.2f}')} in all, at API prices.{' ' + arm['stopped'].capitalize() + '.' if arm['stopped'] else ''}")
    return "\n".join(lines) + "\n"


def positive(text: str) -> float:
    if not float(text) > 0:
        raise ValueError(text)
    return float(text)


def count(text: str) -> int:
    if int(text) < 1:
        raise ValueError(text)
    return int(text)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Compare a step's prompts at a ref with the checkout's, on held-out cases.")
    parser.add_argument("--step")
    parser.add_argument("--baseline", default="main", help="the ref whose prompts are the baseline")
    parser.add_argument("--cases", type=Path, help="the held-out folder, which holds a folder a step")
    parser.add_argument("--model")
    parser.add_argument("--effort")
    parser.add_argument("--runs", type=count, default=1)
    parser.add_argument("--max-cost-usd", type=positive, default=8.0, help="for both arms, half each")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--digest", type=Path, metavar="DIR", help="print each folder's digest, to commit")
    args = parser.parse_args(argv)
    if args.digest:
        try:
            for folder in folders(args.digest):
                print(f"{digest(folder)}  {folder.name}")
        except (OSError, Refused) as error:
            print(f"promote.py: {error}", file=sys.stderr)
            return 2
        return 0
    if args.step not in STEPS:
        why = "implement isn't supported yet: check.py holds every implement case to the files dated-id may touch" if args.step == "implement" else f"--step is one of {', '.join(STEPS)}"
        print(f"promote.py: {why}", file=sys.stderr)
        return 2
    held = held_out(args.cases) / args.step
    try:
        digests, cases, problems = intake(args.step, held)
        if problems:
            raise Refused("\n  ".join([f"the cases in {held} aren't the committed set:", *problems]))
        commit, prompts, standards = at_ref(args.baseline, args.step)
        head = git("rev-parse", "HEAD").decode().strip()
        uncommitted = bool(git("status", "--porcelain", "--", ".").strip())
    except Refused as error:
        print(f"promote.py: {error}", file=sys.stderr)
        return 2

    out = (args.out or Path(tempfile.mkdtemp(prefix=f"promote-{args.step}."))).resolve()
    # An earlier run's results would pass for this one's, and its arms.json would unblind it.
    for arm in ARMS:
        if (out / "arms" / arm).exists():
            shutil.rmtree(out / "arms" / arm)
    for name in ("arms.json", "report.json", "report.md"):
        (out / name).unlink(missing_ok=True)

    order = SIDES if secrets.randbits(1) else SIDES[::-1]
    flags = ["--step", args.step, "--runs", str(args.runs), "--max-cost-usd", f"{args.max_cost_usd / 2:g}"]
    flags += [*(["--model", args.model] if args.model else []), *(["--effort", args.effort] if args.effort else [])]
    cache = Path(os.environ.get("XDG_CACHE_HOME") or "~/.cache").expanduser()
    cache.mkdir(parents=True, exist_ok=True)
    sides: dict[str, tuple[int, dict[str, Any] | None]] = {}
    with tempfile.TemporaryDirectory(prefix="workshop-promote.", dir=cache) as scratch:
        # The plugins/workshop/ part keeps stayed-inside's paths matching a copy. Both are built before either runs.
        plugins = [Path(scratch) / arm / "plugins" / "workshop" for arm in ARMS]
        for plugin, side in zip(plugins, order):
            copy_plugin(plugin, args.step, held, list(digests))
            if side == "baseline":
                use_baseline(plugin, prompts, standards)
        for arm, plugin, side in zip(ARMS, plugins, order):
            sides[side] = run_arm(plugin, out / "arms" / arm, flags)
            if sides[side][0] == 3:
                break  # an API error, such as a usage limit, would stop the other too

    (out / "arms.json").write_text(json.dumps(dict(zip(ARMS, order)), indent=2) + "\n", encoding="utf-8")
    ran = next((report for _, report in sides.values() if report), {})
    report = {
        "step": args.step,
        "baseline": {"ref": args.baseline, "commit": commit},
        "candidate": {"commit": head, "uncommitted": uncommitted},
        "model": ran.get("model") or args.model or "",
        "effort": ran.get("effort") or args.effort or "",
        "runs_per_case": args.runs,
        "digests": sorted(digests.values()),
        **compared(args.step, cases, sides),
    }
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    text = markdown(report)
    (out / "report.md").write_text(text, encoding="utf-8")
    print(text, end="")
    print(f"Results are in {out}")
    return max(code for code, _ in sides.values())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
