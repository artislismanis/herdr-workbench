# Tasks: 291, read a cost line back

Bug: no

## Goal and why

The nightly report gets a step's figures back out of the line that `line()` wrote, to chart them.

## Constraints

- **Invariant:** round trip: `parse(line(label, s))` gives back `label` and the figures in `s`, for every one-line label and any figures at the precision a line shows. It covers `line()` and `parse()`.
- **Limit:** change only `workshop/cost.py` and `tests/test_cost.py`.

## Done when

| Outcome | How it's shown |
| --- | --- |
| `parse()` gives back the label and figures of a written line. | A test. |
| An unpriced line reads back with `usd` as `None`. | A test. |
| Reading a written line gives back what was written, whatever the label. | A test. |

Tests: `python3 -m unittest discover -s tests`

## Risks and unknowns

A label can hold the same marks that a line is split on. (needs review)

VERDICT: READY
