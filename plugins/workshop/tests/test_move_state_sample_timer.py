import isolation  # noqa: F401
import unittest

import test_move_state as base


class SampleTimer(base.State):
    def test_the_sample_timer_alone_stops_the_move_and_is_named(self):
        self.small()
        self.systemctl('case "$*" in *workshop-sample.timer*) echo active;; *) echo inactive; exit 3;; esac')
        self.refused("workshop-sample.timer")


if __name__ == "__main__":
    unittest.main()
