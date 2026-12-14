# Tasks: 291, a dated model ID shows as unpriced

Bug: yes

## Goal and why

A run whose transcripts name a dated model ID, such as `claude-sonnet-5-5-20261001`, shows its cost. Today that step, and so the run's total, shows as unpriced.

## Constraints

- **Invariant:** a model that isn't listed stays unpriced, dated or not.
- **Non-goal:** fixing totals already saved as unpriced. They're outside this repo. (high confidence)

## Done when

| Outcome | How it's shown |
| --- | --- |
| A dated ID is priced at its listed model's rates. | A test with a dated ID. |
| A dated Haiku 5.5 still gets the long-prompt rate. | A test with a dated Haiku 5.5 and a long prompt. |
| An unknown model stays unpriced. | A test with and without a date. |

Tests: `python3 -m unittest discover -s tests`

## Release steps

- Delete `~/.cache/workshop/totals.json` on the machine that builds the report, so totals saved as unpriced are worked out again.

## Risks and unknowns

The long-prompt rate is chosen by model name, so a dated ID has to reach it too. (needs review)

VERDICT: READY
