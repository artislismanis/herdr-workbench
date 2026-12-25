# Review of 283

- Read the work item, `qa.md` and the whole diff. I did not rerun the suite, since `qa.md` shows it passing.
- Probed edge-case transcripts on a scratch copy.
- Nothing outside the work item changed.

## Findings

### F1 blocking: `splitlines()` loses real starts and notices

`workshop/cost.py:40`. `str.splitlines()` also splits on U+0085, U+2028 and U+2029, which JSON allows unescaped in strings and Claude Code writes so. One transcript line then becomes fragments that don't parse, and `entries()` drops them silently. `turns()` reads through it too.

I ran `cost.background()` on a start whose `stdout` holds U+2028: it gave `set()`, so the step looks finished while its work runs. A notice with U+2028 in its summary left the task running, so the step waits out its time limit.

Fix: `.split("\n")`, with a test that writes those characters unescaped into a start and a notice.

## Needs you

VERDICT: CHANGES_NEEDED
