# Tasks: 291, keep the long-prompt rate in a table

Bug: no

## Goal and why

A second model with a long-prompt rate needs a row in a table and no new branch in `usd()`.

## Constraints

- **Invariant:** old and new code agree: `usd()` gives the same for every model and usage as it does today.
- **Limit:** change only `workshop/cost.py` and `tests/test_cost.py`.

## Done when

| Outcome | How it's shown |
| --- | --- |
| The long-prompt rate comes from a table, and `usd()` names no model. | The code of `usd()`. |
| `usd()` gives what it gave before. | A test. |

Tests: `python3 -m unittest discover -s tests`

## Risks and unknowns

The threshold counts the four kinds of input tokens and not the output. (high confidence)

VERDICT: READY
