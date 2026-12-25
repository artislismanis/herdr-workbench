## The `Shipped` tab

`Shipped` is the tab between `Operate` and `Usage` on the board. It lists what workshop delivered by week. The newest week comes first. A digest is at the top. It reads local files and makes no API or model call.

### What gets a line

Each merge of a PR for a work item gets a line. A finished analysis run or sweep gets one too, as `reported` or `swept`. Dropped runs, PRs closed unmerged and PRs from outside workshop get none.

A `reported` or `swept` line also takes the cost of dropped runs before it. It takes none from a later run of its key.

### Fields on a line

A line reads like `app/12 #34 Add the filter  $4.20   7r prod`.

- `$4.20` is the cost of the line, with its prepare rounds.
- The cost of a work item takes in the `ci-`, `conflict-` and `reply-` runs on its PR. It takes in its `rev-`, `pr-` and `check-` runs too.
- A `+` after a cost says a round had no price. The true cost is higher.
- `7r` is seven rounds. Checks and grades add to the cost alone.
- A work item says where its last `deployed` event put it: `preprod` or `prod`. With no such event it says `merged`.

The title comes from the folder of the run. Without that folder, the line has no title.

Where a line is too wide, the title gives way first. It takes the room left after the repo, work item and PR number. Next the name of the repo shortens, or drops out.

A window too narrow for the work item and PR number cuts them too. A line with no run file keeps the work item atop its detail. A long link there breaks before the PR number.

Each week heading adds up its lines. `workshop stats` leaves `rev-`, `check-` and `pr-` runs out of the cost of a merged PR.

### The digest

The digest is for one week, which starts on Monday in UTC. It counts the lines of each kind, then adds up cost and rounds. With nothing yet this week, it takes the last week with a line.

Next is the line with the most rounds, unless all lines have the same count. Then comes each PR workshop saw reverted in that week or since. Its merge can be from an earlier week. The top cost gets a line too, if it is over twice the median. The [`workshop digest`](digest.md) command is a separate thing that gives you next steps.

Where a digest line is too wide, cost or rounds move ahead of the name. The name of the repo then gives way to the work item. Where the work item still has no room, the top cost line drops `over twice the median`.

Reverted PRs get numbers alone there, and `…` stands for those with no room.

### Keys

- `enter` opens the run of a line, and `o` opens its PR.
- With no run file, `enter` says so and gives the PR link if there is one.
- `/` filters by work item, PR number or title. It hides the digest, and the headings add up the lines left. `s` does nothing here.
- A work item merged twice under one key has two lines. Both open the newer run and PR, as they share one run file.
- Lines that share a run file get one pick between them. The digest gets none. `down` on the last pick scrolls on, a line at a time. `up` on the first shows what is above it, as far as that fits.
