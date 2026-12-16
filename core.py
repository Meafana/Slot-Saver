"""Slot Saver core logic: scheduling rules + SQLite persistence. No web code in here."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta

STEP_MIN = 15           # slots start on this grid (minutes)
MIN_NOTICE_MIN = 30     # cannot book sooner than this
CANCEL_CUTOFF_H = 2     # customers cannot cancel closer than this
FMT = "%Y-%m-%d %H:%M"  # PROTOTYPE SHORTCUT: naive local times (move to UTC + timezone later)


class SlotTaken(Exception): pass
class CancelTooLate(Exception): pass
class NotFound(Exception): pass


SCHEMA = """
CREATE TABLE IF NOT EXISTS business(id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS service(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES business(id),
  name TEXT NOT NULL, duration_min INTEGER NOT NULL, price REAL);
CREATE TABLE IF NOT EXISTS staff(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES business(id), name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS working_hours(id INTEGER PRIMARY KEY, staff_id INTEGER NOT NULL REFERENCES staff(id),
  weekday INTEGER NOT NULL, start_min INTEGER NOT NULL, end_min INTEGER NOT NULL);  -- weekday 0=Mon; several rows per day = breaks
CREATE TABLE IF NOT EXISTS time_off(id INTEGER PRIMARY KEY, staff_id INTEGER NOT NULL REFERENCES staff(id),
  start_at TEXT NOT NULL, end_at TEXT NOT NULL, reason TEXT);
CREATE TABLE IF NOT EXISTS appointment(id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL, staff_id INTEGER NOT NULL REFERENCES staff(id),
  service_id INTEGER NOT NULL REFERENCES service(id), customer_name TEXT NOT NULL, start_at TEXT NOT NULL, end_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'booked');  -- 'booked' | 'cancelled'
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


def init_db(path):
    conn = connect(path)
    conn.executescript(SCHEMA)
    if not conn.execute("SELECT 1 FROM business").fetchone():
        conn.execute("INSERT INTO business(name) VALUES('Demo Barbershop')")
        conn.executemany("INSERT INTO service(business_id,name,duration_min,price) VALUES(1,?,?,?)",
                         [("Haircut", 30, 25), ("Beard trim", 20, 15), ("Haircut + beard", 45, 35)])
        conn.executemany("INSERT INTO staff(business_id,name) VALUES(1,?)", [("Alex",), ("Sam",), ("Jordan",)])
        for staff_id in (1, 2, 3):
            for wd in range(6):  # Mon-Sat, 09:00-12:00 and 13:00-17:00 (lunch break)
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


# ---------- database-backed rules ----------
def _m(day, ts):
    """Minutes of `day` for timestamp ts; clamps timestamps on other days."""
    if ts[:10] < day: return 0
    if ts[:10] > day: return 1440
    return int(ts[11:13]) * 60 + int(ts[14:16])


def _staff_slots(conn, staff_id, duration, day, now):
    weekday = datetime.strptime(day, "%Y-%m-%d").weekday()
    work = [(r[0], r[1]) for r in conn.execute(
        "SELECT start_min,end_min FROM working_hours WHERE staff_id=? AND weekday=?", (staff_id, weekday))]
    busy = [(_m(day, r[0]), _m(day, r[1])) for r in conn.execute(
        "SELECT start_at,end_at FROM appointment WHERE staff_id=? AND status='booked' AND start_at<? AND end_at>?",
        (staff_id, day + " 24:00", day + " 00:00"))]
    busy += [(_m(day, r[0]), _m(day, r[1])) for r in conn.execute(
        "SELECT start_at,end_at FROM time_off WHERE staff_id=? AND start_at<? AND end_at>?",
        (staff_id, day + " 24:00", day + " 00:00"))]
    earliest_dt = now + timedelta(minutes=MIN_NOTICE_MIN)
    if day < earliest_dt.strftime("%Y-%m-%d"):
        return []
    earliest = earliest_dt.hour * 60 + earliest_dt.minute if day == earliest_dt.strftime("%Y-%m-%d") else 0
    return free_slots(work, busy, duration, STEP_MIN, earliest)


def _service(conn, service_id):
    svc = conn.execute("SELECT * FROM service WHERE id=?", (service_id,)).fetchone()
    if not svc: raise NotFound("service not found")
    return svc


def _candidates(conn, svc, staff_id):
    if staff_id is None:
        return [r[0] for r in conn.execute("SELECT id FROM staff WHERE business_id=? ORDER BY id", (svc["business_id"],))]
    if not conn.execute("SELECT 1 FROM staff WHERE id=? AND business_id=?", (staff_id, svc["business_id"])).fetchone():
        raise NotFound("staff member not found")
    return [staff_id]


def notify(message):
    print(f"[EMAIL] {message}")  # prototype: real email comes later


def business_info(path):
    conn = connect(path)
    try:
        return {"name": conn.execute("SELECT name FROM business").fetchone()[0],
                "services": [dict(r) for r in conn.execute("SELECT id,name,duration_min,price FROM service ORDER BY id")],
                "staff": [dict(r) for r in conn.execute("SELECT id,name FROM staff ORDER BY id")]}
    finally:
        conn.close()


def availability(path, service_id, day, staff_id=None, now=None):
    """Free slots for a service on a day: [{'time': '10:00', 'staff_ids': [1, 2]}]."""
    now = now or datetime.now()
    datetime.strptime(day, "%Y-%m-%d")
    conn = connect(path)
    try:
        svc = _service(conn, service_id)
        by_time = {}
        for sid in _candidates(conn, svc, staff_id):
            for m in _staff_slots(conn, sid, svc["duration_min"], day, now):
                by_time.setdefault(m, []).append(sid)
        return [{"time": hm(m), "staff_ids": s} for m, s in sorted(by_time.items())]
    finally:
        conn.close()


def book(path, service_id, staff_id, start_at, customer_name, now=None):
    """Book a slot. The availability check and the insert happen in ONE write transaction,
    so two simultaneous requests for the same slot cannot both succeed."""
    now = now or datetime.now()
    start = datetime.strptime(start_at, FMT)
    name = customer_name.strip()
    if not name: raise ValueError("customer name is required")
    result = None
    with _tx(path) as conn:
        svc = _service(conn, service_id)
        for sid in _candidates(conn, svc, staff_id):  # staff_id None = "any available": first free barber
            if start.hour * 60 + start.minute in _staff_slots(conn, sid, svc["duration_min"], start_at[:10], now):
                end_at = (start + timedelta(minutes=svc["duration_min"])).strftime(FMT)
                cur = conn.execute(
                    "INSERT INTO appointment(business_id,staff_id,service_id,customer_name,start_at,end_at) VALUES(?,?,?,?,?,?)",
                    (svc["business_id"], sid, service_id, name, start_at, end_at))
                result = {"id": cur.lastrowid, "staff_id": sid, "start_at": start_at, "end_at": end_at,
                          "staff_name": conn.execute("SELECT name FROM staff WHERE id=?", (sid,)).fetchone()[0]}
                break
        if result is None:
            raise SlotTaken("that time is no longer available")
    notify(f"to {name}: booked with {result['staff_name']} at {start_at}")
    return result


def cancel(path, appt_id, by="customer", now=None):
    now = now or datetime.now()
    with _tx(path) as conn:
        a = conn.execute("SELECT * FROM appointment WHERE id=? AND status='booked'", (appt_id,)).fetchone()
        if not a: raise NotFound("appointment not found or already cancelled")
        if by == "customer" and datetime.strptime(a["start_at"], FMT) - now < timedelta(hours=CANCEL_CUTOFF_H):
            raise CancelTooLate(f"customers cannot cancel within {CANCEL_CUTOFF_H} hours of the appointment")
        conn.execute("UPDATE appointment SET status='cancelled' WHERE id=?", (appt_id,))
    notify(f"to {a['customer_name']}: appointment at {a['start_at']} was cancelled")


def add_time_off(path, staff_id, start_at, end_at, reason="Blocked"):
    """Owner blocks time. Prototype note: existing bookings inside the block are NOT cancelled."""
    if datetime.strptime(end_at, FMT) <= datetime.strptime(start_at, FMT):
        raise ValueError("end must be after start")
    with _tx(path) as conn:
        if not conn.execute("SELECT 1 FROM staff WHERE id=?", (staff_id,)).fetchone(): raise NotFound("staff member not found")
        conn.execute("INSERT INTO time_off(staff_id,start_at,end_at,reason) VALUES(?,?,?,?)", (staff_id, start_at, end_at, reason))


def day_view(path, day):
    datetime.strptime(day, "%Y-%m-%d")
    conn = connect(path)
    try:
        appts = conn.execute(
            "SELECT a.id,a.staff_id,s.name AS staff_name,v.name AS service_name,a.customer_name,a.start_at,a.end_at,a.status "
            "FROM appointment a JOIN staff s ON s.id=a.staff_id JOIN service v ON v.id=a.service_id "
            "WHERE a.start_at>=? AND a.start_at<? ORDER BY a.start_at", (day + " 00:00", day + " 24:00")).fetchall()
        off = conn.execute("SELECT staff_id,start_at,end_at,reason FROM time_off WHERE start_at<? AND end_at>?",
                           (day + " 24:00", day + " 00:00")).fetchall()
        return {"appointments": [dict(r) for r in appts], "time_off": [dict(r) for r in off]}
    finally:
        conn.close()
