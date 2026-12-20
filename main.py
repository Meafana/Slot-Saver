"""Slot Saver prototype server. Run:  python main.py   (opens http://127.0.0.1:8000)
Set SLOT_SAVER_TZ (e.g. Europe/London, America/Chicago) BEFORE the first run to choose the demo shop's timezone."""
import os
import threading
import webbrowser
from pathlib import Path
from typing import Optional

import uvicorn
from fastapi import Cookie, Depends, FastAPI, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

import auth
import core

BASE = Path(__file__).parent
DB = str(BASE / "scheduler.db")  # delete this file to reset the demo data
core.init_db(DB, os.environ.get("SLOT_SAVER_TZ", "UTC"))

app = FastAPI(title="Slot Saver prototype")
for exc, code in [(core.SlotTaken, 409), (core.Conflict, 409), (core.CancelTooLate, 403), (core.Forbidden, 403),
                  (core.Unauthorized, 401), (core.NotFound, 404), (ValueError, 400)]:
    app.add_exception_handler(exc, lambda request, e, c=code: JSONResponse({"detail": str(e)}, status_code=c))


class RegisterIn(BaseModel):
    email: str = Field(max_length=120)
    password: str = Field(max_length=200)
    name: str = Field(min_length=1, max_length=80)


class LoginIn(BaseModel):
    email: str = Field(max_length=120)
    password: str = Field(max_length=200)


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


def _start_session(response, account):
    response.set_cookie("session", auth.create_session(DB, account["id"]), httponly=True, samesite="lax",
                        max_age=auth.SESSION_DAYS * 86400)  # add secure=True once served over HTTPS
    return account


@app.get("/")
def index():
    return FileResponse(BASE / "static" / "index.html")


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
    return (auth.account_for_token(DB, session) if session else None)


@app.get("/api/business")
def business():
    return core.business_info(DB)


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


if __name__ == "__main__":
    threading.Timer(1.0, lambda: webbrowser.open("http://127.0.0.1:8000")).start()
    uvicorn.run(app, host="127.0.0.1", port=8000)
