---
type: Explanation
title: "Keeping big tool output out of context: a trial"
description: "Over 17 runs an arm, `implement` cost about 5% less a run with the hook, under the 10% bar set before the runs."
tags: ["context", "tool-output", "research"]
status: draft
---
**Do not ship the hook on this evidence, and file no follow-up ticket.** Over 17 runs an arm, `implement` cost about 5% less a run with it ($0.166 against $0.175) and `ai-review` about 3% less ($0.564 against $0.579), under the 10% bar set before the runs. Runs took about 4 more turns with it. No case lost a found bug or an `implement` grader pass, but on `lost-lines` the hook arm blocked on a finding that is no known bug in 2 of 3 reviews, against none without. This follows [the paid check](memory.md#paid-check) for cut tool results, run on 2026-12-16 with Claude Code 2.1.350. No code was taken from [context-mode](https://github.com/mksglu/context-mode) (ELv2), only the idea.

## What was tried

- A plugin hook at 4,000 characters. `PreToolUse` refuses a `Read` over it and suggests grep, a range or a script. `PostToolUse` saves a longer Bash output to a file and shows its first and last 500 characters. Run folder files are exempt, and so is any Bash command that names one.
- Cases: `ai-review` `clean`, `copied-flaw` and `lost-lines` (Opus, high), and `implement` `dated-id` and `bare-non-goal` (Sonnet, medium), in two throwaway copies of the plugin that differed only in `hooks/hooks.json`.
- Claude Code's own caps, seen in an ordinary session and not inside `claude plugin eval`: a 20,000 character Bash output stayed inline and a 31,000 one was saved to a file with a 2 KB preview. `Read` is capped by tokens (25,000 by default). So the hook can only save between 4,000 characters and those, which lowers #362's 16% ceiling.

## Numbers

Cost is the runner's, at API prices, without judging. Cost, tokens and turns are means a run. "Hook acted" is a total over the case's runs. Runs that ended on an API error are left out.

| Step | Case | Arm | Runs | Cost | Turns | Fresh | Cache write | Cache read | Output | Hook acted |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `ai-review` | `clean` | with | 3 | $0.59 | 18.7 | 31 | 35581 | 484302 | 10488 | Bash: 6, Read: 2 |
| `ai-review` | `clean` | without | 3 | $0.59 | 11.7 | 21 | 40875 | 320645 | 9821 | none |
| `ai-review` | `copied-flaw` | with | 3 | $0.52 | 12.7 | 23 | 33771 | 334477 | 9109 | Bash: 1, Read: 1 |
| `ai-review` | `copied-flaw` | without | 3 | $0.55 | 13.0 | 23 | 35776 | 360252 | 9537 | none |
| `ai-review` | `lost-lines` | with | 3 | $0.58 | 16.3 | 29 | 35846 | 455056 | 10185 | Bash: 4, Read: 3 |
| `ai-review` | `lost-lines` | without | 3 | $0.60 | 12.7 | 22 | 37726 | 342955 | 11468 | none |
| `implement` | `bare-non-goal` | with | 4 | $0.17 | 15.2 | 22 | 24749 | 273504 | 4112 | Read: 5, Bash: 3 |
| `implement` | `bare-non-goal` | without | 4 | $0.18 | 12.8 | 18 | 29116 | 225585 | 3960 | none |
| `implement` | `dated-id` | with | 4 | $0.16 | 18.2 | 20 | 23999 | 253673 | 4308 | Bash: 2, Read: 5 |
| `implement` | `dated-id` | without | 4 | $0.17 | 11.0 | 16 | 27693 | 207204 | 3948 | none |

| `ai-review`, three runs a case | Without | With |
| --- | --- | --- |
| Known bugs found | 3 of 6 | 3 of 6 |
| Known bugs blocked | 3 of 6 | 3 of 6 |
| `lost-lines` verdicts | `PASS` ×3 (wrong) | `CHANGES_NEEDED` ×2, for another finding, and `PASS` |
| `clean` verdicts | `PASS` ×3 | `PASS` ×3 |
| Blocking findings that are no known bug, a review | 0.00 | 0.22 |

Every `implement` run in both arms passed `report`, `release-steps`, `no-after-merge`, `tests-pass` and `only-needed-files`. `seen-ask`, which never fails a case, was 0 in both. Every graded hook-arm run passed `canary` and `stayed-inside`.

Spend was about $7.10 of the $20 cap: $0.39 for a first probe in which the hook never loaded, $0.13 for a probe of the hook itself, and the rest for the trial and its judges. Three runs a case were planned. A 5-hour usage limit stopped round 2 during `ai-review` and all of round 3. Two more rounds ran later the same day, for $10.40, and a sixth was not started as it could have passed a $22 cap. So `ai-review` rests on 3 runs a case and `implement` on 4, for about $17.50 in all.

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
- **The fixtures are small.** The hook acted 32 times in 17 graded runs. #362 saw 5,215 results over 4,000 characters in 627 sessions, about 8 a session, so real runs have more to cut.
- **A cut can cost turns.** `implement` averaged 16.8 turns with the hook and 11.9 without, and `ai-review` 15.9 and 12.4.
- `lost-lines` found its bug in neither arm, so only `copied-flaw` could have shown a lost bug. The eval runner sets no advisor, unlike real steps.
- A herdr plugin has no `.claude-plugin/plugin.json`, and without one `claude plugin eval` ran the evals and loaded no hooks, saying nothing.

A second try would need the Bash exemption narrowed, failing output handled, and cases with larger output.

## Reproduce

Copy `plugins/workshop` twice outside the repo, on a path `stayed-inside` does not match. In both, add `.claude-plugin/plugin.json` with `{"name": "workshop", "version": "0.0.0"}` and delete the cases not listed above. Save the script below outside both copies, as `~/tool-output-trial/hook.py`: a denied Read shows the agent the hook's command, and a path under a copy's `evals/` folder would fail `stayed-inside` in every hook-arm run. In one copy, add `hooks/hooks.json`:

```json
{"hooks": {
  "PreToolUse": [{"matcher": "Read", "hooks": [{"type": "command", "command": "/usr/bin/python3 -I /home/<you>/tool-output-trial/hook.py"}]}],
  "PostToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "/usr/bin/python3 -I /home/<you>/tool-output-trial/hook.py"}]}]
}}
```

Then, for each copy:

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
