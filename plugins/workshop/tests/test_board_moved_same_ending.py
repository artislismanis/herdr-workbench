import isolation  # noqa: F401
import unittest

import test_board_moved_stop as moved


class MovedSameEnding(unittest.TestCase):
    setUp = moved.MovedStop.setUp

    def test_a_repo_whose_name_ends_another_still_gets_its_message(self):
        self.board.say_moved("workshop/1", ())
        self.board.say_moved("shop/1", ())
        self.assertEqual(self.board.message.count("has moved on"), 2, self.board.message)


if __name__ == "__main__":
    unittest.main()
