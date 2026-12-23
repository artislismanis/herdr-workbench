# Test minutes

Test minutes are the time a step spends running tests. `workshop stats` lists them by step, with the count of calls. `stats --json` holds them in `test_minutes_by_step`. Workshop logs no command text.

For an agent step, workshop reads the Bash calls of each round, subagents too. It counts calls that run `pytest`, `unittest`, `bats`, `npm test` or a `test_*.py` file. It also counts the runner in your `touched` or `test` command. A `qa` command adds its runner where the name of that runner holds `test`. A background call counts until it ends.

For `qa`, workshop counts the time of the `qa` command, lint and all. It leaves out the wait in line for full suites.

The figure can be low, or high:

- It misses a runner inside `bash -c` or a script of your own.
- It misses the tests `proof` runs, and the finding tests `qa` runs.
- An agent that waits inside `workshop suite` has that wait counted.
- A call that only prints help, such as `pytest --version`, counts.
- A command over 64 KB counts no test time. Workshop does not read it here, as a slow read holds up the tick.
