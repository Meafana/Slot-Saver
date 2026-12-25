"""Slot Saver core logic: scheduling rules, time handling and persistence (SQLite). No web code in here."""
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

STEP_MIN = 15           # slots start on this grid (minutes)
MIN_NOTICE_MIN = 30     # cannot book sooner than this
CANCEL_CUTOFF_H = 2     # customers cannot cancel closer than this
FMT = "%Y-%m-%d %H:%M"
UTC = timezone.utc
DB_VERSION = 5

# Limits that keep a public demo from being flooded or abused
MAX_ACCOUNTS = 2000
MAX_BUSINESSES = 300
MAX_SERVICES = 30        # per shop
MAX_STAFF = 20           # per shop
MAX_UPCOMING_PER_CUSTOMER = 10
MAX_ADVANCE_DAYS = 90    # how far ahead appointments can be booked

# Times are STORED in UTC ("YYYY-MM-DD HH:MM"). The API speaks the business's local time.


class SlotTaken(Exception): pass
class CancelTooLate(Exception): pass
class NotFound(Exception): pass
class Forbidden(Exception): pass
class Unauthorized(Exception): pass
class Conflict(Exception): pass


class TooManyRequests(Exception):
    def __init__(self, message, retry_after=60):
        super().__init__(message)
        self.retry_after = retry_after


def clean_text(value, label, max_len=80):
    """Trim, require non-empty, and refuse control characters or over-long text."""
    value = (value or "").strip()
    if not value: raise ValueError(f"{label} is required")
    if len(value) > max_len: raise ValueError(f"{label} must be at most {max_len} characters")
    if any(ord(c) < 32 or ord(c) == 127 for c in value): raise ValueError(f"{label} contains characters that are not allowed")
    return value


SCHEMA = """
CREATE TABLE IF NOT EXISTS account(id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
  name TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('customer','owner')), disabled INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS admin_user(id INTEGER PRIMARY KEY CHECK(id=1), username TEXT NOT NULL, password_hash TEXT NOT NULL);  -- the single site admin
CREATE TABLE IF NOT EXISTS admin_session(token_hash TEXT PRIMARY KEY, expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS waitlist(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES business(id),
  customer_id INTEGER NOT NULL REFERENCES account(id), customer_name TEXT NOT NULL, service_id INTEGER NOT NULL REFERENCES service(id),
  staff_id INTEGER REFERENCES staff(id),            -- NULL = any barber
  day TEXT NOT NULL, from_min INTEGER NOT NULL, to_min INTEGER NOT NULL,  -- local date and the earliest/latest START time wanted
  status TEXT NOT NULL DEFAULT 'waiting' CHECK(status IN ('waiting','offered','booked','cancelled','expired')),
  created_at TEXT NOT NULL,
  offer_staff_id INTEGER REFERENCES staff(id), offer_start TEXT, offer_end TEXT, offer_expires TEXT,  -- the held slot (UTC) while status='offered'
  skipped TEXT NOT NULL DEFAULT '',                  -- blocks this person declined or let expire: "staff@start/end,..."
  appointment_id INTEGER REFERENCES appointment(id));
CREATE TABLE IF NOT EXISTS session(token_hash TEXT PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES account(id), expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS business(id INTEGER PRIMARY KEY, name TEXT NOT NULL, timezone TEXT NOT NULL,
  owner_id INTEGER NOT NULL REFERENCES account(id), slug TEXT NOT NULL UNIQUE,
  suspended INTEGER NOT NULL DEFAULT 0);  -- slug = the shop's booking link /b/<slug>; suspended = hidden by the site admin
CREATE TABLE IF NOT EXISTS service(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES business(id),
  name TEXT NOT NULL, duration_min INTEGER NOT NULL, price REAL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS staff(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES business(id), name TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1);  -- 'removed' services/staff are only deactivated so old appointments keep their history
CREATE TABLE IF NOT EXISTS working_hours(id INTEGER PRIMARY KEY, staff_id INTEGER NOT NULL REFERENCES staff(id),
  weekday INTEGER NOT NULL, start_min INTEGER NOT NULL, end_min INTEGER NOT NULL);  -- LOCAL minutes; weekday 0=Mon; extra rows = breaks
CREATE TABLE IF NOT EXISTS time_off(id INTEGER PRIMARY KEY, staff_id INTEGER NOT NULL REFERENCES staff(id),
  start_at TEXT NOT NULL, end_at TEXT NOT NULL, reason TEXT);  -- UTC
CREATE TABLE IF NOT EXISTS appointment(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL, staff_id INTEGER NOT NULL REFERENCES staff(id),
  service_id INTEGER NOT NULL REFERENCES service(id), customer_id INTEGER NOT NULL REFERENCES account(id), customer_name TEXT NOT NULL,
  start_at TEXT NOT NULL, end_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'booked');  -- UTC; 'booked' | 'cancelled'
"""


def connect(path):
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)  # we manage transactions ourselves
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def _tx(path):
    """Write transaction. BEGIN IMMEDIATE takes the write lock up front, so concurrent bookings queue here."""
    conn = connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def slugify(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "shop"


def _add_column(conn, table, column, ddl):
    if column not in [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def _upgrade(conn):
    """Bring a database made by an older version up to date without losing data."""
    for table, column, ddl in (("business", "slug", "TEXT"), ("business", "suspended", "INTEGER NOT NULL DEFAULT 0"),
                               ("service", "active", "INTEGER NOT NULL DEFAULT 1"), ("staff", "active", "INTEGER NOT NULL DEFAULT 1"),
                               ("account", "disabled", "INTEGER NOT NULL DEFAULT 0")):
        _add_column(conn, table, column, ddl)
    for b in conn.execute("SELECT id,name FROM business WHERE slug IS NULL").fetchall():
        conn.execute("UPDATE business SET slug=? WHERE id=?", (slugify(b["name"]) + ("" if b["id"] == 1 else f"-{b['id']}"), b["id"]))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS business_slug ON business(slug)")


def init_db(path, tz="UTC", demo_owner_password=None):
    """Create or upgrade the database. The built-in demo shop's owner gets a random password nobody knows
    unless demo_owner_password is given, so a public server never ships a known login."""
    import auth  # local import: auth builds on core
    ZoneInfo(tz)  # fail early on an unknown timezone name
    conn = connect(path)
    existing = conn.execute("SELECT 1 FROM sqlite_master WHERE name='business'").fetchone()
    if existing and conn.execute("PRAGMA user_version").fetchone()[0] not in (2, 3, 4, DB_VERSION):
        conn.close()
        raise RuntimeError("scheduler.db was made by an incompatible version. Delete it and start again.")
    conn.executescript(SCHEMA)  # creates anything that is missing
    if existing:
        _upgrade(conn)
    conn.execute(f"PRAGMA user_version={DB_VERSION}")
    if not conn.execute("SELECT 1 FROM business").fetchone():
        password = demo_owner_password or secrets.token_urlsafe(24)
        owner = conn.execute("INSERT INTO account(email,password_hash,name,role) VALUES(?,?,?,'owner')",
                             (auth.DEMO_OWNER_EMAIL, auth.hash_password(password), "Demo Owner")).lastrowid
        conn.execute("INSERT INTO business(name,timezone,owner_id,slug) VALUES('Demo Barbershop',?,?,'demo-barbershop')", (tz, owner))
        conn.executemany("INSERT INTO service(business_id,name,duration_min,price) VALUES(1,?,?,?)",
                         [("Haircut", 30, 25), ("Beard trim", 20, 15), ("Haircut + beard", 45, 35)])
        conn.executemany("INSERT INTO staff(business_id,name) VALUES(1,?)", [("Alex",), ("Sam",), ("Jordan",)])
        for staff_id in (1, 2, 3):
            for wd in range(6):  # Mon-Sat, 09:00-12:00 and 13:00-17:00 local (lunch break)
                if staff_id == 3 and wd == 2:
                    continue     # Jordan does not work Wednesdays
                conn.executemany("INSERT INTO working_hours(staff_id,weekday,start_min,end_min) VALUES(?,?,?,?)",
                                 [(staff_id, wd, 540, 720), (staff_id, wd, 780, 1020)])
    conn.close()


# ---------- pure rules (no database) ----------
def hm(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def free_slots(work, busy, duration, step=STEP_MIN, earliest=0):
    """Start times (minutes of day) where `duration` fits inside a working interval and overlaps nothing busy."""
    out = []
    for ws, we in work:
        t = max(ws, earliest)
        t = -(-t // step) * step  # round up to the slot grid
        while t + duration <= we:
            if all(t + duration <= bs or t >= be for bs, be in busy):
                out.append(t)
            t += step
    return out


# ---------- time helpers ----------
def _now(now):
    return now or datetime.now(UTC)  # `now` must be timezone-aware


def _to_utc(local_str, tz):
    return datetime.strptime(local_str, FMT).replace(tzinfo=ZoneInfo(tz)).astimezone(UTC).strftime(FMT)


def _local(utc_str, tz):
    return datetime.strptime(utc_str, FMT).replace(tzinfo=UTC).astimezone(ZoneInfo(tz))


def _day_bounds_utc(day, tz):
    d0 = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=ZoneInfo(tz))
    return d0, [x.astimezone(UTC).strftime(FMT) for x in (d0, d0 + timedelta(days=1))]


# ---------- database-backed rules ----------
def _staff_slots(conn, staff_id, duration, day, now, tz, ignore_hold=None, skip_notice=False):
    """Free start times (minutes) for one barber. Slots held by a live waitlist offer count as busy,
    except the offer `ignore_hold` (so its owner can accept it)."""
    d0, (lo, hi) = _day_bounds_utc(day, tz)
    base = d0.replace(tzinfo=None)

    def mins(ts):  # minutes since local midnight of `day`, clamped to the day
        return max(0, min(1440, int((_local(ts, tz).replace(tzinfo=None) - base).total_seconds() // 60)))

    work = [(r[0], r[1]) for r in conn.execute(
        "SELECT start_min,end_min FROM working_hours WHERE staff_id=? AND weekday=?", (staff_id, d0.weekday()))]
    busy = []
    for table, extra in (("appointment", " AND status='booked'"), ("time_off", "")):
        busy += [(mins(r[0]), mins(r[1])) for r in conn.execute(
            f"SELECT start_at,end_at FROM {table} WHERE staff_id=?{extra} AND start_at<? AND end_at>?", (staff_id, hi, lo))]
    busy += [(mins(r[0]), mins(r[1])) for r in conn.execute(
        "SELECT offer_start,offer_end FROM waitlist WHERE offer_staff_id=? AND status='offered' AND offer_expires>? AND offer_start<? AND offer_end>? AND id IS NOT ?",
        (staff_id, now.astimezone(UTC).strftime(FMT), hi, lo, ignore_hold))]
    cut = (now + timedelta(minutes=0 if skip_notice else MIN_NOTICE_MIN)).astimezone(ZoneInfo(tz))
    if day < cut.strftime("%Y-%m-%d") or d0.date() > cut.date() + timedelta(days=MAX_ADVANCE_DAYS):
        return []
    earliest = cut.hour * 60 + cut.minute if day == cut.strftime("%Y-%m-%d") else 0
    return free_slots(work, busy, duration, STEP_MIN, earliest)


def _service(conn, service_id):
    svc = conn.execute("SELECT v.*, b.timezone FROM service v JOIN business b ON b.id=v.business_id WHERE v.id=? AND v.active=1 AND b.suspended=0",
                       (service_id,)).fetchone()
    if not svc: raise NotFound("service not found")
    return svc


def _candidates(conn, svc, staff_id):
    if staff_id is None:
        return [r[0] for r in conn.execute("SELECT id FROM staff WHERE business_id=? AND active=1 ORDER BY id", (svc["business_id"],))]
    if not conn.execute("SELECT 1 FROM staff WHERE id=? AND business_id=? AND active=1", (staff_id, svc["business_id"])).fetchone():
        raise NotFound("staff member not found")
    return [staff_id]


def _owned_business(conn, account):
    b = conn.execute("SELECT * FROM business WHERE owner_id=?", (account["id"],)).fetchone()
    if not b: raise Forbidden("this action is for business owners")
    return b


def notify(message):
    print(f"[EMAIL] {message}")  # prototype: real email comes later


def business_info(path, slug, viewer_id=None):
    """Public shop details. A shop hidden by the admin is only visible to its own owner."""
    conn = connect(path)
    try:
        b = conn.execute("SELECT id,name,timezone,slug,owner_id,suspended FROM business WHERE slug=?", (slug,)).fetchone()
        if not b or (b["suspended"] and b["owner_id"] != viewer_id): raise NotFound("shop not found")
        q = "SELECT id,name%s FROM %s WHERE business_id=? AND active=1 ORDER BY id"
        return {"name": b["name"], "slug": b["slug"], "timezone": b["timezone"], "suspended": bool(b["suspended"]),
                "services": [dict(r) for r in conn.execute(q % (",duration_min,price", "service"), (b["id"],))],
                "staff": [dict(r) for r in conn.execute(q % ("", "staff"), (b["id"],))]}
    finally:
        conn.close()


def list_businesses(path):
    conn = connect(path)
    try:
        return [dict(r) for r in conn.execute("SELECT name,slug FROM business WHERE suspended=0 ORDER BY name")]
    finally:
        conn.close()


def availability(path, service_id, day, staff_id=None, now=None):
    """Free slots for a service on a LOCAL day: [{'time': '10:00', 'staff_ids': [1, 2]}]."""
    now = _now(now)
    datetime.strptime(day, "%Y-%m-%d")
    import waitlist
    waitlist.maintain(path, now)  # expired waitlist offers pass to the next person (no background job needed)
    conn = connect(path)
    try:
        svc = _service(conn, service_id)
        by_time = {}
        for sid in _candidates(conn, svc, staff_id):
            for m in _staff_slots(conn, sid, svc["duration_min"], day, now, svc["timezone"]):
                by_time.setdefault(m, []).append(sid)
        return [{"time": hm(m), "staff_ids": s} for m, s in sorted(by_time.items())]
    finally:
        conn.close()


def _book_in_tx(conn, account, svc, staff_id, start_at, now, ignore_hold=None, skip_notice=False):
    """Check the rules and insert the appointment inside a write transaction the caller already holds."""
    tz = svc["timezone"]
    start_naive = datetime.strptime(start_at, FMT)
    if start_naive.date() > now.astimezone(ZoneInfo(tz)).date() + timedelta(days=MAX_ADVANCE_DAYS):
        raise ValueError(f"You can book up to {MAX_ADVANCE_DAYS} days ahead.")
    upcoming = conn.execute("SELECT COUNT(*) FROM appointment WHERE customer_id=? AND status='booked' AND end_at>?",
                            (account["id"], now.astimezone(UTC).strftime(FMT))).fetchone()[0]
    if upcoming >= MAX_UPCOMING_PER_CUSTOMER:
        raise Conflict(f"You already have {MAX_UPCOMING_PER_CUSTOMER} upcoming appointments. Cancel one to book another.")
    for sid in _candidates(conn, svc, staff_id):  # staff_id None = "any available": first free barber
        if start_naive.hour * 60 + start_naive.minute in _staff_slots(conn, sid, svc["duration_min"], start_at[:10], now, tz, ignore_hold, skip_notice):
            end_local = (start_naive + timedelta(minutes=svc["duration_min"])).strftime(FMT)
            cur = conn.execute(
                "INSERT INTO appointment(business_id,staff_id,service_id,customer_id,customer_name,start_at,end_at) VALUES(?,?,?,?,?,?,?)",
                (svc["business_id"], sid, svc["id"], account["id"], account["name"], _to_utc(start_at, tz), _to_utc(end_local, tz)))
            return {"id": cur.lastrowid, "staff_id": sid, "start_at": start_at, "end_at": end_local,
                    "staff_name": conn.execute("SELECT name FROM staff WHERE id=?", (sid,)).fetchone()[0]}
    raise SlotTaken("that time is no longer available")


def book(path, account, service_id, staff_id, start_at, now=None):
    """Book a slot (start_at = local business time). The availability check and the insert happen in ONE
    write transaction, so two simultaneous requests for the same slot cannot both succeed."""
    now = _now(now)
    datetime.strptime(start_at, FMT)
    with _tx(path) as conn:
        result = _book_in_tx(conn, account, _service(conn, service_id), staff_id, start_at, now)
    notify(f"to {account['email']}: booked with {result['staff_name']} at {start_at}")
    return result


def cancel(path, account, appt_id, now=None):
    """The customer who booked it (2-hour cutoff) or the owner of the business (any time) can cancel."""
    now = _now(now)
    with _tx(path) as conn:
        a = conn.execute("SELECT a.*, b.owner_id, b.timezone FROM appointment a JOIN business b ON b.id=a.business_id "
                         "WHERE a.id=? AND a.status='booked'", (appt_id,)).fetchone()
        is_owner = a is not None and a["owner_id"] == account["id"]
        if not a or not (is_owner or a["customer_id"] == account["id"]):
            raise NotFound("appointment not found")  # same answer for 'not yours' so ids cannot be probed
        start = datetime.strptime(a["start_at"], FMT).replace(tzinfo=UTC)
        if not is_owner and start - now < timedelta(hours=CANCEL_CUTOFF_H):
            raise CancelTooLate(f"you cannot cancel within {CANCEL_CUTOFF_H} hours of the appointment")
        conn.execute("UPDATE appointment SET status='cancelled' WHERE id=?", (appt_id,))
        import waitlist  # local import: waitlist builds on core
        offers = waitlist.offer_freed(conn, a, now)  # the freed time goes to the first matching person on the waitlist
    for message in offers:
        notify(message)
    notify(f"appointment of {a['customer_name']} at {_local(a['start_at'], a['timezone']).strftime(FMT)} was cancelled")


def my_appointments(path, account):
    conn = connect(path)
    try:
        rows = conn.execute("SELECT a.id,a.start_at,a.end_at,a.status,s.name AS staff_name,v.name AS service_name,b.name AS business_name,b.timezone "
                            "FROM appointment a JOIN staff s ON s.id=a.staff_id JOIN service v ON v.id=a.service_id "
                            "JOIN business b ON b.id=a.business_id WHERE a.customer_id=? ORDER BY a.start_at", (account["id"],)).fetchall()
        return [{**{k: r[k] for k in ("id", "status", "staff_name", "service_name", "business_name")},
                 "start_at": _local(r["start_at"], r["timezone"]).strftime(FMT),
                 "end_at": _local(r["end_at"], r["timezone"]).strftime(FMT)} for r in rows]
    finally:
        conn.close()


def add_time_off(path, account, staff_id, start_at, end_at, reason="Blocked"):
    """Owner blocks time (local business time). Prototype note: bookings inside the block are NOT cancelled."""
    if datetime.strptime(end_at, FMT) <= datetime.strptime(start_at, FMT):
        raise ValueError("end must be after start")
    reason = clean_text(reason or "Blocked", "reason", 60)
    with _tx(path) as conn:
        b = _owned_business(conn, account)
        if not conn.execute("SELECT 1 FROM staff WHERE id=? AND business_id=?", (staff_id, b["id"])).fetchone():
            raise NotFound("staff member not found")
        conn.execute("INSERT INTO time_off(staff_id,start_at,end_at,reason) VALUES(?,?,?,?)",
                     (staff_id, _to_utc(start_at, b["timezone"]), _to_utc(end_at, b["timezone"]), reason))


def day_view(path, account, day):
    """Owner calendar for one local day."""
    conn = connect(path)
    try:
        b = _owned_business(conn, account)
        tz = b["timezone"]
        _, (lo, hi) = _day_bounds_utc(day, tz)
        loc = lambda ts: _local(ts, tz).strftime(FMT)
        appts = conn.execute(
            "SELECT a.id,a.staff_id,s.name AS staff_name,v.name AS service_name,a.customer_name,a.start_at,a.end_at,a.status "
            "FROM appointment a JOIN staff s ON s.id=a.staff_id JOIN service v ON v.id=a.service_id "
            "WHERE a.business_id=? AND a.start_at<? AND a.end_at>? ORDER BY a.start_at", (b["id"], hi, lo)).fetchall()
        off = conn.execute("SELECT o.staff_id,o.start_at,o.end_at,o.reason FROM time_off o JOIN staff s ON s.id=o.staff_id "
                           "WHERE s.business_id=? AND o.start_at<? AND o.end_at>?", (b["id"], hi, lo)).fetchall()
        holds = conn.execute("SELECT w.offer_staff_id AS staff_id,w.offer_start AS start_at,w.offer_end AS end_at,w.customer_name FROM waitlist w "
                             "WHERE w.business_id=? AND w.status='offered' AND w.offer_expires>? AND w.offer_start<? AND w.offer_end>?",
                             (b["id"], datetime.now(UTC).strftime(FMT), hi, lo)).fetchall()
        return {"holds": [{**dict(r), "start_at": loc(r["start_at"]), "end_at": loc(r["end_at"])} for r in holds],
                "appointments": [{**dict(r), "start_at": loc(r["start_at"]), "end_at": loc(r["end_at"])} for r in appts],
                "time_off": [{**dict(r), "start_at": loc(r["start_at"]), "end_at": loc(r["end_at"])} for r in off]}
    finally:
        conn.close()
