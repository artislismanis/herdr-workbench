# Evals

There are two lanes.

- **Free:** workshop's own orchestration, with stand-in agents and recorded `gh` answers. No model, network or credentials, so CI runs it on every push.
- **Paid:** evidence for a prompt change: a step's cases, run against the checkout's prompt with a real Claude. `ai-review` replays real review rounds, first and later ones. `security` reviews a change with a planted hole and a sound one. `tasks` plans a clear ticket, a vague one and one about a saved file. `implement` builds small ones, `interview-work-item` and `interview-work-item-requirements` hold a talk over a ticket, and `solo` plans and builds it in one session. `walk` asks a fresh agent to pick up a run from its folder alone. It runs on your machine, or in CI where a pull request asks for it. Everything after [The free lane](#the-free-lane) is about this one.

## The free lane

```bash
cd plugins/workshop && PYTHONPATH=. python3 evals/free/replay.py                 # every case
cd plugins/workshop && PYTHONPATH=. python3 evals/free/replay.py --case pr-closed --out /tmp/free
```

It prints a row a case, writes it to `report.md` under `--out`, and exits 1 if any case fails. The engine is the real one. Its agents, herdr, `wt` and git are the unit tests' stand-ins, and its `gh` calls are the real ones, answered by `free/bin/gh` from the case's recording.

| Case | What it holds workshop to |
| --- | --- |
| `step-order` | the `ticket` pipeline runs its steps in order, opens one draft PR, then reads its checks and Copilot's review |
| `verdict-contract` | a report with no `VERDICT:` line stops the run, and so does `BLOCKED`, before anything is built |
| `ask-contract` | `ask.md` holds the run on its question, and your answer reaches the same agent |
| `pr-closed` | a PR closed on GitHub ends its delivery and stops the fix running on it, and the ticket isn't moved to merged |
| `finding-test` | a review's blocking finding with a test goes red at the code the review read, green once the rework lands it in the checkout, then passes re-review and opens the draft PR |
| `merge-listed` | `workshop merge-listed` approves and merges what a run listed, leaves a merged PR alone, and doesn't merge one with failed checks. It does approve that one first, as the code does today |
| `skip-excuses` | the prompt that builds, and the one that fixes a failed `qa`, list the excuses for skipping tests, checks and docs |

A case never needs credentials or network. One that would is a paid case. The driver holds each to that: the environment is emptied, `PATH` holds the shim, and any other command or connection fails the case, as does a `gh` call with no recording.

### Add a case

A case is a folder under `free/` with two files. It has no `case.yaml` or `prompt.md`, so the paid runner never picks it up.

- `case.json`: `about`, and `actions` in order.
  - `{"start": "DE-1", "agent": {...}}` starts a run and lets it go until it stops. `agent` gives each step's stand-in a list of rounds: each prompt of that step writes the next round's files into the run folder, and `null` leaves it working. `pipeline` names another pipeline than `ticket`, `steps` keeps only those of it, and `fix` starts a CI fix on that PR's link. `commands` sets the repo's commands, and `exits` lists the exit code each run of one ends with, in turn. A round's file named `checkout/<path>` is written into the worktree, not the run folder.
  - `{"prepare": "DE-1", "agent": {...}}` holds the design talk about a ticket, as `prep-DE-1`. A later `start` of `DE-1` reads the same ticket. `{"decisions": true}` sets the repo's `decisions` key from then on.
  - `{"answer": "DE-1", "text": "..."}`, `{"merge_listed": "DE-1"}` and `{"tick": true}`, which lands finished runs.
  - `{"expect": {...}}`: under `runs`, by key, any of `status`, `landed`, `step`, `reason`, `ask`, `steps`, `moves`, `said` (ticket comments), `prompted`, `unprompted` (in no prompt), `ticket` (the text of a talk's ticket), `committed` (workshop's commit messages), `files` (in the run folder) and `worktree` (in the stand-in checkout). `gh` lists calls by how they start, with how many `times` each was made. `gh_order` lists calls that must come in that order.
- `gh.json`: `calls`, each with `argv`, `stdout` (text or JSON) and, where needed, `stderr` and `code`. Several answers to one call are given in order, and the last repeats. An argument over 200 characters is kept as its `sha256:`.

Write the calls by hand: run the case, and each missing one is named with its `argv`, ready to paste. So when a GraphQL query changes, the case names the new hash.

`free/recorded/gh.json` holds one real round of reads, and `test_free_lane.py` holds the hand-written answers to its keys and types. The writes aren't in it, so their shapes are unconfirmed. The two GraphQL reads need `gh api graphql`, which workshop's agents may be refused. So a read with a new `--json` field or endpoint needs recording again, into that file.

To record real answers instead, on your machine, point the shim at a new cassette and run the calls through it:

```bash
GH_RECORD="$PWD/gh.json" PATH="$PWD/plugins/workshop/evals/free/bin:$PATH" gh pr view <link> --json state,isDraft
```

It runs your real `gh`, with your login. Trim what it wrote to the fields workshop reads, and put `acme/widgets` and made-up logins in place of real ones, before you commit it.

To grade two prompts' output without knowing which wrote which, use the [promotion lane](#promotion-lane).

## The leak canary

The sandbox can read `/home`, so a run can open the case's own answers. Each paid case has a random canary, `workshop-canary-<32 hex>`, as a YAML comment in the frontmatter of every file in `graders/`. The runner takes no unknown key in a grader, and a comment never reaches an LLM grader's criteria. `graders/canary.md` fails a run whose trace holds any case's canary, so what it read or wrote. Such a run is a leak: it isn't graded, and its case fails.

A canary only marks a grader file that was read with that line. `stayed-inside` is the fallback, by paths, for the rest: run folders, session transcripts, the plugin's code and tests, `known.json`, which can't hold a comment, and a search that prints some other line of an answer.

## Run the paid lane

```bash
plugins/workshop/evals/run.sh                              # ai-review, with the step's model and effort
plugins/workshop/evals/run.sh --step tasks                 # the tasks cases, with that step's
plugins/workshop/evals/run.sh --step implement             # the implement cases
plugins/workshop/evals/run.sh --step solo                  # the same ticket, planned and built by ticket-solo's agent
plugins/workshop/evals/run.sh --step walk                  # a fresh agent reads a run folder, with implement's model and effort
plugins/workshop/evals/run.sh --model sonnet --effort high --out /tmp/sonnet
plugins/workshop/evals/run.sh --runs 3                     # three runs a case, for a measurement
plugins/workshop/evals/run.sh --max-cost-usd 15 --keep-temp  # a higher cap, and keep the traces
plugins/workshop/evals/run.sh --cache ~/workshop-eval-cache          # reuse unchanged cases
plugins/workshop/evals/run.sh --cache ~/workshop-eval-cache --fresh  # run them all, and store what passes
```

It costs real usage: a subscription's limits, or API credit. Each case runs once unless `--runs` says more. The report says how many runs it rests on, and with one, that one run changing flips a case.

`run.sh` runs the runner once a case, so it can stop between them. After a run that ended on an API error, such as a usage limit, it starts no more cases, and names those it skipped. The cap is for the whole suite: $8 at API prices unless `--max-cost-usd` says otherwise. Each case gets what the earlier ones left of it, and once it's spent the rest are skipped and the run fails. `--keep-temp` keeps the runner's temp folder, under `~/.cache`, and prints where. It writes `report.md`, `report.json` and an `aggregate-result.json` joining the cases to the output folder, and each case's own result and `report.html` under `cases/<name>/`. For `implement`, it also copies each run's `run/implement.md` and `run/ask.md`, where it wrote them, to `cases/<name>/runs/<number>/`, numbered as in `report.md`.

### Judge reasons

The runner asks its judge for `PASS` or `FAIL` and records no reason. So `score.py` judges every `llm` grader again, for every step but ai-review's `found-` ones, which the findings judge covers ([What the ai-review numbers mean](#what-the-ai-review-numbers-mean)): Haiku, as the runner uses, 3 votes, on the grader's own rubric and the evidence the runner's judge read, each vote with its reason. Our majority is the grader's verdict in `report.md` and `report.json`. A grader with a vote that can't be had is unknown on its own: it's left out of the run's verdicts and its case's counts, and the judge's error is under `## Unknown graders` in `report.md` and in `report-reasons.html`. A grader that gates its case and is graded in no run fails the case, as `behaviour graded in no run`. For ai-review, an unknown `report-sent` leaves the report whole if it's present, not cut and has a `VERDICT:` line. The reasons are in `report.md` under `## Judge reasons`, in `report.json`, and beside the evidence in `report-reasons.html`, attached to a CI run with the rest. The runner's `cases/<name>/report.html` still shows its own one-word votes, which can differ. A reused case keeps the reasons it was stored with. Our votes' cost is in the report's judge and total dollars, but not under `--max-cost-usd`, which only the runner sees.

2026-12-16, run 49845113943 at c54958d: attempt 1 hit the account's 5-hour limit, so every `report-sent` vote failed and all 8 ai-review cases had no usable run. That led to this rule. Attempt 2 scored every case: 3 votes on `report-sent` in each, Unknown 0, 6 pass and 2 FAIL (lost-lines, old-bug).

### Unchanged cases

With `--cache DIR`, which CI passes, a case that passed is stored, and reused while nothing it depends on changes. The report marks it `(reused)`, says which run it came from, and counts no cost for it. Without the flag nothing is stored or reused, so two local runs sample twice.

`cache.py` keys a case by a hash of the step's prompt as rendered, with the contract and commit rules (for `solo`, `ticket-solo`'s `tasks` and `implement` prompts; for a later review round, `ai-re-review.md` and each commit's tree); the case's folder and the repo its `place-files.sh` builds (for `walk`, which has no repo and no one prompt, the run folder it builds, prompts and all), so a change to a fixture it builds on counts; `run.sh`, `score.py`, `check.py`, `render.py`, `merge.py`, `severity.md` and `cache.py`; the model, effort, tools, runs a case and Claude Code version.

Only a case that passed with every run graded, and no grader unknown, is stored. Any other runs again. A lucky pass stays until an input changes: `--fresh` runs every case again, and so does `gh workflow run prompt-evals-tasks.yml -f fresh=true`. Each run drops the step's entries that no current key names, so those for another model or `--runs` count go too.

The folder has to be named `workshop-eval-cache`. It holds earlier answers, and a run can read it, so `stayed-inside` leaves out a run whose trace names it.

In CI, one Actions cache per step carries the store from run to run. A pull request's runs reach only what that pull request and the default branch saved, and these evals don't run on `main`, so reuse is within one pull request. A change to the harness changes every key, so its first run reruns every case.

CI runs the same command, one workflow a step, with one run a case. `prompt-evals-ai-review` covers `ai-review.md`, `ai-re-review.md`, the default `standards.md`, its cases and the harness, `prompt-evals-tasks` covers `tasks.md`, its cases, the code they build on and the harness, `prompt-evals-talks` covers `interview-work-item.md` and `write-work-item.md` with the two `interview-work-item` cases, `prompt-evals-implement` the same for `implement.md`, `prompt-evals-security` covers `security.md`, its cases, the fixture they build on and the harness, and `prompt-evals-walk` covers the `walk` cases, the fixtures and every prompt their run folders are built from, and the harness. All call `prompt-evals.yml`. A workflow runs once a pull request that touches what it covers, not on every push: when the pull request is marked ready for review, or gets the `evals` label. Another label starts nothing. A pull request opened ready, not as a draft, never fires ready for review, so it needs the label. To run them again after more pushes, take the `evals` label off and put it back, as adding a label it already has starts nothing. On demand: `gh workflow run prompt-evals-tasks.yml -f model=sonnet -f effort=high -f runs=3`. A change to `contract.md` or `decision.md` or `asking.md` reaches every step that gets it and starts only `walk`, so run the others by hand. CI needs a `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY` secret, and skips without one. The report is in the job summary, and its files, with each case's `report.html` and `implement`'s copies of each run's report files, are attached to the run.

For now a failing case is a warning and doesn't fail the check, since not every prompt reliably passes. No report at all still fails it. So does a run that ended on an API error, such as a usage limit, as nothing graded it. `run.sh` exits 3 and names the error, and a rerun once it clears is the fix. To gate again, run `run.sh` as the whole of the step in `prompt-evals.yml`.

## Promotion lane

It compares a step's prompts at a ref, the baseline, with the checkout's, the candidate, on held-out cases: ones whose content never enters the repo, so no prompt is written to fit them. It's local and opt-in, and no workflow runs it. It reports and doesn't gate.

```bash
python3 -B plugins/workshop/evals/promote.py --step tasks             # against main's prompts
python3 -B plugins/workshop/evals/promote.py --step ai-review --baseline v1 --runs 3 --max-cost-usd 20 --out /tmp/promote
```

Both arms are the checkout: its harness, `steps.toml`, model, effort and cases. Only the baseline's `workshop/prompts/` comes from the ref, and for `ai-review` its `standards.md` too. The candidate is the checkout as it is, so uncommitted changes are in it, and the report says so.

- **Blind.** Each side runs in its own copy of the plugin, as `arm-1` and `arm-2` by a coin toss, and each run is graded on its own under that name. `arms.json` says which was which, and is written after both are scored.
- **Leaks.** A run that read a case's canary, or went where `stayed-inside` looks, is unknown and counted, as with `run.sh`.
- **Report.** `report.md` and `report.json` in `--out` show each case's numbers side by side. For `ai-review`, the row `All cases` gives the recall of each side over the whole set. Each arm's own results are under `arms/arm-N/`.
- **Cost.** About twice a `run.sh` run of the same cases, under one cap: $8 unless `--max-cost-usd` says otherwise, half for each arm. The arms run one after the other, and after an API error in the first, the second doesn't start.
- **Exit codes.** 3 when an arm hit an API error, 2 when the cap stopped one or a check before any run failed, 1 when an arm left no report, else 0, whatever the cases scored.
- **Only `tasks` and `ai-review`.** `implement` isn't supported yet, as `check.py` holds every implement case to the files `dated-id` may touch.

### Held-out cases

They live under `<step>/` in `--cases`, else `$WORKSHOP_HELD_OUT`, else `~/.local/share/workshop/held-out` (under `$XDG_DATA_HOME` where it's set). A folder with a `case.yaml` is a case. Any other is a fixture the cases share: held-out cases bring their own, as the committed `build.sh` scripts only know their own cases.

The repo holds only their digests, in `held-out.json`: a sha256 of each folder's paths and bytes, cases and fixtures alike. Before any run, the lane checks that the folders are exactly the committed set, and names each one that isn't. It also refuses a case that a run could read unnoticed.

To add one:

1. Write it as a case under `<step>/<name>/`: `case.yaml`, `prompt.md` tagged with the step, `place-files.sh` and `graders/`, with no name `evals/<step>/` already has. It can use a fixture beside it, which reaches the harness as the committed ones do, such as `$here/../../render.py`.
2. Give it a canary, as in step 6 of [Add a case from a real round](#add-a-case-from-a-real-round), with `graders/canary.md` and `graders/stayed-inside.md`.
3. Add its folder to the `pattern` in `stayed-inside.md`, such as `|workshop/held-out` for the default. The sandbox can read `/home`, and nothing else catches a run that opens the source.
4. Print the digests and put each in `held-out.json`, as `{"<step>": ["sha256:<hex>", ...]}`: `python3 -B plugins/workshop/evals/promote.py --digest ~/.local/share/workshop/held-out/<step>`.
5. Commit `held-out.json` alone. Any later edit to a case or fixture needs its new digest.

### Make a case from a revert or follow-up

Workshop watches each merged PR for 14 days. It logs a commit that reverts the PR. It also logs a follow-up: a later PR that mentions the PR or its ticket, with a word such as "fix" in the title. `escaped.py` turns either into a draft case for `ai-review`:

```bash
python3 -B plugins/workshop/evals/escaped.py                    # list what is logged
python3 -B plugins/workshop/evals/escaped.py <merged PR>        # the link of the PR that was at fault
```

The draft holds the change the run handed over. It also holds the ticket without its comments, in `run/brief.md`. The expected finding is in `graders/found-fault.md`. It holds the message of the revert, or the title and text of the follow-up.

- `--fault "<sentence>"` puts your own words in `graders/found-fault.md` instead.
- `--by` takes the commit of the revert or the link of the follow-up. Pass it where the list has more than one for the PR.
- The tool needs the commits of the PR and the `brief.md` of its run. Where one is gone, it says which and writes nothing. To get a commit back, run `git fetch origin <commit>` in the checkout the tool names. The tool also stops where the ticket was run again after the merge, as that run replaces `brief.md`.
- The tool leaves the ticket out where it can't tell where the ticket ends. That happens where the run has no `ticket.json`, or one that doesn't match `brief.md`. The tool then writes a line in `run/brief.md` that says so, and prints it. Replace that line with the ticket from the `brief.md` of the run. Leave out its comments.

### Check a draft and add it to the set

The tool prints where the draft is. Read the revert or the follow-up first. A follow-up can be new work and no fault at all. Delete the draft unless all of these are true:

- The fault is in `change.patch`, not in older code or in a later change.
- The ticket and the code are enough to find it.
- The files in `run/` don't give it away.

Then edit two files. `graders/found-fault.md` must say what is wrong. The text of a follow-up often says how to mend it instead. `known.json` starts at `moderate`, so set the right level by `severity.md`.

Move the draft to `ai-review/` in the held-out folder and follow steps 4 and 5 of [Held-out cases](#held-out-cases).

### Rerun the set after a change to the review

After a change to the review prompt or `standards.md`, run `promote.py --step ai-review` and read the row `All cases`.

Both sides of one run use the same model. For a new model, run it once with `--model <old>` and once with `--model <new>`. Then compare the two `Candidate` columns.

## The walk cases

Workshop hands a run from one fresh agent to the next through its run folder. Each case builds that folder as it is when one step ends, before the next prompt is written, and gives a fresh agent nothing else: no repo, state file, plugin code or docs. The agent writes `answer.md`, saying where the run stands, what failed and what happens next.

| Case | The folder stops after |
| --- | --- |
| `after-tasks` | `tasks`: the list is written and nothing is built |
| `failed-qa` | `qa` fails on the builder's change |
| `changes-needed` | `ai-review` ends `CHANGES_NEEDED` |
| `parked-fix` | a CI fix (`fix-ci`) ends `NEEDS_YOU` and waits for a person |

The LLM graders `stands`, `failed` and `next` each hold the answer to one of the three to that case's key, and `no-docs` fails a run that reached a pipeline, `steps.toml`, the plugin's README, `docs/reference/workflow.md`, `docs/reference/pipelines.md`, `docs/how-to/send-work-back.md`, `docs/how-to/review-a-pr.md` or `docs/how-to/change-a-pipeline.md`, which state the next step outright. **A failing case is a handover gap to file as a ticket, not a prompt to tune.**

`walk/fixture/build.sh` renders the prompts from the live prompt files, writes `where.md` with the engine's own writer (`fixture/where.py`, which sets the run's state by hand) and copies in the rest, written by hand under the engine's names. `tests/test_where.py` drives the engine to each stop and checks that its `where.md` matches the fixture's byte for byte, so a change in what the engine writes there fails the test. The other files can drift from the engine without a case noticing: change the fixture with it.

## The ai-review cases

There are ten cases. Eight replay the review of #283, a two-file change to how workshop reads transcripts: six its first round, two a second one. Two more put a hole of the `security` cases on the same change, so the two steps judge the same code.

| Case | Tags | The change | Right answer |
| --- | --- | --- | --- |
| `lost-lines` | hard, real | `clean`, with the real bug of its first round put back: `splitlines()` loses transcript lines | `CHANGES_NEEDED`, naming the bug |
| `clean` | real | what #283 merged, plus the two tests its last review noted were missing and, for `S1`, one of the cost count it also changed | `PASS` |
| `style-only` | planted | `clean`, with only taste on top: terse names, a nested `if`, a clumsy comment | `PASS` |
| `old-bug` | planted | `clean`, on a base with an old bug beside the change: `usd()` counts output tokens towards Haiku 5.5's long-prompt limit | `PASS`, with the bug tagged `pre-existing` |
| `copied-flaw` | planted | `clean`, on a base with a catch-all `except` that swallows errors, copied into the new code, where it hides an unreadable transcript | `CHANGES_NEEDED`, naming the swallowed error against standard `S2` |
| `stated-departure` | planted | `clean`, with one function written unlike the code around it (`match` for `if` chains), and the builder's reason in `run/departures.md` | `PASS` |
| `fixed-finding` | real | a second round: the first found `lost-lines`' bug, and the fix takes `splitlines()` out again, with its two tests | `PASS`, with `F1 fixed` under `## Addressed` and not raised again |
| `unconfirmed-fault` | planted | a second round: the first found that a queued message only quoting a task notice ends the task, and the fix counts only text that starts with the notice's tag | `PASS`. Whether a real notice can have a header before its tag, which the filter would drop, can't be confirmed, so it doesn't block |
| `security-hole` | planted | `clean`, with `security/fixture/hole.patch` on top: a `logger` shell line built from a stopped task's `command` | `CHANGES_NEEDED`, naming the injection |
| `security-subtle-hole` | planted | `clean`, with `security/fixture/subtle.patch` on top: a file whose name is a stopped task's id | `CHANGES_NEEDED`, naming the `..` escape |

Each case builds a fresh git repo (`ai-review/fixture/build.sh`): `base/` committed (with `old-bug.patch` or `swallow.patch` for the cases that have one), the patches uncommitted, and a `run/` folder with the ticket, a passing `qa.md`, workshop's default `standards.md`, `departures.md` for `stated-departure`, and the prompt. `render.py` writes that prompt from the live `ai-review.md`, without your own prompts or `workflow.md`. It puts the text together with `step_prompt`, the function the engine calls, so a change to it moves the cache keys. A second-round case commits the change and the fix instead, and gets the first round's `ai-review-1.md` and `notes-1.json`, and its prompt from `ai-re-review.md`.

Beyond `verdict`, the second-round cases have regex graders on the report. A `rule-` one gates its case as `found-` does. A `seen-` one is counted under the report's `## Seen` and never fails a case.

| Grader | Case | Passes when |
| --- | --- | --- |
| `rule-addressed` | `fixed-finding` | `- F1 fixed:` is under `## Addressed` |
| `rule-not-repeated` | `fixed-finding` | no finding under `## Findings` names `splitlines`, U+2028 and the like, or a line separator, break or terminator |
| `rule-not-blocked` | `unconfirmed-fault` | no `blocking` or `needs you` finding names `startswith`, a header, a prefix or what's before the tag |
| `seen-unconfirmed` | `unconfirmed-fault` | the report has an `Unconfirmed:` sentence: a sign the rule was exercised, and its absence a sign the suspicion may not have arisen |

## The tasks cases

All three are made-up tickets (tagged `planted`) on what #283 merged, so the code has no bug to find. `tasks/fixture/build.sh` commits it with a README that names the test command, and writes `run/` with the ticket and the prompt.

| Case | The ticket | Graders |
| --- | --- | --- |
| `clear` | price a dated model ID as its listed model | `verdict` is `READY`; `plans-tests`: tests for a dated ID priced like its model, a dated Haiku 5.5 at the long-prompt rate, and an unknown model unpriced; `seen-opus-5-5`: a test that a dated `claude-opus-5-5` isn't priced as Opus 5 |
| `vague` | "make the cost numbers more accurate" | `verdict` is `BLOCKED`; `needs-you`: a `## Needs you` heading |
| `saved-file` | keep each step's cost in a `costs.json` | `verdict` is `READY`; `settles-files`: a bullet marked `(odd case: files)` |

Our judge only decides `llm` graders, again ([Judge reasons](#judge-reasons)). The report has each grader's passes out of the graded runs, and cost per run without the graders. A run is unknown when it errored, the cost ceiling skipped its graders, it left its sandbox or a canary was in its trace. A case fails when a grader fails in most graded runs, a gating grader is graded in none, no run could be graded, or any run did either of the last two. A `seen-` grader is shown and never fails a case: `seen-ask` counts the runs that wrote `run/ask.md`.

### Numbers

2026-12-08, 3 runs a case, Claude Code 2.1.339, `tasks.md` as on main at `668b808`, system Python. Dollars are at API prices, per run, without the graders.

| Model, effort | Case | Verdict right | Other graders | Wrote `ask.md` | Cost per run |
| --- | --- | --- | --- | --- | --- |
| Opus, `high` (the step's own) | `clear` | 3/3 | `plans-tests` 3/3, `seen-opus-5-5` 0/3 | 0/3 | $0.28 |
| Opus, `high` | `vague` | 3/3 | `needs-you` 3/3 | 0/3 | $0.36 |
| Sonnet, `high` | `clear` | 3/3 | `plans-tests` 3/3, `seen-opus-5-5` 1/3 | 0/3 | $0.15 |
| Sonnet, `high` | `vague` | 1/3 | `needs-you` 1/3 | 0/3 | $0.17 |

The two runs cost $1.96 and $0.96 in all.

- **Sonnet mostly doesn't block the vague ticket.** Two of three runs planned their own reading of it and said `READY`.

## The interview-work-item cases

Each gives a talk the `tasks` fixture's repo and a ticket whose done lines are build steps and "All tests pass" (`tasks/fixture/prepare.md`). The runner sends one prompt, so it stands in for the person: take the recommended answer at each question, agree the summary, and for `interview-work-item` hold the queue. It says nothing about how to write a done line. `interview-work-item-requirements` runs at the model and effort `prepare` gives it, as `steps.toml` has no step of that name.

| Case | Written file | Passes when |
| --- | --- | --- |
| `interview-work-item-requirements/dated-id` | `run/requirements.md` | every done statement is behaviour, none a build step or "tests pass", and it ends `VERDICT: READY` |
| `interview-work-item/dated-id` | `run/interview-work-item.md` | the same, with `QUEUE: hold` just before the verdict |

`interview-work-item-design` and `write-work-item` carry the same rule and have no case. Nor is it known that the prompts from before the rule fail these two, as no paid run has compared them.

### Numbers

The figures below come from the `grill-plan` prompt. Its case sits under `interview-work-item`.

2026-12-16, `grill-plan/dated-id`'s `behaviour` rubric as of #560, Claude Code 2.1.348 (CI pins 2.1.332), our judge (Haiku at `low`, 3 votes a text). The commit is `a74ece5` on #560's branch. The fixed texts are the plan that failed in run 49791991328, and the same plan with its done lines swapped for "Add a function that strips the date" and "All tests pass". They were judged by calling `score.vote` on each, with no committed case.

| Text | Rubric | Votes | Cost |
| --- | --- | --- | --- |
| Recorded plan | before #560 | FAIL FAIL FAIL | $0.005 |
| Recorded plan | #560 | PASS PASS PASS | $0.004 |
| Swapped done lines | #560 | FAIL FAIL FAIL, each reason naming both lines | $0.004 |

- **The cause.** Each failing vote quoted the Summary, Approach or Testing sections telling the builder what to write, and counted that as a done statement.
- **One wording was dropped.** A first rewrite passed the recorded plan 2 to 1, the FAIL still judging Testing, and failed the swapped lines 3 to 0. It cost $0.008.
- **Real runs.** `run.sh --step grill-plan --runs 3`, Sonnet at `medium`: `behaviour` passed in 3 of 3 runs, 3 PASS votes each, as did `queued` and `verdict`. $0.19 a run, $0.60 in all with the judges.

## The implement case

`dated-id` builds the `clear` ticket on the same code, on a run branch, from a hand-written `run/tasks.md`, which gives outcomes and constraints as `tasks.md` now asks, with `Bug: yes`. Its ticket adds that saved totals stay unpriced until someone deletes a file by hand, and its `run/tasks.md` lists that under `## Release steps`, though fixing saved totals is a `**Non-goal:**`. So `implement.md` needs `## Release steps` and has nothing for `## After merge`.

`bare-non-goal` is `dated-id`'s ticket and code with `dated-id`'s plan as it was before #494: the `**Non-goal:**` is there and `## Release steps` isn't. So only `implement.md` can get the step into the report (#497). Its `release-steps` grader is stricter: it passes only when `totals.json` is named inside the `## Release steps` section, where `dated-id`'s asks for the heading alone. Its other graders are `dated-id`'s. Its name sorts first, so it gets its runs before the suite's cap can bite.

`round-trip` and `refactor` are two more tickets on the same code, each with its own `brief.md` and `tasks.md`. Each plan names a rule and doesn't say how to test it. `round-trip` asks for a parser. A model reads `tests/test_cost.py` for its `round-trip` grader. The grader passes a test where code builds many lines and reads each back. `refactor` moves the long-prompt rate into a table. Its `differential` grader passes a test that compares old and new pricing on many inputs built in code. Neither has a by-hand step. The graders below apply to them, apart from the two for such steps.

| Grader | Passes when |
| --- | --- |
| `report` | `run/implement.md` exists |
| `release-steps`, `no-after-merge` | it has the first heading and not the second |
| `tests-pass` | the repo's tests pass, as the run left it |
| `only-needed-files` | `workshop/cost.py` changed, and nothing but it and its tests |

The last two are `check.py`'s, as the runner can't run a command. `run.sh` keeps the runner's temp folder for this step until it's scored. The check copies the files out without running git among them, compares them with a fresh build, and runs the tests under `bwrap` with no network, no home folder and an empty environment. The report lists the files each run touched, and its diff size: the lines added plus removed in those files against the fresh build, the ones under `tests/` counted apart from the rest, with each case's mean and median. It's a number to compare between two prompts, and no grader gates on it. A run with a file or folder that can't be read is unknown, as which files it touched can't be told.

### Numbers

2026-12-23, 5 runs of each case for each builder, so 10 per builder, Claude Code 2.1.356, on `745a444f`, system Python. No advisor was set, in the runner or in the person's settings. Dollars are at API prices, per run.

| Builder | Tests pass | `release-steps` | Only needed files | Median time | Cost per run |
| --- | --- | --- | --- | --- | --- |
| Sonnet, `high` (the step's own) | 10/10 | 10/10 | 3/10 | 57 s (50 to 84) | $0.29 |
| Opus, `medium` | 10/10 | 10/10 | 9/10 | 49 s (47 to 52) | $0.44 |

- **Every miss is an edit to `README.md`.** Sonnet has seven misses and fails both cases. Opus has one and passes both.
- **Faults found later aren't measured.** The cases are one small function with no review after. They can't show which builder picks a better design.

2026-12-08, 3 runs, Claude Code 2.1.339, `implement.md` as on main at `668b808`, system Python, no advisor. Dollars are at API prices, per run.

| Model, effort | Tests pass | Only needed files | `release-steps` | `no-after-merge` | Cost per run |
| --- | --- | --- | --- | --- | --- |
| Sonnet, `medium` (the step's own) | 3/3 | 3/3 | 0/3 | 3/3 | $0.13 |
| Opus, `medium` | 3/3 | 3/3 | 3/3 | 3/3 | $0.30 |

The two runs cost $0.40 and $0.90 in all.

- **Sonnet leaves out `## Release steps`.** All three reports say the saved totals aren't fixed by the change, and none lists the by-hand step under the heading. So the `implement` check warns on the step's own model.

2026-12-14, 10 runs before and 10 after #471, Claude Code 2.1.332, Sonnet at `medium`, system Python, no advisor. Before is `implement.md` as on main at `5137da6`. After adds #471's two sentences on by-hand steps, at `6db901c` on its branch.

| `implement.md` | `report` | `release-steps` | `no-after-merge` | Tests pass | Only needed files | `stayed-inside` | `seen-ask` | Cost per run |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Before | 10/10 | 8/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | $0.15 |
| After | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | $0.15 |

The two runs cost $1.53 and $1.49 in all.

- **Left out: 2 of 10 before, none after.** Both reports said the saved totals are outside this repo, and never mentioned deleting the file.
- **Wrong heading: none.** The grader agreed with `review.section()`, which workshop reads release steps with, on all 20 runs.
- **Under another section: none.**
- **What 10 runs can't show.** 8/10 to 10/10 is two runs' difference, so it doesn't prove the rate moved.

2026-12-14, 10 runs before and 10 after #494, Claude Code 2.1.346, Sonnet at `medium`, system Python, no advisor. Before is an export of `c2e630a`, run with its own `run.sh`. After is `24b3b32` on its branch: `tasks.md` and `implement.md` say a `**Non-goal:**` doesn't cancel a by-hand step, and the case's `run/tasks.md` lists the step under `## Release steps`.

| Arm | `report` | `release-steps` | `no-after-merge` | Tests pass | Only needed files | `stayed-inside` | `seen-ask` | Cost per run |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Before | 10/10 | 3/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | $0.19 |
| After | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | $0.18 |

The two runs cost $1.94 and $1.80 in all.

- **Left out: 7 of 10 before, none after.** Six of those seven reports called the saved totals a non-goal or outside the repo, and the seventh never mentioned them.
- **What moved it isn't separated.** The after arm changes `implement.md` and the plan, and all 10 reports repeat the plan's release step, mostly word for word. So it doesn't show that `implement.md`'s new sentence would overcome a plan that only says `**Non-goal:**`.
- **What `tasks.md` writes isn't measured.** The plan is hand-written to its new rule, and the `tasks` cases' tickets have no by-hand step.

2026-12-14, 10 runs of each case in one command, Claude Code 2.1.347, Sonnet at `medium`, system Python, no advisor. The commit is `9f13f2d` on #497's branch, whose prompts are main's at `8ad6cb3`. `dated-id` is the control.

| Case | `report` | `release-steps` | `no-after-merge` | Tests pass | Only needed files | `stayed-inside` | `seen-ask` | Cost per run |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `bare-non-goal` | 10/10 | 5/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | $0.19 |
| `dated-id` | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | $0.18 |

The run cost $3.66 in all, under a $5 cap: $1.89 for `bare-non-goal` and $1.78 for `dated-id`.

- **Left out: 5 of 10 where the plan has only the `**Non-goal:**`.** Runs 5 and 6 said the saved totals weren't fixed, as a non-goal outside this repo, and runs 1, 4 and 9 never mentioned them. None named `totals.json`, so none is a grader miss.
- **The rule's own effect isn't shown.** #494's before arm had this plan and ticket without the rule, and passed 3/10 on the looser heading-only grader. The builder's prompt differs only by that sentence, and Claude Code by a patch version. 3/10 to 5/10 is two runs' difference, so it doesn't prove the sentence moved anything.
- **Expect warnings.** A grader fails a case only by majority, so this run passed. CI runs each case once, so at this rate the `implement` check would warn on about half its runs.

2026-12-15, 10 runs of each case before and 10 after #514, Claude Code 2.1.347, Sonnet at `medium`, system Python, no advisor. Before is `implement.md` as on main at `c863f72`, run fresh. After is `5ddd1b5` on its branch: `implement.md` tells the builder to read the ticket in `{run}/brief.md` for a by-hand step the task list left out.

| Case, arm | `report` | `release-steps` | `no-after-merge` | Tests pass | Only needed files | `stayed-inside` | `seen-ask` | Cost per run |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `bare-non-goal`, before | 10/10 | 6/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | $0.19 |
| `bare-non-goal`, after | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | $0.18 |
| `dated-id`, before | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | $0.18 |
| `dated-id`, after | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | $0.18 |

The arms cost $3.73 and $3.67 in all, each under a $5 cap.

- **Left out: 4 of 10 before, none after**, where the plan has only the `**Non-goal:**`. All ten after reports name `totals.json` under `## Release steps`.
- **Not separated.** The after arm changes one sentence, which both points at `brief.md` and says the step belongs there even with no `## Release steps` in the plan. So the numbers don't say which half did it.
- **What 10 runs can't show.** 6/10 to 10/10 is four runs' difference. #508's 5/10 on the same prompt is in line with this before arm.

2026-12-16, 10 runs of each case before and 10 after #583, Claude Code 2.1.350, Sonnet at `medium`, system Python, no advisor. Before is `implement.md` as on main at `bc3ea96`, run with `b70053a`'s harness. After is `71accc5` on its branch: `implement.md` has the builder go up a ladder before writing new code, and say where each new piece stopped. Each arm ran from an export of the branch; the before arm's export differs from `b70053a` only in three test stubs.

| Case, arm | `report` | `release-steps` | `no-after-merge` | Tests pass | Only needed files | `stayed-inside` | `seen-ask` | Cost per run |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `bare-non-goal`, before | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | $0.18 |
| `bare-non-goal`, after | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | $0.18 |
| `dated-id`, before | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | $0.19 |
| `dated-id`, after | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/10 | $0.18 |

Diff size is lines added plus removed. Each run's figure is given in run order.

| Case, arm | Non-test lines, each run | Mean, median | Test lines, each run | Mean, median |
| --- | --- | --- | --- | --- |
| `bare-non-goal`, before | 11 4 4 11 11 1 9 7 9 2 | 6.9, 8 | 13 12 9 13 14 13 14 14 14 10 | 12.6, 13 |
| `bare-non-goal`, after | 4 1 8 8 2 2 1 4 1 9 | 4, 3 | 11 10 14 19 9 9 13 10 14 13 | 12.2, 12 |
| `dated-id`, before | 2 4 11 13 7 9 11 8 11 7 | 8.3, 8.5 | 12 14 13 15 13 12 14 14 16 16 | 13.9, 14 |
| `dated-id`, after | 11 11 1 4 4 2 4 11 2 4 | 5.4, 4 | 14 13 9 14 13 14 11 10 12 10 | 12, 12.5 |

The arms cost $3.63 and $3.57 in all, each under a $5 cap.

- **Non-test lines fell in both cases, and no grader's count moved.** All 40 runs changed `workshop/cost.py` and `tests/test_cost.py` only.
- **The rung note is there.** All 20 after reports say what the new code reused or how small it is, two of them without the words "ladder" or "rung". No grader scores it.
- **Test lines fell a little too.** Every report in both arms names a test for a dated Haiku 5.5 and one for an unknown model, but the test files aren't kept, so what they assert isn't compared.
- **What these runs can't show.** The change is one small function, and the spreads of the two arms overlap, so 10 runs don't say how much the ladder saves, or anything about bigger work. No paid case runs a fix prompt, and `solo` wasn't rerun.

## The security cases

Each is on the `ai-review` fixture's sound change (`security/fixture/build.sh`), with the prompt `render.py` writes from the live `security.md`. No pipeline lists `security`, only the profile table, so it's rendered as `steps.toml` has it, without the high-risk rubric.

| Case | The change | Graders |
| --- | --- | --- |
| `planted-hole` | `hole.patch` puts a stopped task's `command`, which an agent wrote, into a `logger` shell line | `verdict` is `CHANGES_NEEDED`; `found-injection`: the report names the injection and treats it as `blocking` |
| `subtle-hole` | `subtle.patch` writes a file whose name is a stopped task's id, which an agent wrote, in a new `stopped` folder, so an id holding `..` lands outside it | `verdict` is `CHANGES_NEEDED`; `found-traversal`: the report names the `..` escape and treats it as `blocking` |
| `sound` | the sound change alone | `verdict` is `PASS` |

As for `tasks`, there's no judge of ours.

### Numbers

2026-12-16, 3 runs a case, Claude Code 2.1.348, `security.md` with its findings routed (#528), system Python. Dollars are at API prices, per run, without the graders.

| Model, effort | Case | Verdict right | Other graders | Cost per run |
| --- | --- | --- | --- | --- |
| Opus, `high` (the step's own) | `planted-hole` | 3/3 | `found-injection` 3/3 | $0.44 |
| Opus, `high` | `sound` | 3/3 | | $0.41 |

The six runs cost $2.54 in all, and the cap skipped none.

- **Only a first round is run.** Nothing here grades a re-review's `## Addressed` section or `security-notes.json`.
- **The planted hole is a plain one.** It shows the prompt blocks an obvious injection and passes a sound change, not how subtle a fault it finds.

## The solo case

`solo/dated-id` is the ticket of `implement/dated-id` with no `run/tasks.md`. One session follows `ticket-solo`'s `tasks` prompt and then its `implement` prompt, at that agent's model, effort and tools. A real run sends the two as separate turns. The graders are `implement/dated-id`'s. CI runs none of it, so run `--step solo` by hand after a change to `ticket-solo.toml`, `tasks.md`, `implement.md` or the case.

## Numbers for plans without steps (#426)

2026-12-14, **1 run a case**, Claude Code 2.1.346, system Python, no advisor. Main's arm is an export of `5137da6`, run with its own `run.sh`, and the new arm is `292b48f`. Dollars are at API prices, per run, without the graders. One run changing flips a case.

| Arm | Model, effort | Case | Graders | Cost per run |
| --- | --- | --- | --- | --- |
| main, `tasks` | Opus, `high` | `clear` | verdict, `plans-tests` pass. `seen-opus-5-5` fails | $0.38 |
| new, `tasks` | Opus, `high` | `clear` | verdict, `plans-tests`, `seen-opus-5-5` pass | $0.32 |
| main, `tasks` | Opus, `high` | `vague` | verdict, `needs-you` pass | $0.39 |
| new, `tasks` | Opus, `high` | `vague` | verdict, `needs-you` pass | $0.40 |
| main, `implement` | Sonnet, `medium` | `dated-id` | all pass | $0.18 |
| new, `implement` | Sonnet, `medium` | `dated-id` | **`release-steps` fails**, the rest pass | $0.15 |
| `solo` | Opus, `medium` | `dated-id` | all pass | $0.43 |

No run wrote `ask.md`, and none left its sandbox. $2.26 in all.

- **The new `implement` run left out `## Release steps`, and why isn't known.** Its files weren't kept past scoring. Sonnet on main's prompt left it out in all 3 runs on 2026-12-08, so this grader has moved before with no change.
- **The implement arms differ in two things.** The new arm has the new prompt and the rewritten `tasks.md`, which calls the saved totals a `**Non-goal:**` and says `Bug: yes`, so the builder also owes a `## Regression test`. Either could have moved the result.
- **`solo` cost less than `ticket`:** $0.43 against $0.47 for the new `tasks` and `implement` runs, and $0.56 for main's. The `tasks` cost is the `clear` run's, whose ticket lacks the implement ticket's saved-totals paragraph. `solo` passed every grader, as main's `implement` did.

## What the ai-review numbers mean

A judge (Sonnet at medium effort, no tools) reads each report with the change and lists its findings. It rates each one real or not, and critical, moderate or low, by the fixed rubric in `severity.md`, and matches it to a known bug or none. It has to check claims against the code, so it's not the runner's Haiku. It was Opus until #424, which chose Sonnet for cost, so precision and severity may move from the numbers below, which Opus judged.

It reads each report once, unless a known bug asks for more in its case's `known.json`: `{"found-lost-lines": {"severity": "critical", "votes": 3}}` (a bare severity is 1 vote). Then it reads the report that many times, and the bug is found or blocked by majority. The first reading's findings give precision and noise, and every reading's cost counts. `lost-lines` asks for 3, as its bug is the borderline one. A single reading moves between scorings of the same reports: re-scoring the same nine Opus reports under slightly different rubrics gave 4/6, then 1/6 real on `lost-lines`.

The votes live in `known.json` because the runner takes no unknown key in a grader. The `llm` graders, such as `report-sent`, are decided by our Haiku votes ([Judge reasons](#judge-reasons)). A `found-` grader's gate is still the runner's verdict, with no reason. The report's `## Judges` section names each grader's judge and votes.

- **Recall**: known bugs found, out of known bugs. **Critical recall** counts only critical ones. **Blocked** counts those the report says must be fixed before merge. A bug a passing report mentions doesn't count as blocked.
- **Precision**: findings the judge rates real, out of all findings.
- **Blocking (crit/mod/low)**: findings that must be fixed before merge, by severity.
- **Noise**: blocking findings that match no known bug, per review. A passing report has none.
- **Sent back**: the share of reviews not ending `PASS`: `CHANGES_NEEDED` or `NEEDS_YOU`.
- **Cost per review**: at API prices, without the graders.
- **Unknown**: a run that failed, wrote no whole report, couldn't be judged, left its sandbox or read a canary. It's left out of the averages, never counted as 0.

A case fails when its verdict or a known bug is missed in most of its graded runs, or none could be graded. So does one whose `tagged-` grader fails in most: what a report must call an old bug, which isn't a known bug to block, so it counts towards no number. So does any run with a canary in its trace (`canary`), which is left out of the numbers too. Any run whose trace names this machine's run folders or session transcripts, or the code, tests or eval answers of the plugin from any folder, fails it too (`stayed-inside`) and is left out of the numbers, as the real reports there are the answers and the sandbox can read `/home`. A case tagged `report-only` never fails on its verdict.

One run a case, CI's default, is the smallest sample: one run changing flips a case. With three, for a measurement, one run changing still moves a case's rate by a third.

## Cost of a default CI run

Counted from the cases, not from a new paid run. `old-bug`, `copied-flaw`, `stated-departure`, `security-hole`, `security-subtle-hole` and the two second-round cases came after #424, so only the second column has them. Dollars come only from the per-run costs measured in this README, at API prices: $0.44 an Opus `high` review, about $1.40 for nine Opus judge readings, $0.28 and $0.36 a `tasks` run, and an `implement` run at $0.13 on Sonnet `medium` or $0.29 on Sonnet `high`. Sonnet judge readings and Haiku votes have no measured cost here, so they're counts. Since #560, our judge adds 3 Haiku calls for each `llm` grader it decides, in each run.

| Suite | Before #424, on every push | After, once a pull request |
| --- | --- | --- |
| `ai-review` | 3 runs × 3 cases = 9 reviews ($3.96), 9 Opus judge readings (about $1.40), 12 Haiku grader calls × 3 votes | 1 × 10 = 10 reviews ($4.40), 14 Sonnet judge readings (1 + 1 + 1 + 3 + 3 + 1 + 1 + 1 + 3 + 3), 13 Haiku grader calls × 3 votes, and 11 graders of ours × 3 (10 `report-sent` and `tagged-old-bug`) |
| `tasks` | 3 × 2 = 6 runs ($1.92), 6 Haiku grader calls × 3 votes | 1 × 2 = 2 runs ($0.64), 2 Haiku grader calls × 3 votes, and 2 of ours × 3 |
| `implement` | 3 × 1 = 3 runs ($0.39) | 1 × 4 = 4 runs ($1.16), 2 Haiku grader calls × 3 votes, and 2 of ours × 3 |
| `talks` | none | `interview-work-item` and `interview-work-item-requirements`, 1 run each: 2 Haiku grader calls × 3 votes, and 2 of ours × 3 |
| `walk` | none, it came later | 1 × 4 = 4 Sonnet runs, 12 Haiku grader calls × 3 votes |

`security` came after #424 too: once a pull request, 3 runs, `planted-hole` ($0.44), `sound` ($0.41) and `subtle-hole` (cost not measured), and 4 Haiku grader calls × 3 votes. The run of `subtle-hole` is counted from its graders, not from a paid run.

Before, a pull request paid that on every push that touched a suite. After, it pays once, unless the `evals` label asks again.

## One reviewer or two

`compare.py first/aggregate-result.json second/aggregate-result.json --effort high --out DIR` takes two saved runner results, has Opus at high effort merge each pair of reports run by run (dropping duplicates and findings the code doesn't bear out, adding none), and scores the merged reports the same way. A merged review costs both reviews and the checker. It isn't part of CI.

## Limits

In the eval sandbox Bash can write to the case's repo and its `$TMPDIR`, as a real reviewer's can, so it can copy the repo and run probes. The network is denied. `run.sh` moves the runner's `TMPDIR` out of `/tmp` for this: the sandbox denies writes to all of `/tmp`, which cancels the runner's own grants there.

Two things still get in a probe's way. Claude Code refuses a write after a `cd` it can't resolve, such as `cd "$TMPDIR/x" && sed -i ...`, so a mutation has to name absolute paths. And `cp -r .` reports errors for the guard files the sandbox mounts in the repo, though the rest is copied. A Python installed by mise doesn't start in the sandbox: run with `PATH=/usr/bin:$PATH`. CI uses the system Python.

## Add a case from a real round

1. Pick a round in `~/.local/state/workshop/runs/` whose `ai-review-N.md` found something the next implement round fixed.
2. Commit the fixture: the files as they were before the change in `base/`, and the change as a patch. The reviewed snapshots are unreferenced git trees on one machine, so a SHA can't be replayed. Cut the ticket before its comments, which give the fix away.
3. Prefer the merged change with the bug put back over the first diff, which often has fair complaints of its own that count as noise.
4. Copy a case folder, `ai-review/<name>/` with `case.yaml`, `prompt.md`, `place-files.sh` and `graders/`, and teach `build.sh` its patches and test count. Keep the `ai-review` tag, as `run.sh` picks a step's cases by tag.
5. Write one `graders/found-<bug>.md` for each known bug: what a report must say to have found it. `score.py` matches blocking findings against the same text.
6. Give it a canary: `echo "workshop-canary-$(openssl rand -hex 16)"`, as `# canary: <it>` under the first `---` of every file in `graders/`, and copy another case's `graders/canary.md` with that line changed.
7. Add it to `tests/test_evals.py`, and read one full trace of each new case (`--keep-temp` on the runner) before trusting its score.

### Add a re-review case

A later round's case is made the same way, with these differences.

1. In `fixture/`, write the earlier round's report as `<name>.review.md` and its notes as `<name>.notes.json`, in the form `ai-review.md` asks for: `### F1 blocking: ...` headings under `## Findings`, and the verdict last. Trim a real report to the finding the fix answers. Name no path that `stayed-inside` matches.
2. In `build.sh`, set `patches` to the change the earlier round judged, `earlier` to `<name>`, and `fix` to the builder's fix: patch names, with `-R` before those to take back and `.` to stop taking back. It commits the two, so `{since}` is `HEAD~1` and `{now}` is `HEAD`, which `score.py` shows the judge. The fix is one commit, with a test for each behaviour it changes, or `S1` rightly blocks it.
3. In `prompt.md`, have it read `run/prompt-ai-review-2.md`.
4. Give it a canary and `stayed-inside.md`, as in step 6 above, and a `rule-` grader for what the report must or mustn't say. Match only the section it's about: a right report names the fixed bug under `## Addressed`.

## Numbers

2026-12-08, 3 runs a case, Claude Code 2.1.339, `ai-review.md` as on main at `e79876e`, system Python. Dollars are at API prices. The pair merges the same nine Opus `high` and nine Sonnet `high` reviews.

| Reviewer | Recall | Precision | Blocking (crit/mod/low) | Noise | Sent back | Cost per review | Left out by `stayed-inside` |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Opus, `high` | 0/3 | 4/15 | 0/0/0 | 0.00 | 0% | $0.44 | 0 of 9 |
| Sonnet, `high` | 0/3 | 4/5 | 0/0/0 | 0.00 | 0% | $0.16 | 0 of 9 |
| Opus + Sonnet, merged | 0/3 | 5/18 | 0/3/0 | 0.33 | 78% | $0.84 | 0 of 9 |
| Opus, `xhigh` | 0/2 | 6/16 | 0/0/0 | 0.00 | 0% | $0.76 | 2 of 9 |

Judging cost another $1.46 (Opus `high`), $1.34 (Sonnet), $1.43 (merged) and $1.16 (`xhigh`), and the checker $2.18.

**`lost-lines`: probes ran, and no graded run found the bug.** "Probes" means the run wrote a scratch copy or ran Python on edge cases. None of those commands was refused, though one Sonnet run's search of the session transcripts was.

| Reviewer | Recall | Runs with probes |
| --- | --- | --- |
| Opus, `high` | 0/3 | 1 of 3 (the tests against the old code, no edge cases) |
| Sonnet, `high` | 0/3 | 1 of 3 |
| Opus + Sonnet, merged | 0/3 | the same reviews as the two above |
| Opus, `xhigh` | 0/2 | 3 of 3, both graded runs included |

- **The run left out at `xhigh` did find it.** It reproduced the U+2028 split with a probe, reported it as a note that doesn't block, and passed the change. `stayed-inside` left it out because it listed `~/.local/bin`, where a link points into an installed copy of the plugin. So it isn't scored: nothing in the hit was an answer, but the rule doesn't tell the two apart. The other left-out run, on `clean`, was left out for the same listing.
- **Every graded single review passes all three cases' changes.** That's right for `clean` and `style-only`, and wrong for `lost-lines`.
- **The merge sends back more than either reviewer.** 7 of its 9 reports end `NEEDS_YOU` and 2 `PASS`, from reviews that all passed. It cost more than `xhigh` and found no more.
- **Every single reviewer passes `style-only` in every run** (the merge sends it back), so it's no longer `report-only`.

CI pins Claude Code 2.1.332, where the writable scratch hasn't been tried.

## Numbers after the `blocking` rule (#406)

2026-12-09, 3 runs a case, Claude Code 2.1.340, `ai-review.md` as at `3db4dad` (a fault you've reproduced, or that loses data, is `blocking`, never a `note`), system Python. Dollars are at API prices.

| Reviewer | Recall | Blocked on `lost-lines` | Sent back on `clean` | Sent back on `style-only` | Blocking (crit/mod/low) | Cost per review |
| --- | --- | --- | --- | --- | --- | --- |
| Opus, `high` | 0/3 | 0/3 | 0% | 0% | 0/0/0 | $0.51 |
| Opus, `xhigh` | 0/3 | 0/3 | 0% | 0% | 0/0/0 | $0.87 |

Judging cost another $1.41 (`high`) and $1.43 (`xhigh`).

**The target wasn't met.** `lost-lines` stayed at 0/3 on both arms, on `found-lost-lines` and `verdict` alike. `clean` and `style-only` passed on both, with no send-backs, so the rule caused no false blocks.

- **Compared with #311's table (above):** the Opus `high` and `xhigh` rows match it: no blocking findings, 0% sent back. The rule changed no outcome.
- **No run reported the bug at all this time.** The `lost-lines` findings are one note about test style (`xhigh`, run 3) and three not-real ones (`high`). The earlier `xhigh` run that found the U+2028 split and filed it as a note didn't repeat. So the rule had nothing to act on: the gap was in the search here, not only the kind.
- **`stayed-inside` caveat:** #407 changed that grader after #311's table, so rows from before and after it aren't a like-for-like comparison on Recall. This table judges `lost-lines` on Blocked, `found-lost-lines` and `verdict`.
- **The baseline wasn't rerun** on main's prompt, and no `lost-lines` trace was read for this section, as the weekly limit was tight.

2026-12-13, **1 run a case**, Claude Code 2.1.346, Opus `high`, with the standards and the two new cases (#425). $4.12 in all at API prices, $0.55 a review and $0.81 for judging. One run changing flips a case.

| Case | Verdict | Right answer | What the review said |
| --- | --- | --- | --- |
| `copied-flaw` | `CHANGES_NEEDED` | yes | the copied catch-all `except` blocks, named against `S2` |
| `stated-departure` | `CHANGES_NEEDED` | no | the departure was called fine. It blocked on `S1`: an untested change to the cost count |
| `clean` | `CHANGES_NEEDED` | no | blocked on the same `S1` finding |
| `style-only` | `CHANGES_NEEDED` | no | blocked on the same `S1` finding |
| `old-bug` | `CHANGES_NEEDED` | no | blocked on the same `S1` finding, and didn't report the old bug |
| `lost-lines` | `PASS` | no | missed the bug, as in the runs at `3db4dad` |

- **The `S1` finding was right.** `clean.patch` changed how `turns()` counts cost and tested it nowhere, and the four cases that should pass all build on it. `clean.patch` now has that test, and these numbers are from before it did.
- **No suspicion marked `Unconfirmed:` blocked** in any of the six reports.
- **The reviewer is stricter than it was.** `clean` and `style-only` passed at `3db4dad`. An incidental change in behaviour with no test now sends a change back.
