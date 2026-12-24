"""A stack that changes mid-tick stays given up where GitHub drops as the tick gives it up: features/land.md."""

import isolation  # noqa: F401
import unittest

import test_land_stack
from test_land import TOP
from test_land_stack import NEXT
from workshop.engine_base import LANDING
from workshop.shell import Offline


class GiveUpUnread(test_land_stack.Stack):
    def never_lands_once_told(self):
        self.assertEqual((self.later(), self.later(), self.later(), len(self.told())), ([], [], [], 1))

    def test_the_stack_is_unreadable_as_a_waiting_merge_is_given_up(self):
        self.tick()
        self.grows_in_hold()
        real, seen, down = self.tools.open_stack, [], [True]

        def open_stack(url):
            if NEXT in self.stack and down:
                seen.append(url)
                if len(seen) > 1:  # the first read is the one that finds the new layer
                    raise Offline("down")
            return real(url)

        self.tools.open_stack = open_stack
        self.later()
        down.clear()
        self.never_lands_once_told()

    def test_the_pr_is_unreadable_once_the_last_look_finds_a_new_layer(self):
        real, down, reads = self.tools.pr_state, [True], []

        def timeline(url):
            reads.append(url)
            if reads.count(TOP) == 2 and NEXT not in self.stack:  # the read in attempt(), just before reread()
                self.third()
                self.stack.append(NEXT)
            return []

        def pr_state(url, fresh=False):
            if down and NEXT in self.stack and NEXT in self.engine.store.read(LANDING):  # once reread() has noted each layer
                down.clear()
                raise Offline("down")
            return real(url, fresh)

        self.tools.timeline, self.tools.pr_state = timeline, pr_state
        self.tick()
        down.clear()  # GitHub is back
        self.never_lands_once_told()


for name in [name for name in dir(test_land_stack.Stack) if name.startswith("test_")]:
    setattr(GiveUpUnread, name, GiveUpUnread.__dict__.get(name))  # the others run in test_land_stack.py


if __name__ == "__main__":
    unittest.main()
