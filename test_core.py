"""Run with:  python -m unittest -v   (standard library only)"""
import os, tempfile, threading, unittest
from datetime import datetime, timezone
import auth, core

MON = "2030-01-07"                                   # a Monday
DEMO_PW = "demo-owner-test-pw"
NOW = datetime(2030, 1, 1, 8, 0, tzinfo=timezone.utc)  # "current time" for the tests, well before MON


class FreeSlotsRules(unittest.TestCase):
    def test_fits_inside_working_hours(self):
        self.assertEqual(core.free_slots([(540, 600)], [], 30), [540, 555, 570])

    def test_lunch_break_splits_the_day(self):
        s = core.free_slots([(540, 720), (780, 1020)], [], 30)
        self.assertNotIn(710, s)
        self.assertIn(780, s)

    def test_back_to_back_is_allowed(self):
        self.assertEqual(core.free_slots([(540, 660)], [(570, 600)], 30), [540, 600, 615, 630])

    def test_notice_period_hides_early_slots(self):
        self.assertEqual(core.free_slots([(540, 600)], [], 30, earliest=561), [570])


class Base(unittest.TestCase):
    TZ = "UTC"

    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "t.db")
        core.init_db(self.db, self.TZ, DEMO_PW)
        self.owner = auth.login(self.db, auth.DEMO_OWNER_EMAIL, DEMO_PW)
        self.ann = auth.register(self.db, "ann@test.dev", "password-1", "Ann")
        self.bob = auth.register(self.db, "bob@test.dev", "password-2", "Bob")

    def times(self, svc=1, staff=None, day=MON, now=NOW):
        return [s["time"] for s in core.availability(self.db, svc, day, staff, now)]


class BookingRules(Base):
    def test_booked_slot_disappears_and_cannot_be_rebooked(self):
        self.assertIn("10:00", self.times(1, 1))
        core.book(self.db, self.ann, 1, 1, f"{MON} 10:00", NOW)
        self.assertNotIn("10:00", self.times(1, 1))
        with self.assertRaises(core.SlotTaken):
            core.book(self.db, self.bob, 1, 1, f"{MON} 10:00", NOW)

    def test_overlapping_booking_is_rejected(self):
        core.book(self.db, self.ann, 3, 1, f"{MON} 10:00", NOW)   # 45 min -> until 10:45
        with self.assertRaises(core.SlotTaken):
            core.book(self.db, self.bob, 1, 1, f"{MON} 10:30", NOW)

    def test_any_available_falls_back_to_next_barber(self):
        a = core.book(self.db, self.ann, 1, None, f"{MON} 10:00", NOW)
        b = core.book(self.db, self.bob, 1, None, f"{MON} 10:00", NOW)
        self.assertNotEqual(a["staff_id"], b["staff_id"])

    def test_simultaneous_requests_only_one_wins(self):
        results = []
        def attempt(account):
            try:
                core.book(self.db, account, 1, 1, f"{MON} 11:00", NOW); results.append("ok")
            except core.SlotTaken:
                results.append("taken")
        threads = [threading.Thread(target=attempt, args=(self.ann if i % 2 else self.bob,)) for i in range(12)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual((results.count("ok"), results.count("taken")), (1, 11))

    def test_time_off_removes_slots(self):
        core.add_time_off(self.db, self.owner, 1, f"{MON} 09:00", f"{MON} 12:00")
        self.assertEqual([t for t in self.times(1, 1) if t < "12:00"], [])
        self.assertIn("13:00", self.times(1, 1))

    def test_days_off_past_days_and_sundays(self):
        self.assertEqual(self.times(1, 3, "2030-01-09"), [])                                   # Jordan: no Wednesdays
        self.assertEqual(self.times(1, 1, MON, datetime(2030, 1, 8, 8, 0, tzinfo=timezone.utc)), [])  # day already past
        self.assertEqual(self.times(1, 1, "2030-01-13"), [])                                   # Sunday


class CancellationRules(Base):
    def test_cancel_frees_the_slot(self):
        a = core.book(self.db, self.ann, 1, 1, f"{MON} 10:00", NOW)
        core.cancel(self.db, self.ann, a["id"], NOW)
        self.assertIn("10:00", self.times(1, 1))

    def test_customer_cutoff_but_owner_can_cancel_late(self):
        a = core.book(self.db, self.ann, 1, 1, f"{MON} 10:00", NOW)
        late = datetime(2030, 1, 7, 9, 0, tzinfo=timezone.utc)
        with self.assertRaises(core.CancelTooLate):
            core.cancel(self.db, self.ann, a["id"], late)
        core.cancel(self.db, self.owner, a["id"], late)

    def test_cannot_cancel_someone_elses_appointment(self):
        a = core.book(self.db, self.ann, 1, 1, f"{MON} 10:00", NOW)
        with self.assertRaises(core.NotFound):
            core.cancel(self.db, self.bob, a["id"], NOW)

    def test_my_appointments_only_lists_own(self):
        core.book(self.db, self.ann, 1, 1, f"{MON} 10:00", NOW)
        self.assertEqual(len(core.my_appointments(self.db, self.ann)), 1)
        self.assertEqual(core.my_appointments(self.db, self.bob), [])


class AccessRules(Base):
    def test_customers_cannot_use_owner_features(self):
        with self.assertRaises(core.Forbidden):
            core.day_view(self.db, self.ann, MON)
        with self.assertRaises(core.Forbidden):
            core.add_time_off(self.db, self.ann, 1, f"{MON} 09:00", f"{MON} 10:00")

    def test_owner_calendar_shows_bookings(self):
        core.book(self.db, self.ann, 1, 1, f"{MON} 10:00", NOW)
        view = core.day_view(self.db, self.owner, MON)
        self.assertEqual([(a["customer_name"], a["start_at"]) for a in view["appointments"]], [("Ann", f"{MON} 10:00")])


class AccountRules(Base):
    def test_register_login_and_session(self):
        self.assertEqual(auth.login(self.db, " ANN@test.dev ", "password-1")["name"], "Ann")
        token = auth.create_session(self.db, self.ann["id"])
        self.assertEqual(auth.account_for_token(self.db, token)["email"], "ann@test.dev")
        auth.logout(self.db, token)
        self.assertIsNone(auth.account_for_token(self.db, token))

    def test_bad_logins_and_duplicates(self):
        for email, pw in (("ann@test.dev", "wrong-pass"), ("nobody@test.dev", "password-1")):
            with self.assertRaises(core.Unauthorized):
                auth.login(self.db, email, pw)
        with self.assertRaises(core.Conflict):
            auth.register(self.db, "ANN@test.dev", "password-3", "Ann 2")
        with self.assertRaises(ValueError):
            auth.register(self.db, "short@test.dev", "short", "Sho")

    def test_password_is_not_stored_in_plain_text(self):
        row = core.connect(self.db).execute("SELECT password_hash FROM account WHERE email='ann@test.dev'").fetchone()
        self.assertNotIn("password-1", row[0])


class TimezoneRules(Base):
    TZ = "America/New_York"   # UTC-5 in January

    def test_stored_in_utc_shown_in_business_time(self):
        a = core.book(self.db, self.ann, 1, 1, f"{MON} 10:00", NOW)
        stored = core.connect(self.db).execute("SELECT start_at FROM appointment").fetchone()[0]
        self.assertEqual(stored, f"{MON} 15:00")                                     # 10:00 New York = 15:00 UTC
        self.assertEqual(core.my_appointments(self.db, self.ann)[0]["start_at"], f"{MON} 10:00")
        self.assertNotIn("10:00", self.times(1, 1))                                  # slot is blocked in local time

    def test_notice_period_uses_the_shops_clock(self):
        now = datetime(2030, 1, 7, 14, 50, tzinfo=timezone.utc)   # 09:50 in New York
        self.assertEqual(self.times(1, 1, MON, now)[0], "10:30")  # 09:50 + 30 min notice -> next grid slot


if __name__ == "__main__":
    unittest.main()
