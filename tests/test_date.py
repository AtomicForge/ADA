# SPDX-License-Identifier: GPL-3.0-or-later
"""The date note: today, the time and the next days, from the local clock."""
import datetime
import unittest

from ada.ollama import CALENDAR_DAYS, date_note

NOW = datetime.datetime(2026, 12, 7, 20, 15, tzinfo=datetime.timezone(datetime.timedelta(hours=1)))


class DateNoteTests(unittest.TestCase):
    def test_today_time_and_zone(self):
        note = date_note(NOW)
        self.assertIn("Monday 2026-12-07, 20:15 (UTC+01:00)", note)

    def test_relative_days(self):
        note = date_note(NOW)
        self.assertIn("Mon 2026-12-07 (today)", note)
        self.assertIn("Tue 2026-12-08 (tomorrow)", note)
        self.assertIn("Wed 2026-12-09 (in 2 days)", note)
        self.assertIn("Sun 2026-12-20 (in 13 days)", note)

    def test_number_of_days(self):
        self.assertEqual(date_note(NOW).count("("), CALENDAR_DAYS + 1)  # the days and the zone

    def test_year_change(self):
        late = datetime.datetime(2026, 12, 30, 23, 59, tzinfo=datetime.timezone.utc)
        self.assertIn("Fri 2027-01-01 (in 2 days)", date_note(late))

    def test_negative_zone(self):
        zone = datetime.timezone(datetime.timedelta(hours=-5, minutes=-30))
        self.assertIn("(UTC-05:30)", date_note(datetime.datetime(2026, 12, 7, 9, 5, tzinfo=zone)))

    def test_default_uses_the_clock(self):
        self.assertIn(datetime.date.today().isoformat(), date_note())


if __name__ == "__main__":
    unittest.main()
