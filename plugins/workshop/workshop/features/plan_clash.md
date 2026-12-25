# When two plans clash

Two plans clash where they set opposite rules for one behaviour. Say one plan lets an agent start a run, and the other says no agent may. Sharing a file is no clash. The [file hold](../../../../docs/reference/commands.md#json-output) deals with that.

Workshop holds a run whose plan clashes, before its build. The [Operator](../../../../docs/reference/lead-agent.md), the Principal for short, weighs the clash first. You get the risky ones.

## The plans it compares

The prompt of `tasks` lists the other runs in the repo. For each, it gives the work item, the design and the list of files. The planner is told to read nothing else of theirs. With no other run to list, the prompt adds nothing.

Workshop lists:

- each open delivery that has a plan
- each delivery whose PR merged since this run began

It leaves out:

- a run sent back to `tasks`, which has no plan
- the runs above and below this one in its stack
- a PR that no run of workshop built

Where two runs plan at once, the later one compares again. It waits only if the plans clash.

The planner writes a clash in `tasks.md`, under `## Plan clash`. It gives both work items, both rules, a risk and the rule it would pick. Workshop sends a section it can't read back to the planner once. If it is still wrong, you get asked what to do.

Workshop checks for clashes only as `tasks` ends. An error in the check stops the run before its build.

## Who picks the rule

The Principal looks at the next tick, so this works while you are away. `workshop status` says what the run waits for. The wait takes no slot.

- At low or medium risk, the Principal picks a rule. The planner puts it in the plan and the run goes on.
- At high risk, you get one question with the advice of the Principal. Your answer goes to the planner.
- Where the Principal sees no clash at low or medium risk, the run goes on.
- The wait ends if you drop the other run. It also ends if its PR closes or it returns to `tasks`.

The Principal can pick the rule of the waiting run. The other run then gets a [note](note.md). Where its PR is open or merged, you get the clash instead.

Where you pick the rule of the waiting run yourself, tell the other run with `workshop note`.

## A new pair of rules is a new clash

A settled clash stays settled for the same two rules, whoever settled it. If either rule changes, the run waits again.

Workshop tells the planner each pick of the Principal. If the plan still lacks one after a reminder, workshop asks you. You can keep the pick or overrule it.

## What counts as high

The Principal can raise the rating the planner gave, never lower it. A clash is high where any of these is true:

- It changes the design of workshop or the format of saved state. It changes a guard or a permission.
- It changes what you see or have to do.
- It reverses something you decided, or git can't undo it. Workshop looks for [what you have decided](#what-you-have-decided) on the work item that would lose.
- Either work item is high risk, or has no rating workshop can read.
- The Principal is not sure.

You also get the clash where the Operator is off or over its daily budget. The same goes for a reply workshop can't read. At a usage limit, the run waits for the reset.

## What you have decided

The Principal never picks against a work item where you may have decided something. You get the clash instead. Workshop reads the log of that work item and of the talk that planned it.

Any event there gives you the clash, unless its kind is known to settle nothing. Those kinds are in `SETTLE_NOTHING` in `plan_clash.py`. A new kind asks you until someone lists it. At worst, you get one question too many.

You also get the clash after:

- a plan you approved, or were asked to
- any words you gave on that work item, such as with `workshop retry`
- a clash with it you settled on another work item, unless you picked the other rule

A retry with no words settles nothing. The same goes for a pass at a budget stop.

## The log

`plan_clash_found` has the other work item and the rating of the planner. `plan_clash_settled` has who picked, the pick and the reason. `by` is `none` where the Principal saw no clash. It is `ended` where the other run had no plan any more. Where you overrule the Principal, workshop logs `plan_clash_settled` again. That line has the same `clash`, with `by` as `person`. An answer the Principal sends has `by` as `person` too. There `who` is `principal`. It is `person` for your own answer and empty where no sender is saved.

The `clashes` in `workshop stats` are something else: [conflicts the file hold missed](plan_check.md#clashes-the-hold-let-through).
