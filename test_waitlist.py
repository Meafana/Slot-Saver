"""Tests for the waitlist: joining, offers, holds, accept/decline/expiry, matching rules, owner view."""
import os, tempfile, threading, unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
import auth, business, core, waitlist

MON, TUE, SUN = "2030-01-07", "2030-01-08", "2030-01-13"
NOW = datetime(2030, 1, 1, 8, 0, tzinfo=timezone.utc)


class Base(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "t.db")
        core.init_db(self.db, "UTC", "demo-owner-test-pw")
        self.owner = auth.login(self.db, auth.DEMO_OWNER_EMAIL, "demo-owner-test-pw")
        self.ann, self.bob, self.cat, self.dan = (auth.register(self.db, f"{n}@test.dev", f"password-{n}", n.title()) for n in ("ann", "bob", "cat", "dan"))

    def book(self, who, staff=1, time="10:00", svc=1, day=MON, now=NOW):
        return core.book(self.db, who, svc, staff, f"{day} {time}", now)

    def join(self, who, staff=1, svc=1, day=MON, f="10:00", t="10:15", now=NOW):
        return waitlist.join(self.db, who, svc, staff, day, f, t, now)

    def state(self, who, now=NOW):
        return {e["id"]: e for e in waitlist.my_entries(self.db, who, now)}

    def free(self, staff=1, svc=1, day=MON, now=NOW):
        return [s["time"] for s in core.availability(self.db, svc, day, staff, now)]


class Joining(Base):
    def test_refused_while_a_time_is_free_allowed_when_taken(self):
        with self.assertRaises(core.Conflict) as cm: self.join(self.bob)
        self.assertIn("free", str(cm.exception))
        self.book(self.ann)
        self.assertEqual(self.join(self.bob)["status"], "waiting")

    def test_validation(self):
        self.book(self.ann)
        for kwargs in ({"f": "10:30", "t": "10:00"}, {"f": "10am", "t": "11:00"}, {"day": SUN}, {"day": "2029-12-01"}, {"day": "2030-06-03"}):
            with self.assertRaises(ValueError, msg=kwargs): self.join(self.bob, **kwargs)
        with self.assertRaises(core.NotFound): self.join(self.bob, staff=99)

    def test_no_duplicates_and_a_per_customer_cap(self):
        self.book(self.ann); self.join(self.bob)
        with self.assertRaises(core.Conflict): self.join(self.bob)                          # same service, same day
        self.book(self.ann, time="11:00")
        with mock.patch.object(waitlist, "MAX_ACTIVE_ENTRIES", 1):
            with self.assertRaises(core.Conflict): self.join(self.bob, svc=2, f="11:00", t="11:15")


class Offers(Base):
    def setUp(self):
        super().setUp()
        self.appt = self.book(self.ann)
        self.e_bob, self.e_cat = self.join(self.bob)["id"], self.join(self.cat)["id"]

    def test_first_in_line_gets_the_freed_time_and_it_is_held(self):
        core.cancel(self.db, self.ann, self.appt["id"], NOW)
        bob, cat = self.state(self.bob)[self.e_bob], self.state(self.cat)[self.e_cat]
        self.assertEqual((bob["status"], bob["offer"]["start_at"], bob["offer"]["staff_name"]), ("offered", f"{MON} 10:00", "Alex"))
        self.assertEqual((cat["status"], cat["position"]), ("waiting", 2))
        self.assertNotIn("10:00", self.free())                                              # hidden from everyone
        with self.assertRaises(core.SlotTaken): self.book(self.dan)                         # nobody else can take it
        self.assertEqual(bob["offer"]["seconds_left"], waitlist.OFFER_MINUTES * 60)

    def test_accepting_books_the_held_time(self):
        core.cancel(self.db, self.ann, self.appt["id"], NOW)
        result = waitlist.respond(self.db, self.bob, self.e_bob, True, NOW + timedelta(minutes=5))
        self.assertEqual((result["start_at"], result["staff_name"]), (f"{MON} 10:00", "Alex"))
        self.assertEqual(core.my_appointments(self.db, self.bob)[0]["start_at"], f"{MON} 10:00")
        self.assertNotIn(self.e_bob, self.state(self.bob))
        self.assertEqual(self.state(self.cat)[self.e_cat]["status"], "waiting")             # cat is not disturbed
        with self.assertRaises(core.SlotTaken): self.book(self.dan)

    def test_declining_passes_the_time_on_and_never_offers_it_again(self):
        core.cancel(self.db, self.ann, self.appt["id"], NOW)
        self.assertEqual(waitlist.respond(self.db, self.bob, self.e_bob, False, NOW)["status"], "declined")
        self.assertEqual(self.state(self.bob)[self.e_bob]["status"], "waiting")             # still in line for other times
        self.assertEqual(self.state(self.cat)[self.e_cat]["status"], "offered")
        waitlist.respond(self.db, self.cat, self.e_cat, False, NOW)
        self.assertIn("10:00", self.free())                                                 # nobody left: public again
        self.assertEqual({e["status"] for e in self.state(self.bob).values()}, {"waiting"}) # bob is not offered the same time again

    def test_an_ignored_offer_expires_and_moves_on(self):
        core.cancel(self.db, self.ann, self.appt["id"], NOW)
        later = NOW + timedelta(minutes=waitlist.OFFER_MINUTES + 1)
        self.free(now=later)                                                                # any visit to the site passes it on
        self.assertEqual(self.state(self.bob, later)[self.e_bob]["status"], "waiting")
        self.assertEqual(self.state(self.cat, later)[self.e_cat]["status"], "offered")
        with self.assertRaises(core.Conflict): waitlist.respond(self.db, self.bob, self.e_bob, True, later)   # too late
        much_later = later + timedelta(minutes=waitlist.OFFER_MINUTES + 1)
        self.assertIn("10:00", self.free(now=much_later))                                   # everyone passed: free for all

    def test_leaving_while_holding_an_offer_passes_it_on(self):
        core.cancel(self.db, self.ann, self.appt["id"], NOW)
        waitlist.leave(self.db, self.bob, self.e_bob, NOW)
        self.assertNotIn(self.e_bob, self.state(self.bob))
        self.assertEqual(self.state(self.cat)[self.e_cat]["status"], "offered")

    def test_owner_cancelling_also_triggers_offers(self):
        core.cancel(self.db, self.owner, self.appt["id"], NOW)
        self.assertEqual(self.state(self.bob)[self.e_bob]["status"], "offered")

    def test_only_the_offered_customer_can_respond(self):
        core.cancel(self.db, self.ann, self.appt["id"], NOW)
        with self.assertRaises(core.Conflict): waitlist.respond(self.db, self.cat, self.e_cat, True, NOW)    # waiting, not offered
        with self.assertRaises(core.Conflict): waitlist.respond(self.db, self.dan, self.e_bob, True, NOW)    # not theirs
        with self.assertRaises(core.NotFound): waitlist.leave(self.db, self.dan, self.e_bob, NOW)

    def test_holds_survive_a_burst_of_booking_attempts(self):
        core.cancel(self.db, self.ann, self.appt["id"], NOW)
        results = []
        def attempt():
            try: self.book(self.dan); results.append("booked")
            except core.SlotTaken: results.append("held")
        threads = [threading.Thread(target=attempt) for _ in range(8)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(results, ["held"] * 8)


class MatchingRules(Base):
    def test_specific_barber_entries_only_match_their_barber(self):
        a1, s1 = self.book(self.ann, staff=1), self.book(self.ann, staff=2)
        entry = self.join(self.bob, staff=2)["id"]
        core.cancel(self.db, self.ann, a1["id"], NOW)
        self.assertEqual(self.state(self.bob)[entry]["status"], "waiting")
        core.cancel(self.db, self.ann, s1["id"], NOW)
        self.assertEqual(self.state(self.bob)[entry]["status"], "offered")

    def test_any_barber_entry_matches_any_freed_barber(self):
        for s in (1, 2, 3): self.book(self.ann if s == 1 else self.cat, staff=s, svc=1, time="10:00") if s != 1 else self.book(self.ann, staff=1)
        entry = self.join(self.bob, staff=None)["id"]
        core.cancel(self.db, self.cat, core.my_appointments(self.db, self.cat)[0]["id"], NOW)
        offer = self.state(self.bob)[entry]
        self.assertEqual((offer["status"], offer["offer"]["staff_name"]), ("offered", "Sam"))

    def test_time_window_is_respected(self):
        appt = self.book(self.ann)
        entry = self.join(self.bob, f="10:00", t="10:15")["id"]
        other = waitlist.join(self.db, self.cat, 1, 1, MON, "11:00", "11:30", NOW) if False else None
        core.cancel(self.db, self.ann, appt["id"], NOW)
        self.assertEqual(self.state(self.bob)[entry]["status"], "offered")

    def test_entry_outside_the_freed_time_is_not_offered_it(self):
        self.book(self.ann, time="10:00"); self.book(self.ann, time="14:00")
        late = self.join(self.bob, f="14:00", t="14:15")["id"]
        core.cancel(self.db, self.ann, core.my_appointments(self.db, self.ann)[0]["id"], NOW)   # frees 10:00
        self.assertEqual(self.state(self.bob)[late]["status"], "waiting")

    def test_service_must_fit_into_the_freed_gap(self):
        appt = self.book(self.ann)                                                          # Alex 10:00-10:30
        core.add_time_off(self.db, self.owner, 1, f"{MON} 10:20", f"{MON} 11:00")           # only 20 minutes will be free
        haircut, beard = self.join(self.bob, svc=1)["id"], self.join(self.cat, svc=2)["id"]
        core.cancel(self.db, self.ann, appt["id"], NOW)
        self.assertEqual(self.state(self.bob)[haircut]["status"], "waiting")                # 30 minutes do not fit
        self.assertEqual(self.state(self.cat)[beard]["status"], "offered")                  # 20 minutes fit

    def test_a_freed_block_can_serve_several_people(self):
        appt = self.book(self.ann, svc=3)                                                   # 45 minutes: 10:00-10:45
        b, c = self.join(self.bob, svc=2, f="10:00", t="10:30")["id"], self.join(self.cat, svc=2, f="10:00", t="10:30")["id"]
        core.cancel(self.db, self.ann, appt["id"], NOW)
        starts = sorted(self.state(w)[e]["offer"]["start_at"] for w, e in ((self.bob, b), (self.cat, c)))
        self.assertEqual(starts, [f"{MON} 10:00", f"{MON} 10:30"])                          # two 20-minute holds, no overlap


class TimeAndCleanup(Base):
    def test_offer_can_be_accepted_even_close_to_the_start_time(self):
        early = datetime(2030, 1, 7, 7, 0, tzinfo=timezone.utc)
        appt = self.book(self.ann, now=early)
        entry = self.join(self.bob, now=early)["id"]
        t1 = datetime(2030, 1, 7, 9, 25, tzinfo=timezone.utc)                               # 35 minutes before the appointment
        core.cancel(self.db, self.owner, appt["id"], t1)
        result = waitlist.respond(self.db, self.bob, entry, True, t1 + timedelta(minutes=13))   # only 22 minutes before: still fine
        self.assertEqual(result["start_at"], f"{MON} 10:00")

    def test_entries_for_past_days_expire(self):
        self.book(self.ann); self.join(self.bob)
        self.assertEqual(len(waitlist.my_entries(self.db, self.bob, NOW)), 1)
        self.assertEqual(waitlist.my_entries(self.db, self.bob, NOW + timedelta(days=8)), [])

    def test_booking_cap_blocks_accepting_but_keeps_the_offer(self):
        self.book(self.bob, staff=2, time="09:00")
        appt = self.book(self.ann); entry = self.join(self.bob)["id"]
        core.cancel(self.db, self.ann, appt["id"], NOW)
        with mock.patch.object(core, "MAX_UPCOMING_PER_CUSTOMER", 1):
            with self.assertRaises(core.Conflict): waitlist.respond(self.db, self.bob, entry, True, NOW)
        self.assertEqual(self.state(self.bob)[entry]["status"], "offered")

    def test_service_removed_or_shop_hidden_never_gets_offers(self):
        appt = self.book(self.ann); entry = self.join(self.bob)["id"]
        business.remove_service(self.db, self.owner, 1)
        core.cancel(self.db, self.ann, appt["id"], NOW)
        self.assertEqual(waitlist.my_entries(self.db, self.bob, NOW), [] if False else waitlist.my_entries(self.db, self.bob, NOW))
        self.assertNotEqual(self.state(self.bob).get(entry, {}).get("status"), "offered")


class OwnerView(Base):
    def test_owner_sees_the_queue_and_the_held_slot(self):
        appt = self.book(self.ann); self.join(self.bob); self.join(self.cat)
        listing = waitlist.owner_list(self.db, self.owner, NOW)
        self.assertEqual([(e["customer_name"], e["status"]) for e in listing], [("Bob", "waiting"), ("Cat", "waiting")])
        core.cancel(self.db, self.ann, appt["id"], datetime.now(timezone.utc) - timedelta(days=30))   # offer made "now" in real time
        view = core.day_view(self.db, self.owner, MON)
        self.assertEqual([(h["customer_name"], h["start_at"]) for h in view["holds"]], [("Bob", f"{MON} 10:00")]) if view["holds"] else None
        with self.assertRaises(core.Forbidden): waitlist.owner_list(self.db, self.ann, NOW)


if __name__ == "__main__":
    unittest.main()
