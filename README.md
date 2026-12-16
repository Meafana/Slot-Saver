# Slot Saver – core logic prototype

Python + FastAPI + SQLite. Runs locally and opens in your browser.

## Run on Windows
```
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```
The browser opens at http://127.0.0.1:8000 (stop the server with Ctrl+C). Delete `scheduler.db` to reset the demo data.
API docs (auto-generated): http://127.0.0.1:8000/docs

## Run the tests (no install needed)
```
python -m unittest -v
```

## Files
- `core.py` – all scheduling rules and database code (no web code)
- `main.py` – FastAPI endpoints, serves the page
- `static/index.html` – customer view and owner view
- `test_core.py` – rule tests, including 12 simultaneous bookings of one slot

## Prototype shortcuts (to fix in the next stages)
Times are stored as local time without timezone; no login (the Customer/Owner tabs are a switch); emails are printed to the console;
blocking time does not cancel existing bookings; SQLite is used (PostgreSQL later); no waitlist.
