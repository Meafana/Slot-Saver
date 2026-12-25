"""The waitlist. When an appointment is cancelled, the freed time is OFFERED to the first matching person in line and
held for them for a few minutes (nobody else can book it). They accept or decline; if they do nothing, the offer expires and
passes to the next person. No background job is needed: expired offers are passed on whenever the site is used."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import core
from core import FMT, UTC, Conflict, NotFound, _local, _to_utc, _tx, connect, hm

OFFER_MINUTES = 15
MAX_ACTIVE_ENTRIES = 5   # per customer


def _parse_hm(text):
    try:
        h, m = text.split(":")
        value = int(h) * 60 + int(m)
        assert len(text) == 5 and 0 <= value < 1440
        return value
    except (ValueError, AssertionError):
        raise ValueError("enter times as HH:MM")


def _utc(dt): return dt.astimezone(UTC).strftime(FMT)


# ---------- passing freed or expired time to the next person ----------
def _make_offers(conn, business_id, staff_id, lo_utc, hi_utc, now):
    """Offer the free block [lo_utc, hi_utc) of one barber to waiting people, first come first served."""
    tz = conn.execute("SELECT timezone FROM business WHERE id=?", (business_id,)).fetchone()[0]
    lo_local = _local(lo_utc, tz)
    day, lo_min = lo_local.strftime("%Y-%m-%d"), lo_local.hour * 60 + lo_local.minute
    hi_min = lo_min + int((datetime.strptime(hi_utc, FMT) - datetime.strptime(lo_utc, FMT)).total_seconds() // 60)
    entries = conn.execute(
        "SELECT w.*, v.duration_min, v.name AS service_name, a.email, s.name AS staff_name FROM waitlist w "
        "JOIN service v ON v.id=w.service_id AND v.active=1 JOIN account a ON a.id=w.customer_id AND a.disabled=0 "
        "JOIN staff s ON s.id=? WHERE w.business_id=? AND w.status='waiting' AND w.day=? AND (w.staff_id IS NULL OR w.staff_id=?) ORDER BY w.id",
        (staff_id, business_id, day, staff_id)).fetchall()
    messages = []
    for e in entries:
        declined = [x.split("@") for x in e["skipped"].split(",") if x]  # blocks this person already turned down: "staff@start/end"
        for t in core._staff_slots(conn, staff_id, e["duration_min"], day, now, tz):  # held slots already count as busy
            start_utc = _to_utc(f"{day} {hm(t)}", tz)
            end_utc = _to_utc((datetime.strptime(f"{day} {hm(t)}", FMT) + timedelta(minutes=e["duration_min"])).strftime(FMT), tz)
            turned_down = any(int(sid) == staff_id and start_utc < rng.split("/")[1] and end_utc > rng.split("/")[0] for sid, rng in declined)
            if lo_min <= t < hi_min and e["from_min"] <= t <= e["to_min"] and not turned_down:
                expires = min(now + timedelta(minutes=OFFER_MINUTES), datetime.strptime(start_utc, FMT).replace(tzinfo=UTC))
                conn.execute("UPDATE waitlist SET status='offered', offer_staff_id=?, offer_start=?, offer_end=?, offer_expires=? WHERE id=?",
                             (staff_id, start_utc, end_utc, _utc(expires), e["id"]))
                messages.append(f"to {e['email']}: a time opened up - {e['service_name']} with {e['staff_name']} on {day} at {hm(t)}. "
                                f"Accept within {OFFER_MINUTES} minutes under My appointments.")
                break
    return messages


def offer_freed(conn, appointment, now):
    """Called inside the cancel transaction for the cancelled appointment row."""
    return _make_offers(conn, appointment["business_id"], appointment["staff_id"], appointment["start_at"], appointment["end_at"], now)


def _release(conn, row, now):
    """Take a held offer away from `row` (declined or expired): back to waiting, never offered anything overlapping it again, slot goes on."""
    skipped = (row["skipped"] + "," if row["skipped"] else "") + f"{row['offer_staff_id']}@{row['offer_start']}/{row['offer_end']}"
    conn.execute("UPDATE waitlist SET status='waiting', skipped=?, offer_staff_id=NULL, offer_start=NULL, offer_end=NULL, offer_expires=NULL WHERE id=?",
                 (skipped, row["id"]))
    return _make_offers(conn, row["business_id"], row["offer_staff_id"], row["offer_start"], row["offer_end"], now)


def _process(conn, now):
    messages, now_s = [], _utc(now)
    for r in conn.execute("SELECT * FROM waitlist WHERE status='offered' AND offer_expires<=?", (now_s,)).fetchall():
        messages += _release(conn, r, now)
    for r in conn.execute("SELECT w.id,w.day,b.timezone FROM waitlist w JOIN business b ON b.id=w.business_id WHERE w.status IN ('waiting','offered')").fetchall():
        if r["day"] < now.astimezone(ZoneInfo(r["timezone"])).strftime("%Y-%m-%d"):
            conn.execute("UPDATE waitlist SET status='expired' WHERE id=?", (r["id"],))  # the day has passed
    return messages


def maintain(path, now=None):
    """Cheap check, and a write only when something has expired."""
    now = core._now(now)
    conn = connect(path)
    try:
        due = conn.execute("SELECT 1 FROM waitlist WHERE (status='offered' AND offer_expires<=?) OR (status IN ('waiting','offered') AND day<?) LIMIT 1",
                           (_utc(now), (now - timedelta(days=1)).strftime("%Y-%m-%d"))).fetchone()
    finally:
        conn.close()
    if due:
        with _tx(path) as conn:
            messages = _process(conn, now)
        for m in messages: core.notify(m)


# ---------- customer actions ----------
def join(path, account, service_id, staff_id, day, from_time, to_time, now=None):
    """Join the waitlist for a day and a range of START times. Refused while a suitable time is still free."""
    now = core._now(now)
    d = date.fromisoformat(day)
    f, t = _parse_hm(from_time), _parse_hm(to_time)
    if f > t: raise ValueError("the latest start time must not be before the earliest")
    with _tx(path) as conn:
        svc = core._service(conn, service_id)
        tz, dur = svc["timezone"], svc["duration_min"]
        today = now.astimezone(ZoneInfo(tz)).date()
        if d < today: raise ValueError("that day is in the past")
        if d > today + timedelta(days=core.MAX_ADVANCE_DAYS): raise ValueError(f"you can join the waitlist up to {core.MAX_ADVANCE_DAYS} days ahead")
        staff_ids = core._candidates(conn, svc, staff_id)
        if conn.execute("SELECT COUNT(*) FROM waitlist WHERE customer_id=? AND status IN ('waiting','offered')", (account["id"],)).fetchone()[0] >= MAX_ACTIVE_ENTRIES:
            raise Conflict(f"You can be on at most {MAX_ACTIVE_ENTRIES} waitlists at once. Leave one to join another.")
        if conn.execute("SELECT 1 FROM waitlist WHERE customer_id=? AND service_id=? AND day=? AND status IN ('waiting','offered')",
                        (account["id"], service_id, day)).fetchone():
            raise Conflict("You are already on the waitlist for this service on that day.")
        weekday = d.weekday()
        works = any(max(ws, f) <= min(t, we - dur) for sid in staff_ids for ws, we in
                    conn.execute("SELECT start_min,end_min FROM working_hours WHERE staff_id=? AND weekday=?", (sid, weekday)).fetchall())
        if not works: raise ValueError("nobody works at those times, so there is nothing to wait for")
        free = sorted({hm(m) for sid in staff_ids for m in core._staff_slots(conn, sid, dur, day, now, tz) if f <= m <= t})
        if free:
            raise Conflict("Times are still free in that range (" + ", ".join(free[:4]) + (", ..." if len(free) > 4 else "") + "). Please book one instead.")
        cur = conn.execute("INSERT INTO waitlist(business_id,customer_id,customer_name,service_id,staff_id,day,from_min,to_min,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                           (svc["business_id"], account["id"], account["name"], service_id, staff_id, day, f, t, _utc(now)))
        entry_id = cur.lastrowid
    core.notify(f"to {account['email']}: you are on the waitlist for {day} between {hm(f)} and {hm(t)}")
    return {"id": entry_id, "status": "waiting"}


def _view(conn, r, now):
    tz = r["timezone"]
    out = {"id": r["id"], "status": r["status"], "business_name": r["business_name"], "service_name": r["service_name"],
           "staff_name": r["staff_name"] or "Any barber", "day": r["day"], "from": hm(r["from_min"]), "to": hm(r["to_min"]),
           "customer_name": r["customer_name"], "offer": None,
           "position": conn.execute("SELECT COUNT(*) FROM waitlist WHERE business_id=? AND day=? AND status IN ('waiting','offered') AND id<=?",
                                    (r["business_id"], r["day"], r["id"])).fetchone()[0]}
    if r["status"] == "offered":
        left = int((datetime.strptime(r["offer_expires"], FMT).replace(tzinfo=UTC) - now).total_seconds())
        out["offer"] = {"staff_name": conn.execute("SELECT name FROM staff WHERE id=?", (r["offer_staff_id"],)).fetchone()[0],
                        "start_at": _local(r["offer_start"], tz).strftime(FMT), "end_at": _local(r["offer_end"], tz).strftime(FMT), "seconds_left": max(0, left)}
    return out


_SELECT = ("SELECT w.*, b.name AS business_name, b.timezone, v.name AS service_name, s.name AS staff_name FROM waitlist w "
           "JOIN business b ON b.id=w.business_id JOIN service v ON v.id=w.service_id LEFT JOIN staff s ON s.id=w.staff_id ")


def my_entries(path, account, now=None):
    now = core._now(now)
    maintain(path, now)
    conn = connect(path)
    try:
        rows = conn.execute(_SELECT + "WHERE w.customer_id=? AND w.status IN ('waiting','offered') ORDER BY w.day, w.id", (account["id"],)).fetchall()
        return [_view(conn, r, now) for r in rows]
    finally:
        conn.close()


def leave(path, account, entry_id, now=None):
    now = core._now(now)
    with _tx(path) as conn:
        r = conn.execute("SELECT * FROM waitlist WHERE id=? AND customer_id=? AND status IN ('waiting','offered')", (entry_id, account["id"])).fetchone()
        if not r: raise NotFound("waitlist entry not found")
        conn.execute("UPDATE waitlist SET status='cancelled' WHERE id=?", (entry_id,))
        messages = _make_offers(conn, r["business_id"], r["offer_staff_id"], r["offer_start"], r["offer_end"], now) if r["status"] == "offered" else []
    for m in messages: core.notify(m)


def respond(path, account, entry_id, accept, now=None):
    """Accept (books the held time) or decline (the next person in line gets it) a waitlist offer."""
    now = core._now(now)
    result, messages = None, []
    with _tx(path) as conn:
        messages += _process(conn, now)  # an offer that ran out of time is gone
        r = conn.execute("SELECT * FROM waitlist WHERE id=? AND customer_id=? AND status='offered' AND offer_expires>?", (entry_id, account["id"], _utc(now))).fetchone()
        if not r: raise Conflict("This offer has expired or is no longer available.")
        if accept:
            svc = core._service(conn, r["service_id"])
            local_start = _local(r["offer_start"], svc["timezone"]).strftime(FMT)
            result = core._book_in_tx(conn, account, svc, r["offer_staff_id"], local_start, now, ignore_hold=entry_id, skip_notice=True)
            conn.execute("UPDATE waitlist SET status='booked', appointment_id=? WHERE id=?", (result["id"], entry_id))
        else:
            messages += _release(conn, r, now)
    for m in messages: core.notify(m)
    if result:
        core.notify(f"to {account['email']}: booked with {result['staff_name']} at {result['start_at']} (from the waitlist)")
        return result
    return {"status": "declined"}


# ---------- shop owner ----------
def owner_list(path, account, now=None):
    now = core._now(now)
    maintain(path, now)
    conn = connect(path)
    try:
        b = core._owned_business(conn, account)
        rows = conn.execute(_SELECT + "WHERE w.business_id=? AND w.status IN ('waiting','offered') ORDER BY w.day, w.id", (b["id"],)).fetchall()
        return [_view(conn, r, now) for r in rows]
    finally:
        conn.close()
