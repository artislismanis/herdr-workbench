---
type: Reference
title: The check of a hidden test that fails twice
description: What happens when a hidden test fails on two proofs in a row. Also when the run stops.
---

# The check of a hidden test that fails twice

A hidden test can be wrong, and the builder can't read it. A done line is due where its test fails on two proofs in a row. `proof` checks that test first.

After one failure the work goes to `implement`. A line you [passed by hand](../../../../docs/reference/pipelines.md#pipelines) gets no check.

The check is one model call with no tools, for all the lines due. It reads each done line, its test files and the end of its log. It gets no code of the build.

| Answer | What it means | What happens |
|---|---|---|
| `code` | The build doesn't meet the done line | The work goes to `implement`, with the fault in `proof.md` |
| `test` | The test itself is wrong | The test writer writes it again, then `proof` runs |
| `test setup` | The test fails before it reaches its check | The same as `test` |
| `none` | The call failed, gave no clear answer or the test didn't fit | The work goes to `implement` |

## A rewrite costs the builder nothing

No build or `qa` runs before the next `proof`. A rewrite uses no round of `proof`. It isn't a send-back. It moves no rung on the [effort ladder](ladder.md).

The same proof can find other faults too. The builder gets those after the rewrite, and that send-back counts.

The test writer gets the done line, the answer and the reason. They are in `rewrite.md`, beside the tests. The writer reads the code as it was before the build. The other done lines keep their tests, byte for byte.

## One rewrite for each done line

Workshop writes the test of a done line again once in a run. A done line with the same words is the same line.

A second `test` or `test setup` answer for that line stops the run at `proof`. The Lead can then act on the stop, as on any failed step.

`workshop pass` passes each done line that failed. `workshop send-to <key> acceptance-tests` writes the tests again. You asked for that rewrite, so workshop doesn't count it.

The writer you send for gets `rewrite.md` too. It says which tests the check found wrong.

## A stopped rewrite keeps the last tests

A writer can stop before it hands a rewrite back. You can pass that stop or send the work on.

The next `proof` runs the tests from before the rewrite. The wrong test is one of them, so the run can stop again.

## Reasons that quote a test

The check can quote a test or its log in a reason. It can name a path, an id or a word of one. Workshop leaves such a reason out. `proof.md` then says the hidden test fails, as usual.

A word of a name matters where it has 8 characters or more. A folder name doesn't. Nor does a word from the ticket or the plan.

Where a `reason` from the test writer quotes or names a test, `proof` drops that `reason`. `proof.md` and `evidence.md` list its done line alone.

In a rewrite, the writer can give a done line a `reason` in place of a test. That `reason` must not quote or name a test. Nor may it repeat what the check said. Workshop tells the writer once of a `reason` that does. If it still does, the run stops.

## What gets counted

An event holds the number of the done line and the answer. `workshop stats` counts the answers.
