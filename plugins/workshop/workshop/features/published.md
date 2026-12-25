# A page the Principal publishes

An analysis report can come with a page, such as one with charts. Give a publisher `lead = true` to publish it as a private Claude artifact. The Principal does that. Only an open session has the tool, and the agents of workshop run without it.

```toml
[[publishers]]
name = "artifact"
lead = true
```

It takes no `command` or `agent`. `workshop doctor` warns of it until you have opened the Principal on this machine with `workshop lead`. The tab also needs the connector for artifacts. Where it lacks one, add it to `[lead] mcp`.

## What happens to a run

1. `write-up` saves the page as `page/index.html` in the run folder, with its files beside it. `report-review` reads them too.
2. The report proposes a place such as `artifact: Spend by workload`. You can also name one at the gate, with `places:`.
3. On your go, the other places get the report first. The gate refuses a place for the Principal where `page/index.html` is missing.
4. The run then waits under Needs you. Run `workshop needs-you` for the place, the path of the page and the command.
5. The Principal asks you before it publishes. It then runs the command, and the run goes on. The comment on the work item lists the link beside the others.

The work item gets no report and doesn't move to `done` before each such place has its link.

## The command

`workshop published <[repo/]key> <publisher> "<link>"` hands over the link. A run agent or a Lead can't run it. You can also type `artifact <link>` as the answer on the board.

- One publisher can have two places. Each call then fills the first open one in `places.md`. Each needs its own link.
- It takes one `http` or `https` address. Workshop doesn't check what is behind it.
- It refuses a run that isn't waiting for the Principal. It also refuses a link the run already has. A repeat changes nothing.

## Ways out of the wait

- `workshop retry` comes back to the same wait and posts nothing twice.
- `workshop send-to <repo>/<key> write-up "<note>"` sends the run back to change the report or the page. The Principal then publishes again. Other places already posted keep the old report.
- `workshop drop` ends the run. The work item never gets the report, though other places have it.
- `workshop start <repo> <key> --restart` starts afresh, with a new page and a new link.

## What workshop doesn't check

Workshop takes the text of denied commands out of the report before it posts. It doesn't do that for the files in `page/`. Look at the page before you let the Principal publish it.
