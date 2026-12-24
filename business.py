"""Business registration and owner tools: shop setup (services, staff, weekly hours) and the upcoming-appointments list."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import auth
import core
from core import FMT, Conflict, NotFound, _local, _owned_business, _tx, clean_text, connect, slugify

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def register_business(path, email, password, name, business_name, tz):
    business_name = clean_text(business_name, "business name")
    try:
        ZoneInfo(tz)
    except (KeyError, ValueError):
        raise ValueError("unknown timezone (use a name like Europe/London)")
    account = auth.register(path, email, password, name, role="owner")
    with _tx(path) as conn:
        if conn.execute("SELECT COUNT(*) FROM business").fetchone()[0] >= core.MAX_BUSINESSES:
            raise Conflict("This demo has reached its shop limit. Please try again later.")
        base, n, slug = slugify(business_name), 1, slugify(business_name)
        while conn.execute("SELECT 1 FROM business WHERE slug=?", (slug,)).fetchone():
            n += 1; slug = f"{base}-{n}"
        conn.execute("INSERT INTO business(name,timezone,owner_id,slug) VALUES(?,?,?,?)", (business_name, tz, account["id"], slug))
    return account


def owner_slug(path, account):
    if account["role"] != "owner": return None
    conn = connect(path)
    try:
        b = conn.execute("SELECT slug FROM business WHERE owner_id=?", (account["id"],)).fetchone()
        return b["slug"] if b else None
    finally:
        conn.close()


def add_service(path, account, name, duration_min, price):
    name = clean_text(name, "service name", 60)
    if not 5 <= duration_min <= 480: raise ValueError("duration must be between 5 and 480 minutes")
    if not 0 <= price <= 100000: raise ValueError("price must be between 0 and 100000")
    with _tx(path) as conn:
        b = _owned_business(conn, account)
        if conn.execute("SELECT COUNT(*) FROM service WHERE business_id=? AND active=1", (b["id"],)).fetchone()[0] >= core.MAX_SERVICES:
            raise Conflict(f"A shop can have at most {core.MAX_SERVICES} services.")
        conn.execute("INSERT INTO service(business_id,name,duration_min,price) VALUES(?,?,?,?)", (b["id"], name, duration_min, price))


def add_staff(path, account, name):
    name = clean_text(name, "staff name", 60)
    with _tx(path) as conn:
        b = _owned_business(conn, account)
        if conn.execute("SELECT COUNT(*) FROM staff WHERE business_id=? AND active=1", (b["id"],)).fetchone()[0] >= core.MAX_STAFF:
            raise Conflict(f"A shop can have at most {core.MAX_STAFF} staff members.")
        conn.execute("INSERT INTO staff(business_id,name) VALUES(?,?)", (b["id"], name))


def _deactivate(path, account, table, row_id):
    with _tx(path) as conn:
        cur = conn.execute(f"UPDATE {table} SET active=0 WHERE id=? AND business_id=? AND active=1", (row_id, _owned_business(conn, account)["id"]))
        if cur.rowcount == 0: raise NotFound(f"{table} not found")


def remove_service(path, account, service_id): _deactivate(path, account, "service", service_id)
def remove_staff(path, account, staff_id): _deactivate(path, account, "staff", staff_id)


def parse_ranges(text):
    """'09:00-12:00, 13:00-17:00' -> [(540, 720), (780, 1020)]; empty text = closed."""
    out = []
    for part in filter(None, (p.strip() for p in text.split(","))):
        try:
            a, b = part.split("-")
            s, e = [int(x[:2]) * 60 + int(x[3:5]) for x in (a.strip(), b.strip())]
            assert len(a.strip()) == len(b.strip()) == 5 and a.strip()[2] == ":" and b.strip()[2] == ":"
        except (ValueError, AssertionError):
            raise ValueError(f"cannot read hours '{part}' (use HH:MM-HH:MM)")
        if not 0 <= s < e <= 1440: raise ValueError(f"'{part}': the end must be after the start, within one day")
        out.append((s, e))
    out.sort()
    if any(out[i][1] > out[i + 1][0] for i in range(len(out) - 1)): raise ValueError("hours overlap")
    return out


def _own_staff(conn, account, staff_id):
    b = _owned_business(conn, account)
    if not conn.execute("SELECT 1 FROM staff WHERE id=? AND business_id=? AND active=1", (staff_id, b["id"])).fetchone():
        raise NotFound("staff member not found")


def get_hours(path, account, staff_id):
    conn = connect(path)
    try:
        _own_staff(conn, account, staff_id)
        h = {d: [] for d in range(7)}
        for r in conn.execute("SELECT weekday,start_min,end_min FROM working_hours WHERE staff_id=? ORDER BY weekday,start_min", (staff_id,)):
            h[r[0]].append(f"{r[1] // 60:02d}:{r[1] % 60:02d}-{r[2] // 60:02d}:{r[2] % 60:02d}")
        return [", ".join(h[d]) for d in range(7)]
    finally:
        conn.close()


def set_hours(path, account, staff_id, hours):
    """hours = 7 strings (Mon..Sun). Changes availability only; existing bookings are untouched."""
    if len(hours) != 7: raise ValueError("expected 7 days")
    parsed = [parse_ranges(t) for t in hours]
    with _tx(path) as conn:
        _own_staff(conn, account, staff_id)
        conn.execute("DELETE FROM working_hours WHERE staff_id=?", (staff_id,))
        conn.executemany("INSERT INTO working_hours(staff_id,weekday,start_min,end_min) VALUES(?,?,?,?)",
                         [(staff_id, d, s, e) for d, ranges in enumerate(parsed) for s, e in ranges])


def upcoming(path, account, now=None, limit=100):
    """All future booked appointments of the owner's business, soonest first, in shop-local time."""
    now = (now or datetime.now(timezone.utc)).strftime(FMT)
    conn = connect(path)
    try:
        b = _owned_business(conn, account)
        rows = conn.execute(
            "SELECT a.id,a.start_at,a.end_at,a.customer_name,s.name AS staff_name,v.name AS service_name FROM appointment a "
            "JOIN staff s ON s.id=a.staff_id JOIN service v ON v.id=a.service_id "
            "WHERE a.business_id=? AND a.status='booked' AND a.end_at>? ORDER BY a.start_at LIMIT ?", (b["id"], now, limit)).fetchall()
        return [{**dict(r), "start_at": _local(r["start_at"], b["timezone"]).strftime(FMT),
                 "end_at": _local(r["end_at"], b["timezone"]).strftime(FMT)} for r in rows]
    finally:
        conn.close()
