"""Run with:  python -m unittest -v   (standard library only)"""
import os, tempfile, threading, unittest
from datetime import datetime
import core

MON = "2030-01-07"                  # a Monday
NOW = datetime(2030, 1, 1, 8, 0)    # "current time" for the tests, well before MON


class FreeSlotsRules(unittest.TestCase):
    def test_fits_inside_working_hours(self):
        self.assertEqual(core.free_slots([(540, 600)], [], 30), [540, 555, 570])

    def test_lunch_break_splits_the_day(self):
        s = core.free_slots([(540, 720), (780, 1020)], [], 30)
        self.assertNotIn(710, s)   # would run into lunch
        self.assertIn(780, s)

    def test_back_to_back_is_allowed(self):
        s = core.free_slots([(540, 660)], [(570, 600)], 30)
        self.assertEqual(s, [540, 600, 615, 630])

    def test_notice_period_hides_early_slots(self):
        self.assertEqual(core.free_slots([(540, 600)], [], 30, earliest=561), [570])


class BookingRules(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.db = os.path.join(self.dir, "t.db")
        core.init_db(self.db)

    def times(self, svc=1, staff=None):
        return [s["time"] for s in core.availability(self.db, svc, MON, staff, NOW)]

    def test_booked_slot_disappears_and_cannot_be_rebooked(self):
        self.assertIn("10:00", self.times(1, 1))
        core.book(self.db, 1, 1, f"{MON} 10:00", "Ann", NOW)
        self.assertNotIn("10:00", self.times(1, 1))
        with self.assertRaises(core.SlotTaken):
            core.book(self.db, 1, 1, f"{MON} 10:00", "Bob", NOW)

    def test_overlapping_booking_is_rejected(self):
        core.book(self.db, 3, 1, f"{MON} 10:00", "Ann", NOW)          # 45 min -> until 10:45
        with self.assertRaises(core.SlotTaken):
            core.book(self.db, 1, 1, f"{MON} 10:30", "Bob", NOW)

    def test_any_available_falls_back_to_next_barber(self):
        a = core.book(self.db, 1, None, f"{MON} 10:00", "Ann", NOW)
        b = core.book(self.db, 1, None, f"{MON} 10:00", "Bob", NOW)
        self.assertNotEqual(a["staff_id"], b["staff_id"])

    def test_simultaneous_requests_only_one_wins(self):
        results = []
        def attempt(i):
            try:
                core.book(self.db, 1, 1, f"{MON} 11:00", f"Customer {i}", NOW); results.append("ok")
            except core.SlotTaken:
                results.append("taken")
        threads = [threading.Thread(target=attempt, args=(i,)) for i in range(12)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(results.count("ok"), 1)
        self.assertEqual(results.count("taken"), 11)

    def test_cancel_frees_the_slot(self):
        a = core.book(self.db, 1, 1, f"{MON} 10:00", "Ann", NOW)
        core.cancel(self.db, a["id"], "customer", NOW)
        self.assertIn("10:00", self.times(1, 1))

    def test_customer_cannot_cancel_too_late_but_owner_can(self):
        a = core.book(self.db, 1, 1, f"{MON} 10:00", "Ann", NOW)
        late = datetime(2030, 1, 7, 9, 0)
        with self.assertRaises(core.CancelTooLate):
            core.cancel(self.db, a["id"], "customer", late)
        core.cancel(self.db, a["id"], "owner", late)

    def test_time_off_removes_slots(self):
        core.add_time_off(self.db, 1, f"{MON} 09:00", f"{MON} 12:00")
        self.assertEqual([t for t in self.times(1, 1) if t < "12:00"], [])
        self.assertIn("13:00", self.times(1, 1))

    def test_days_off_and_past_days(self):
        wed = "2030-01-09"   # Jordan (id 3) does not work Wednesdays
        self.assertEqual(core.availability(self.db, 1, wed, 3, NOW), [])
        self.assertEqual(core.availability(self.db, 1, MON, 1, datetime(2030, 1, 8, 8, 0)), [])
        self.assertEqual(core.availability(self.db, 1, "2030-01-13", 1, NOW), [])  # Sunday


if __name__ == "__main__":
    unittest.main()
