# Slot Saver

An appointment scheduling platform for businesses such as barbershops and salons, built with Python, FastAPI, and SQLite. Customers book online, shop owners manage their schedule, and a **waitlist** automatically offers cancelled times to the next customer in line. Runs locally and opens in your browser.

> **This is a demo / student project, not a real business.** Appointments made here are not real. Do not enter personal information.

## Run on Windows

```bash
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

The browser opens at http://127.0.0.1:8000 (stop the server with Ctrl+C).

Delete `scheduler.db` to reset the demo data. Databases from earlier versions are upgraded automatically and keep their data.

### Choosing the demo shop's timezone

Times are stored in UTC and shown in the shop's timezone. New shops choose their own timezone when they register. For the built-in demo shop
(default `UTC`), set it before the first run (then delete `scheduler.db` if it already exists):

```bash
set SLOT_SAVER_TZ=Europe/London
python main.py
```

### Demo data (local testing only)

`python seed_demo.py` creates the "Sharp & Co Barbershop" test shop (owner, 5 services, 3 staff with working hours, 2 customers), creating
`scheduler.db` first if it was deleted. Options: `--tz Europe/London`, `--bookings` (adds three sample appointments), `--owner-password`.
Its logins are written in the file, so **do not run it on a public server**.

The built-in "Demo Barbershop" has an owner whose password is random and unknown, so there is no known login on a public site.
Set `DEMO_OWNER_PASSWORD` if you want to sign in as `owner@demo.test` locally.

## Run the Tests

No additional installation needed:

```bash
python -m unittest -v
```

## The waitlist (main feature)

When the time a customer wants is taken, they can **join the waitlist** for that day: pick a barber (or "any") and the range of start times that would suit them.

1. Joining is only allowed when no suitable time is free, so the waitlist is never used instead of booking.
2. When an appointment is cancelled (by the customer or the shop), the freed time is **offered to the first matching person in line** (first come, first served). It must match their barber, their time range, and be long enough for their service.
3. The offered time is **held for 15 minutes**. Nobody else can book it. The customer sees it under *My appointments* (with a live countdown and a badge in the menu) and can **Accept** (it becomes a real appointment) or say **No thanks**.
4. If they say no, or the time runs out, the offer passes to the next person in line. They stay on the waitlist for other times but are never offered the same block again.
5. Expired offers are passed on automatically whenever the site is used (no background job needed), and waitlist entries disappear once their day has passed.
6. The shop owner sees the queue in the **Waitlist** tab of the calendar, and held times appear as dashed blocks in the day view.

## Features

- Availability engine: working hours, breaks, service durations, time off, a minimum booking notice, and a 90-day booking window
- Double-booking protection: check and insert happen in one database transaction (tested with 12 simultaneous requests)
- "Any available" barber assignment
- Accounts: registration, sign-in/out, scrypt-hashed passwords (10+ characters), server-side sessions in an HttpOnly cookie
- Roles: customers book and manage their own appointments; owners see the calendar, block time, and cancel any booking
- Multiple independent businesses, each with its own booking link (`/b/<shop-name>`), shop setup for services, staff and weekly hours
- Owner calendar with a time-grid day view, an "Upcoming" list, and block time
- Clean responsive interface with in-app navigation (Back/Forward work, every screen has its own address)
- Times stored in UTC, calculated and displayed in the business timezone
- Waitlist with timed offers (see above)
- Private site admin area to hide shops and disable accounts (see below)

## Security (v0.5)

- **Private admin account:** separate table, separate cookie (`SameSite=Strict`), 2-hour sessions, lockout after repeated failures (5 per address / 10 overall per 15 minutes),
  password stored only as a hash; optional environment-variable login with a one-time code.
- **Rate limits** on sign-in (per address and per account), registration, business registration, and booking.
- **Cross-site request protection:** cross-site and non-JSON POST requests are refused; request bodies are size-limited.
- **Security headers:** strict Content-Security-Policy (no inline scripts), no framing, no content sniffing, no referrer, HSTS over HTTPS, no caching, no search-engine indexing.
- **Cookies** are `HttpOnly`, `SameSite`, and `Secure` when served over HTTPS.
- **Demo protection:** visible "demo site" notices, an acknowledgement box on sign-up, and limits on accounts (2000), shops (300), services and staff per shop, upcoming bookings per customer (10).
- **Input checks:** control characters and over-long text are refused; the automatic API docs page is off.
- Suspended shops are hidden and cannot be booked; disabled accounts are signed out and cannot sign in.

### The admin account

A built-in admin account is installed at startup; its password is stored only as a one-way hash in `admin.py` (the password itself is not in the repository).
The admin page is not linked anywhere on the site. After repeated failed attempts the sign-in locks for 15 minutes.

To use your own admin login from environment variables instead (optionally with a one-time code), run `python make_admin_secrets.py`, set
`ADMIN_USE_ENV=1` together with `ADMIN_USERNAME`, `ADMIN_PASSWORD` and (optionally) `ADMIN_TOTP_SECRET`, and redeploy.

### Environment variables

| Name | Purpose |
|---|---|
| `ADMIN_USE_ENV`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `ADMIN_TOTP_SECRET` | Optional: use your own admin login instead of the built-in one |
| `SHOWCASE_MODE` | `0` hides the demo notices (default: shown) |
| `SLOT_SAVER_TZ` | Timezone of the built-in demo shop (default `UTC`) |
| `DEMO_OWNER_PASSWORD` | Optional password for the built-in demo shop's owner (default: random, unknown) |
| `ALLOWED_HOSTS` | Extra hostnames allowed to call the API (rarely needed) |
| `ENABLE_DOCS` | `1` turns on the automatic API documentation page (default: off) |

### Hosting on Render

Build command `pip install -r requirements.txt`, start command `uvicorn main:app --host 0.0.0.0 --port $PORT`. On the free plan the database resets
whenever the service restarts or redeploys; accounts and bookings disappear and the built-in demo shop is re-created.
Keep the repository free of secrets: all passwords belong in the host's environment settings.

## Project Structure

- `core.py` – Scheduling rules, time handling, limits, and database code.
- `auth.py` – Accounts, password rules and hashing, and sessions.
- `business.py` – Business registration, shop setup (services, staff, hours), and the owner's upcoming list.
- `waitlist.py` – The waitlist: joining, offers, holds, accept/decline/expiry.
- `admin.py` – The private admin account, its sign-in protection, and moderation actions.
- `security.py` – Rate limiter, one-time codes, cross-site request checks, and security headers.
- `main.py` – FastAPI endpoints and web server.
- `static/index.html`, `static/app.js` – The whole interface.
- `make_admin_secrets.py` – Generates the admin username, password, and code secret.
- `seed_demo.py` – Local demo data.
- `test_*.py` – Tests for scheduling, accounts, business setup, security, and the admin area.

## Prototype Limitations

- One business per owner account; no staff logins; no holidays or one-off schedule changes except "Block time".
- Emails are printed to the server console (nothing is really sent).
- The built-in admin credentials are a convenience for this demo: for a real product, switch to your own login (`ADMIN_USE_ENV`) with a one-time code.
- Rate limits are kept in memory and reset when the server restarts; with one server process that is enough for a demo.
- No password reset or email verification yet; no CAPTCHA.
- Daylight-saving transition hours (nonexistent or repeated local times) are not handled specially.
- Blocking time does not cancel existing bookings.
- SQLite is used; PostgreSQL is planned for a later stage.
- Waitlist offers are shown in the app only (email notifications are printed to the server log, not sent).

## Troubleshooting

**The browser shows an old version of the page.** The server tells browsers never to cache the page, and the footer shows the running version
(e.g. "Slot Saver v1.0.0"). If the footer is missing or shows an older version, an old copy of the server is still running:
`python main.py` will say "Port 8000 is already in use". Close the old terminal window, or find and stop it on Windows with
`netstat -ano | findstr :8000` followed by `taskkill /PID <number> /F`, then start the program again.

**The admin sign-in says it is locked.** Wait 15 minutes, or restart the server (the counters live in memory).
