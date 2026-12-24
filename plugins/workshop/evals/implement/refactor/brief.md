# 291: Keep the long-prompt rate in a table

Small.

## Why

`usd()` names Haiku 5.5 in its body to charge its long-prompt rate. A second such model would need another special case.

## What

- Keep each such model's prompt length and multiple in a table beside `RATES`.
- `usd()` reads the table and names no model.
- No price changes.

## Done when

`usd()` gives what it gave before, with the long-prompt rate read from the table.
