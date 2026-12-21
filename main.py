"""Slot Saver prototype server. Run:  python main.py   (opens http://127.0.0.1:8000)
Set SLOT_SAVER_TZ (e.g. Europe/London, America/Chicago) BEFORE the first run to choose the demo shop's timezone.
New shops choose their own timezone when they register."""
import os
import socket
import sys
import threading
import webbrowser
from pathlib import Path
from typing import List, Optional

import uvicorn
from fastapi import Cookie, Depends, FastAPI, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

import auth
import business
import core

VERSION = "0.4.0"
HOST, PORT = "127.0.0.1", 8000
BASE = Path(__file__).parent
DB = str(BASE / "scheduler.db")  # delete this file to reset the demo data
core.init_db(DB, os.environ.get("SLOT_SAVER_TZ", "UTC"))

app = FastAPI(title="Slot Saver prototype")
for exc, code in [(core.SlotTaken, 409), (core.Conflict, 409), (core.CancelTooLate, 403), (core.Forbidden, 403),
                  (core.Unauthorized, 401), (core.NotFound, 404), (ValueError, 400)]:
    app.add_exception_handler(exc, lambda request, e, c=code: JSONResponse({"detail": str(e)}, status_code=c))


@app.middleware("http")
async def never_cache(request, call_next):
    """Browsers must always ask the server for the page, so an update is visible right away."""
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/version")
def version():
    return {"version": VERSION}


class RegisterIn(BaseModel):
    email: str = Field(max_length=120)
    password: str = Field(max_length=200)
    name: str = Field(min_length=1, max_length=80)


class LoginIn(BaseModel):
    email: str = Field(max_length=120)
    password: str = Field(max_length=200)


class RegisterBusinessIn(RegisterIn):
    business_name: str = Field(min_length=1, max_length=80)
    timezone: str = Field(max_length=60)


class ServiceIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    duration_min: int
    price: float


class StaffIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class HoursIn(BaseModel):
    hours: List[str]  # 7 items, Mon..Sun, e.g. "09:00-12:00, 13:00-17:00"; empty = closed


class BookIn(BaseModel):
    service_id: int
    staff_id: Optional[int] = None  # None = any available
    start_at: str                   # business-local time "YYYY-MM-DD HH:MM"


class TimeOffIn(BaseModel):
    staff_id: int
    start_at: str
    end_at: str
    reason: str = Field(default="Blocked", max_length=80)


def current_account(session: Optional[str] = Cookie(default=None)):
    account = auth.account_for_token(DB, session) if session else None
    if not account: raise core.Unauthorized("please sign in")
    return account


def _view(account):  # what the browser may know about the signed-in account
    return {**account, "business_slug": business.owner_slug(DB, account)}


def _start_session(response, account):
    response.set_cookie("session", auth.create_session(DB, account["id"]), httponly=True, samesite="lax",
                        max_age=auth.SESSION_DAYS * 86400)  # add secure=True once served over HTTPS
    return _view(account)


@app.get("/")
def index():
    return FileResponse(BASE / "static" / "index.html")


for _page in ("signin", "register", "appointments", "calendar", "setup"):  # pages handled in the browser; serve the same app
    app.add_api_route(f"/{_page}", index, methods=["GET"], include_in_schema=False)


@app.get("/b/{slug}")
def shop_page(slug: str):
    return FileResponse(BASE / "static" / "index.html")


@app.post("/api/register-business", status_code=201)
def register_business(b: RegisterBusinessIn, response: Response):
    return _start_session(response, business.register_business(DB, b.email, b.password, b.name, b.business_name, b.timezone))


@app.post("/api/register", status_code=201)
def register(b: RegisterIn, response: Response):
    return _start_session(response, auth.register(DB, b.email, b.password, b.name))


@app.post("/api/login")
def login(b: LoginIn, response: Response):
    return _start_session(response, auth.login(DB, b.email, b.password))


@app.post("/api/logout")
def logout(response: Response, session: Optional[str] = Cookie(default=None)):
    if session: auth.logout(DB, session)
    response.delete_cookie("session")
    return {"status": "signed out"}


@app.get("/api/me")
def me(session: Optional[str] = Cookie(default=None)):
    account = auth.account_for_token(DB, session) if session else None
    return _view(account) if account else None


@app.get("/api/businesses")
def businesses():
    return core.list_businesses(DB)


@app.get("/api/business")
def business_info(slug: str):
    return core.business_info(DB, slug)


@app.get("/api/slots")
def slots(service_id: int, day: str, staff_id: Optional[int] = None):
    return core.availability(DB, service_id, day, staff_id)


@app.post("/api/appointments", status_code=201)
def create_appointment(b: BookIn, account=Depends(current_account)):
    return core.book(DB, account, b.service_id, b.staff_id, b.start_at)


@app.get("/api/my-appointments")
def my_appointments(account=Depends(current_account)):
    return core.my_appointments(DB, account)


@app.post("/api/appointments/{appt_id}/cancel")
def cancel_appointment(appt_id: int, account=Depends(current_account)):
    core.cancel(DB, account, appt_id)
    return {"status": "cancelled"}


@app.post("/api/timeoff", status_code=201)
def time_off(t: TimeOffIn, account=Depends(current_account)):
    core.add_time_off(DB, account, t.staff_id, t.start_at, t.end_at, t.reason)
    return {"status": "blocked"}


@app.get("/api/day")
def day(day: str, account=Depends(current_account)):
    return core.day_view(DB, account, day)


@app.get("/api/owner/upcoming")
def owner_upcoming(account=Depends(current_account)):
    return business.upcoming(DB, account)


@app.post("/api/owner/services", status_code=201)
def owner_add_service(s: ServiceIn, account=Depends(current_account)):
    business.add_service(DB, account, s.name, s.duration_min, s.price)
    return {"status": "added"}


@app.post("/api/owner/services/{service_id}/remove")
def owner_remove_service(service_id: int, account=Depends(current_account)):
    business.remove_service(DB, account, service_id)
    return {"status": "removed"}


@app.post("/api/owner/staff", status_code=201)
def owner_add_staff(s: StaffIn, account=Depends(current_account)):
    business.add_staff(DB, account, s.name)
    return {"status": "added"}


@app.post("/api/owner/staff/{staff_id}/remove")
def owner_remove_staff(staff_id: int, account=Depends(current_account)):
    business.remove_staff(DB, account, staff_id)
    return {"status": "removed"}


@app.get("/api/owner/staff/{staff_id}/hours")
def owner_get_hours(staff_id: int, account=Depends(current_account)):
    return business.get_hours(DB, account, staff_id)


@app.post("/api/owner/staff/{staff_id}/hours")
def owner_set_hours(staff_id: int, h: HoursIn, account=Depends(current_account)):
    business.set_hours(DB, account, staff_id, h.hours)
    return {"status": "saved"}


def _port_is_free():
    with socket.socket() as sock:
        return sock.connect_ex((HOST, PORT)) != 0  # 0 = something is already listening


if __name__ == "__main__":
    if not _port_is_free():
        sys.exit(f"Port {PORT} is already in use - an older copy of Slot Saver is probably still running.\n"
                 f"Close its terminal window (or press Ctrl+C in it), then run this again.\n"
                 f'To find it on Windows:  netstat -ano | findstr :{PORT}   then   taskkill /PID <number> /F')
    threading.Timer(1.0, lambda: webbrowser.open(f"http://{HOST}:{PORT}")).start()
    uvicorn.run(app, host=HOST, port=PORT)
