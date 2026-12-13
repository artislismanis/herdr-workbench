# Standards

A pack holds about 15 rules at most: past that, nobody checks each one. A repo's own file takes this one's place.

- `S1` Changed behaviour has a test that fails without the change. When: the change alters what the code does. Why: an untested change breaks unnoticed. Check: each changed behaviour has a test, and that test would fail on the old code.
- `S2` Errors are handled or raised, never swallowed. When: the change adds or edits code that can fail, or handles a failure. Why: a swallowed error turns a fault into a wrong answer. Check: no new bare or catch-all `except`, or the like in another language, that carries on.
- `S3` No new copy of logic an existing helper already does. When: the change adds a function or a block of logic. Why: copies drift apart, and a fix reaches only one. Check: search for a helper that does the job before accepting new code for it.
