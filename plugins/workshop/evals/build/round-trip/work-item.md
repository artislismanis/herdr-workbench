# 291: Read a cost line back

Small.

## Why

The nightly report keeps the text that `summary()` writes and drops the figures. To chart them, it has to get them back out of the text.

## What

- `parse(text)` in `workshop/cost.py` takes one line that `line(label, s)` wrote and gives back `label` and `s`.
- Of `s`, it gives `turns`, `tokens_in`, `tokens_out`, `minutes` and `usd`.
- An unpriced line gives `usd` as `None`.
- People name their own steps, so a label can hold commas, colons and spaces.

## Done when

The figures in a saved line can be read back.
