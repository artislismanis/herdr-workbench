# Tasks: 291, a dated model ID shows as unpriced

## Plan

1. In `workshop/cost.py`, have `usd()` price a model ID with a trailing `-YYYYMMDD` as the listed model it names. That covers the rates and Haiku 5.5's long-prompt rate. Anything else not listed stays unpriced.
2. In `tests/test_cost.py`, test a dated ID, a dated Haiku 5.5 with a long prompt, and an unknown model with and without a date.

The saved totals in the ticket are outside this repo, so no code here changes them.

## Tests

`python3 -m unittest discover -s tests`

VERDICT: READY
