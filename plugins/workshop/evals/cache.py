"""Keeps each passing case's scored result, keyed by what went into it, so run.sh can skip a case where nothing did
change (#429).
Usage: cache.py key --step S --case C --model M --effort E --runs N --version V --tools T...
       cache.py fetch <store/step> <key> <out case folder>    exits 1 on a miss
       cache.py store <store/step> <key> <out case folder> <report.json> --from RUN
       cache.py prune <store/step> <key>...                   drops every other entry"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import render

HERE = Path(__file__).resolve().parent
HARNESS = ("run.sh", "score.py", "check.py", "render.py", "merge.py", "severity.md", "cache.py")
RESULT = "aggregate-result.json"
SOLO = ("tasks", "implement")  # the prompts ticket-solo's one agent gets, which a solo case follows


def hashed(folder: Path) -> dict[str, str]:
    """Each file under a folder by its path, without git's, caches and the built prompt, which names a fresh commit."""
    found = {}
    for top, folders, names in os.walk(folder):
        folders[:] = [f for f in folders if f not in (".git", "__pycache__")]
        links = [f for f in folders if (Path(top) / f).is_symlink()]
        for name in [*names, *links]:
            path = Path(top) / name
            at = path.relative_to(folder).as_posix()
            if not (at.startswith("run/prompt-") and at.endswith(".md")):
                found[at] = hashlib.sha256(os.readlink(path).encode() if path.is_symlink() else path.read_bytes()).hexdigest()
    return found


def key(step: str, case: str, model: str, effort: str, runs: int, version: str, tools: list[str], root: Path = HERE) -> str:
    """A hash of all a case's result depends on. Its repo is built to take it, so what the case reaches outside its
    own folder counts too, without a list of paths to keep."""
    folder = root / step / case
    with tempfile.TemporaryDirectory() as work:
        def said(*command: str) -> str:
            return subprocess.run(command, cwd=work, capture_output=True, text=True, check=True).stdout

        said("bash", str(folder / "place-files.sh"))
        if step == "walk":  # no repo, and no one prompt: the folder's prompts are part of what the agent reads
            built = {path.name: path.read_text(encoding="utf-8").replace(os.path.realpath(work), "/case") for path in Path(work, "run").iterdir()}
            return digest(root, folder, model, effort, runs, version, tools, {"run": built})
        branch = said("git", "branch", "--show-current").strip()
        again = render.rounds(Path(work) / "run", step)
        built = {
            "tree": hashed(Path(work)),
            "committed": said("git", "ls-tree", "-r", "HEAD"),  # the same files, left uncommitted, are another diff
            "branch": branch,
        }
        if again:  # a later round judges a diff between commits, so what the earlier ones held counts too
            built["history"] = said("git", "log", "--format=%T")
    place = (Path("/case/run"), "base")

    # A review's prompt points to its pack, whose own text is hashed with the run folder.
    packed = {"packed": "pack.txt"} if step in ("ai-review", "security") else {}

    def rendered(name: str, *pipeline: str) -> str:
        return render.render(name, *place, branch, *pipeline, **packed)

    if again:
        prompt = render.render_again(step, *place, "since", "now", branch, **packed)
    else:
        prompt = [rendered(name, "ticket-solo") for name in SOLO] if step == "solo" else rendered(step)
    # The prompt as rendered, so contract.md, the commit rules and the pipeline count, and not only the step's own file.
    return digest(root, folder, model, effort, runs, version, tools, {"prompt": prompt, **built})


def digest(root: Path, folder: Path, model: str, effort: str, runs: int, version: str, tools: list[str], given: dict) -> str:
    """The key over what a case was given and what every case's result depends on."""
    inputs = {
        **given,
        "case": hashed(folder),
        "harness": {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in HARNESS},
        "model": model,
        "effort": effort,
        "runs": runs,
        "version": version,
        "tools": tools,
    }
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def fetch(store: Path, hit: str, out: Path) -> bool:
    """Writes a stored case where the runner would have left it, marked as reused and costing nothing."""
    entry = store / hit
    if not (entry / "entry.json").is_file():
        return False
    saved = json.loads((entry / "entry.json").read_text(encoding="utf-8"))
    result = json.loads((entry / RESULT).read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    if (entry / "report.html").is_file():
        shutil.copy(entry / "report.html", out / "report.html")
    marked = {**result, "costUsd": 0, "cases": [{**case, "reused": saved} for case in result["cases"]]}
    (out / RESULT).write_text(json.dumps(marked, indent=2) + "\n", encoding="utf-8")
    print(f"{out.name}: reused from {saved['from']}")
    return True


def keep(store: Path, hit: str, out: Path, report: Path, source: str) -> None:
    """Stores a case that was fully graded and passed. Any other runs again next time."""
    if not (report.is_file() and (out / RESULT).is_file()):
        return
    result = json.loads((out / RESULT).read_text(encoding="utf-8"))
    cases = json.loads(report.read_text(encoding="utf-8"))["cases"]
    scored = next((case for case in cases if case["name"] == out.name), None)
    if result.get("partial") or not scored or scored["failed"] or scored["unknown"]:
        return
    runs = scored.get("reviews", scored.get("results", []))  # ai-review's, or another step's
    if any(said.get("error") for run in runs for said in run.get("llm", {}).values()):  # a grader our judge couldn't decide
        return
    entry = store / hit
    shutil.rmtree(entry, ignore_errors=True)
    entry.mkdir(parents=True)
    shutil.copy(out / RESULT, entry / RESULT)
    if (out / "report.html").is_file():
        shutil.copy(out / "report.html", entry / "report.html")
    # Written last: an entry without it is a miss.
    (entry / "entry.json").write_text(json.dumps({"from": source, "scored": scored}, indent=2) + "\n", encoding="utf-8")


def prune(store: Path, used: list[str]) -> None:
    """Drops the entries no case's key names now, so the store doesn't grow with every change."""
    for entry in store.iterdir():
        if entry.is_dir() and entry.name not in used:
            shutil.rmtree(entry)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Keep eval results by what went into them.")
    commands = parser.add_subparsers(dest="command", required=True)
    keyed = commands.add_parser("key")
    for flag in ("--step", "--case", "--model", "--effort", "--version"):
        keyed.add_argument(flag, required=True)
    keyed.add_argument("--runs", type=int, required=True)
    keyed.add_argument("--tools", nargs="*", default=[])
    for name, paths in (("fetch", ("out",)), ("store", ("out", "report"))):
        command = commands.add_parser(name)
        command.add_argument("store", type=Path)
        command.add_argument("key")
        for path in paths:
            command.add_argument(path, type=Path)
        if name == "store":
            command.add_argument("--from", dest="source", required=True)
    pruned = commands.add_parser("prune")
    pruned.add_argument("store", type=Path)
    pruned.add_argument("keys", nargs="*")
    args = parser.parse_args(argv)
    if args.command == "key":
        print(key(args.step, args.case, args.model, args.effort, args.runs, args.version, args.tools))
    elif args.command == "fetch":
        return 0 if fetch(args.store, args.key, args.out) else 1
    elif args.command == "store":
        keep(args.store, args.key, args.out, args.report, args.source)
    else:
        prune(args.store, args.keys)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
