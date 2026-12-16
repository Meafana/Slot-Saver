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

Delete `scheduler.db` to reset the demo data.

API documentation (auto-generated): http://127.0.0.1:8000/docs

## Run the Tests

No additional installation needed:

```bash
python -m unittest -v
```

## Project Structure

- `core.py` – Scheduling rules and database code.
- `main.py` – FastAPI endpoints and web server.
- `static/index.html` – Customer and owner interfaces.
- `test_core.py` – Scheduling rule tests, including 12 simultaneous bookings of one slot.

## Prototype Limitations

- Times are stored as local time without timezone information.
- No authentication system yet; Customer/Owner tabs are currently a switch.
- Emails are printed to the console.
- Blocking time does not cancel existing bookings.
- SQLite is used; PostgreSQL is planned for a later stage.
- No waitlist functionality yet.