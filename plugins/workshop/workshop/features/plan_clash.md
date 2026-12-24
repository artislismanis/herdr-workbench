# When two plans clash

Two plans clash where they set opposite rules for one behaviour. Say one plan lets an agent start a run, and the other says no agent may. Two plans that share a file don't clash for that alone. The [file hold](../../../../docs/reference/pipelines.md) deals with those.

Workshop holds a run whose plan clashes, before its build. The Lead weighs the clash first. You get the risky ones.

## The plans it compares

The prompt of `tasks` lists the other runs in the repo. For each, it gives the brief, the design and the list of files. The planner reads nothing else of theirs. With no other run to list, the prompt stays as it was.

- Listed: each open delivery that has a plan. A run sent back to `tasks` has none.
- Listed: each delivery whose PR merged since this run began.
- Left out: the runs above and below this one in its stack.
- Left out: a PR that no run of workshop built.

Two runs can plan side by side. The one that ends last hears of the new plan once and compares again. That one waits, and the other goes on.

The planner writes a clash in `tasks.md`, under `## Plan clash`. It gives both tickets, both rules, a risk and the rule it would pick. Where workshop can't read the section, it goes back to the planner once. After that, you get the question.

## Who picks the rule

The lead agent looks at the next tick. It is the one the tick runs, so this works while you are away. `workshop status` says what the run waits for, and the wait takes no slot.

- At low or medium risk, the Lead picks a rule. The planner puts it in the plan and the run goes on.
- At high risk, you get one question, with the options and the advice of the Lead. Your answer goes to the planner.
- Where the Lead sees no clash, the run goes on.
- The wait ends once the other run has no plan going. You dropped it, its PR closed or it went back to `tasks`.

The Lead can pick the rule of this run. The other run then gets the pick as a [note](note.md), if it is still open. A run with its PR open can't take a note, and you get the clash. If you pick that rule yourself, leave the other run a note with `workshop note`.

## What counts as high

The Lead can raise the rating of the planner and never lower it. A clash is high where any of these is true:

- It changes the design of workshop, a guard, a permission or the format of saved state.
- It changes what you see or have to do.
- It reverses something you decided, or git can't undo it.
- Either ticket is high risk, or workshop can't read its rating.
- The Lead is not sure.

You also get the clash where the Lead gives no answer. It may be off with `[lead] enabled = false`. It may be over its budget for the day, or its reply can't be read. A usage limit waits for the reset.

## The log

`plan_clash_found` has the other ticket and the rating of the planner. `plan_clash_settled` has who settled it, the pick and the reason. `by` is `none` where the Lead saw no clash. It is `ended` where the other run had no plan any more. The `clashes` in `workshop stats` are something else: [conflicts the file hold missed](plan_check.md#clashes-the-hold-let-through).

An error in this check stops the run for you, before the build. Workshop looks as `tasks` ends, and at no later step.
