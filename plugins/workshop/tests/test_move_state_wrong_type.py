import isolation  # noqa: F401
import json
import unittest

import test_move_state as base


class WrongType(base.State):
    def test_a_list_where_a_word_goes_is_named_and_nothing_is_written(self):
        for name, content, said in (
            ("runs/shop--K-2.json", base.run("K-2", ["running"]), "runs/shop--K-2.json: can't be read"),
            ("events.jsonl", base.event("ready") | {"type": ["ready"]}, "events.jsonl: can't be read: line 1"),
            ("events.jsonl", base.event("spent", step=["qa"]), "events.jsonl: can't be read: line 1"),
        ):
            with self.subTest(said=said, content=content):
                self.fresh()
                self.small()
                (self.root / name).write_text(json.dumps(content), encoding="utf-8")
                self.refused(said, "Nothing is written.")


if __name__ == "__main__":
    unittest.main()
