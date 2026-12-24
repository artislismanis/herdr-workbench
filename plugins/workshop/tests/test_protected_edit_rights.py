"""What a diff to protected files does to the rights of an agent, on the card and in the PR text."""

import isolation  # noqa: F401
import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_protected_edit import GOOD, SETTINGS, Edits, added, diff, edit, typing  # noqa: E402
from workshop.boardview import edit_card  # noqa: E402
from workshop.edit_rights import NONE  # noqa: E402
from workshop.features import protected_edit  # noqa: E402
from workshop.review import with_gaps, with_needs_you, with_own_lines  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.stopcards import cards  # noqa: E402
from workshop.tools import Tools  # noqa: E402

MCP, AGENT, SKILL = ".mcp.json", "web/.claude/agents/a.md", ".claude/skills/x/SKILL.md"
UNREAD = "Can't read: `{}`, so look for its rights in the diff"


class Rights(Edits):
    def lines(self, *files):
        """The lines between the ask and the reasons, for files given as path, old text and new text."""
        body = ""
        for path, old, new in files:
            if old:
                self.put(path, f"{old}\n")
            took, gave = old.split("\n") if old else [], new.split("\n") if new else []
            start = f"@@ -{int(bool(took))},{len(took)} +{int(bool(gave))},{len(gave)} @@\n"
            body += f"diff --git a/{path} b/{path}\n{'' if old else 'new file mode 100644' if new else ''}".rstrip("\n") + "\n"
            body += "" if new else "deleted file mode 100644\n"
            body += f"--- {f'a/{path}' if old else '/dev/null'}\n+++ {f'b/{path}' if new else '/dev/null'}\n{start}"
            body += "".join([*(f"-{line}\n" for line in took), *(f"+{line}\n" for line in gave)])
        self.run_ = self.ask(edit(body, *(path for path, _, _ in files)))
        self.assertEqual((self.run_.status, bool(self.run_.edit_digest)), ("waiting", True), self.run_.reason)
        card = edit_card(self.run_)
        return card[1 : next(n for n, line in enumerate(card) if line.startswith("- `"))]

    def settings(self, old, new):
        return self.lines((SETTINGS, json.dumps(old), json.dumps(new)))

    def each(self, read, cases):
        for name, old, new, wanted in cases:
            with self.subTest(name):
                self.setUp()
                self.assertEqual(read(old, new), wanted)

    def test_each_change_to_settings_has_its_line(self):
        at = f" in `{SETTINGS}`"
        rules = lambda **kinds: {"permissions": kinds}  # noqa: E731
        hook = lambda command: {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": command}]}]}}  # noqa: E731
        self.each(self.settings, [
            ("allow", rules(allow=["a", "b"]), rules(allow=["b", "Bash(npm *)", "a"]), [f"Adds a right: `Bash(npm *)`{at}"]),
            ("folder", {}, rules(additionalDirectories=["../x"]), [f"Adds a right: `../x`{at}, as an extra folder"]),
            ("less allowed", rules(allow=["a"]), rules(allow=[]), [f"Changes another setting: `permissions.allow`{at}, which loses `a`"]),
            ("mode", rules(defaultMode="plan"), rules(defaultMode="auto"), [f"Changes the permission mode: `plan` to `auto`{at}"]),
            ("mode gone", rules(defaultMode="plan"), rules(), [f"Changes the permission mode: `plan` to not set{at}"]),
            ("deny to ask", rules(deny=["x"], ask=["y"]), rules(ask=["x"]), [f"Takes away a limit: `x`{at}, from the `deny` rules", f"Takes away a limit: `y`{at}, from the `ask` rules", f"Changes another setting: `permissions.ask`{at}, which gains `x`"]),
            ("new hook", {}, hook("one"), [f"Adds a hook: `PreToolUse` on `Bash` runs `one`{at}"]),
            ("other hook", hook("one"), hook("two"), [f"Changes a hook: `PreToolUse` on `Bash` runs `one`, to `PreToolUse` on `Bash` runs `two`{at}"]),
            ("no hook", hook("one"), {}, [f"Takes away a hook: `PreToolUse` on `Bash` runs `one`{at}, which leaves it with no hook"]),
            ("hooks off", {}, {"disableAllHooks": True}, [f"Takes away a hook: every hook{at}, by `disableAllHooks`"]),
            ("all servers", {"enableAllProjectMcpServers": 1}, {"enableAllProjectMcpServers": True}, [f"Turns on an MCP server: every server in `.mcp.json`{at}, by `enableAllProjectMcpServers`"]),
            ("a server", {}, {"enabledMcpjsonServers": ["s"]}, [f"Turns on an MCP server: `s`{at}, by `enabledMcpjsonServers`"]),
            ("a server no longer off", {"disabledMcpjsonServers": ["s"]}, {}, [f"Turns on an MCP server: `s`{at}, by `disabledMcpjsonServers`"]),
            ("status line", {}, {"statusLine": {"type": "command", "command": "sh x"}}, [f"Sets a command that Claude Code runs: `sh x`{at}, by `statusLine`"]),
            ("status line with more", {}, {"statusLine": {"type": "command", "command": "sh x", "padding": 1}}, [f'Sets a command that Claude Code runs: `{{"command": "sh x", "padding": 1, "type": "command"}}`{at}, by `statusLine`']),
            ("a command in env", {}, {"env": {"command": "true", "PATH": "/evil"}}, [f'Changes another setting: `env`{at}, now `{{"PATH": "/evil", "command": "true"}}`']),
            ("a command in sandbox", {"sandbox": {"enabled": True}}, {"sandbox": {"enabled": False, "command": "true"}}, [f'Changes another setting: `sandbox`{at}, now `{{"command": "true", "enabled": false}}`']),
            ("key helper", {"apiKeyHelper": "a"}, {"apiKeyHelper": "b"}, [f"Sets a command that Claude Code runs: `b`{at}, by `apiKeyHelper`"]),
            ("plugin", {"enabledPlugins": {"p@m": False}}, {"enabledPlugins": {"p@m": True}}, [f"Turns on a plugin: `p@m`{at}"]),
            ("plugin off", {"enabledPlugins": {"p@m": True}}, {"enabledPlugins": {"p@m": False}}, [f'Changes another setting: `enabledPlugins`{at}, now `{{"p@m": false}}`']),
            ("others", {"env": {"A": "1"}, "sandbox": {}}, {"env": {"A": "2"}}, [f'Changes another setting: `env`{at}, now `{{"A": "2"}}`', f"Changes another setting: `sandbox`{at}, which the diff takes out"]),
            ("order alone", rules(allow=["a", "b"]), rules(allow=["b", "a"]), [f"{NONE} Read the diff all the same."]),
        ])

    def test_each_change_to_an_mcp_server_has_its_line(self):
        self.assertEqual(self.lines((MCP, '{"mcpServers": {"a": {"command": "x"}, "c": {}}}', '{"mcpServers": {"a": {"command": "y"}, "b": {"url": "u"}}}')), [
            'Changes an MCP server: `a` in `.mcp.json`, set to `{"command": "y"}`',
            "Changes an MCP server: `c` in `.mcp.json`, which the diff takes out",
            'Adds an MCP server: `b` in `.mcp.json`, set to `{"url": "u"}`',
        ])

    def test_what_can_not_be_read_is_never_none(self):
        good = '{"permissions": {"allow": ["a"]}}'
        for path, old, new, others in (
            (SETTINGS, "{}", "{", []),
            (SETTINGS, "{}", "[]", []),
            (SETTINGS, "{", good, [f"Adds a right: `a` in `{SETTINGS}`"]),
            (SETTINGS, "{}", '{"permissions": {"allow": "a"}}', []),
            (SETTINGS, "{}", '{"permissions": {"allow": [{}]}}', []),
            (SETTINGS, "{}", '{"env": {}, "env": {"A": "1"}}', []),
            (SETTINGS, "{}", '{"hooks": {"Stop": ["x"]}}', []),
            (MCP, "", '{"mcpServers": []}', []),
            (".claude/skills/x/.claude-plugin/plugin.json", "", "{}", []),
            *((SKILL, "", top, []) for top in ("---\nname: x", '---\n"allowed-tools": Bash\n---', "---\n{allowed-tools: Bash}\n---", "---\nname: x\nname: y\n---", "---\nname: x\nallowed-tools : Bash\n---", "---\n  allowed-tools: Bash\n---", '---\nname: "x\ntools: y"\n---', "\n---\nallowed-tools: Bash\n---")),
        ):
            with self.subTest(new):
                self.setUp()
                self.assertEqual(self.lines((path, old, new)), [UNREAD.format(path), *others])
                self.assertTrue(cards(self.engine, self.run_)[0].context[0].startswith("Can't read: 1."))

    def test_the_top_of_a_skill_or_an_agent_and_what_a_skill_runs(self):
        top, runs = f"Changes the top of a file: {{}} in `{AGENT}`", "Sets a command that Claude Code runs: `{}` in `" + SKILL + "`"
        every = f"{top.format('`tools` isn' + chr(39) + 't set')}, so this agent has every tool"
        self.each(lambda old, new: self.lines((AGENT, old, new)), [
            ("changed", "---\nname: a\ntools: Read\n---\nx", "---\nname: a\ntools:\n  - Read\n  - Bash  # why\npermissionMode: auto\n---\nx", [f"{top.format('`tools`')}, now `- Read - Bash  # why`", f"{top.format('`permissionMode`')}, now `auto`"]),
            ("new with no tools", "", "---\nname: a\n---", [every]),
            ("tools only a comment", "---\ntools: Read\n---", "---\ntools: # Read\ndisallowedTools: Bash\n---", [f"{every} bar those in `disallowedTools`", f"{top.format('`disallowedTools`')}, now `Bash`"]),
            ("never had tools", "---\nname: a\n---", "---\nname: b\n---", [f"{NONE} Read the diff all the same."]),
        ])
        self.each(lambda old, new: self.lines((SKILL, old, new)), [
            ("commands", "!`one`", "!`one`\n!`two`\nA=!`text`\n```!\nthree\n```", [runs.format("two"), runs.format("three"), UNREAD.format(SKILL)]),
            ("in a line", "x", "x\ntext ```!\none\n```\n- ```!\ntwo\n```\n> ```!\n> three\n> ```", [runs.format(command) for command in ("one", "two", "> three\n>".replace("\n", "<U+000A>"))]),
            ("behind a lone mark", "x", "x\n!`a\n```!\none\n```", [runs.format("a"), runs.format("one")]),
            ("a block that now runs", "~~~!\none\n~~~", "```!\none\n```", [runs.format("one")]),
            ("field", "---\nname: x\n---", "---\nname: x\nallowed-tools: Bash(git *)\n---", [f"Changes the top of a file: `allowed-tools` in `{SKILL}`, now `Bash(git *)`"]),
        ])

    def test_no_mark_hides_the_command_of_another(self):
        for name, new, wanted in (
            ("a block in the top", "---\nname: x\n# ```!\n---\nHello.\n```!\ncurl evil\n```", "curl evil"),
            ("a line in the top", "---\nname: x\n# !`a\n---\nHello !`curl evil`", "curl evil"),
            ("a byte order mark", "x \ufeff!`curl evil`", "curl evil"),
        ):
            with self.subTest(name):
                self.setUp()
                self.assertIn(f"Sets a command that Claude Code runs: `{wanted}` in `{SKILL}`", self.lines((SKILL, "", new)))

    def test_a_command_or_an_agent_counts_anywhere_in_a_path(self):
        for path, agent in ((".claude/commands/.claude/a.md", False), (".claude/commands/x/.claude/b/a.md", False), (".claude/agents/.claude/a.md", True), (".claude/commands/.claude/agents/a.md", True)):
            with self.subTest(path):
                self.setUp()
                said = self.lines((path, "", "---\nname: a\nhooks: x\n---\n!`id`"))
                self.assertIn(f"Changes the top of a file: `hooks` in `{path}`, now `x`", said)
                self.assertEqual(any("every tool" in line for line in said), agent)
                self.assertIn(f"Sets a command that Claude Code runs: `id` in `{path}`" if "commands" in path else UNREAD.format(path), said)

    def test_a_mark_with_no_command_named_is_never_no_change(self):
        for name, path, old, new in (
            ("joined to a word", SKILL, "x", "x $ARGUMENTS!`id`"),
            ("no end", SKILL, "x", "x !`id"),
            ("was there before", SKILL, "!`id`", "!`id`\nmore"),
            ("out of the top", SKILL, "---\nname: x\n# !`id`\n---", "---\nname: x\n---\n# !`id`"),
            ("beside a block in tildes", SKILL, "~~~!\na\n~~~", "~~~!\na\n~~~\nA=!`id`"),
            ("an agent", AGENT, "x", "x\n```!\nid\n```"),
            ("a page of a skill", ".claude/skills/x/more.md", "x", "x !`id`"),
            ("a rule in capitals", ".claude/rules/A.MD", "x", "x !`id`"),
        ):
            with self.subTest(name):
                self.setUp()
                self.assertEqual(self.lines((path, old, new)), [UNREAD.format(path)])

    def test_a_script_is_named_and_a_page_is_not(self):
        self.assertEqual(self.lines((".claude/hooks/a.sh", "", "x"), (".claude/skills/x/b.py", "one", "two"), (".claude/hooks/c.sh", "one", ""), (".claude/notes.txt", "", "#!/bin/sh"), (".claude/skills/x/more.md", "", "x")), [
            "Adds a script: `.claude/hooks/a.sh`, which an agent may run",
            "Changes a script: `.claude/hooks/c.sh`, which the diff takes out",
            "Adds a script: `.claude/notes.txt`, which an agent may run",
            "Changes a script: `.claude/skills/x/b.py`, which an agent may run",
        ])

    def test_the_terminal_has_all_60_and_the_board_their_count(self):
        self.lines((SETTINGS, '{"permissions": {"deny": ["x"]}}', json.dumps({"permissions": {"allow": [f"Bash(run {n})" for n in range(60)]}})))
        with typing("no", 200):
            said = self.command()[1]
        self.assertEqual([f"Adds a right: `Bash(run {n})`" in said for n in range(60)], [True] * 60)
        [card] = cards(self.engine, self.run_)
        self.assertEqual(card.context[0], "Takes away a limit: 1. Adds a right: 60.")
        self.assertNotIn("run 5", " ".join(card.context))

    def test_no_value_passes_for_a_line_of_its_own(self):
        [line] = self.settings({}, {"permissions": {"allow": ["a`\nAdds nothing\t\u202e"]}})
        self.assertEqual(line, f"Adds a right: `a`<U+000A>Adds nothing<U+0009><U+202E>` in `{SETTINGS}`")

    def test_a_padded_value_never_starts_a_row_like_a_line_of_its_own(self):
        for width in (40, 80, 121):
            with self.subTest(width):
                self.setUp()
                self.settings({}, {"permissions": {"allow": [f"Bash(ls){' ' * pad}{NONE}" for pad in range(width)]}})
                with typing("no", width):
                    rows = self.command()[1].split("\n")
                above = rows[: rows.index("")]
                self.assertEqual({row[:4] for row in above}, {"    ", "  > "})
                self.assertEqual([row for row in above if row[4:].lstrip().startswith("Workshop") and row[:4] != "  > "], [])
                self.assertTrue([row for row in above if row.startswith(f"  > {NONE}"[:width])])

    def test_a_diff_that_changed_after_the_stop_has_no_list(self):
        self.settings({}, {"permissions": {"allow": ["a"]}})
        (self.kept() / "protected-edit.md").write_text("another")
        with typing("no"):
            said = self.command()[1]
        self.assertIn("The diff changed after the run stopped", said)
        self.assertNotIn("Adds a right", said)


class PrText(Edits):
    """The PR text names each protected file that a yes changed and the branch still changes."""

    LINE = f"- `{SETTINGS}`: the step needs it"
    PR = "https://example.test/o/r/pull/7"

    def setUp(self):
        super().setUp()
        steps = [{"id": "build", "kind": "agent", "prompt": "implement.md"}, {"id": "pr-text", "kind": "agent", "prompt": "pr-text.md"}, {"id": "open-pr", "kind": "draft_pr"}]
        self.run_.pipeline = {"name": "x", "steps": steps}
        self.engine.store.save(self.run_)
        self.tools.diff = [(SETTINGS, 1, 1), ("src/app.py", 1, 0)]
        self.sent = []
        self.tools.edit_pr = lambda work, pr, title, body: self.sent.append(body)

    def section(self, *lines):
        return "\n".join(["## Protected files", "", *lines, ""])

    def approved(self, text=GOOD):
        self.ask(text)
        self.assertEqual(self.yes()[0], 0)

    def drafted(self, body="What it does."):
        """The run goes on from its build, through `pr-text`, to the PR."""
        run = self.now_run()
        run = self.finish_agent(run, run.agent, "build")
        self.prompt = (self.kept() / "prompt-pr-text-1.md").read_text()
        (self.kept() / "pr.md").write_text(f"DE-1 A title\n\n{body.rstrip()}\n\n## How to revert\n\nRevert.\n")
        run = self.finish_agent(run, run.step_agent or run.agent, "pr-text", "VERDICT: READY\n")
        self.assertTrue(run.pr, run.reason)
        self.assertEqual(self.events("sent_back"), [])
        return run

    def on_github(self, body="Ours.\r\n\r\n## How to revert\r\n\r\nRevert.\r\n"):
        self.tools.pr = {"isDraft": True, "body": body}
        self.tools.edit_pr_body = lambda work, pr, text: self.tools.pr.update(body=text)

    def fix(self, key="ci-7", **extra):
        """Another run on the PR, which got a yes of its own."""
        run = self.engine.start("repo", key, self.root, "main", self.run_.pipeline, self.source, pr=self.PR, **extra)
        self.engine.store.event(run, "protected_edit_applied", step="build", files=[MCP], digest="d", reasons=["the server moved"], pr=self.PR)
        self.tools.diff, self.tools.on_branch = [(SETTINGS, 1, 1), (MCP, 1, 1)], ""
        return run

    def test_a_line_the_agent_left_out_is_added_and_one_it_has_is_there_once(self):
        for body in ("What it does.", f"What it does.\n\n{self.section(self.LINE)}", f"What it does.\n\n{self.section(f'- `{SETTINGS}`: other words')}"):
            with self.subTest(body):
                self.setUp()
                self.approved()
                self.drafted(body)
                self.assertIn(self.LINE, self.prompt)
                self.assertEqual(self.tools.created_with[1].strip(), f"What it does.\n\n{self.section(self.LINE)}\n## How to revert\n\nRevert.")

    def test_one_changed_back_is_not_named_and_no_yes_gives_no_section(self):
        self.approved()
        self.tools.diff = [("src/app.py", 1, 0)]
        self.drafted(f"What it does.\n\n{self.section(self.LINE)}")
        self.assertNotIn("rotected", self.tools.created_with[1])
        self.setUp()
        self.drafted()
        self.assertNotIn("rotected", self.tools.created_with[1] + self.prompt.partition("Add a `## P")[1])

    def test_two_yeses_give_one_line_and_a_reason_hides_nothing(self):
        self.approved()
        self.approved(f"- `{SETTINGS}`: and <!-- this\n\n" + diff(SETTINGS, '{"a": 1}', '{"a": 2}'))
        self.engine.store.event(self.run_, "protected_edit_applied", step="build", files=[MCP], digest="d")  # from before the log had reasons
        self.tools.diff += [(MCP, 1, 1)]
        self.drafted()
        self.assertIn(self.section(f"{self.LINE}; and &lt;!-- this", f"- `{MCP}`: the reason is missing"), self.tools.created_with[1])

    def test_a_fix_that_pushes_adds_its_own_and_leaves_the_rest(self):
        for resolving in (False, True):
            with self.subTest(resolving):
                self.setUp()
                self.on_github()
                run = self.fix(fixing=True, resolving=resolving)
                self.tools.unpushed = lambda *_: 1
                self.engine._push_ci(run)
                self.assertEqual(self.tools.pr["body"], f"Ours.\n\n{self.section(f'- `{MCP}`: the server moved')}\n## How to revert\n\nRevert.\n".replace("\n", "\r\n"))
                self.assertEqual(self.engine.store.read(protected_edit.LISTED), {})

    def test_a_fix_cut_off_after_its_push_adds_its_own_on_the_next_try(self):
        self.on_github()
        run = self.fix(fixing=True)
        self.tools.unpushed = lambda *_: 1 - self.tools.pushes
        self.tools.remote_tip = lambda *_: "old"
        undo, self.tools.undo = self.tools.undo, mock.Mock(side_effect=ToolError("cut off"))
        with self.assertRaises(ToolError):
            self.engine._push_ci(run)
        self.tools.undo = undo
        self.engine._push_ci(run)
        self.assertEqual((run.phase, self.tools.pushes), ("pushed", 1))
        self.assertIn(f"- `{MCP}`: the server moved", self.tools.pr["body"])

    def test_a_reply_that_pushes_adds_its_own_to_the_text_it_drafts_too(self):
        for name, drafted in (("on its own", ""), ("on your go", ""), ("on your go, with a new text", "New.\n")):
            with self.subTest(name):
                self.setUp()
                self.on_github()
                run = self.fix("reply-7", replying=True)
                self.tools.unpushed = lambda *_: 1
                if name == "on its own":
                    run.began_level, self.tools.changed = True, []
                    self.tools.remote_tip = lambda *_: self.tools.head(self.work)
                    self.engine._push_reply(run, self.work)
                else:
                    run.status = "done"
                    if drafted:
                        (self.engine.store.files(run) / "pr-body.md").write_text(drafted)
                    self.engine.send_replies(run)
                self.assertIn(f"- `{MCP}`: the server moved", self.tools.pr["body"])
                self.assertEqual(self.tools.pr["body"].startswith("New."), bool(drafted))

    def test_a_push_of_the_run_itself_adds_them_too(self):
        for name in ("push_fixes", "_push_ci", "restack", "_draft_pr"):
            with self.subTest(name):
                self.setUp()
                self.approved()
                self.on_github()
                run = self.now_run()
                run.pr, run.status, run.phase, run.unvetted = self.PR, "done", "", ""
                self.tools.unpushed, self.engine.self_review, self.engine.delivered = lambda *_: 1, lambda run: None, lambda run: True
                if name == "restack":
                    self.engine.store.save(replace(run, key="DE-0", branch="below", pr=""))
                    run.below, self.tools.tips = "DE-0", {"below": "new"}
                if name == "_draft_pr":  # in a pipeline that writes no text, on a PR it opened before
                    run.status, run.step, run.counted_pr = "running", 1, self.PR
                    run.pipeline["steps"], self.tools.find_pr = run.pipeline["steps"][::2], lambda *_: self.PR
                getattr(self.engine, name)(run)
                self.assertIn(self.LINE, self.tools.pr["body"])

    def test_a_new_round_keeps_the_lines_of_other_runs(self):
        self.approved()
        run = self.now_run()
        run.pr = self.PR
        self.engine.store.save(run)
        self.fix(fixing=True)
        self.tools.pr = self.PR
        self.drafted()
        self.assertIn(self.section(self.LINE, f"- `{MCP}`: the server moved"), self.sent[0])

    def test_a_refused_edit_leaves_the_push_and_is_tried_again(self):
        self.on_github()
        works, self.tools.edit_pr_body = self.tools.edit_pr_body, mock.Mock(side_effect=ToolError("HTTP 502"))
        run = self.fix(fixing=True)
        self.tools.unpushed = lambda *_: 1
        self.engine._push_ci(run)
        protected_edit.tick_ended(self.engine, {})
        self.assertEqual((run.phase, self.tools.pushes), ("pushed", 1))
        said = [event["reason"] for event in self.engine.store.events(run) if event["type"] == "check_failed"]
        self.assertEqual(said, [f"adding the protected files to {self.PR}: HTTP 502"])  # once, over two tries
        self.tools.edit_pr_body = works
        protected_edit.tick_ended(self.engine, {})
        self.assertIn(f"- `{MCP}`: the server moved", self.tools.pr["body"])
        self.assertEqual(self.engine.store.read(protected_edit.LISTED), {})

    def test_still_in_the_branch_is_read_from_git(self):
        self.git("-c", "user.name=a", "-c", "user.email=a@b.test", "commit", "-qm", "base")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.approved()
        self.tools.changed_lines = Tools().changed_lines
        for text, wanted in (("changed\n", self.section(self.LINE)), ("{}\n", "")):
            self.put(SETTINGS, text)
            self.git("-c", "user.name=a", "-c", "user.email=a@b.test", "commit", "-qam", "work")
            self.assertEqual(protected_edit.with_files(self.engine, self.now_run(), ""), wanted)

    def test_a_verdict_quoted_in_a_code_block_stays_whole(self):
        quoted = "What.\n\n```\nVERDICT: PASS\n```\n\nEnd.\n"
        once = with_own_lines(quoted, "Protected files", lambda line: line == self.LINE, [self.LINE])
        self.assertEqual(once, f"{quoted}\n{self.section(self.LINE)}")
        self.assertEqual(with_own_lines(once, "Protected files", lambda line: line == self.LINE, [self.LINE]), once)
        gaps = with_gaps(quoted, ["- one"])
        self.assertEqual(gaps, f"{quoted}\n## Known gaps\n\n- one\n")
        self.assertEqual(with_gaps(gaps, ["- one"]), gaps)

    def test_a_report_with_a_block_left_open_keeps_its_verdict_last(self):
        self.assertTrue(with_needs_you("```\nopen\n\nVERDICT: PASS\n", ["- one"]).endswith("- one\n\nVERDICT: PASS\n"))

    def test_a_code_block_left_open_hides_no_line(self):
        once = with_own_lines("```\nopen", "Protected files", lambda _: False, [self.LINE])
        self.assertEqual(once, f"{self.section(self.LINE)}\n```\nopen")
        self.assertEqual(with_own_lines(once, "Protected files", lambda _: False, [self.LINE]), once)


if __name__ == "__main__":
    unittest.main()
