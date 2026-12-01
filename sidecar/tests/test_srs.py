from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from sidecar.app import srs


class AgainIntervalTests(unittest.TestCase):
    def setUp(self) -> None:
        local = datetime.now().astimezone()
        self.now = local.replace(hour=10, minute=0, second=0, microsecond=0)

    def test_again_is_pushed_to_the_next_study_day(self) -> None:
        # 11 hours from 10:00 would be the same evening; a once-a-day learner
        # should see this card again tomorrow instead.
        due = self.now + timedelta(hours=11)
        result = srs.normalize_due(self.now, due, rating=1)
        local_result = result.astimezone()
        self.assertEqual(local_result.hour, 4)
        self.assertEqual(local_result.date(), self.now.date() + timedelta(days=1))

    def test_again_keeps_a_longer_fsrs_interval(self) -> None:
        due = self.now + timedelta(days=4)
        result = srs.normalize_due(self.now, due, rating=1)
        local_result = result.astimezone()
        self.assertEqual(local_result.date(), self.now.date() + timedelta(days=4))
        self.assertEqual(local_result.hour, 4)

    def test_other_ratings_keep_sub_day_intervals(self) -> None:
        due = self.now + timedelta(hours=11)
        self.assertEqual(srs.normalize_due(self.now, due, rating=2), due)

    def test_next_day_label_reads_tomorrow(self) -> None:
        due = srs.normalize_due(
            self.now, self.now + timedelta(hours=11), rating=1
        )
        self.assertEqual(srs.format_interval(self.now, due), "明天")


if __name__ == "__main__":
    unittest.main()
