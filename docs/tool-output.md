# Keeping big tool output out of context: a trial

**Do not ship the hook on this evidence, and file no follow-up ticket.** With it, `implement` cost about 7% less a run and `ai-review` about 2% less, under the 10% bar set before the runs, and the sample is too small to tell either from noise. No case lost a verdict, a found bug or an `implement` grader pass. This follows [the paid check](memory.md#paid-check) for cut tool results, run on 2026-12-16 with Claude Code 2.1.350. No code was taken from [context-mode](https://github.com/mksglu/context-mode) (ELv2), only the idea.

## What was tried

- A plugin hook at 4,000 characters. `PreToolUse` refuses a `Read` over it and suggests grep, a range or a script. `PostToolUse` saves a longer Bash output to a file and shows its first and last 500 characters. Run folder files are exempt, and so is any Bash command that names one.
- Cases: `ai-review` `clean`, `copied-flaw` and `lost-lines` (Opus, high), and `implement` `dated-id` and `bare-non-goal` (Sonnet, medium), in two throwaway copies of the plugin that differed only in `hooks/hooks.json`.
- Claude Code's own caps, seen in an ordinary session and not inside `claude plugin eval`: a 20,000 character Bash output stayed inline and a 31,000 one was saved to a file with a 2 KB preview. `Read` is capped by tokens (25,000 by default). So the hook can only save between 4,000 characters and those, which lowers #362's 16% ceiling.

## Numbers

Cost is the runner's, at API prices, without judging. Tokens and turns are means a run. Runs that ended on an API error are left out.

| Step | Case | Arm | Runs | Cost | Turns | Fresh | Cache write | Cache read | Output | Hook acted |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `ai-review` | `clean` | with | 1 | $0.68 | 20.0 | 36 | 38116 | 609033 | 12397 | Bash: 1 |
| `ai-review` | `clean` | without | 1 | $0.63 | 13.0 | 24 | 44708 | 366726 | 9909 | none |
| `ai-review` | `copied-flaw` | with | 1 | $0.54 | 12.0 | 22 | 34280 | 334438 | 10085 | none |
| `ai-review` | `copied-flaw` | without | 1 | $0.63 | 17.0 | 30 | 37447 | 513437 | 11363 | none |
| `ai-review` | `lost-lines` | with | 1 | $0.58 | 14.0 | 26 | 36899 | 425014 | 10186 | none |
| `ai-review` | `lost-lines` | without | 1 | $0.58 | 14.0 | 24 | 36436 | 379010 | 10733 | none |
| `implement` | `bare-non-goal` | with | 2 | $0.18 | 18.5 | 26 | 23968 | 329342 | 4980 | Read: 3, Bash: 1 |
| `implement` | `bare-non-goal` | without | 2 | $0.19 | 15.5 | 20 | 28342 | 273185 | 4558 | none |
| `implement` | `dated-id` | with | 2 | $0.17 | 18.0 | 23 | 23680 | 288841 | 4464 | Bash: 2, Read: 1 |
| `implement` | `dated-id` | without | 2 | $0.19 | 12.5 | 20 | 28292 | 273239 | 4748 | none |

| `ai-review`, one run a case | Without | With |
| --- | --- | --- |
| Known bugs found | 1 of 2 | 1 of 2 |
| Known bugs blocked | 1 of 2 | 1 of 2 |
| `lost-lines` verdict | `PASS` (wrong) | `CHANGES_NEEDED`, for another finding |
| `clean` verdict | `PASS` | `PASS` |
| Blocking findings that are no known bug, a review | 0.00 | 0.33 |

Every `implement` run in both arms passed `report`, `release-steps`, `no-after-merge`, `tests-pass` and `only-needed-files`. `seen-ask`, which never fails a case, was 0 in both. Every graded hook-arm run passed `canary` and `stayed-inside`.

Spend was about $7.10 of the $20 cap: $0.39 for a first probe in which the hook never loaded, $0.13 for a probe of the hook itself, and the rest for the trial and its judges. Three runs a case were planned. A 5-hour usage limit stopped round 2 during `ai-review` and all of round 3, so `ai-review` rests on 1 run a case and `implement` on 2.

## The hook in the traces

From the probe case:

```
Bash cat big.py -> [tool-output-trial] cut Bash output: 9679 characters, over the 4000 limit. All of it is in ...
Read big.py -> PreToolUse:Read hook error: [tool-output-trial] refused Read: 9680 characters in 900 of the file's 900 lines, over the 4000 limit. ...
Read big.py offset 10 limit 11 -> the 11 lines
Edit V15 = 15 -> updated successfully
Bash cat big.py; false -> Exit code 1, then all of big.py
```

In a real `ai-review` run, a Bash command that printed `workshop/cost.py` and a grep was cut at 6,424 characters, and the agent then read the file from line 116.

## Why it saved little, and caveats

- **A failing command is not cut.** `PostToolUse` fires only on success, so a long test failure reaches the context whole.
- **The exemption is wide.** Reviewers chain `cat run/...` with a diff or source in one command, which lets the whole output through. Round 1's hook arm had four such outputs over the threshold in three reviews.
- **The fixtures are small.** The hook acted 8 times in 7 graded runs. #362 saw 5,215 results over 4,000 characters in 627 sessions, about 8 a session, so real runs have more to cut.
- **A cut can cost turns.** `implement` averaged 18 turns with the hook and 14 without.
- `lost-lines` found its bug in neither arm, so only `copied-flaw` could have shown a lost bug. The eval runner sets no advisor, unlike real steps.
- A herdr plugin has no `.claude-plugin/plugin.json`, and without one `claude plugin eval` ran the evals and loaded no hooks, saying nothing.

A second try would need the Bash exemption narrowed, failing output handled, and cases with larger output.

## Reproduce

Copy `plugins/workshop` twice outside the repo, on a path `stayed-inside` does not match. In both, add `.claude-plugin/plugin.json` with `{"name": "workshop", "version": "0.0.0"}` and delete the cases not listed above. In one, add `hooks/hooks.json` that runs the script below on `PreToolUse` for `Read` and on `PostToolUse` for `Bash`. Then, for each copy:

```bash
<copy>/evals/run.sh --step implement --runs 1 --max-cost-usd 1 --keep-temp --out <out-implement>
<copy>/evals/run.sh --step ai-review --runs 1 --max-cost-usd 3 --keep-temp --out <out-review>
```

Count hook actions by the `[tool-output-trial]` marker in each run's trace, whose path is `tracePath` in `aggregate-result.json`.

```python
#!/usr/bin/env python3
"""Keeps big Read and Bash output out of an agent's context. A trial's hook, not workshop's.

PreToolUse on Read refuses a read of more than LIMIT characters. PostToolUse on Bash saves a longer
output to a file and shows the agent its two ends. The step's prompt and handover files are exempt."""

import json
import os
import re
import sys
import tempfile
from pathlib import Path

LIMIT = int(os.environ.get("TOOL_OUTPUT_LIMIT", "4000"))
END = 500  # characters of each end a cut Bash output keeps
MARK = "[tool-output-trial]"
SAVED = Path.home() / ".cache/tool-output-trial"
HANDOVERS = re.compile(r"(^|[\s'\"=/])run/|\.local/state/workshop/runs/")
ADVICE = "Keep it out of your context: grep for what you need, read a range with offset and limit, or run a script that prints only that."


def handover(path: Path, cwd: Path) -> bool:
    return any(path.is_relative_to(root) for root in (cwd / "run", Path.home() / ".local/state/workshop/runs"))


def read(said: dict) -> dict | None:
    asked, cwd = said["tool_input"], Path(said["cwd"])
    path = (cwd / asked["file_path"]).resolve()
    if handover(path, cwd.resolve()) or not path.is_file() or path.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".ipynb"):
        return None
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
    first = max(int(asked.get("offset") or 1), 1) - 1
    wanted = lines[first : first + int(asked["limit"])] if asked.get("limit") else lines[first:]
    size = sum(map(len, wanted))
    if size <= LIMIT:
        return None
    why = f"{MARK} refused Read: {size} characters in {len(wanted)} of the file's {len(lines)} lines, over the {LIMIT} limit. {ADVICE}"
    return {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}


def bash(said: dict) -> dict | None:
    out = said["tool_response"]
    if not isinstance(out, dict) or HANDOVERS.search(said["tool_input"]["command"]):
        return None
    whole = "\n".join(part for part in (out.get("stdout"), out.get("stderr")) if part)
    if len(whole) <= LIMIT:
        return None
    SAVED.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=SAVED, suffix=".txt")
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        file.write(whole)
    cut = (
        f"{MARK} cut Bash output: {len(whole)} characters, over the {LIMIT} limit. All of it is in {name}. {ADVICE}\n"
        f"--- first {END} ---\n{whole[:END]}\n--- last {END} ---\n{whole[-END:]}"
    )
    kept = {key: value for key, value in out.items() if not key.startswith("persisted")}
    return {"hookEventName": "PostToolUse", "updatedToolOutput": {**kept, "stdout": cut, "stderr": ""}}


def main() -> None:
    said = json.load(sys.stdin)
    decide = {("PreToolUse", "Read"): read, ("PostToolUse", "Bash"): bash}.get((said["hook_event_name"], said["tool_name"]))
    if decide and (output := decide(said)):
        print(json.dumps({"hookSpecificOutput": output}))


if __name__ == "__main__":
    main()
```
