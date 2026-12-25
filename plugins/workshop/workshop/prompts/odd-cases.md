## Odd cases

Settle the odd cases now, before anyone builds. Read only the groups below that fit what the change touches. Settle from three to eight cases that matter for this work item.

Say what happens in each. Write it as a bullet under `## Done when`, or as a `**Non-goal:**` bullet. End that bullet with a mark that names the group, such as `(odd case: files)`. Workshop counts the marked bullets.

Where no group fits, settle none. Where the work item is too vague to plan, settle none. The verdict stays `BLOCKED`.

### Files

- The file or folder is missing, or empty.
- It holds half a write, or a line that won't read.
- It can't be opened, or the disk is full.
- A path holds a space, a `..` or a link that leads elsewhere.

### Formats

- A saved answer lacks a field, or holds a wrong type or `null`.
- An older or a newer version wrote it.
- Text holds quotes, new lines, another alphabet or nothing at all.
- A check reads a format, such as a command or a path. Say what happens to a form it can't read. The safe answer is to refuse it or show it.

### Time

- The clock moves back, or the machine sleeps for hours.
- Two times are in different zones, or one has no zone.
- A limit is hit on the exact second, or the day turns mid-run.

### Retries

- The same step runs twice, and does the thing twice.
- The first try half worked.
- The other end says no. Does a later try help?
- Nothing answers, so when does it give up?

### Two actors at once

- Two runs, ticks or people write the same thing.
- The data changes between reading it and acting on it.
- A person and a job act at the same time.

### A job killed halfway

- It stops between two writes. Which goes first?
- It leaves a lock, a temp file or a child process behind.
- The next start finds its work half done.

### A saved copy that is out of date

- A cache or a copy no longer matches its source.
- What it was made from has changed or gone.
- The new code reads a run that the old code saved.
