# Slot Saver – Core Logic Prototype

A student-driven appointment scheduling application built with Python, FastAPI, and SQLite. Runs locally and opens in your browser.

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
- Private site admin area (`/admin`) to hide shops and disable accounts (see below)

## Security (v0.5)

- **Private admin account** from environment variables only; never in the code or GitHub. Separate table, separate cookie (`SameSite=Strict`), 2-hour sessions,
  password rules (14+ characters), optional one-time code (TOTP) that works only once, lockout after repeated failures (5 per address / 10 overall per 15 minutes).
- **Rate limits** on sign-in (per address and per account), registration, business registration, and booking.
- **Cross-site request protection:** cross-site and non-JSON POST requests are refused; request bodies are size-limited.
- **Security headers:** strict Content-Security-Policy (no inline scripts), no framing, no content sniffing, no referrer, HSTS over HTTPS, no caching, no search-engine indexing.
- **Cookies** are `HttpOnly`, `SameSite`, and `Secure` when served over HTTPS.
- **Demo protection:** visible "demo site" notices, an acknowledgement box on sign-up, and limits on accounts (2000), shops (300), services and staff per shop, upcoming bookings per customer (10).
- **Input checks:** control characters and over-long text are refused; the automatic API docs page is off.
- Suspended shops are hidden and cannot be booked; disabled accounts are signed out and cannot sign in.

### Setting up the admin account

1. On your own computer run `python make_admin_secrets.py`. It prints a private username, a strong password and a one-time-code secret. Save them in a password manager.
2. On your host (Render: **Environment** tab) add `ADMIN_USERNAME`, `ADMIN_PASSWORD`, and `ADMIN_TOTP_SECRET` with those values, then redeploy.
3. Add the code secret to an authenticator app (choose "enter a setup key", time based).
4. Open `https://<your-site>/admin` and sign in with the username, password and the 6-digit code. The page is not linked anywhere on the site.

If the values are too weak the admin account is simply not enabled, and the reason appears in the server log.

### Environment variables

| Name | Purpose |
|---|---|
| `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `ADMIN_TOTP_SECRET` | Enable the private admin account (see above) |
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
- Rate limits are kept in memory and reset when the server restarts; with one server process that is enough for a demo.
- No password reset or email verification yet; no CAPTCHA.
- Daylight-saving transition hours (nonexistent or repeated local times) are not handled specially.
- Blocking time does not cancel existing bookings.
- SQLite is used; PostgreSQL is planned for a later stage.
- No waitlist functionality yet.

## Troubleshooting

**The browser shows an old version of the page.** The server tells browsers never to cache the page, and the footer shows the running version
(e.g. "Slot Saver v0.5.0"). If the footer is missing or shows an older version, an old copy of the server is still running:
`python main.py` will say "Port 8000 is already in use". Close the old terminal window, or find and stop it on Windows with
`netstat -ano | findstr :8000` followed by `taskkill /PID <number> /F`, then start the program again.

**The admin sign-in says it is locked.** Wait 15 minutes, or restart the server (the counters live in memory).
