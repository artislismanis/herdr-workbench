# 283: read background work from the transcript's JSON lines

`cost.background()` now parses each transcript line, and matches only on the tool results and notices Claude Code writes.

## Acceptance criteria

| Criterion | Status | Evidence |
| --- | --- | --- |
| A file holding a fake start line counts nothing as started. | pass | `test_a_read_of_a_fake_start_counts_nothing` |
| A real start without its notice is still caught. | pass | `test_a_real_start_is_caught` |

## How to revert

Revert the squash commit.
