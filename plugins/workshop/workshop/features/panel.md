## The reviewer panel

On a high-risk work item, extra reviewers read the same change as `ai-review`. Workshop logs what they find and acts on none of it. The verdict, the report and the next step stay as they are.

Two settings of a [profile cell](../../../../docs/reference/pipelines.md) turn it on:

```toml
reviewers = 3
reviewer_models = ["sonnet", "sonnet"]
```

- `reviewers` counts `ai-review` itself. It takes 1 to 3, and 1 is the default.
- `reviewer_models` names a model for each reviewer after the first.

The `S-high`, `M-high` and `L-high` cells in `profiles.toml` have these lines. A table such as `[repos.my-app.profiles.S-high]` replaces the whole cell. Copy the rest of the cell into it too. A repo that sets `pipeline` has one reviewer.

### How it runs

The extra reviewers start with the first round of `ai-review`. Later rounds start none. Each is a `claude -p` process with no pane, at the effort of `ai-review`.

### What each reviewer is given

Each gets its own checkout, with the files as `ai-review` starts. It gets the work item, the plan and the answers. 

It gets no report of another reviewer. Deny rules keep it from reading the folder of the run.

It judges by the method of `ai-review`. That can be your own or one in the repo. It has the deny rules of that step. It also has the block on hidden tests and the token for read-only agents.

Its checkout has the [hook that refuses a push](../../../../docs/reference/safety.md) to a base branch. Workshop keeps its settings file in `agent-settings/`, in the state folder. Deny rules guard that folder, but a script can get past them. Workshop removes the file when the reviewer ends.

It takes no run slot. The run never waits for it. It stops at the time limit of `ai-review`. Workshop then stops whatever its `claude` left running.

A usage limit can hold `ai-review` back. That holds the panel back too, as they start together. A started reviewer that hits a limit fails.

### Merging the findings

The merge waits for every reviewer and for `ai-review`. One `sonnet` call then checks each finding against the code. A repeat joins the earlier finding.

The call answers `DROP` where the code shows a finding is wrong. An unclear answer keeps the finding.

### What you get

The [folder of the run](../../../../docs/reference/run-files.md) gets `panel.json`. It lists the merged findings:

| Field | What it holds |
|---|---|
| `id` | the id of the finding |
| `kind` | `blocking` where any reviewer said so |
| `summary` | the line of the first reviewer that raised it |
| `reviewers` | who raised it, where `reviewer-1` is `ai-review` |
| `kept` | `false` where the merge call dropped it |
| `reason` | why, from the merge call, or that it gave no clear answer |

Kept findings come first. Within those, `blocking` ones lead. More reviewers rank a finding higher.

The `panel` event in `events.jsonl` has the same list, with no text from a finding. It also gives the model of each reviewer that reported.

A reviewer can fail or run out of time. It can also leave a bad report. Workshop then logs `check_failed`. A failed merge call logs it too, with no `panel` event.

A drop or a restart stops the reviewers and removes their checkouts.

### What it costs

By estimate, two `sonnet` reviewers and one merge call add about $2.25 a work item. A large change can reach $4.

Workshop logs each as a `spent` event with `panel` set. It does not count toward `max_usd` or as a round of `ai-review`. A reviewer that fails or times out costs money with no `spent` event.

Each attempt also leaves a folder under `panel/` in the state folder. It holds the prompt and answer of each extra reviewer.
