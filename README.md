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

Delete `scheduler.db` to reset the demo data. A database from the previous version (v0.2) is upgraded automatically and keeps its data.

API documentation (auto-generated): http://127.0.0.1:8000/docs

### Choosing the demo shop's timezone

Times are stored in UTC and shown in the shop's timezone. New shops choose their own timezone when they register. For the seeded demo shop
(default `UTC`), set it before the first run (then delete `scheduler.db` if it already exists):

```bash
set SLOT_SAVER_TZ=Europe/London
python main.py
```

### Demo accounts

- Owner: `owner@demo.test` / `owner-demo-1` (demo only; remove before any real deployment)
- Customers: create an account from the **Sign in** button.
- Shop owners: use **Register your business** to create your own shop, then open **Shop setup** to add services, staff and working hours.
- Every shop has its own booking link: `http://127.0.0.1:8000/b/<shop-name>` (the demo shop is `/b/demo-barbershop`).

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
- Multiple independent businesses: owner registration, a booking link per shop, and a shop list on the home page
- Shop setup for owners: add/remove services and staff, and edit each person's weekly working hours
- Owner calendar: a time-grid day view per staff member with day navigation, an "Upcoming" list across all days, appointment details, and block time
- Redesigned interface (v0.4): clean responsive layout, shop search, step-by-step booking with a date strip and a live summary, confirmation dialogs and notifications
- Navigation without reloads: every screen has its own address (`/`, `/b/<shop>`, `/signin`, `/register`, `/appointments`, `/calendar`, `/setup`), so the browser's Back and Forward buttons work, a visible "All shops" link returns to the shop list, and signing in sends you back to where you were

## Project Structure

- `core.py` – Scheduling rules, time handling, and database code.
- `auth.py` – Accounts, password hashing, and sessions.
- `business.py` – Business registration, shop setup (services, staff, hours), and the owner's upcoming list.
- `main.py` – FastAPI endpoints and web server.
- `static/index.html` – The whole interface (shop list, booking, accounts, "My appointments", owner calendar, shop setup).
- `test_core.py` – Tests for scheduling, access control, accounts, and timezones.
- `test_business.py` – Tests for business registration, shop setup, owner visibility, and the database upgrade.

## Prototype Limitations

- One business per owner account; no staff logins; no holidays or one-off schedule changes except "Block time".
- Emails are printed to the console.
- No sign-in rate limiting, password reset, or email verification yet; the cookie is not marked `secure` (HTTP only, local use).
- Daylight-saving transition hours (nonexistent or repeated local times) are not handled specially.
- Blocking time does not cancel existing bookings.
- SQLite is used; PostgreSQL is planned for a later stage.
- No waitlist functionality yet.

## Troubleshooting

**The browser shows an old version of the page.** The server now tells browsers never to cache the page, and the footer shows the
running version (e.g. "Slot Saver v0.4.0"). If the footer is missing or shows an older version, an old copy of the server is still running:
`python main.py` will say "Port 8000 is already in use". Close the old terminal window, or find and stop it on Windows with
`netstat -ano | findstr :8000` followed by `taskkill /PID <number> /F`, then start the program again.

## Demo data

`python seed_demo.py` creates the "Sharp & Co Barbershop" test shop (owner, 5 services, 3 staff with working hours, 2 customers) in one command,
creating `scheduler.db` first if it was deleted. Options: `--tz Europe/London` (shop timezone), `--bookings` (adds three sample appointments).
It is safe to run twice. Login details are printed when it finishes.
