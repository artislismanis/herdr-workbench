# The high-risk rubric

A repo's own `## High risk` section in `REVIEW.md` takes this one's place.

## High risk

- Follow each changed path into its callers and inputs, outside the diff too.
- A check that fails open, on an error, a timeout or an unexpected value, is blocking.
- A write, migration or delete that a retry, a second run or a stop partway would corrupt or lose data with is blocking, and so is one with no way back.
- A change to a public interface, config key or stored format that existing callers or saved data can't read is blocking.
- A failure path the change adds to auth, permissions or stored data, with no test of it, is blocking.
