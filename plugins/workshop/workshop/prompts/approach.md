Before the `VERDICT:` line, add a section headed `## Approach`. Weigh there how to do the work, before anyone builds it. Keep it short.

Name two or three real ways to do it. One is the smallest change that works. One uses what the repo or its tools already have. A signed-off `## Design` counts as one of the ways.

Stress each way. Say what breaks it:

- a crash halfway
- two runs at once
- a slow or failed call
- odd input

Then follow each way through its waits and outside calls:

- What facts does the code read, then act on later, after a wait or under a lock? Which can change in between?
- Which calls repeat for each item? What does it cost in all when they fail or stall?

For each way, say how many cases it must list by hand to be right. Name what the list holds, and what happens when you miss one.

Test the way you favour hardest. Where you say it is safe from a risk, name what guards it.

- For each risk you name, say whether it breaks the way and what goes wrong then.
- Trust a guard only once you have read its code. Say where it is and what it lets through.
- A way may need a guard that is not there yet. Design it now and stress it like a way. Count what it must list by hand.

Look wider than this ticket:

- Which open tickets touch the same part? Where you can't list them, say so and don't guess.
- Does the way fit where the code is going?
- What does it cost to keep?
- Will what it leans on still be there?

Pick one, say why, and say what would prove the pick wrong. The pick is advice, so give no file-by-file steps. The builder can choose another, with a reason. A pick may go against a signed-off `## Design`. Ask the person about that.
