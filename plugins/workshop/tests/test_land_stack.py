"""The tick lands a whole GitHub stack, where each layer passes every rule of a single PR: features/land.md."""

import isolation  # noqa: F401
import contextlib
import io
import unittest
from unittest import mock

import test_land
from test_land import GREEN, RED, RUNNING, TO_DRAFT, TOP, URL
from workshop.engine_base import BASES, CANCELLED, CI_MINUTES, LANDING_HELD, MERGING, SECOND_VERDICTS, pr_key
from workshop.features import asks
from workshop.merging import finish_merges, merge
from workshop.shell import Offline, ToolError
from workshop.tools import Shadowed

NEXT = "https://github.com/o/r/pull/11"


class Stack(test_land.Lands):
    """Two finished S-low runs whose green drafts are one stack, URL below TOP. Each fact is held by PR."""

    def setUp(self):
        super().setUp()
        self.top = self.other("DE-2", pr=TOP, pushed="b1")
        self.stack, self.merges, self.readied, self.table = [URL, TOP], [], [], {}
        self.prs = {url: {"state": "OPEN", "isDraft": True, "baseRefName": base, "reviewDecision": "", "body": "", "headRefOid": head} for url, base, head in ((URL, "main", "a1"), (TOP, "layer1", "b1"), (NEXT, "main", "c1"))}
        self.heads, self.checks = {URL: "a1", TOP: "b1", NEXT: "c1"}, {URL: GREEN, TOP: GREEN, NEXT: GREEN}
        self.gaps, self.threads, self.events, self.authors, self.labelled = {}, {}, {}, {}, {}
        tools = self.tools
        tools.open_stack = lambda url: list(self.stack) if url in self.stack else []
        tools.in_stack = lambda url: url in self.stack
        tools.open_below = lambda url: [{"html_url": layer} for layer in self.stack[:self.stack.index(url)]] if url in self.stack else []
        tools.pr_state = lambda url, fresh=False: dict(self.prs[url])
        tools.checks = lambda url: (self.heads[url], list(self.checks[url]))
        tools.against_base = lambda url, head: {"behind": 0, "base": "m1", "branch": self.prs[url]["baseRefName"], "mergeable": "MERGEABLE", "files": ["a.py"], "theirs": None} | self.gaps.get(url, {})
        tools.open_threads = lambda url: self.threads.get(url, 0)
        tools.author = lambda url: self.authors.get(url, "me")
        tools.timeline, tools.mark_ready, tools.merge = self.timeline, self.mark_ready, self.merge
        self.on_ready = lambda url: None
        work_item = mock.Mock(**{"labels.side_effect": lambda key: self.labelled.get(key, ["size-s", "risk-low"])})
        self.asks = []
        for patch in (mock.patch("workshop.without_me.prepare_source", side_effect=lambda cfg, name: test_land.PrepareSource(work_item, {})), mock.patch("workshop.features.asks.listing", side_effect=lambda engine, cfg: self.asks)):
            patch.start()
            self.addCleanup(patch.stop)

    def timeline(self, url):
        if isinstance(found := self.events.get(url, []), Exception):
            raise found
        return found

    def mark_ready(self, work, url):
        self.prs[url]["isDraft"] = False
        self.readied.append(url)
        self.on_ready(url)

    def merge(self, url, admin, sha):
        self.merges.append((url, sha))
        for layer in self.stack if url in self.stack else [url]:
            self.prs[layer]["state"] = "MERGED"

    def cfg(self, **how):
        cfg = super().cfg(**how)
        cfg["repos"]["repo"] |= self.table
        return cfg

    def later(self, seconds=200):
        """The next tick, once new checks have had time to show."""
        self.now += seconds
        with contextlib.redirect_stdout(io.StringIO()):
            finish_merges(self.engine, self.cfg())
        self.tick()
        return self.merges

    def told(self):
        """The notices of a merge that failed. A run that lands sends one of its own."""
        return [title for title in self.tools.notes if "wasn't merged" in title]

    def lands(self):
        return [(e["key"], e["pr"]) for e in self.kinds("landed_by_tick")]

    def test_two_green_drafts_land_in_one_merge_of_the_top(self):
        self.tick()
        self.assertEqual((self.readied, self.merges), ([URL, TOP], []))
        self.assertEqual(self.later(), [(TOP, "b1")])
        self.assertEqual((self.lands(), self.told()), ([("DE-1", URL), ("DE-2", TOP)], []))
        self.assertEqual([self.engine.store.load("repo", key).landed for key in ("DE-1", "DE-2")], ["merged", "merged"])

    def test_a_merged_layer_at_the_foot_is_passed_over(self):
        self.stack, self.prs[URL]["state"], self.prs[TOP]["baseRefName"] = [TOP], "MERGED", "main"
        self.tick()
        self.assertEqual(self.merges, [(TOP, "b1")])

    def medium(self, **table):
        """The lower layer alone is M-medium, with an AI review of its commit."""
        self.labelled["DE-1"], self.table = ["size-m", "risk-medium"], table
        self.change(passed={"ai-review": ["tree", "a1"]})

    def moves(self):
        seen = []
        self.tools.checks = lambda url: (seen.append(url) or "a2" if url == URL and URL in seen else seen.append(url) or self.heads[url], GREEN)

    def unapproved(self):
        self.labelled["DE-1"], self.tools.asks_review = ["size-m", "risk-low"], True
        self.table = {"without_me": {"merge": ["S-low", "M-low"], "admin": ["S-low"]}}

    def late_base(self):
        self.tools.behind = lambda url, commit, head: 1  # the branch lacks that merge
        self.engine.store.write(BASES, {NEXT: {"repo": "repo", "slug": "o/r", "branch": "main", "commit": "c0", "files": None, "at": self.now, "red": [], "done": True}})

    def rules(self):
        """Each rule of hold(), broken on the lower layer alone, and what is said of it."""
        note = self.engine.store
        return (
            ("a cancelled merge", lambda: note.write(CANCELLED, {URL: "it waits for a new go"}), "it waits for a new go"),
            ("no finished run", lambda: self.change(pr=""), "no finished run"),
            ("an unfinished run", lambda: self.other("DE-7", stands="working", fixing=True), "DE-7 isn't finished"),
            ("a below", lambda: self.change(below="DE-0"), "a layer below it"),
            ("a merge-after", lambda: self.change(merge_after="DE-0 ships"), "an order to merge in"),
            ("an open decision", lambda: self.asks.append(asks.Found("x", "lead", "Is DE-1 safe?")), "an open decision"),
            ("an unlisted cell", lambda: self.labelled.update({"DE-1": ["size-l", "risk-low"]}), "leaves out"),
            ("no size or risk", lambda: self.labelled.update({"DE-1": []}), "no size or no risk"),
            ("Dependabot", lambda: self.authors.update({URL: "app/dependabot"}), "Dependabot"),
            ("a change to CI", lambda: self.gaps.update({URL: {"files": [".github/x.yml"]}}), "changes CI"),
            ("files cut short", lambda: self.gaps.update({URL: {"files": None}}), "can't be read in full"),
            ("a conflict", lambda: self.gaps.update({URL: {"mergeable": "CONFLICTING"}}), "conflicts"),
            ("behind its base", lambda: self.gaps.update({URL: {"behind": 2}}), "it is behind main"),
            ("a base merged a moment ago", self.late_base, "a merge into main isn't in it yet"),
            ("release steps", lambda: self.prs[URL].update(body="## Release steps\n\n- Refresh it.\n"), "release steps"),
            ("no second check", lambda: self.medium(second_check=["medium"]), "no second check yet"),
            ("an unsafe second check", lambda: (self.medium(second_check=["medium"]), note.write(SECOND_VERDICTS, {pr_key(URL): {"url": URL, "head": "a1", "verdict": "not safe"}})), "says not safe"),
            ("no AI review at medium risk", lambda: (self.medium(), self.change(passed={})), "no AI review"),
            ("someone else's push at low risk", lambda: self.change(pushed="a0"), "someone else pushed"),
            ("an ai-review passed by hand", lambda: (self.medium(), note.event(self.run_, "overridden", step="ai-review", note="")), "passed by hand"),
            ("a review that asks for changes", lambda: self.verdict("CHANGES_NEEDED"), "asks for changes"),
            ("a review that hasn't ended", lambda: self.change(wants_review=True), "hasn't ended"),
            ("a head that moved", self.moves, "its head moved"),
            ("a failed check", lambda: self.checks.update({URL: RED}), "checks haven't passed"),
            ("a running check", lambda: self.checks.update({URL: RUNNING}), "checks haven't passed"),
            ("changes requested", lambda: self.prs[URL].update(reviewDecision="CHANGES_REQUESTED"), "has changes requested"),
            ("a missing approval", self.unapproved, "isn't approved"),
            ("an open thread", lambda: self.threads.update({URL: 1}), "an open thread"),
            ("a past return to draft", lambda: self.events.update({URL: TO_DRAFT}), "put back to draft"),
            ("events that can't be read", lambda: self.events.update({URL: ToolError("HTTP 502")}), "HTTP 502"),
        )

    def test_each_rule_broken_on_the_lower_layer_alone_stops_the_whole_stack(self):
        for at in range(len(self.rules())):
            self.setUp()
            why, breaks, said = self.rules()[at]
            with self.subTest(why):
                breaks()
                self.tick()
                self.assertEqual((self.readied, self.merges), ([], []))
                told = self.engine.store.read(LANDING_HELD).get(TOP) or " ".join(getattr(self.tools, "bodies", []))
                self.assertIn(f"{URL} holds its stack: ", told)
                self.assertIn(said, told)

    def test_status_names_the_layer_that_holds_each_green_one(self):
        self.gaps[URL] = {"behind": 1}
        self.tick()
        self.assertEqual(self.status(), [f"unlanded repo/{key} {URL} holds its stack: it is behind main" for key in ("DE-1", "DE-2")])
        self.assertEqual((self.told(), hasattr(self.tools, "updated")), ([], False))

    def test_a_required_check_that_has_not_started_below_holds_it_once_ready(self):
        self.checks[TOP] = self.tip = GREEN + [{"name": "test", "state": "SUCCESS", "link": ""}]
        self.tools.required = ("ci", "test")
        self.tick()
        self.assertEqual((self.readied, self.later()), ([URL, TOP], []))
        self.assertIn("a check main requires hasn't started on it", self.status()[0])
        self.checks[URL] = self.checks[TOP]
        self.assertEqual(self.later(), [(TOP, "b1")])

    def test_a_rule_that_turns_false_below_later_stops_the_merge(self):
        def reviewed():
            self.verdict("CHANGES_NEEDED")

        def pushed_at_the_last():  # after hold() has read the lower layer for the last time
            self.tools.timeline = lambda url: self.heads.update({URL: "a2"}) or [] if url == TOP else []

        for when, change in (("once ready", reviewed), ("before the merge", reviewed), ("before the merge", pushed_at_the_last)):
            with self.subTest(when=when, change=change.__name__):
                self.setUp()
                if when == "once ready":
                    self.on_ready = lambda url: url == TOP and reviewed()
                else:
                    self.tools.stale_below = lambda url, change=change: change()  # read between the two looks of merge()
                self.tick()
                self.assertEqual((self.readied, self.later(), self.later(), len(self.told())), ([URL, TOP], [], [], 1))

    def test_a_layer_a_person_marked_ready_leaves_it_whichever_it_is(self):
        for layer in (URL, TOP):
            with self.subTest(layer):
                self.setUp()
                self.prs[layer]["isDraft"] = False
                self.tick()
                self.assertEqual((self.readied, self.later()), ([], []))
                self.assertIn(f"{layer} holds its stack: it has left draft with no mark", self.status()[0])

    def test_a_push_below_after_the_tick_marked_it_ready_leaves_it(self):
        self.tick()
        self.heads[URL] = "a2"
        self.change(pushed="a2")
        self.assertEqual((self.later(), self.later(), len(self.told())), ([], [], 1))
        self.assertIn(f"{URL} holds its stack: it was pushed to since the tick read it", self.tools.bodies[0])
        self.assertIn("it was pushed to since the tick marked it ready", self.status()[0])

    def test_a_layer_added_while_it_waits_leaves_it_and_is_told(self):
        self.tick()
        self.stack.append(NEXT)
        self.assertEqual((self.later(), self.later(), len(self.told())), ([], [], 1))
        self.assertIn("its stack changed", self.tools.bodies[0])
        self.assertIn("its last merge failed at this commit: The tick won't merge it: its stack changed", self.status()[0])

    def third(self):
        """A finished run whose green draft NEXT sits on TOP."""
        self.prs[NEXT]["baseRefName"] = "layer2"
        self.other("DE-3", pr=NEXT, pushed="c1", branch="layer3")

    def test_a_look_alike_of_a_name_only_a_lower_layer_uses_stops_a_stack_of_three(self):
        def look_alikes(repo, *branches):
            if "layer1" in branches:
                raise Shadowed("a tag named `origin/layer1`")

        for when in ("before a layer leaves draft", "while the merge waits"):
            with self.subTest(when):
                self.setUp()
                self.change(branch="layer1")  # the base of TOP too, and no name that NEXT uses
                self.other("DE-2", pr=TOP, pushed="b1", branch="layer2")
                self.third()
                self.stack.append(NEXT)
                if when.startswith("while"):
                    self.tick()
                    self.checks[NEXT] = RUNNING  # so the look in the wait is the one that ends it
                self.tools.look_alikes = look_alikes
                self.tick()
                self.assertEqual((self.later(), self.later(), len(self.told())), ([], [], 1))
                self.assertIn("origin/layer1", self.tools.bodies[0])
                self.assertEqual(self.readied, [URL, TOP, NEXT] if when.startswith("while") else [])

    def test_a_layer_with_a_finished_run_added_while_it_waits_never_lands_with_it(self):
        for at in (2, 1):  # on top of the stack, then in place of its top
            with self.subTest(at=at):
                self.setUp()
                self.tick()
                self.third()
                self.stack[at:] = [NEXT]
                self.assertEqual((self.later(), self.later(), self.later(), len(self.told())), ([], [], [], 1))
                self.assertIn("its stack changed", self.tools.bodies[0])
                self.assertEqual(self.readied, [URL, TOP])

    def grows_in_hold(self, at=2):
        """NEXT joins the stack inside the next read of the events of URL, which hold() makes last."""
        self.third()

        def timeline(url):
            if url == URL and NEXT not in self.stack:
                self.stack[at:] = [NEXT]
            return []

        self.tools.timeline = timeline

    def never_lands(self, said):
        self.assertEqual((self.later(), self.later(), self.later(), len(self.told())), ([], [], [], 1))
        self.assertIn(said, self.tools.bodies[0])
        self.assertNotIn(NEXT, self.readied)

    def test_a_layer_added_between_two_reads_of_one_tick_never_lands_after_the_notice(self):
        for at in (2, 1):  # on top of the stack, then in place of its top
            with self.subTest(at=at):
                self.setUp()
                self.tick()
                self.grows_in_hold(at)
                self.never_lands("its stack changed")

    def test_a_layer_added_as_a_check_fails_never_lands_once_it_passes(self):
        self.tick()
        self.third()
        self.checks[URL] = RED
        reads = []

        def checks(url):
            reads.append(url)
            if reads.count(URL) == 2 and NEXT not in self.stack:  # the read in hold(), after that of the whole stack
                self.stack.append(NEXT)
            return self.heads[url], list(self.checks[url])

        self.tools.checks = checks
        self.later()
        self.checks[URL] = GREEN
        self.never_lands("Checks failed")

    def test_a_layer_added_as_the_tick_looks_again_at_a_ready_stack_never_lands_after_the_notice(self):
        self.tick()
        self.asks.append(asks.Found("x", "lead", "Is DE-1 safe?"))
        self.later()  # gives up its turn, and tells nobody
        self.assertEqual((self.engine.store.read(MERGING), self.told()), ({}, []))
        self.asks.clear()
        self.grows_in_hold()
        self.never_lands("its stack changed")

    def pauses(self):
        """An open decision has the tick give up its turn, and it tells nobody."""
        self.asks.append(asks.Found("x", "lead", "Is DE-1 safe?"))
        self.later()
        self.assertEqual((self.engine.store.read(MERGING), self.told()), ({}, []))
        self.asks.clear()

    def refused(self):
        self.tools.merge = mock.Mock(side_effect=ToolError("GitHub said no"))

    def test_a_merge_given_up_as_github_drops_never_lands_with_a_layer_added_later(self):
        for why, breaks, seconds in (
            ("a rule turned false", lambda: self.verdict("CHANGES_NEEDED"), 200),
            ("a check failed", lambda: self.checks.update({URL: RED}), 200),
            ("a check never ended", lambda: self.checks.update({URL: RUNNING}), CI_MINUTES * 60),
            ("a push below", lambda: (self.heads.update({URL: "a2"}), self.change(pushed="a2")), 200),
            ("a push below to a draft", lambda: (self.heads.update({URL: "a2"}), self.change(pushed="a2"), self.prs[URL].update(isDraft=True)), 200),
            ("GitHub refused", self.refused, 200),
            ("a check failed after a pause", lambda: (self.pauses(), self.checks.update({URL: RED})), 200),
            ("a rule turned false after a pause", lambda: (self.pauses(), self.verdict("CHANGES_NEEDED")), 200),
        ):
            with self.subTest(why):
                self.setUp()
                self.tick()
                breaks()
                with self.offline_from_the_notice():
                    self.later(seconds)
                self.assertEqual(len(self.told()), 1)
                self.third()
                self.stack.append(NEXT)
                self.checks[URL], self.tools.merge = GREEN, self.merge
                self.verdict("PASS", self.heads[URL])
                self.assertEqual((self.later(), self.later(), self.later(), len(self.told())), ([], [], [], 1))
                self.assertNotIn(NEXT, self.readied)

    def test_a_new_head_on_a_layer_added_after_the_notice_gives_a_new_try(self):
        self.tick()
        self.refused()
        self.later()
        self.third()
        self.stack.append(NEXT)
        self.tools.merge = self.merge
        self.assertEqual((self.later(), self.later()), ([], []))
        self.heads[NEXT] = "c2"
        self.other("DE-3", pr=NEXT, pushed="c2", branch="layer3")
        self.later()
        self.assertEqual((self.later(), len(self.told())), ([(NEXT, "c2")], 1))

    def test_a_stack_the_tick_gave_no_notice_of_is_tried_again(self):
        def once(name, *found):
            real, left = getattr(self.tools, name), list(found)

            def call(*args):
                if isinstance(one := left.pop(0) if left else None, Exception):
                    raise one
                return real(*args)

            setattr(self.tools, name, call)

        def your_go_is_refused():
            self.tick()
            self.threads[URL] = 1
            with self.assertRaisesRegex(ToolError, "open thread"):
                merge(self.engine, self.cfg(), URL, "a1")
            self.threads.clear()

        for why, ends in (
            ("a pause", lambda: (self.tick(), self.pauses())),
            ("your go below was refused", your_go_is_refused),
            ("the second look waits", lambda: (once("timeline", None, None, ToolError("HTTP 502")), self.tick())),
            ("GitHub dropped on leaving draft", lambda: (once("mark_ready", None, Offline("offline")), self.tick())),
        ):
            with self.subTest(why):
                self.setUp()
                ends()
                self.assertEqual((self.engine.store.read(MERGING), self.merges), ({}, []))
                self.later()
                self.assertEqual((self.later(), self.told()), ([(TOP, "b1")], []))

    def test_a_stack_a_person_merges_during_the_first_look_is_no_failed_merge(self):
        looks = []

        def timeline(url):  # the last read of hold(), the second time for the top one
            looks.append(url)
            if looks == [URL, TOP] * 2:
                for layer in (URL, TOP):
                    self.prs[layer]["state"] = "MERGED"
                self.stack = []
            return []

        self.tools.timeline = timeline
        self.tick()
        self.assertEqual((self.later(), self.told(), self.lands()), ([], [], []))

    def test_a_pr_stacked_on_while_it_waits_never_lands_after_the_notice(self):
        self.stack = []
        self.on_ready = lambda url: self.checks.update({URL: RUNNING})
        self.tick()
        self.assertEqual(self.readied, [URL])
        self.stack, self.checks[URL] = [URL, TOP], GREEN
        self.assertEqual((self.later(), self.later(), self.later(), len(self.told())), ([], [], [], 1))
        self.assertIn("its stack changed", self.tools.bodies[0])
        self.assertEqual(self.readied, [URL])

    def test_a_layer_a_person_marks_ready_during_the_first_look_leaves_it_and_is_told(self):
        for layer in (URL, TOP):
            with self.subTest(layer):
                self.setUp()
                looks = []

                def timeline(url, layer=layer, looks=looks):  # the last read of hold(), the second time for the top one
                    looks.append(url)
                    if looks == [URL, TOP] * 2:
                        self.prs[layer]["isDraft"] = False
                    return []

                self.tools.timeline = timeline
                self.tick()
                self.assertEqual((self.readied, self.later(), self.later(), len(self.told())), ([], [], [], 1))
                self.assertIn(f"{layer} holds its stack: it has left draft with no mark", self.tools.bodies[0])

    def test_your_go_on_the_lower_layer_ends_the_merge_of_the_stack(self):
        self.tick()
        with self.assertRaises(ToolError):
            merge(self.engine, self.cfg(), URL, "a0")
        self.assertIn(TOP, self.engine.store.read(MERGING))
        self.threads[URL] = 1  # so your go merges nothing, and what it left waiting shows
        with self.assertRaisesRegex(ToolError, "open thread"):
            merge(self.engine, self.cfg(), URL, "a1")
        self.assertEqual((self.engine.store.read(MERGING), self.merges), ({}, []))

    def test_it_waits_for_checks_that_start_on_the_lower_layer_alone(self):
        self.on_ready = lambda url: self.checks.update({URL: RUNNING})
        self.tick()
        self.assertEqual((self.later(), self.later(), self.told()), ([], [], []))
        self.checks[URL] = GREEN
        self.assertEqual((self.later(), self.told()), ([(TOP, "b1")], []))

    def test_a_check_below_that_fails_or_never_ends_is_told_once_and_gives_up_the_turn(self):
        test = [{"name": "test", "state": "SUCCESS", "link": ""}]
        for why, ends, seconds, said in (
            ("fails", RED, 200, f"Checks failed after it was marked ready: ci on {URL}."),
            ("never ends", RUNNING, CI_MINUTES * 60, "hadn't finished"),
            ("never starts", GREEN, CI_MINUTES * 60, "hadn't finished"),
        ):
            with self.subTest(why):
                self.setUp()
                if why == "never starts":
                    self.tools.required, self.tip, self.checks[TOP], self.checks[NEXT] = ("ci", "test"), GREEN + test, GREEN + test, GREEN + test
                self.on_ready = lambda url: self.checks.update({URL: RUNNING})
                self.tick()
                self.other("DE-3", pr=NEXT, pushed="c1")
                self.checks[URL] = ends
                self.assertEqual(self.later(seconds), [(NEXT, "c1")])
                self.later()
                self.assertEqual((len(self.told()), self.engine.store.read(MERGING)), (1, {}))
                self.assertIn(said, self.tools.bodies[0])

    def test_a_failed_merge_is_told_once_until_the_head_of_a_layer_changes(self):
        self.tools.merge = mock.Mock(side_effect=ToolError("GitHub said no"))
        self.tick()
        self.later()
        self.later()
        self.assertEqual((self.tools.merge.call_count, len(self.told())), (1, 1))
        self.assertIn("GitHub said no", self.status()[0])
        self.heads[URL], self.prs[URL]["isDraft"] = "a2", True
        self.change(pushed="a2")
        self.later()
        self.later()
        self.assertEqual((self.tools.merge.call_count, len(self.told())), (2, 2))

    def test_each_layer_is_logged_where_the_call_failed_after_the_merge(self):
        for failed, down in ((ToolError("HTTP 502"), False), (Offline("offline"), True)):
            with self.subTest(str(failed)):
                self.setUp()
                real = self.tools.pr_state

                def merge(url, admin, sha, failed=failed, down=down):
                    self.merge(url, admin, sha)
                    if down:
                        self.tools.pr_state = mock.Mock(side_effect=failed)
                    raise failed

                self.tools.merge = merge
                self.tick()
                self.later()
                self.tools.pr_state = real
                self.later()
                self.assertEqual((self.lands(), self.told(), len(self.merges)), ([("DE-1", URL), ("DE-2", TOP)], [], 1))


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(Stack, name, None)  # its tests run in test_land.py


if __name__ == "__main__":
    unittest.main()
