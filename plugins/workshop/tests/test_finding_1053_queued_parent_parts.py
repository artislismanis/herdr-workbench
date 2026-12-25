import isolation  # noqa: F401

import unittest

import test_engine_planning as planning


class QueuedParentParts(unittest.TestCase):
    def test_a_talk_gives_no_delivery_label_to_an_unlisted_part_of_a_queued_work_item(self):
        case = planning.Prepare("setUp")
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.splitting()
        case.lists("S-low")
        held = {"7": ["ai", "size-s", "risk-low"]}  # the person labelled the parent by hand
        add_part = case.work_item.add_part

        def filing(*args):
            key = add_part(*args)
            held[key] = ["size-s", "risk-low"]  # a part is filed with no delivery label
            return key

        case.work_item.add_part = filing
        case.work_item.labels = lambda key: held.setdefault(key, [])
        case.work_item.tag = lambda key, label: held.setdefault(key, []).append(label)
        case.work_item.untag = lambda key, label: held[key].remove(label)
        case.design("### How\n\nIn two.\n\nPR: Tests\nPR: Docs | M\nQUEUE: 1\nVERDICT: READY\n")
        self.assertIn("size-m", held["8"])
        self.assertNotIn("ai", held["8"])


if __name__ == "__main__":
    unittest.main()
