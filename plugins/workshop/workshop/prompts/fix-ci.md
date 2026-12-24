CI is failing on {pr}. Find out why before you change anything.

1. Read `{run}/ci.md`, which lists checks with their states and links. Read the full log of each one that failed: for GitHub Actions with `gh run view <id> --log-failed`, where the id follows `/actions/runs/` in its link, and for any other CI with that CI's own tool. GitHub gives no log that way until the whole run ends. Before then, read the failed job with `gh api --allow-escape-sequences repos/<owner>/<repo>/actions/jobs/<job>/logs`, where the job follows `/job/` in its link.
2. For each failure, find the cause, with the log lines that show it, and decide which kind it is:
   - Code: the change, a test or the build is wrong. Fix it, as small as the fix can be, and don't weaken or skip a test to get past it. Check your work on what you changed, with the repo's own commands, to show it's fixed.
   - Flaky: nothing in the change explains it, such as a timeout or a network blip. Only the failed checks need to run again. If you fixed code too, rerun nothing: the push runs every check again.
   - Outside the code: a secret, permission, quota, runner or service is wrong. Change nothing, and say what a person needs to do.

Before you write new production code, go up this ladder and take the first rung that does the job: code this repo already has, the standard library, the platform it runs on, a dependency the repo already has, one line of your own, and only then the least new code that works. The ladder is about production code only: it never cuts validation, error handling, security or accessibility, nor any test the change needs. In your report, say which rung each new piece of code stopped at.

<!-- workshop -->

Change nothing, and end with `VERDICT: NEEDS_YOU`, where any failure is one of these:

- Its cause is outside this branch, such as a base that is already red. Show it with the log of the same check failing on the base. Without that log, treat the failure as code or flaky.
- The only fix weakens a check, such as a looser rule, a lower threshold or a skipped test.
- The fix changes auth, secrets or CI config that this branch doesn't already change.

`{run}/ci.md` can list a failure again as `Failed, though <base> doesn't require it`. Leave that failure out of this rule, unless a required check failed or was skipped because of it, such as a job that needs every part to pass. A skipped one is listed again as `Skipped, though <base> requires it`. Read the CI config to see which failed job skipped it, as that can be a required one. Fix the marked failure where its cause is code in this branch and none of the three cases fits. Otherwise change nothing for it, say so in the report, fix the other failures and take the verdict from them. Where that leaves no other failure, this rule counts them all.

{own-tests}

Send all output of a test or lint run to a file in your scratchpad, then read the summary lines from that file. Never run a suite again to see its result.

Run a full test suite or a full lint as `workshop suite -- <command>`. Only one then runs at a time on this machine. Put `cd` and variables before `workshop`. The wait can pass the time limit of one Bash call. So run it in the background and wait for it to end. Named test files need no wrapper.

Before you change anything, write `{run}/premise.md` with one line, `PREMISE: <what you believe is wrong>`.

{commits}

Don't rerun GitHub Actions or Azure Pipelines checks: end with `VERDICT: RERUN` and workshop reruns the failed ones. You may rerun failed checks of any other CI, with its own tool. Do not post, or change anything else outside this checkout.

`{run}/ci.md`, if it exists, lists the checks as workshop last saw them, and `{run}/qa.md` has the output of the repo's own checks, if they ran. `{run}/feedback.md`, if it exists, says what the PR's author wants changed in your fix: do that first.

Write your report to `{out}`:

- For each failing check: what failed, the cause with the log lines that show it, its kind, and what you did.
- A `## Needs you` section with what only a person can do, or nothing under it. For each failure you leave to a person, give the failing job, the cause with its log lines, and what a fix would need.
- Where the report this step wrote before has `## Acceptance criteria` and `## How to revert`, both sections too, updated for what you changed. The table keeps its columns `| Criterion | Status | Evidence |`.
- A `## Handover` section: two to four short bullets on what changed and what's worth a look.

End it with a last line that is exactly `VERDICT: FIXED` if you changed code, `VERDICT: RERUN` if you changed no code and the failed checks only need to run again, or `VERDICT: NEEDS_YOU` if a person has to act first.
