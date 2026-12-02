from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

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


class DueCardLongTermTests(unittest.TestCase):
    """A card due at 04:00 is often reviewed less than 24h after the last
    review. FSRS must still use its long-term formula, otherwise the four
    ratings all collapse onto the one-day minimum."""

    def setUp(self) -> None:
        local = datetime.now().astimezone()
        self.now = local.replace(
            hour=16, minute=0, second=0, microsecond=0
        ).astimezone(timezone.utc)
        self.row = {
            "card_id": 7,
            "state": 2,
            "step": None,
            "stability": 0.212,
            "difficulty": 6.4133,
            "due": (self.now - timedelta(hours=12)).isoformat(),
            "last_review": (self.now - timedelta(hours=23)).isoformat(),
        }

    def test_ratings_do_not_collapse_onto_one_day(self) -> None:
        result = srs.previews(self.row, now=self.now)
        dues = [item["due"] for item in result]
        self.assertGreater(len(set(dues)), 1)
        self.assertLess(dues[0], dues[3])

    def test_good_review_grows_stability(self) -> None:
        result = srs.apply_review(self.row, 3, now=self.now)
        self.assertGreater(result["stability"], 0.5)


class FormatIntervalTests(unittest.TestCase):
    def setUp(self) -> None:
        local = datetime.now().astimezone()
        self.local_now = local.replace(hour=16, minute=0, second=0, microsecond=0)

    def _at_4am(self, days: int) -> datetime:
        due = (self.local_now + timedelta(days=days)).replace(
            hour=4, minute=0, second=0, microsecond=0
        )
        return due.astimezone(timezone.utc)

    def test_calendar_day_labels(self) -> None:
        now = self.local_now.astimezone(timezone.utc)
        self.assertEqual(srs.format_interval(now, self._at_4am(1)), "明天")
        self.assertEqual(srs.format_interval(now, self._at_4am(2)), "后天")
        self.assertEqual(srs.format_interval(now, self._at_4am(3)), "3 天")

    def test_early_morning_due_in_hours_is_not_tomorrow(self) -> None:
        early = self.local_now.replace(hour=2, minute=0)
        due = early.replace(hour=4)
        self.assertEqual(
            srs.format_interval(early.astimezone(timezone.utc), due.astimezone(timezone.utc)),
            "2 小时",
        )


if __name__ == "__main__":
    unittest.main()
