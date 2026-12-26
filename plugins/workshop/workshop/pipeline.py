"""Pipelines are data. Loading validates them, so a bad file fails before any work starts."""

import os
import re
import tomllib
from importlib import resources
from pathlib import Path
from typing import Any, Callable

from .review import section

ID = r"[\w-]+"  # a session id that is safe in a file name
OUTER_STATE = "WORKSHOP_OUTER_STATE_ROOT"  # for an agent in a live check, the state folder of the workshop outside it
KINDS = ("agent", "gate", "command", "proof", "draft_pr", "ci", "copilot")
PUBLISH = ("pr", "ticket")
EFFORTS = ("low", "medium", "high", "xhigh")  # no max: the setting a resume relies on refuses it
SUBAGENT_MODEL = "sonnet"  # what an agent's own sub-agents run on, for a step that sets none
FIGURES = ("cost", "minutes", "rounds", "stops", "later_bugs", "ci_failures")  # what can decide or guard a trial, where lower is better: features/trial.md
EFFORT = "medium"  # for a step that sets none, so custom steps and ones workshop slots in get it too
RENAMED = {"prepare": "large", "prepare-medium": "medium"}  # old pipeline names that a config may still use
SECTIONS = ("Requirements", "Design")  # what a gate can write to a work item, in the order they read
STAGES = ("planned", "designed")
SIZES = ("S", "M", "L")  # how much preparing a new work item gets
RISKS = ("low", "medium", "high")  # how much could go wrong building it
# The commands that act for the person, each with the words after its name that make it act. The `use-workshop` skill lists them under "Acts for the person", and a test holds the two together.
# Left out: follow-up, which contract.md has a run agent run on the person's ask, and reset-auto, which has its own rule in agent_settings.
ACTING = {
    **dict.fromkeys(("answer", "retry", "rethink", "override", "drop", "tidy", "approve", "send-to", "keep", "merge", "merge-listed", "merge-cancel", "merge-after", "claim", "resume", "start", "prepare", "sweep", "pr", "reply", "rerequest", "fix-ci", "fix-conflict", "review", "talk"), " *"),
    **dict.fromkeys(("finish", "schedule", "update"), "*"),
    # The bare form reads. A trailing space keeps `pr` from taking in `pr-context`, and `answer` from taking in `answers`.
    # Named by the words that act, as no glob tells a redirect from them.
    **dict.fromkeys(("decisions", "digest"), (" go*", " no*")),
    "reconcile": (" apply*", " skip*"),
    "follow-ups": (" file*", " skip*"),
    "workstream": (" on*", " off*", " open*"),
    "cause": " * *",
    "focus": " *--top*",  # `--top` sets the top item, wherever it stands. The rest reads
    "lead": " *--fresh*",  # it closes the chat the Principal has open. The bare form goes to the tab
    "wait": "*",  # one that a run agent ran would keep from a lead what it was told: features/lead_wait.md
}
STEP_KEYS = {"id", "stage", "queues", "parts", "kind", "prompt", "again", "read_only", "fresh", "verdict", "then", "model", "effort", "advisor", "minutes", "soft_minutes", "output", "publish", "report", "interactive", "section", "label", "proposes", "learns", "proposals", "ask", "go", "change", "mcp", "workshop_commands", "tools", "skills", "subagent_model", "rubric", "own", "trial", "no_writes", "panel"}
GATE_KEYS = {"id", "stage", "kind", "report", "section", "label", "proposals", "ask", "go", "change", "then"}
COMMAND_KEYS = {"id", "stage", "kind", "minutes", "verdict", "then"}
COMMAND_VERDICTS = ["PASS", "FAILED"]
FAILS = {"gate": ["REJECTED"], "ci": ["FAILED"], "proof": ["FAILED"], "copilot": ["COMMENTS"]}  # the one verdict a step of that kind can route, as it has no verdict list
CI_KEYS = {"id", "stage", "kind", "minutes", "then"}  # a proof step takes the same
RULE_KEYS = {"goto", "max", "prompt", "park", "last"}
SHIPPED = Path(__file__).resolve().parent.parent / "pipelines"
STEPS = SHIPPED.parent / "steps.toml"  # workshop's steps, which pipelines list by name
MARK = "<!-- workshop -->"  # above it, how to do the step, which a repo or you can replace; below, how it reports back
STANDARDS = SHIPPED.parent / "standards.md"  # the rules a repo without its own is judged by. Not in prompts/, where each .md is a step's prompt
REPO_STANDARDS = ".workshop/standards.md"  # a repo's own, only ever read from the base branch, so a change can't relax the rules it's judged by
REPO_PAIRS = ".workshop/pairs.toml"  # read from the worktree, as a change that renames a file has to fix its pair: features/pairs.md


INTERVIEW, WRITE = "interview-work-item", "write-work-item"
PARTS = {  # what each part of a work item decides. With both, the last one does
    "requirements": {"section": "Requirements", "label": "planned", "stage": "Plan"},
    "design": {"section": "Design", "label": "designed", "stage": "Design", "queues": True},
}
# By id, the step of steps.toml it is and the parts it covers. An id ending in one part covers that part, so a pipeline can list both.
PREPARES = {f"{step}{end}": (step, parts) for step in (INTERVIEW, WRITE) for end, parts in (("", list(PARTS)), *((f"-{part}", [part]) for part in PARTS))}
# By an old step name: the step that does its work, the prompt it had and the model it ran on. Its report stays `<old name>.md`: docs/reference/run-files.md
OLD_STEPS = {
    "requirements": ("interview-work-item-requirements", "grill-requirements.md", "opus"),
    "design": ("interview-work-item-design", "grill-design.md", "opus"),
    "grill-plan": ("interview-work-item", "grill-plan.md", "sonnet"),
    "draft-plan": ("write-work-item", "draft-plan.md", "sonnet"),
}
ONLY = re.compile(r"^<!-- only ((?:requirements|design|both|, ?)+) --> ?(.*)$")  # starts a line of a prompt that only some parts get. A misspelt one stays in the text, where it shows
LENT = ("security",)  # workshop's steps where a table that sets a prompt is a step of the repo's own
RUBRICS = ("high-risk",)  # a stricter bar a step's reviewer is also held to
HIGH_RISK = SHIPPED.parent / "rubric-high.md"  # beside STANDARDS, for the same reason
REVIEW = "REVIEW.md"  # its `## High risk` section is a repo's own high-risk rubric, only ever read from the base branch


def is_security(step: dict[str, Any]) -> bool:
    """Workshop's own security step. A repo's own may use the same prompt name, and there's no knowing the shape of its report."""
    return step.get("id") == "security" and step.get("prompt") == "security.md" and not step.get("own")


def moves_branch(step: dict[str, Any]) -> bool:
    """A step workshop slips in to move the branch: `restack`, or one of `fix-conflict`. None of them is a step of the repo's pipeline."""
    return step["id"] == "restack" or bool(step.get("clash"))


def read_together(steps: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Workshop's own `ai-review` with its own `security` straight after, where both send work back to one step. See docs/reference/pipelines.md."""
    ours_only = [step for step in steps if not moves_branch(step)]
    for first, second in zip(ours_only, ours_only[1:]):
        ours = first["id"] == "ai-review" and first.get("prompt") == "ai-review.md" and "NEEDS_YOU" in first.get("verdict", []) and not first.get("own")
        if ours and is_security(second):
            backs = {step.get("then", {}).get("CHANGES_NEEDED", {}).get("goto") for step in (first, second)}
            return (first, second) if len(backs) == 1 and None not in backs else None
    return None


def whole(value: Any, least: int) -> bool:
    """A whole number of at least that. TOML's true is an int to Python, so it's ruled out by name."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= least


class PipelineError(ValueError):
    reason_code = "broken"  # of a run it stops: reason_codes.py


def config_path() -> Path:
    return Path(os.environ.get("WORKSHOP_CONFIG", "~/.config/workshop/config.toml")).expanduser()


def config() -> dict[str, Any]:
    return tomllib.loads(config_path().read_text(encoding="utf-8"))


def state_root() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME", "~/.local/state")).expanduser() / "workshop"


def _yours(kind: str) -> Path:
    """Your pipelines or prompts for every repo."""
    return Path(os.environ.get(f"WORKSHOP_{kind.upper()}", f"~/.config/workshop/{kind}")).expanduser()


def config_folders() -> list[Path]:
    """Every folder your own settings are read from, config.toml's first."""
    return [config_path().parent, _repos(), _yours("pipelines"), _yours("prompts")]


def _repos() -> Path:
    """Where your settings for each repo live."""
    return Path(os.environ.get("WORKSHOP_REPOS", "~/.config/workshop/repos")).expanduser()


def own_pairs(repo: str) -> Path:
    """Your map of hand-copied values for a repo, named as its main checkout is: features/pairs.md."""
    return _repos() / repo / "pairs.toml"


def folders(kind: str, path: Path | None = None, repo: str = "") -> list[tuple[str, Path]]:
    """Where your and a repo's pipelines or prompts live, the first with the file winning: yours for this repo, the repo's, then yours for every repo."""
    # The repo's main checkout, never a run's worktree: a PR under review can't rewrite its own reviewer.
    repos = _repos()
    return ([("yours for this repo", repos / repo / kind)] if repo else []) + ([("repo", path / ".workshop" / kind)] if path else []) + [("yours", _yours(kind))]


PROSE_SKILL = "say-less:prose"
PROSE_SKILLS: dict[str, str] = {}  # a repo's prose_skill by repo name, and the top level's under ""


def prose_skill(repo: str = "") -> str:
    """A repo's prose_skill beats the top level's, which beats the default."""
    return PROSE_SKILLS.get(repo) or PROSE_SKILLS.get("") or PROSE_SKILL


def contract_text(name: str, repo: str = "") -> str:
    return resources.files("workshop.prompts").joinpath(name).read_text(encoding="utf-8").replace("{prose_skill}", prose_skill(repo))


def prompt_dirs(path: Path | None = None, repo: str = "") -> list[tuple[str, Path]]:
    return folders("prompts", path, repo)


def workflow_source(path: Path | None = None, repo: str = "") -> Path | None:
    """Your workflow choices: the first workflow.md beside the prompt folders. One file, never merged, so the whole set reads in one place."""
    return next((file for _, folder in prompt_dirs(path, repo) if (file := folder.parent / "workflow.md").is_file()), None)


def workflow_files(path: Path | None = None, repo: str = "") -> list[Path]:
    """Every workflow.md a repo reads: the one for all repos, then the repo's own, which wins where they clash."""
    found = [(where, file) for where, folder in prompt_dirs(path, repo) if (file := folder.parent / "workflow.md").is_file()]
    return [file for where, file in found if where == "yours"] + [file for where, file in found if where != "yours"][:1]


def standards(repo: str, path: Path | None, ref: str, file_at: Callable[[Path, str, str], str | None]) -> tuple[str, str]:
    """The standards a change is judged by, and where they came from: the first of yours for this repo, the repo's at `ref`, and workshop's default."""
    if repo and (mine := _repos() / repo / "standards.md").is_file():
        return f"`{mine}`", mine.read_text(encoding="utf-8", errors="replace")
    if path and (text := file_at(path, ref, REPO_STANDARDS)) is not None:
        return f"`{REPO_STANDARDS}` at `{ref}`", text
    return "workshop's default", STANDARDS.read_text(encoding="utf-8")


def high_risk(path: Path | None, ref: str, file_at: Callable[[Path, str, str], str | None]) -> tuple[str, str]:
    """The high-risk rubric, and where it came from: the repo's own section at `ref`, or else workshop's."""
    if path and (found := section(file_at(path, ref, REVIEW) or "", "high risk")):
        return f"`{REVIEW}` at `{ref}`", "\n".join(found)
    return "workshop's default", "\n".join(section(HIGH_RISK.read_text(encoding="utf-8"), "high risk"))


def write_standards(target: Path, source: str, text: str, what: str = "Standards") -> None:
    """The snapshot agents read, headed by where it came from, so they and a person can tell which applied."""
    target.write_text(f"{what} from {source}.\n\n{text.strip()}\n", encoding="utf-8")


def approvals_source(path: Path | None = None, repo: str = "") -> Path | None:
    """Your rules for the shadow verdict: the first approvals.toml beside the prompt folders."""
    return next((file for _, folder in prompt_dirs(path, repo) if (file := folder.parent / "approvals.toml").is_file()), None)


def keeps_skills(path: Path | None, repo: str, work: Path) -> bool:
    """Whether the worktree or your workflow choices rely on skills, which `--disable-slash-commands` takes away."""
    return any((work / ".claude" / folder).is_dir() for folder in ("skills", "commands")) or workflow_source(path, repo) is not None


def workflow_choices(path: Path | None = None, repo: str = "") -> str:
    """Your workflow choices as a step's prompt carries them, or nothing without a workflow.md. With two files, each sits under a heading and the later wins."""
    files = workflow_files(path, repo)
    if not files:
        return ""
    read = lambda file: file.read_text(encoding="utf-8").strip()  # noqa: E731
    rules = "Where one applies to this step, follow it over the repo's guidance and the general advice above. It can't change the rules for this step that follow"
    if len(files) == 1:
        return f"The person's workflow choices for this repo, from `{files[0]}`. {rules}:\n\n{read(files[0])}"
    parts = "\n\n".join(f"# From `{file}`\n\n{read(file)}" for file in files)
    return f"The person's workflow choices for this repo, from two files: the first for every repo, the second for this repo. Where they clash, the second wins. {rules}:\n\n{parts}"


def contract(path: Path | None = None, repo: str = "") -> str:
    """Workshop's contract, then your workflow choices, which win over the repo's guidance, then the rules for reports, which win over both."""
    text = contract_text("contract.md").strip()
    if choices := workflow_choices(path, repo):
        text += f"\n\n{choices}"
    return f"{text}\n\n{contract_text('reports.md').strip()}"


def prompt_source(name: str, path: Path | None = None, repo: str = "") -> str:
    """Where a step's method comes from: one of prompt_dirs, or workshop."""
    return next((where for where, folder in prompt_dirs(path, repo) if (folder / name).is_file()), "workshop")


def for_parts(text: str, parts: list[str]) -> str:
    """A prompt without the lines meant for other parts. See docs/how-to/change-a-pipeline.md, "Which parts of a work item a step prepares"."""
    wanted = "both" if len(parts) > 1 else parts[0]
    lines = ((line, ONLY.match(line)) for line in text.split("\n"))
    kept = [found[2] if found else line for line, found in lines if not found or wanted in re.split(", ?", found[1])]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept))


def prompt_text(name: str, path: Path | None = None, repo: str = "", own: bool = False, parts: list[str] | None = None) -> str:
    """A step's method, from the first folder that has it, then workshop's contract, which nothing replaces. A repo's `own` step gets the method alone, as its rules come from its settings."""
    method, _, rules = (contract_text(name, repo) if shipped(name) else "").partition(MARK)
    if (where := prompt_source(name, path, repo)) != "workshop":
        method = (dict(prompt_dirs(path, repo))[where] / name).read_text(encoding="utf-8").partition(MARK)[0]
    elif not shipped(name):
        raise PipelineError(f"no prompt called {name}: put one in {' or '.join(str(folder) for _, folder in prompt_dirs(path, repo))}")
    if own:
        rules = ""
    if parts:
        method, rules = for_parts(method, parts), for_parts(rules, parts)
    return "\n\n".join(part for part in (method.strip(), rules and contract(path, repo), rules.strip()) if part).replace("{prose_skill}", prose_skill(repo))


def shipped(name: str) -> bool:
    return resources.files("workshop.prompts").joinpath(name).is_file()


def prompts_of(pipeline: dict[str, Any]) -> list[str]:
    steps = pipeline["steps"]
    named = [t[k] for s in steps for t in (s, s.get("trial", {})) for k in ("prompt", "again") if k in t] + [r["prompt"] for s in steps for r in s.get("then", {}).values() if "prompt" in r]
    return list(dict.fromkeys(named))


def _check_prompt(where: str, name: Any) -> None:
    # A prompt of your own may live in a repo, so whether it exists is for the run and doctor to say.
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.md", name):
        raise PipelineError(f"{where}: a prompt is a file name, like security.md")


def _check_parts(where: str, step: dict[str, Any]) -> None:
    if step["id"] not in PREPARES:
        raise PipelineError(f"{where}: only {INTERVIEW} and {WRITE} take parts")
    if step["parts"] not in ([part] for part in PARTS) and step["parts"] not in (list(PARTS), list(PARTS)[::-1]):
        raise PipelineError(f'{where}: parts must be ["requirements"], ["design"] or ["requirements", "design"]')


def _with_parts(where: str, step: dict[str, Any], mine: dict[str, Any]) -> dict[str, Any]:
    """A step that prepares a work item, with all that its parts decide, so a pipeline can't set one without the other."""
    _check_parts(where, step)
    name, covers = PREPARES[step["id"]]
    if step["id"] != name and step["parts"] != covers:
        raise PipelineError(f"{where}: its name sets parts to {covers}, so list {name} to set others")
    parts = [part for part in PARTS if part in step["parts"]]
    decided = PARTS[parts[-1]]
    if fixed := sorted({key for part in PARTS.values() for key in part} & set(mine)):
        raise PipelineError(f"{where}: {fixed[0]} is decided by parts, so set that instead")
    step = step | decided | {"parts": parts}
    if len(parts) == 1:
        step = {"output": f"{parts[0]}.md"} | step  # the name the design talk and plan_clash.py read
        if "verdict" not in mine:  # one part has no smaller talk to turn into
            step["verdict"] = [verdict for verdict in step["verdict"] if verdict != "TALK_LARGE"]
    return step


def move_old_steps(steps: list[dict[str, Any]]) -> dict[str, str]:
    """Moves each agent step under an old name to the step that does its work, and returns the ids that changed. Beside that step it keeps its id."""
    ids = {step["id"] for step in steps}
    names = {}
    for step in steps:
        if step.get("kind") != "agent" or step["id"] not in OLD_STEPS:
            continue
        old = step["id"]
        new, prompt, _ = OLD_STEPS[old]
        name, parts = PREPARES[new]
        if step.get("prompt") == prompt:
            step["prompt"] = blocks()[name]["prompt"]
        step.setdefault("parts", list(parts))
        step.setdefault("output", f"{old}.md")
        if new not in ids:
            names[old] = new

    def moved(value: Any) -> Any:
        return names.get(value, value) if isinstance(value, str) else value

    for step in steps if names else []:
        step.update({key: moved(step[key]) for key in ("id", "report") if key in step})
        if "then" in step:  # copied, as a rule can be the table's own
            step["then"] = {verdict: rule | {key: moved(rule[key]) for key in ("goto", "last") if key in rule} if isinstance(rule, dict) else rule for verdict, rule in step["then"].items()}
    return names


def _check_rule(where: str, rule: Any, ids: set[str]) -> None:
    if not isinstance(rule, dict) or set(rule) - RULE_KEYS:
        raise PipelineError(f"{where}: a rule takes only {sorted(RULE_KEYS)}")
    if ("goto" in rule) == ("park" in rule) and not set(rule) == {"last"}:
        raise PipelineError(f"{where}: a rule needs exactly one of goto or stop, or only a last step")
    if "last" in rule and ("park" in rule or rule["last"] not in ids):
        raise PipelineError(f"{where}: last names the step a route ends on, after a goto or alone: {rule['last']}")
    if "goto" in rule:
        if rule["goto"] not in ids:
            raise PipelineError(f"{where}: goto names an unknown step: {rule['goto']}")
        if not whole(rule.get("max"), 1):
            raise PipelineError(f"{where}: a goto needs a max of 1 or more, so it can't loop forever")
    if "prompt" in rule:
        _check_prompt(where, rule["prompt"])


def _check_trial(where: str, step: dict[str, Any]) -> None:
    trial = step["trial"]
    if not step.get("fresh"):
        raise PipelineError(f"{where}: trial needs fresh = true, as steps that aren't fresh share an agent, which has one model")
    if not isinstance(trial, dict) or "share" not in trial or not {"model", "effort", "prompt"} & set(trial) or set(trial) - {"model", "effort", "prompt", "again", "share", "runs", "later", "decides", "guards"}:
        raise PipelineError(f"{where}: trial takes share, one or more of model, effort and prompt, and optionally again, runs, later, decides and guards")
    if "model" in trial and (not isinstance(trial["model"], str) or not trial["model"]):
        raise PipelineError(f"{where}: trial.model is a model name")
    if trial.get("effort", EFFORT) not in EFFORTS:
        raise PipelineError(f"{where}: trial.effort must be one of {EFFORTS}")
    if not isinstance(trial.get("later", False), bool):
        raise PipelineError(f"{where}: trial.later is true or false")
    if trial.get("decides", FIGURES[0]) not in FIGURES:
        raise PipelineError(f"{where}: trial.decides must be one of {FIGURES}")
    if not isinstance(trial.get("guards", []), list) or not all(guard in FIGURES for guard in trial.get("guards", [])):
        raise PipelineError(f"{where}: trial.guards is a list from {FIGURES}")
    if "again" in trial and "prompt" not in trial:
        raise PipelineError(f"{where}: trial.again needs trial.prompt")
    if "prompt" in trial and "again" in step and "again" not in trial:
        raise PipelineError(f"{where}: trial needs again as well as prompt, as the step has its own")
    for key in ("prompt", "again"):
        if key in trial:
            _check_prompt(f"{where}: trial.{key}", trial[key])
    share = trial["share"]
    if isinstance(share, bool) or not isinstance(share, int | float) or not 0 < share < 100:
        raise PipelineError(f"{where}: trial.share is a percentage above 0 and below 100")
    if "runs" in trial and not whole(trial["runs"], 1):
        raise PipelineError(f"{where}: trial.runs must be 1 or more")


def validate(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or not {"name", "steps"} <= set(raw) <= {"name", "work_item_stage", "steps", "skips"}:
        raise PipelineError("a pipeline has name, steps and optionally work_item_stage and skips")
    steps = raw["steps"]
    if not isinstance(steps, list) or not steps:
        raise PipelineError(f"{raw['name']}: steps must be a non-empty list")
    skips = raw.get("skips", [])
    if not isinstance(skips, list) or not all(isinstance(s, str) and re.fullmatch(r"[a-z][a-z0-9-]*", s) for s in skips):
        raise PipelineError(f'{raw["name"]}: skips lists step names, like ["proof"]')
    ids = [s.get("id") for s in steps if isinstance(s, dict)]
    if len(ids) != len(steps) or None in ids or len(set(ids)) != len(ids):
        raise PipelineError(f"{raw['name']}: every step needs a unique id")
    lead = next((s["id"] for s in steps if isinstance(s, dict) and s.get("kind") == "agent" and not s.get("fresh")), None)
    for step in steps:
        where = f"{raw['name']}.{step['id']}"
        if unknown := set(step) - STEP_KEYS:
            raise PipelineError(f"{where}: unknown keys {sorted(unknown)}")
        if "parts" in step:
            _check_parts(where, step)
        if not isinstance(step.get("stage", ""), str):
            raise PipelineError(f"{where}: stage is a name")
        if step.get("kind") not in KINDS:
            raise PipelineError(f"{where}: kind must be one of {KINDS}")
        if not re.fullmatch(r"[a-z][a-z0-9-]*", step["id"]):
            raise PipelineError(f"{where}: ids are lowercase letters, digits and hyphens")
        if step["kind"] == "agent":
            if "prompt" not in step:
                raise PipelineError(f"{where}: an agent step needs a prompt")
            _check_prompt(where, step["prompt"])
            if "again" in step:
                _check_prompt(where, step["again"])
            for key in ("minutes", "soft_minutes"):
                if key in step and not whole(step[key], 1):
                    raise PipelineError(f"{where}: {key} must be 1 or more")
            if not re.fullmatch(r"[a-z0-9-]+\.[a-z]+", step.get("output", "report.md")):
                raise PipelineError(f"{where}: output is a plain file name, like spec.md")
            if step.get("publish", "pr") not in PUBLISH:
                raise PipelineError(f"{where}: publish must be one of {PUBLISH}")
            if step.get("effort", EFFORT) not in EFFORTS:
                raise PipelineError(f"{where}: effort must be one of {EFFORTS}")
            if "tools" in step and (not isinstance(step["tools"], list) or not step["tools"] or not all(isinstance(t, str) and t for t in step["tools"])):
                raise PipelineError(f"{where}: tools is a non-empty list of tool names")
            if "workshop_commands" in step and (not isinstance(step["workshop_commands"], list) or not step["workshop_commands"] or not all(isinstance(c, str) and c in ACTING for c in step["workshop_commands"])):
                raise PipelineError(f"{where}: workshop_commands is a non-empty list of the commands that act for you, from {', '.join(ACTING)}")
            if "workshop_commands" in step and not step.get("fresh"):
                raise PipelineError(f"{where}: workshop_commands needs fresh = true, as the run's own agent keeps its flags for the steps that follow")
            if "skills" in step and not isinstance(step["skills"], bool):
                raise PipelineError(f"{where}: skills is true or false")
            if "rubric" in step and step["rubric"] not in RUBRICS:
                raise PipelineError(f"{where}: rubric must be one of {RUBRICS}")
            if "subagent_model" in step and (not isinstance(step["subagent_model"], str) or not step["subagent_model"]):
                raise PipelineError(f"{where}: subagent_model is a model name")
            if "trial" in step:
                _check_trial(where, step)
            if "mcp" in step:
                if not isinstance(step["mcp"], list) or not all(isinstance(s, str) and s for s in step["mcp"]):
                    raise PipelineError(f"{where}: mcp is a list of server names or URLs")
                if not step.get("fresh") and step["id"] != lead:
                    raise PipelineError(f"{where}: mcp goes on {lead}, or this step needs fresh = true, as the run's own agent keeps the servers {lead} started it with")
            if step.get("learns") and not step.get("proposes"):
                raise PipelineError(f"{where}: learns needs proposes, as what it learns reaches you as proposals")
            if step.get("interactive") and not step.get("verdict"):
                raise PipelineError(f"{where}: an interactive step needs a verdict, the only sign you've agreed")
        elif step["kind"] == "gate":
            if set(step) - GATE_KEYS:
                raise PipelineError(f"{where}: a gate takes only {sorted(GATE_KEYS)}")
            if step.get("report") not in ids:
                raise PipelineError(f"{where}: a gate's report names the step whose report you approve")
            if ("section" in step) != ("label" in step):
                raise PipelineError(f"{where}: a gate that writes to the work item needs a section and a label")
            if "section" in step and step["section"] not in SECTIONS:
                raise PipelineError(f"{where}: section must be one of {SECTIONS}")
            if "label" in step and step["label"] not in STAGES:
                raise PipelineError(f"{where}: label must be one of {STAGES}")
        elif step["kind"] == "command":
            if set(step) - COMMAND_KEYS:
                raise PipelineError(f"{where}: a command takes only {sorted(COMMAND_KEYS)}")
            if step.get("verdict") != COMMAND_VERDICTS:
                raise PipelineError(f"{where}: a command's verdict is {COMMAND_VERDICTS}")
            if "minutes" in step and not whole(step["minutes"], 1):
                raise PipelineError(f"{where}: minutes must be 1 or more")
        elif step["kind"] in ("proof", "ci", "copilot"):
            if set(step) - CI_KEYS:
                raise PipelineError(f"{where}: a {step['kind']} step takes only {sorted(CI_KEYS)}")
            if "minutes" in step and not whole(step["minutes"], 1):
                raise PipelineError(f"{where}: minutes must be 1 or more")
        elif set(step) - {"id", "stage", "kind"}:
            raise PipelineError(f"{where}: {step['kind']} takes no options")
        for verdict, rule in step.get("then", {}).items():
            if verdict not in FAILS.get(step["kind"], step.get("verdict", [])):
                raise PipelineError(f"{where}: then names {verdict}, which isn't in verdict")
            _check_rule(f"{where}.then.{verdict}", rule, set(ids))
        if step["id"] == "evidence" and not (step.get("fresh") and step.get("read_only")):
            raise PipelineError(f"{where}: needs fresh = true and read_only = true, as workshop checks what its own agent left behind")
    # They share the main agent, which has one model, one effort, one advisor and one launch.
    for key, unset in (("model", None), ("effort", EFFORT), ("advisor", None), ("tools", None), ("skills", None), ("subagent_model", None), ("read_only", False)):
        if len({str(s.get(key, unset)) for s in steps if s["kind"] == "agent" and not s.get("fresh") and (key != "advisor" or key in s)}) > 1:
            raise PipelineError(f"{raw['name']}: steps that aren't fresh share an agent, so they need the same {key}")
    return raw


def blocks() -> dict[str, dict[str, Any]]:
    return tomllib.loads(STEPS.read_text(encoding="utf-8"))["step"]


def expand(raw: dict[str, Any], name: str, lend: tuple[str, ...] = ()) -> dict[str, Any]:
    """A list of step names to the steps themselves: workshop's, changed by any [step.<name>] table, and yours, which a table defines. A step of yours under a name in LENT has its unset keys filled from workshop's only where `lend` names it."""
    if not isinstance(raw.get("steps"), list) or not all(isinstance(step, str) for step in raw["steps"]):
        raise PipelineError(f'{name}: steps is a list of step names, like ["build", "qa", "open-pr"]')
    tables = raw.get("step", {})
    if not isinstance(tables, dict) or not all(isinstance(table, dict) and isinstance(table.get("then", {}), dict) for table in tables.values()):
        raise PipelineError(f"{name}: each [step.<name>] is a table of settings")
    if extra := sorted(set(tables) - set(raw["steps"])):
        raise PipelineError(f"{name}: [step.{extra[0]}] isn't in steps")
    if named := sorted(id for id, table in tables.items() if "id" in table):
        raise PipelineError(f"{name}.{named[0]}: a step's id is its name in steps")
    if set_by := sorted(id for id, table in tables.items() if "own" in table):
        raise PipelineError(f"{name}.{set_by[0]}: `own` is set by workshop")
    if set_by := sorted(id for id, table in tables.items() if "panel" in table):
        raise PipelineError(f"{name}.{set_by[0]}: `panel` is set by a cell's reviewer_models")
    ours = blocks()
    steps = []
    for id in raw["steps"]:
        mine = tables.get(id, {})
        old = OLD_STEPS.get(id) if mine.get("kind", "agent") == "agent" else None  # a gate or command of that name is yours
        name_of, covers = PREPARES.get(old[0] if old else id, (id, []))
        if name_of not in ours and id not in tables:
            raise PipelineError(f"{name}: workshop has no step called {id}, so define it with [step.{id}]")
        base = ours.get(name_of, {"kind": "agent"})
        if old:
            if old[0] in raw["steps"]:
                raise PipelineError(f"{name}: {id} and {old[0]} do the same work, so list {old[0]} alone")
            if "parts" in mine:
                _check_parts(f"{name}.{id}", {"id": id} | mine)  # refused under the old name
            base = base | PARTS[covers[-1]] | {"model": old[2]}  # your table can change any of these
        own = id in LENT and "prompt" in mine
        if own and id not in lend:
            base = {"kind": "agent"}
        if mine.get("kind", base["kind"]) != base["kind"]:  # another kind of step under a name of workshop's is yours alone
            base = {}
        # Workshop's rules are for workshop's verdicts, so new verdicts start without them.
        then = ({} if "verdict" in mine else base.get("then", {})) | mine.get("then", {})
        step = {"id": id} | {k: v for k, v in (base | mine).items() if k != "then"} | ({"then": then} if then else {}) | ({"own": True} if own else {})
        steps.append(_with_parts(f"{name}.{id}", {"parts": covers} | step, mine) if covers and base and not old else step)
    move_old_steps(steps)
    return {k: v for k, v in raw.items() if k != "step"} | {"name": raw.get("name", name), "steps": steps}


def interview(parts: list[str]) -> dict[str, Any]:
    """The talk over these parts, as workshop's own pipelines have it: `large` for one part, and `medium` for both."""
    name = "large" if len(parts) == 1 else "medium"
    steps = expand(tomllib.loads((SHIPPED / f"{name}.toml").read_text(encoding="utf-8")), name)["steps"]
    return next(step for step in steps if step.get("parts") == parts)


def shipped_steps(name: str) -> list[str] | None:
    """The step names of workshop's own pipeline of this name, or None when it ships none."""
    file = SHIPPED / f"{name}.toml"
    return tomllib.loads(file.read_text(encoding="utf-8"))["steps"] if file.is_file() else None


def pipeline_source(name: str, path: Path | None = None, repo: str = "") -> str:
    """Where a pipeline comes from: one of folders, or workshop."""
    return next((where for where, folder in folders("pipelines", path, repo) if (folder / f"{name}.toml").is_file()), "workshop")


def renamed(name: str, path: Path | None = None, repo: str = "") -> str:
    """The name a pipeline loads by: the new one for an old name, unless you have a file under the old one."""
    return RENAMED[name] if name in RENAMED and pipeline_source(name, path, repo) == "workshop" else name


def raw(name: str, path: Path | None = None, repo: str = "") -> dict[str, Any]:
    """A pipeline file as written, before its steps are looked up. An old name gets the file and the name of the new one."""
    if not re.fullmatch(r"[a-z][a-z0-9-]*", name):
        raise PipelineError(f"bad pipeline name: {name}")
    asked, name = name, renamed(name, path, repo)
    where = pipeline_source(name, path, repo)
    file = (dict(folders("pipelines", path, repo))[where] if where != "workshop" else SHIPPED) / f"{name}.toml"
    if not file.exists():
        raise PipelineError(f"no pipeline called {name}")
    try:
        found = tomllib.loads(file.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as bad:
        raise PipelineError(f"{file}: {bad}") from bad  # their messages don't name the file
    return found if name == asked else {"name": name} | found


def load(name: str, path: Path | None = None, repo: str = "") -> dict[str, Any]:
    return validate(expand(raw(name, path, repo), name))
