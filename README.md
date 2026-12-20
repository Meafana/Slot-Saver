# Slot Saver – Core Logic Prototype

A student-driven appointment scheduling application built with Python, FastAPI, and SQLite. Runs locally and opens in your browser.

## Run on Windows

```bash
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

The browser opens at http://127.0.0.1:8000 (stop the server with Ctrl+C).

Delete `scheduler.db` to reset the demo data. **Delete it after updating from the first version too:** the database layout changed.

API documentation (auto-generated): http://127.0.0.1:8000/docs

### Choosing the demo shop's timezone

Times are stored in UTC and shown in the shop's timezone (default `UTC`). To use your own, set it before the first run
(then delete `scheduler.db` if it already exists):

```bash
set SLOT_SAVER_TZ=Europe/London
python main.py
```

### Demo accounts

- Owner: `owner@demo.test` / `owner-demo-1` (demo only; remove before any real deployment)
- Customers: create an account from the **Sign in** button.

## Run the Tests

No additional installation needed:

```bash
python -m unittest -v
```

## Features

- Availability engine: working hours, breaks, service durations, time off, and a minimum booking notice
- Double-booking protection: check and insert happen in one database transaction (tested with 12 simultaneous requests)
- "Any available" barber assignment
- Accounts: registration, sign-in/out, scrypt-hashed passwords, server-side sessions in an HttpOnly cookie
- Roles: customers book and manage their own appointments; owners see the calendar, block time, and cancel any booking
- Cancellation rule: customers cannot cancel within 2 hours of the appointment; owners can at any time
- Times stored in UTC, calculated and displayed in the business timezone

## Project Structure

- `core.py` – Scheduling rules, time handling, and database code.
- `auth.py` – Accounts, password hashing, and sessions.
- `main.py` – FastAPI endpoints and web server.
- `static/index.html` – Customer, "My appointments", and owner interfaces.
- `test_core.py` – Tests for scheduling, access control, accounts, and timezones.

## Prototype Limitations

- One business only (the seeded demo shop); services, staff, and hours are set in code, not in the UI.
- Emails are printed to the console.
- No sign-in rate limiting, password reset, or email verification yet; the cookie is not marked `secure` (HTTP only, local use).
- Daylight-saving transition hours (nonexistent or repeated local times) are not handled specially.
- Blocking time does not cancel existing bookings.
- SQLite is used; PostgreSQL is planned for a later stage.
- No waitlist functionality yet.
