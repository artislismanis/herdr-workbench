"""A layer you marked ready leaves its stack to you."""

import isolation  # noqa: F401
import unittest

import test_land


class ReadyLayer(test_land.Lands):
    def test_the_tick_does_not_merge_a_stack_with_a_layer_you_marked_ready(self):
        url, top = test_land.URL, test_land.TOP
        ready = [top]  # the drafts left: the lower layer is one you marked ready
        self.engine.store.save(type(self.run_)(**{**self.run_.__dict__, "key": "DE-2", "pr": top}))
        self.tools.stacked, self.tools.below = True, ()
        self.tools.open_below = lambda pr: [{"html_url": url, "base": {"ref": "main"}}] if pr == top else []
        self.tools.stack_layers = lambda pr: (3, [url, top])
        self.tools.stack_merge = lambda work, number, pr: self.merged.append(number)
        self.tools.stack_base = lambda pr: "main"
        self.tools.pr_state = lambda pr, fresh=False: {"state": "OPEN", "isDraft": pr in ready, "baseRefName": "main", "reviewDecision": ""}
        self.tools.mark_ready = lambda work, pr: ready.remove(pr)
        self.tick()
        self.assertEqual(self.tick(), [])


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(ReadyLayer, name, None)  # its tests run in test_land.py


if __name__ == "__main__":
    unittest.main()
