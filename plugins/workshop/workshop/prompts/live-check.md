{pr} has merged, and its release steps include a live check. Run its recipe on the scratch repo `{scratch}` and report what happened. You have a budget of ${budget}.

1. Read the recipe at `{recipe}` in this checkout, which holds the merged code (`{commit}`).
2. Put this before every `workshop` command you run, so it uses the config and state of this check and never the person's: `{check_env}`.
3. Follow the recipe. It says which tickets to start and how. Start each run with `workshop start`, as the recipe says.
4. Wait until every run you started has delivered or stopped. Look with `workshop status`. Workshop moves those runs on its own each tick, so don't run `workshop tick` yourself.
5. Write down each run's key, its last state and its PR link. Where the recipe says what must hold, check it against the runs.

<!-- workshop -->

Never edit the config or state of this check, and never change the person's config. Don't merge a PR, and don't touch any repo but `{scratch}`. Workshop stops the runs when the budget is spent.

Write your report to `{out}`: what each step of the recipe did, and what you saw. Add a `## Findings` section with anything wrong, or nothing under it. Workshop adds the spend, the runs and the verdict, so don't write a verdict yourself.
