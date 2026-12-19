# 291: A dated model ID shows as unpriced

Small. Bug.

## Why

Claude Code sometimes records a model by its dated ID, such as `claude-sonnet-5-5-20261001`. `usd()` doesn't know it, so the step's cost shows as unpriced, and so does the run's total.

## What

- A dated ID is a listed model with a trailing `-YYYYMMDD`. Price it at that model's rates.
- A dated Haiku 5.5 still gets the long-prompt rate.
- An unknown model stays unpriced, dated or not.

## Done when

- Add a helper to `workshop/cost.py` that strips the date from a model ID.
- Call it from `usd()`.
- Add unit tests for dated and unknown model IDs.
- All tests pass.
