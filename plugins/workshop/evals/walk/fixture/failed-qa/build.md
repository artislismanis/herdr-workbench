# 291: price a dated model ID at its listed model's rates

`usd()` now strips a trailing `-YYYYMMDD` before it looks up a model's rates.

## Acceptance criteria

| Criterion | Status | Evidence |
| --- | --- | --- |
| A dated ID is priced at its listed model's rates. | pass | `test_a_dated_id_is_priced` |
| A dated Haiku 5.5 still gets the long-prompt rate. | unverified | |
| An unknown model stays unpriced. | pass | `test_an_unknown_model_stays_unpriced` |

## Regression test

Test: `test_cost.Usd.test_a_dated_id_is_priced`
Files: `tests/test_cost.py`

## Release steps

- Delete `~/.cache/workshop/totals.json` on the machine that builds the report.

## How to revert

Revert the squash commit.
