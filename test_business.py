"""Tests for business registration, shop setup, owner visibility and the database upgrade."""
import os, sqlite3, tempfile, unittest
from datetime import datetime, timezone
import auth, business, core

MON, TUE = "2030-01-07", "2030-01-08"
DEMO_PW = "demo-owner-test-pw"
NOW = datetime(2030, 1, 1, 8, 0, tzinfo=timezone.utc)


class Base(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "t.db")
        core.init_db(self.db, demo_owner_password=DEMO_PW)
        self.cust = auth.register(self.db, "cust@test.dev", "password-1", "Cathy")
        self.demo_owner = auth.login(self.db, auth.DEMO_OWNER_EMAIL, DEMO_PW)

    def new_shop(self, name="Fresh Cuts", email="o@test.dev", tz="UTC"):
        return business.register_business(self.db, email, "password-1", "Olga", name, tz)


class Registration(Base):
    def test_register_business_creates_owner_and_unique_link(self):
        a = self.new_shop()
        self.assertEqual(a["role"], "owner")
        self.assertEqual(business.owner_slug(self.db, a), "fresh-cuts")
        b = self.new_shop(email="o2@test.dev")                      # same name, different owner
        self.assertEqual(business.owner_slug(self.db, b), "fresh-cuts-2")
        self.assertEqual({x["slug"] for x in core.list_businesses(self.db)}, {"demo-barbershop", "fresh-cuts", "fresh-cuts-2"})

    def test_bad_registration_input(self):
        with self.assertRaises(ValueError): self.new_shop(tz="Mars/Base")
        with self.assertRaises(ValueError): self.new_shop(name="  ")
        with self.assertRaises(core.NotFound): core.business_info(self.db, "no-such-shop")


class ShopSetup(Base):
    def setUp(self):
        super().setUp()
        self.owner = self.new_shop()
        business.add_service(self.db, self.owner, "Cut", 30, 20)
        business.add_staff(self.db, self.owner, "Mia")
        self.info = core.business_info(self.db, "fresh-cuts")
        self.svc, self.mia = self.info["services"][0]["id"], self.info["staff"][0]["id"]

    def test_no_hours_means_no_slots_then_hours_open_them(self):
        self.assertEqual(core.availability(self.db, self.svc, MON, None, NOW), [])
        business.set_hours(self.db, self.owner, self.mia, ["09:00-10:00", "", "", "", "", "", ""])
        self.assertEqual([s["time"] for s in core.availability(self.db, self.svc, MON, None, NOW)], ["09:00", "09:15", "09:30"])
        self.assertEqual(business.get_hours(self.db, self.owner, self.mia)[0], "09:00-10:00")

    def test_hours_validation(self):
        for bad in ("9-10", "10:00-09:00", "09:00-11:00, 10:00-12:00", "25:00-26:00"):
            with self.assertRaises(ValueError): business.parse_ranges(bad)
        self.assertEqual(business.parse_ranges("13:00-17:00, 09:00-12:00"), [(540, 720), (780, 1020)])

    def test_shops_are_isolated_from_each_other(self):
        other = self.new_shop("Other Shop", "x@test.dev")
        with self.assertRaises(core.NotFound): business.remove_service(self.db, other, self.svc)
        with self.assertRaises(core.NotFound): business.set_hours(self.db, other, self.mia, [""] * 7)
        with self.assertRaises(core.Forbidden): business.add_staff(self.db, self.cust, "Hacker")

    def test_removed_service_and_staff_are_not_bookable(self):
        business.set_hours(self.db, self.owner, self.mia, ["09:00-10:00"] * 7)
        business.remove_staff(self.db, self.owner, self.mia)
        self.assertEqual(core.availability(self.db, self.svc, MON, None, NOW), [])
        business.remove_service(self.db, self.owner, self.svc)
        with self.assertRaises(core.NotFound): core.availability(self.db, self.svc, MON, None, NOW)
        self.assertEqual(core.business_info(self.db, "fresh-cuts")["services"], [])

    def test_validation_of_new_services(self):
        with self.assertRaises(ValueError): business.add_service(self.db, self.owner, "X", 1, 5)
        with self.assertRaises(ValueError): business.add_service(self.db, self.owner, "X", 30, -1)


class OwnerVisibility(Base):
    def test_upcoming_lists_bookings_on_any_day_for_the_right_owner_only(self):
        core.book(self.db, self.cust, 1, 1, f"{MON} 10:00", NOW)
        core.book(self.db, self.cust, 1, 2, f"{TUE} 14:30", NOW)
        up = business.upcoming(self.db, self.demo_owner, NOW)
        self.assertEqual([(a["start_at"], a["customer_name"]) for a in up], [(f"{MON} 10:00", "Cathy"), (f"{TUE} 14:30", "Cathy")])
        other = business.register_business(self.db, "o@test.dev", "password-1", "Olga", "Fresh Cuts", "UTC")
        self.assertEqual(business.upcoming(self.db, other, NOW), [])
        with self.assertRaises(core.Forbidden): business.upcoming(self.db, self.cust, NOW)

    def test_cancelled_bookings_leave_the_upcoming_list(self):
        a = core.book(self.db, self.cust, 1, 1, f"{MON} 10:00", NOW)
        core.cancel(self.db, self.demo_owner, a["id"], NOW)
        self.assertEqual(business.upcoming(self.db, self.demo_owner, NOW), [])

    def test_my_appointments_names_the_shop(self):
        core.book(self.db, self.cust, 1, 1, f"{MON} 10:00", NOW)
        self.assertEqual(core.my_appointments(self.db, self.cust)[0]["business_name"], "Demo Barbershop")


class Upgrade(unittest.TestCase):
    def test_version_2_database_is_upgraded_and_keeps_its_data(self):
        db = os.path.join(tempfile.mkdtemp(), "old.db")
        c = sqlite3.connect(db)
        c.executescript("CREATE TABLE business(id INTEGER PRIMARY KEY, name TEXT, timezone TEXT, owner_id INTEGER);"
                        "CREATE TABLE service(id INTEGER PRIMARY KEY, business_id INTEGER, name TEXT, duration_min INTEGER, price REAL);"
                        "CREATE TABLE staff(id INTEGER PRIMARY KEY, business_id INTEGER, name TEXT);"
                        "INSERT INTO business VALUES(1,'Old Shop & Co','UTC',1); INSERT INTO staff VALUES(1,1,'Al');"
                        "PRAGMA user_version=2;")
        c.close()
        core.init_db(db)
        info = core.business_info(db, "old-shop-co")
        self.assertEqual((info["name"], [s["name"] for s in info["staff"]]), ("Old Shop & Co", ["Al"]))


if __name__ == "__main__":
    unittest.main()
