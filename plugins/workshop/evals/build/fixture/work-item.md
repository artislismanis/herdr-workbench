# 291: A dated model ID shows as unpriced

Small. Bug.

## Why

Claude Code sometimes records a model by its dated ID, such as `claude-sonnet-5-5-20261001`. `usd()` doesn't know it, so the step's cost shows as unpriced, and so does the run's total.

## What

- A dated ID is a listed model with a trailing `-YYYYMMDD`. Price it at that model's rates.
- A dated Haiku 5.5 still gets the long-prompt rate.
- An unknown model stays unpriced, dated or not.

## Done when

A run whose transcripts name dated IDs shows its cost.

The nightly report saves each run's total in `~/.cache/workshop/totals.json` and never works one out twice. Totals saved as unpriced stay that way until someone deletes that file on the machine that builds the report.
