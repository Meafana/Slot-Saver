"""Create the "Sharp & Co Barbershop" demo data in one command: owner, shop, services, staff, working hours and two customers.

Usage (from the project folder, with the virtual environment active):
    python seed_demo.py                       # creates scheduler.db if it is missing, then adds the demo shop
    python seed_demo.py --tz Europe/London    # choose the shop's timezone (default: SLOT_SAVER_TZ, else UTC)
    python seed_demo.py --bookings            # also add three sample appointments so the calendar is not empty
Run it while the server is stopped or running; it is safe to run twice (it skips what already exists).

FOR LOCAL TESTING ONLY: it creates accounts with passwords that are written in this file. Do not run it on a public server
(or pass --owner-password with a private value and delete the customer accounts afterwards).
"""
import argparse
import os
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import auth
import business
import core

OWNER = {"email": "marcus@sharpco.test", "password": "Barber-Test-1", "name": "Marcus Webb"}  # local demo login
SHOP = "Sharp & Co Barbershop"
SERVICES = [("Classic Haircut", 30, 25), ("Beard Trim", 20, 15), ("Haircut + Beard", 45, 35), ("Kids Cut", 20, 15), ("Hot Towel Shave", 40, 30)]
# Working hours Mon..Sun; an empty string means closed
STAFF = {
    "Leo Martin": ["09:00-12:00, 13:00-17:00", "09:00-12:00, 13:00-17:00", "", "09:00-12:00, 13:00-17:00", "09:00-12:00, 13:00-17:00", "10:00-15:00", ""],
    "Nina Duarte": ["10:00-18:00", "10:00-18:00", "10:00-18:00", "10:00-14:00, 15:00-19:00", "10:00-14:00, 15:00-19:00", "09:00-13:00", ""],
    "Omar Haddad": ["09:00-13:00", "09:00-13:00", "13:00-20:00", "13:00-20:00", "13:00-20:00", "", ""],
}
CUSTOMERS = [("Ava Thompson", "ava@customer.test", "Customer-Test-1"), ("Ben Carter", "ben@customer.test", "Customer-Test-2")]


def next_weekday(weekday, min_days=2):
    d = datetime.now().date() + timedelta(days=min_days)
    while d.weekday() != weekday:
        d += timedelta(days=1)
    return d.isoformat()


def add_sample_bookings(db, info):
    svc = {s["name"]: s["id"] for s in info["services"]}
    staff = {s["name"]: s["id"] for s in info["staff"]}
    ava, ben = (auth.login(db, c[1], c[2]) for c in CUSTOMERS)
    plan = [(ava, "Classic Haircut", "Leo Martin", next_weekday(1), "10:00"),
            (ben, "Haircut + Beard", "Nina Duarte", next_weekday(1), "11:00"),
            (ava, "Beard Trim", None, next_weekday(3), "14:00")]
    for account, service, barber, day, time in plan:
        try:
            core.book(db, account, svc[service], staff.get(barber), f"{day} {time}")
        except core.SlotTaken:
            print(f"  (slot {day} {time} was already taken, skipped)")


def main():
    parser = argparse.ArgumentParser(description="Create the Sharp & Co demo data.")
    parser.add_argument("--tz", default=os.environ.get("SLOT_SAVER_TZ", "UTC"), help="shop timezone, e.g. Europe/London")
    parser.add_argument("--db", default=str(Path(__file__).parent / "scheduler.db"), help="database file (default: scheduler.db next to this script)")
    parser.add_argument("--owner-password", default=OWNER["password"], help="password for the demo shop owner (default: the one in this file)")
    parser.add_argument("--bookings", action="store_true", help="also add three sample appointments")
    args = parser.parse_args()
    try:
        ZoneInfo(args.tz)
    except (KeyError, ValueError):
        sys.exit(f"Unknown timezone '{args.tz}'. Use a name like Europe/London or America/Chicago.")

    core.init_db(args.db, args.tz)  # creates the database (and the built-in demo shop) if it does not exist yet
    conn = core.connect(args.db)
    exists = conn.execute("SELECT 1 FROM account WHERE email=?", (OWNER["email"],)).fetchone()
    conn.close()
    if exists:
        print(f"The demo owner {OWNER['email']} already exists - nothing to do. Delete scheduler.db to start fresh.")
        return

    owner = business.register_business(args.db, OWNER["email"], args.owner_password, OWNER["name"], SHOP, args.tz)
    for name, minutes, price in SERVICES:
        business.add_service(args.db, owner, name, minutes, price)
    for name in STAFF:
        business.add_staff(args.db, owner, name)
    slug = business.owner_slug(args.db, owner)
    info = core.business_info(args.db, slug)
    for member in info["staff"]:
        business.set_hours(args.db, owner, member["id"], STAFF[member["name"]])
    for name, email, password in CUSTOMERS:
        try:
            auth.register(args.db, email, password, name)
        except core.Conflict:
            pass
    if args.bookings:
        add_sample_bookings(args.db, info)

    print(f"Done. Shop: {SHOP} (timezone {args.tz})")
    print(f"  Booking link : http://127.0.0.1:8000/b/{slug}")
    print(f"  Owner login  : {OWNER['email']} / {args.owner_password}")
    for _, email, password in CUSTOMERS:
        print(f"  Customer     : {email} / {password}")


if __name__ == "__main__":
    main()
