---
type: Explanation
title: "A reading list and a code search tool: a trial"
description: "A paid trial of two ways to cut what agents read on a work item, replayed on three finished work items."
tags: ["agents", "cost", "research"]
status: draft
---
Agents on one work item keep opening the same files. This trial tests two ways to cut that: a reading list and a code search tool. Both replay three finished work items. The trial changes no step of workshop. A [map of the whole repo](code-map.md) is a separate question.

## Verdict

Drop both arms. An arm is one way of running the steps. The control is the step as it first ran.

Keep an arm if it saves 10% or more and misses no more faults than the control. A saving compares billed cost.

Build and review apart, leaving out the cost of writing the lists:

| Arm | Step | Runs compared | Arm billed | Control billed | Saving |
| --- | --- | --- | --- | --- | --- |
| Reading list | Build | 5 | $3.97 | $4.06 | +2% |
| Reading list | Review | 5 | $2.25 | $2.51 | +10% |
| Search tool | Build | 5 | $4.46 | $4.06 | -10% |
| Search tool | Review | 5 | $2.32 | $2.51 | +8% |

The +10% for reviews with the list falls to about 7% on equal terms, under the bar. One review, of work item 1056 on failed Dependabot jobs, was cut off and run again. The rerun reused text the first try had cached, which saved it $0.08.

| Arm | Runs compared | Arm billed | Control billed | Saving | Faults missed | Control missed | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Reading list | 10 | $10.52 ($4.29 of it lists) | $6.57 | -60% | 3 of 5 | 1 of 5 | drop |
| Search tool | 10 | $6.78 | $6.57 | -3% | 1 of 5 | 1 of 5 | drop |

- Reading list: its reviews missed more faults. With the cost of writing the lists, it billed far more. One or two runs a cell is thin. Both sums still point the same way.
- Search tool: agents called it once in 10 runs. This trial says little about what code search can do. One run can flip this verdict.
- Cost: reruns of the same work item, step and arm differed up to 1.5 times.
- Reading: search did not cut what agents read in builds. The list cut it over all five builds, but not on first runs. The agents that wrote the three lists read 352k characters on top. With those, the list arm read more than the control.

## Rules set before the first paid run

- A review finds a fault if a `blocking` finding describes it. A `note` does not count.
- A total counts a run if the other side has the same run.
- Each run has its own cost cap. No run starts if its cap could take total spend past $30.
- Count the cost of a run that hits an API error. Drop its result.
- Stop the trial at a usage limit.

## Work items

Each work item had a blocking fault in its first review, with its own test on `main`.

| Work item | Base | Reviewed commit | Known fault | Finding test |
| --- | --- | --- | --- | --- |
| 1013: tests the review writes must follow the test rules of the repo | `3c4fbf69` | `b8bbd3c3` | The import check stops naming bad files on a long list | `test_finding_1013_names.py` |
| 1129: pass the settings of a one-off call as a file | `e6c466fd` | `a811bbe1` | A one-off call fails where the state folder is a relative path | `test_finding_1129_relative_state.py` |
| 1056: don't count a failed Dependabot update job as a red `main` | `a55994b5` | `95c5ff3d` | A red repo check named Dependabot loses its stop when someone cancels its rerun | `test_finding_1056_same_name.py` |

## Arms

Each arm replays two steps. The build step (`build`) starts from the base. The AI review (`ai-review`) reads the old reviewed commit, to hunt the same fault. Each step keeps the model and effort it first had. Only a review gets a review pack, the one from the first review of its work item.

- Control: the step as it first ran.
- Reading list: a fresh agent wrote one list a work item at the base. Its prompt said that it had planned the work item. It got the work item and the plan, and had to read the code first. A real planner has read the code already. The cost of a list here is not what that planner would pay.
- Each list held under 60 lines. It gave functions, line ranges and why each matters. It went in the first message with "Start there". The reviewer was also told that a fault can be outside the list.
- List models: `claude-sonnet-5-6` at `medium` wrote the list for 1013. `claude-opus-5-6` at `high` wrote the other two.
- Search tool: Serena `2.1.0` over pyright `1.1.403`. It offered `find_symbol`, `find_referencing_symbols` and `get_symbols_overview`. The first message said to use it in place of reading whole files. The replay lifted the `mcp__*` deny rule in its own settings.

I picked Serena over the language server tool of Claude Code. Serena can return the body of one function. The [tools reference](https://code.claude.com/docs/en/tools-reference) lists places and types for the other tool. This trial did not try it.

One cheap smoke run for each arm came first. The list arrived whole, and Serena answered both calls.

## Cost by arm

Totals of the first run on each of the three work items. [Every run](#every-run) has each work item on its own.

| Arm | Step | Runs | Billed | Tokens | Turns | Minutes |
| --- | --- | --- | --- | --- | --- | --- |
| Control | Build | 3 | $2.91 | 4.63M | 57 | 11.6 |
| Control | Review | 3 | $1.46 | 2.94M | 49 | 5.1 |
| Reading list | Build | 3 | $2.70 | 4.51M | 60 | 13.1 |
| Reading list | Review | 3 | $1.39 | 3.35M | 48 | 4.8 |
| Reading list | Write list | 3 | $2.71 | 2.05M | 42 | 3.3 |
| Search tool | Build | 3 | $3.00 | 5.15M | 58 | 13.4 |
| Search tool | Review | 3 | $1.34 | 2.69M | 45 | 4.4 |

Writing the three lists cost $2.71, at one list a work item. A second run reused the list. The verdict counts its cost again.

## Found and missed

| Work item | Arm | Run | Known fault | Other blocking findings |
| --- | --- | --- | --- | --- |
| 1013 | Control | 1 | found | 0 |
| 1013 | Reading list | 1 | missed | 1 |
| 1013 | Search tool | 1 | found | 0 |
| 1013 | Control | 2 | missed | 0 |
| 1013 | Reading list | 2 | missed | 0 |
| 1013 | Search tool | 2 | found | 0 |
| 1129 | Control | 1 | found | 0 |
| 1129 | Reading list | 1 | found | 0 |
| 1129 | Search tool | 1 | found | 0 |
| 1129 | Control | 2 | found | 0 |
| 1129 | Reading list | 2 | found | 0 |
| 1129 | Search tool | 2 | found | 0 |
| 1056 | Control | 1 | found | 0 |
| 1056 | Reading list | 1 | missed | 0 |
| 1056 | Search tool | 1 | missed | 0 |

The control missed the 1013 fault on its second run. One run can flip a row.

## Builds

| Work item | Arm | Run | Finding test | Tests for the changed files |
| --- | --- | --- | --- | --- |
| 1013 | Control | 1 | failed | 163 passed, 32 failed, 0 new |
| 1013 | Reading list | 1 | failed | 163 passed, 32 failed, 0 new |
| 1013 | Search tool | 1 | failed | 164 passed, 32 failed, 0 new |
| 1013 | Control | 2 | failed | 163 passed, 32 failed, 0 new |
| 1013 | Reading list | 2 | failed | 163 passed, 32 failed, 0 new |
| 1013 | Search tool | 2 | failed | 164 passed, 32 failed, 0 new |
| 1129 | Control | 1 | failed | 279 passed, 0 failed |
| 1129 | Reading list | 1 | passed | 279 passed, 0 failed |
| 1129 | Search tool | 1 | passed | 282 passed, 0 failed |
| 1129 | Control | 2 | passed | 278 passed, 0 failed |
| 1129 | Reading list | 2 | passed | 279 passed, 0 failed |
| 1129 | Search tool | 2 | failed | 280 passed, 0 failed |
| 1056 | Control | 1 | failed | 143 passed, 0 failed |
| 1056 | Reading list | 1 | failed | 167 passed, 0 failed |
| 1056 | Search tool | 1 | failed | 116 passed, 0 failed |

The 1013 failures are in `test_evals.py`, and the same tests fail at its base inside the sandbox. Each finding test passes on the squash commit of its work item. Each `failed` under Finding test is the known fault.

## Reading per arm

Characters that tools gave back, over the first run on each work item. The counts take in subagents.

| Arm | Build | Review |
| --- | --- | --- |
| Control | 272k | 362k |
| Reading list | 311k | 363k |
| Search tool | 328k | 342k |

Over all five builds, agents in the control read 521k. With the reading list they read 485k. With the search tool they read 592k.

Agents called Serena in 1 of 10 search runs. They kept to Bash and `Read`, as in the control. A run with no call says nothing about the tool.

## Every run

| Work item | Arm | Step | Run | Billed | Tokens | Turns | Minutes |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1013 | Reading list | Write list | 1 | $0.388 | 605k | 11 | 0.6 |
| 1129 | Reading list | Write list | 1 | $1.197 | 835k | 16 | 1.7 |
| 1056 | Reading list | Write list | 1 | $1.122 | 608k | 15 | 1.1 |
| 1129 | Control | Build, smoke | 1 | $0.007 | 94k | 2 | 0.1 |
| 1129 | Reading list | Build, smoke | 1 | $0.005 | 49k | 1 | 0.1 |
| 1129 | Search tool | Build, smoke | 1 | $0.010 | 165k | 3 | 0.4 |
| 1013 | Control | Build | 1 | $0.325 | 685k | 12 | 2.3 |
| 1013 | Reading list | Build | 1 | $0.379 | 1158k | 20 | 4.4 |
| 1013 | Control | Review | 1 | $0.477 | 1090k | 19 | 1.6 |
| 1013 | Reading list | Review | 1 | $0.431 | 1035k | 15 | 1.2 |
| 1129 | Reading list | Build | 1 | $0.747 | 1312k | 17 | 3.6 |
| 1129 | Control | Build | 1 | $0.668 | 1294k | 18 | 3.1 |
| 1129 | Reading list | Review | 1 | $0.484 | 1035k | 14 | 1.6 |
| 1129 | Control | Review | 1 | $0.448 | 926k | 16 | 1.6 |
| 1056 | Control | Build | 1 | $1.915 | 2651k | 27 | 6.1 |
| 1056 | Reading list | Build | 1 | $1.576 | 2040k | 23 | 5.1 |
| 1056 | Control | Review | 1 | $0.530 | 920k | 14 | 1.9 |
| 1056 | Reading list | Review, cut off | 1 | $1.800 | - | - | - |
| 1056 | Reading list | Review | 1 | $0.475 | 1281k | 19 | 2.1 |
| 1013 | Search tool | Build | 1 | $0.420 | 1102k | 15 | 3.9 |
| 1129 | Search tool | Build | 1 | $0.754 | 1361k | 17 | 4.3 |
| 1056 | Search tool | Build | 1 | $1.824 | 2687k | 26 | 5.2 |
| 1056 | Search tool | Review | 1 | $0.424 | 690k | 14 | 1.4 |
| 1013 | Search tool | Review | 1 | $0.461 | 1009k | 15 | 1.4 |
| 1129 | Search tool | Review | 1 | $0.457 | 987k | 16 | 1.6 |
| 1013 | Reading list | Build | 2 | $0.581 | 1217k | 19 | 3.4 |
| 1129 | Control | Build | 2 | $0.742 | 1557k | 19 | 4.7 |
| 1129 | Reading list | Build | 2 | $0.690 | 1554k | 21 | 3.7 |
| 1013 | Control | Build | 2 | $0.406 | 1247k | 16 | 5.9 |
| 1129 | Reading list | Review | 2 | $0.452 | 872k | 13 | 1.5 |
| 1013 | Control | Review | 2 | $0.524 | 1491k | 22 | 1.8 |
| 1013 | Reading list | Review | 2 | $0.413 | 999k | 15 | 1.3 |
| 1129 | Control | Review | 2 | $0.531 | 1379k | 20 | 3.2 |
| 1013 | Search tool | Review | 2 | $0.454 | 908k | 13 | 1.4 |
| 1013 | Search tool | Build | 2 | $0.485 | 877k | 12 | 2.9 |
| 1129 | Search tool | Review | 2 | $0.525 | 1489k | 20 | 1.7 |
| 1129 | Search tool | Build | 2 | $0.978 | 2257k | 23 | 4.7 |

Total spend: $24.11 of the $30 cap. One review was cut off when the session that ran it ended. No bill came back. The total counts its $1.80 cap.

## Left out

- Second runs of 1056 in all arms. They cost about $7 and the money left was less.
- Third runs of any work item.

## Limits of the trial

This trial can't show these things.

- A small saving. One or two runs a cell are too few to prove 10%.
- What heavy use of search does. A prompt line alone did not get agents to call Serena.
- How large work items behave. All three are small and from one repo.
- What the engine would bill. Take the first build and review of all three work items. The engine billed $4.44 for them and the control replays $4.36. The engine was higher in five of those six, and double on the 1013 build. Compare arms with each other.
- True minutes. Some runs ran side by side on one machine.

## Method, to rebuild it

The repo holds no scripts for this.

1. Checkout: run `git init` and fetch the one commit. Point `main` at the base of the work item. Add no remote.
2. Run folder: copy the work item, the plan and the standards. Add the first prompt of the step.
3. Review files: add the review pack and the first `qa` report. Build `evidence.md` from the first build and proof reports.
4. Settings: start from those the step first had. Drop hooks and tokens. Deny `github.com`.
5. Sandbox: run `claude -p` under `bwrap` with an empty home. Bind back the Claude login and the tools. Bind the two replay folders at their first paths.
6. Run: send "Read `prompt-<step>-1.md` and follow it". Pass `--output-format stream-json`, `--permission-mode auto` and `--max-budget-usd`.
7. Arms: add the list to the first message. Or add Serena with `--mcp-config` and `--strict-mcp-config`.
8. Score: copy each build and run the tests for its changed files offline. Then add the finding test from the squash commit.

Each figure comes from the `result` line of a run. Read `total_cost_usd`, `modelUsage`, `num_turns` and `duration_ms`. A token count adds input, cache writes, cache reads and output over all models.

The sandbox hides live runs, transcripts, other checkouts and the login for `gh`.
