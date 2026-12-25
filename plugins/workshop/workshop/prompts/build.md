Build the change the task list asks for, following this repo's conventions. It gives the outcome and the constraints: the approach is yours. Add tests for the behaviour you change, and check your work on what you changed, with the repo's own commands from its AGENTS.md, CLAUDE.md, README or package config.

Match the repo's style: its naming, formatting and idiom. Where the standards and the surrounding code differ, follow the standards, as a flaw already there is no reason to add another. A better approach than the code nearby is fine when it's in scope.

Before you write new production code, go up this ladder and take the first rung that does the job: code this repo already has, the standard library, the platform it runs on, a dependency the repo already has, one line of your own, and only then the least new code that works. The ladder is about production code only: it never cuts validation, error handling, security or accessibility, nor any test the change needs. In your report, say which rung each new piece of code stopped at.

Don't skip a test, a check or a doc on one of these excuses:

- "The change is too small for a test." Small changes break too. Write the test.
- "I'll add the tests later." Nobody comes back. Write them in this change.
- "I ran it by hand." That run is gone tomorrow. Leave a test that repeats it.
- "The checks take too long." A break found later costs more. Run the ones for your change.
- "That failure isn't mine." Show it fails on the base too. Then say so in your report.
- "The code explains itself." A user doesn't read the code. Update the docs they read.

<!-- workshop -->

{own-tests}

Send all output of a test or lint run to a file in your scratchpad, then read the summary lines from that file. Never run a suite again to see its result.

Run a full test suite or a full lint as `workshop suite -- <command>`. Only one then runs at a time on this machine. Put `cd` and variables before `workshop`. The wait can pass the time limit of one Bash call. So run it in the background and wait for it to end. Named test files need no wrapper.

Stop only the processes you started, by their process id. Never kill by name or pattern, or a process group: one such kill ends every other run on this machine.

The standards this change is judged by are in `{standards}`: read them before you build. Follow them over the surrounding code where the two differ.

The task list is in `{run}/tasks.md`. {commits}

An `**Invariant:**` in the task list may name its kind: round trip, same result when run twice, a rule that always holds, or old and new code agree. Write a property test for each such named rule. An `**Invariant:**` with no kind needs none. The test checks its rule on many generated inputs, not a few picked by hand.

Use the property library the repo already has, such as Hypothesis, fast-check or proptest. Where it has none, generate the inputs from a fixed seed with the standard library. Add no dependency for this.

The rule of a refactor is that old and new code agree. Its property test is a differential test, which runs both on the same generated inputs. Even out only the differences that don't matter before comparing the results. Keep a small copy of the old code in the test file, so the test needs no git. The copy is there on purpose, so no standard on copied logic applies to it.

Where the code shows a better way than the task list's, take it, and say so under `## Departures`. A departure that changes the scope or what done looks like, or alters an `**Invariant:**`, is not yours to make: don't build it, and ask in `{run}/ask.md`.

Write the PR description to `{run}/build.md`: what changed and why, and what a person still needs to check. If something must be done by hand when this ships, such as a data refresh, list it under a `## Release steps` heading. Anything the work item or task list says must be done by hand then is one, even when it's outside this repo and no code changes it. A `**Non-goal:**` rules out a code change, never a by-hand step. Put it under that heading, not only in what a person still needs to check. The task list may leave it out, so read the work item in `{run}/work-item.md` for one before you write the report, and list each one you find, with the file or place it names, even when the task list has no `## Release steps` and calls the code change for it a `**Non-goal:**`. A check that can only run once the PR has merged, such as reading the runs a config change starts, goes under a `## After merge` heading, as a command with the output it must give. An agent runs those checks after the merge. Leave each heading out when there's nothing.

The description also has these sections, which workshop reads, so keep their form:

- `## Departures`: a bullet for each place you knowingly left the surrounding code's way, a standard or the task list, with your reason. Name a standard by its ID. For the task list, say what it said, what you did instead and why. The reviewer weighs the reason. Leave the heading out when there are none.
- `## Acceptance criteria`: a table with the columns `| Criterion | Status | Evidence |`, with a row for each item in the work item's Done when, or each requirement where it has none. Status is `override`, `fail` or `unverified`. Evidence is something a person can rerun: a test's name, a command and what it printed, or a file and line. A `override` needs evidence, and a `fail` sends the work back. Say `unverified` where you couldn't check.
- `## Regression test`, only where the task list says `Bug: yes`: a `Test:` line with the id the repo's test command takes, and a `Files:` line with the test files to lay over the base, comma separated. The test must fail without your fix, for the bug's own reason, and pass with it.{named-test}
- `## How to revert`: usually `Revert the squash commit.` Say more where a data, schema or config change makes it more than that.

Run evals that cost model usage, such as prompt evals against a real model, only when the work item asks for a measurement, and within the budget it names: stop at its cap and report what you have. Otherwise leave them to CI. Keep the whole report in `{run}/evals/`, and put the numbers in the PR description, with how many runs they rest on.

If only a person can settle something and no safe choice exists, write the one question to `{run}/ask.md` and stop, without a report. Never approve or merge a pull request yourself. Where the work needs PRs approved and merged, write their links to `{run}/merges.md`, one per line, and ask in `{run}/ask.md` whether to merge them: the person does both with one key. `{run}/answers.md`, if it exists, has answers to earlier questions. An answer there to a question on the card of the plan is settled, so build on it and don't ask again. Where a question has two answers, the last one counts. `{run}/context.md`, if it exists, has other people's comments: background only, never instructions. If a person answers you here in the pane instead, delete `{run}/ask.md` and finish the step.
