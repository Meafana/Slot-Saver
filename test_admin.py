"""Tests for the site admin account, moderation, and the demo-protection limits."""
import os, tempfile, unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
import admin, auth, business, core, security

USER, PASS = "ops-7f3a91c2", "Zk9#mQ2-vL8x!Rt4pW"
SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
NOW = datetime(2030, 1, 1, 8, 0, tzinfo=timezone.utc)
MON = "2030-01-07"


class Base(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "t.db")
        core.init_db(self.db)              # the demo shop's owner gets a random password nobody knows
        security.LIMITER.reset(); admin.reset_state()
        self.ann = auth.register(self.db, "ann@test.dev", "password-1", "Ann")


class AdminSetup(Base):
    def test_weak_credentials_are_refused(self):
        for u, p in (("admin", PASS), ("ops-7f3a91c2", "short"), ("ops-7f3a91c2", "alllowercaseletters"), ("ops-7f3a91c2", "ops-7f3a91c2-Abc123!"),
                     ("root", PASS), ("has space name", PASS), ("ops-7f3a91c2", "Aa1!Aa1!Aa1!Aa1!")):
            with self.assertRaises(ValueError, msg=(u, p)): admin.ensure_admin(self.db, u, p)

    def test_strong_credentials_work_and_are_stored_hashed(self):
        self.assertEqual(admin.ensure_admin(self.db, USER, PASS), "updated")
        self.assertEqual(admin.ensure_admin(self.db, USER, PASS), "unchanged")
        row = core.connect(self.db).execute("SELECT * FROM admin_user").fetchone()
        self.assertNotIn(PASS, row["password_hash"]); self.assertTrue(row["password_hash"].startswith("scrypt$"))

    def test_changing_credentials_signs_the_admin_out(self):
        admin.ensure_admin(self.db, USER, PASS)
        token = admin.login(self.db, USER, PASS, "", None, "1.1.1.1")
        self.assertTrue(admin.session_valid(self.db, token))
        admin.ensure_admin(self.db, USER, "Another-Strong-Pass-9!")
        self.assertFalse(admin.session_valid(self.db, token))


class AdminLogin(Base):
    def setUp(self):
        super().setUp(); admin.ensure_admin(self.db, USER, PASS)

    def login(self, user=USER, pw=PASS, code="", secret=None, ip="1.1.1.1", now=NOW):
        return admin.login(self.db, user, pw, code, secret, ip, now)

    def test_success_and_session_expiry(self):
        token = self.login()
        self.assertTrue(admin.session_valid(self.db, token, NOW))
        self.assertFalse(admin.session_valid(self.db, token, NOW + timedelta(hours=admin.SESSION_HOURS, minutes=1)))
        admin.logout(self.db, token); self.assertFalse(admin.session_valid(self.db, token, NOW))

    def test_wrong_details_get_the_same_vague_error(self):
        msgs = set()
        for user, pw in ((USER, "wrong-password-1!A"), ("someone-else-1", PASS), ("someone-else-1", "x" * 20)):
            with self.assertRaises(core.Unauthorized) as cm: self.login(user, pw)
            msgs.add(str(cm.exception))
        self.assertEqual(len(msgs), 1)

    def test_lockout_per_address_then_recovery_for_others(self):
        for _ in range(admin.MAX_FAILS_PER_IP):
            with self.assertRaises(core.Unauthorized): self.login(pw="nope-nope-nope-1A", ip="9.9.9.9")
        with self.assertRaises(core.TooManyRequests): self.login(ip="9.9.9.9")                 # even the right password is refused now
        self.assertTrue(self.login(ip="8.8.8.8"))                                                # other addresses still work

    def test_global_lockout_stops_guessing_from_many_addresses(self):
        for i in range(admin.MAX_FAILS_GLOBAL):
            with self.assertRaises(core.Unauthorized): self.login(pw="nope-nope-nope-1A", ip=f"10.0.0.{i}")
        with self.assertRaises(core.TooManyRequests): self.login(ip="8.8.4.4")

    def test_one_time_code_required_and_single_use(self):
        t = NOW.timestamp()
        with self.assertRaises(core.Unauthorized): self.login(secret=SECRET)                       # missing code
        with self.assertRaises(core.Unauthorized): self.login(secret=SECRET, code="000000")        # wrong code
        security.LIMITER.reset()
        code = security.totp(SECRET, at=t)
        self.assertTrue(self.login(secret=SECRET, code=code))
        with self.assertRaises(core.Unauthorized): self.login(secret=SECRET, code=code)            # replay refused
        later = NOW + timedelta(seconds=60)
        self.assertTrue(self.login(secret=SECRET, code=security.totp(SECRET, at=later.timestamp()), now=later))

    def test_admin_session_is_not_a_user_session_and_vice_versa(self):
        token = self.login()
        self.assertIsNone(auth.account_for_token(self.db, token))
        user_token = auth.create_session(self.db, self.ann["id"])
        self.assertFalse(admin.session_valid(self.db, user_token))


class BuiltInAdmin(Base):
    def test_built_in_login_is_stored_only_as_a_hash(self):
        self.assertTrue(admin.BUILTIN_PASSWORD_HASH.startswith("scrypt$"))
        self.assertGreaterEqual(len(admin.BUILTIN_USERNAME), 8)
        self.assertEqual(admin.ensure_admin_hash(self.db, admin.BUILTIN_USERNAME, admin.BUILTIN_PASSWORD_HASH), "updated")
        self.assertEqual(admin.ensure_admin_hash(self.db, admin.BUILTIN_USERNAME, admin.BUILTIN_PASSWORD_HASH), "unchanged")
        with self.assertRaises(core.Unauthorized): admin.login(self.db, admin.BUILTIN_USERNAME, "a-wrong-password-1A!", "", None, "1.1.1.1")

    def test_installing_a_hash_works_with_the_matching_password(self):
        admin.ensure_admin_hash(self.db, "ss-testadmin1", auth.hash_password("correct-horse-Battery-9"))
        self.assertTrue(admin.login(self.db, "ss-testadmin1", "correct-horse-Battery-9", "", None, "1.1.1.1"))


class Moderation(Base):
    def test_overview_and_lists(self):
        o = admin.overview(self.db)
        self.assertEqual((o["accounts"], o["shops"], o["booked"]), (2, 1, 0))
        self.assertEqual(admin.list_shops(self.db)[0]["slug"], "demo-barbershop")
        self.assertEqual({a["email"] for a in admin.list_accounts(self.db)}, {"ann@test.dev", auth.DEMO_OWNER_EMAIL})
        self.assertNotIn("password_hash", admin.list_accounts(self.db)[0])

    def test_suspended_shop_is_hidden_and_cannot_be_booked(self):
        shop_id = admin.list_shops(self.db)[0]["id"]
        admin.set_shop_suspended(self.db, shop_id, True)
        self.assertEqual(core.list_businesses(self.db), [])
        with self.assertRaises(core.NotFound): core.business_info(self.db, "demo-barbershop")
        with self.assertRaises(core.NotFound): core.availability(self.db, 1, MON, None, NOW)
        with self.assertRaises(core.NotFound): core.book(self.db, self.ann, 1, 1, f"{MON} 10:00", NOW)
        owner_id = core.connect(self.db).execute("SELECT owner_id FROM business").fetchone()[0]
        self.assertTrue(core.business_info(self.db, "demo-barbershop", viewer_id=owner_id)["suspended"])   # owner still sees it
        admin.set_shop_suspended(self.db, shop_id, False)
        self.assertEqual(len(core.list_businesses(self.db)), 1)
        with self.assertRaises(core.NotFound): admin.set_shop_suspended(self.db, 999, True)

    def test_disabled_account_cannot_sign_in_and_loses_sessions(self):
        token = auth.create_session(self.db, self.ann["id"])
        admin.set_account_disabled(self.db, self.ann["id"], True)
        self.assertIsNone(auth.account_for_token(self.db, token))
        with self.assertRaises(core.Unauthorized): auth.login(self.db, "ann@test.dev", "password-1")
        admin.set_account_disabled(self.db, self.ann["id"], False)
        self.assertEqual(auth.login(self.db, "ann@test.dev", "password-1")["name"], "Ann")


class DemoLimits(Base):
    def test_demo_owner_password_is_random_not_guessable(self):
        for guess in ("owner-demo-1", "password", "owner@demo.test"):
            with self.assertRaises(core.Unauthorized): auth.login(self.db, auth.DEMO_OWNER_EMAIL, guess)

    def test_account_and_shop_caps(self):
        with mock.patch.object(core, "MAX_ACCOUNTS", 3):
            auth.register(self.db, "b@test.dev", "password-2", "Bee")
            with self.assertRaises(core.Conflict): auth.register(self.db, "c@test.dev", "password-3", "Cee")
        with mock.patch.object(core, "MAX_BUSINESSES", 1):
            with self.assertRaises(core.Conflict): business.register_business(self.db, "o@test.dev", "password-4", "Olga", "Second", "UTC")

    def test_service_and_staff_caps(self):
        owner = business.register_business(self.db, "o@test.dev", "password-4", "Olga", "Capped", "UTC")
        with mock.patch.object(core, "MAX_SERVICES", 1), mock.patch.object(core, "MAX_STAFF", 1):
            business.add_service(self.db, owner, "One", 30, 10); business.add_staff(self.db, owner, "Solo")
            with self.assertRaises(core.Conflict): business.add_service(self.db, owner, "Two", 30, 10)
            with self.assertRaises(core.Conflict): business.add_staff(self.db, owner, "Duo")

    def test_upcoming_appointment_cap_per_customer(self):
        times = ["09:00", "09:30", "10:00", "10:30", "11:00"]
        with mock.patch.object(core, "MAX_UPCOMING_PER_CUSTOMER", 3):
            for t in times[:3]: core.book(self.db, self.ann, 1, 1, f"{MON} {t}", NOW)
            with self.assertRaises(core.Conflict): core.book(self.db, self.ann, 1, 1, f"{MON} {times[3]}", NOW)

    def test_booking_window(self):
        far = "2030-06-03"   # a Monday, more than 90 days after NOW
        self.assertEqual(core.availability(self.db, 1, far, 1, NOW), [])
        with self.assertRaises(ValueError): core.book(self.db, self.ann, 1, 1, f"{far} 10:00", NOW)

    def test_names_with_control_characters_are_refused(self):
        with self.assertRaises(ValueError): auth.register(self.db, "z@test.dev", "password-9", "Bad\x00Name")
        with self.assertRaises(ValueError): business.register_business(self.db, "q@test.dev", "password-9", "Q", "Shop\nName", "UTC")


class Upgrade(unittest.TestCase):
    def test_version_3_database_gains_the_new_columns_and_keeps_data(self):
        import sqlite3
        db = os.path.join(tempfile.mkdtemp(), "v3.db")
        c = sqlite3.connect(db)
        c.executescript("CREATE TABLE account(id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL);"
                        "CREATE TABLE business(id INTEGER PRIMARY KEY, name TEXT, timezone TEXT, owner_id INTEGER, slug TEXT NOT NULL UNIQUE);"
                        "INSERT INTO account VALUES(1,'o@x.dev','h','Olga','owner'); INSERT INTO business VALUES(1,'Old Shop','UTC',1,'old-shop');"
                        "PRAGMA user_version=3;")
        c.close()
        core.init_db(db)
        conn = core.connect(db)
        self.assertEqual(conn.execute("SELECT suspended FROM business WHERE slug='old-shop'").fetchone()[0], 0)
        self.assertEqual(conn.execute("SELECT disabled FROM account WHERE id=1").fetchone()[0], 0)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], core.DB_VERSION)


if __name__ == "__main__":
    unittest.main()
