"""Slot Saver server. Run locally:  python main.py   (opens http://127.0.0.1:8000)
On a host such as Render:  uvicorn main:app --host 0.0.0.0 --port $PORT

Settings are read from environment variables (see README):
  SLOT_SAVER_TZ      timezone of the built-in demo shop (default UTC)
  SHOWCASE_MODE      "0" hides the "this is a demo" notices (default: shown)
  DEMO_OWNER_PASSWORD  optional password for the built-in demo shop's owner (default: random, unknown)
  ADMIN_USE_ENV=1 with ADMIN_USERNAME / ADMIN_PASSWORD / ADMIN_TOTP_SECRET   use your own admin login instead of the built-in one
  ALLOWED_HOSTS      extra hostnames allowed to send requests to the API (comma separated, rarely needed)
  ENABLE_DOCS        "1" turns on the automatic API documentation page (default: off)
"""
import logging
import os
import socket
import sys
import threading
import webbrowser
from pathlib import Path
from typing import List, Optional

import uvicorn
from fastapi import Cookie, Depends, FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import admin
import auth
import business
import core
import security
import waitlist

VERSION = "1.0.0"
HOST, PORT = "127.0.0.1", 8000
BASE = Path(__file__).parent
DB = str(BASE / "scheduler.db")  # delete this file to reset the demo data
SHOWCASE = os.environ.get("SHOWCASE_MODE", "1") != "0"
ADMIN_TOTP_SECRET = os.environ.get("ADMIN_TOTP_SECRET", "").strip()  # only used with ADMIN_USE_ENV=1
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("slot_saver")

core.init_db(DB, os.environ.get("SLOT_SAVER_TZ", "UTC"), os.environ.get("DEMO_OWNER_PASSWORD") or None)

ADMIN_ENABLED = True
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "").strip()   # stray spaces or line breaks from copy and paste are ignored
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "").strip()
if os.environ.get("ADMIN_USE_ENV") == "1" and ADMIN_USERNAME and ADMIN_PASSWORD:
    # optional: take the admin login from environment variables instead of the built-in one
    try:
        if ADMIN_TOTP_SECRET:
            security.check_totp_secret(ADMIN_TOTP_SECRET)
        admin.ensure_admin(DB, ADMIN_USERNAME, ADMIN_PASSWORD)
        if not ADMIN_TOTP_SECRET:
            log.warning("Admin account enabled WITHOUT a one-time code. Set ADMIN_TOTP_SECRET for much stronger protection.")
    except ValueError as e:
        ADMIN_ENABLED = False
        log.error("Admin account NOT enabled: %s", e)  # fail closed: a weak admin login is worse than none
else:
    ADMIN_TOTP_SECRET = ""  # the built-in login has no one-time code
    admin.ensure_admin_hash(DB, admin.BUILTIN_USERNAME, admin.BUILTIN_PASSWORD_HASH)
    log.info("Built-in admin account ready.")

docs_on = os.environ.get("ENABLE_DOCS") == "1"
app = FastAPI(title="Slot Saver", docs_url="/docs" if docs_on else None, redoc_url=None, openapi_url="/openapi.json" if docs_on else None)


def _too_many(request, e):
    return JSONResponse({"detail": str(e)}, status_code=429, headers={"Retry-After": str(e.retry_after)})


app.add_exception_handler(core.TooManyRequests, _too_many)
for exc, code in [(core.SlotTaken, 409), (core.Conflict, 409), (core.CancelTooLate, 403), (core.Forbidden, 403),
                  (core.Unauthorized, 401), (core.NotFound, 404), (ValueError, 400)]:
    app.add_exception_handler(exc, lambda request, e, c=code: JSONResponse({"detail": str(e)}, status_code=c))


@app.middleware("http")
async def protect(request: Request, call_next):
    """Refuse cross-site or malformed requests, and add security headers to every response."""
    problem = security.guard(request.method, request.url.path, request.headers, ALLOWED_HOSTS)
    response = JSONResponse({"detail": problem[1]}, status_code=problem[0]) if problem else await call_next(request)
    for name, value in security.response_headers(security.is_https(request.headers, request.url.scheme)).items():
        response.headers[name] = value
    return response


class RegisterIn(BaseModel):
    email: str = Field(max_length=120)
    password: str = Field(max_length=200)
    name: str = Field(min_length=1, max_length=80)
    demo_ack: bool = False  # the visitor confirmed this is a demo site


class RegisterBusinessIn(RegisterIn):
    business_name: str = Field(min_length=1, max_length=80)
    timezone: str = Field(max_length=60)


class LoginIn(BaseModel):
    email: str = Field(max_length=120)
    password: str = Field(max_length=200)


class AdminLoginIn(BaseModel):
    username: str = Field(max_length=80)
    password: str = Field(max_length=200)
    code: str = Field(default="", max_length=12)


class FlagIn(BaseModel):
    value: bool


class ServiceIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    duration_min: int
    price: float


class StaffIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class HoursIn(BaseModel):
    hours: List[str]  # 7 items, Mon..Sun, e.g. "09:00-12:00, 13:00-17:00"; empty = closed


class WaitJoinIn(BaseModel):
    service_id: int
    staff_id: Optional[int] = None  # None = any barber
    day: str                        # "YYYY-MM-DD" in the shop's timezone
    from_time: str = Field(max_length=5)  # earliest start, "HH:MM"
    to_time: str = Field(max_length=5)    # latest start, "HH:MM"


class BookIn(BaseModel):
    service_id: int
    staff_id: Optional[int] = None  # None = any available
    start_at: str                   # business-local time "YYYY-MM-DD HH:MM"


class TimeOffIn(BaseModel):
    staff_id: int
    start_at: str
    end_at: str
    reason: str = Field(default="Blocked", max_length=60)


def ip_of(request: Request):
    return security.client_ip(request.headers, request.client.host if request.client else "unknown")


def current_account(session: Optional[str] = Cookie(default=None)):
    account = auth.account_for_token(DB, session) if session else None
    if not account: raise core.Unauthorized("please sign in")
    return account


def current_admin(admin_session: Optional[str] = Cookie(default=None)):
    if not (ADMIN_ENABLED and admin_session and admin.session_valid(DB, admin_session)):
        raise core.Unauthorized("admin sign-in required")


def _view(account):  # what the browser may know about the signed-in account
    return {**account, "business_slug": business.owner_slug(DB, account)}


def _start_session(request, response, account):
    response.set_cookie("session", auth.create_session(DB, account["id"]), httponly=True, samesite="lax",
                        secure=security.is_https(request.headers, request.url.scheme), max_age=auth.SESSION_DAYS * 86400)
    return _view(account)


def _require_ack(b):
    if not b.demo_ack: raise ValueError("Please confirm that you understand this is a demo site.")


# ---------- pages ----------
@app.get("/")
def index():
    return FileResponse(BASE / "static" / "index.html")


@app.get("/b/{slug}")
def shop_page(slug: str):
    return FileResponse(BASE / "static" / "index.html")


for _page in ("signin", "register", "appointments", "calendar", "setup", "admin"):  # screens drawn in the browser
    app.add_api_route(f"/{_page}", index, methods=["GET"], include_in_schema=False)


@app.get("/robots.txt")
def robots():
    return PlainTextResponse("User-agent: *\nDisallow: /\n")


app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


# ---------- public and customer API ----------
@app.get("/api/config")
def config():
    return {"version": VERSION, "showcase": SHOWCASE}


@app.post("/api/register", status_code=201)
def register(b: RegisterIn, request: Request, response: Response):
    _require_ack(b)
    security.LIMITER.check("register:ip:" + ip_of(request), 10, 3600)
    return _start_session(request, response, auth.register(DB, b.email, b.password, b.name))


@app.post("/api/register-business", status_code=201)
def register_business(b: RegisterBusinessIn, request: Request, response: Response):
    _require_ack(b)
    security.LIMITER.check("register-business:ip:" + ip_of(request), 5, 3600)
    return _start_session(request, response, business.register_business(DB, b.email, b.password, b.name, b.business_name, b.timezone))


@app.post("/api/login")
def login(b: LoginIn, request: Request, response: Response):
    security.LIMITER.check("login:ip:" + ip_of(request), 40, 600)
    security.LIMITER.check("login:email:" + b.email.strip().lower(), 8, 600)  # cannot be dodged by changing address
    return _start_session(request, response, auth.login(DB, b.email, b.password))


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
def business_info(slug: str, session: Optional[str] = Cookie(default=None)):
    account = auth.account_for_token(DB, session) if session else None
    return core.business_info(DB, slug, account["id"] if account else None)


@app.get("/api/slots")
def slots(service_id: int, day: str, staff_id: Optional[int] = None):
    return core.availability(DB, service_id, day, staff_id)


@app.post("/api/appointments", status_code=201)
def create_appointment(b: BookIn, account=Depends(current_account)):
    security.LIMITER.check("book:account:%d" % account["id"], 30, 3600)
    return core.book(DB, account, b.service_id, b.staff_id, b.start_at)


@app.get("/api/my-appointments")
def my_appointments(account=Depends(current_account)):
    return core.my_appointments(DB, account)


@app.post("/api/appointments/{appt_id}/cancel")
def cancel_appointment(appt_id: int, account=Depends(current_account)):
    core.cancel(DB, account, appt_id)
    return {"status": "cancelled"}


# ---------- waitlist ----------
@app.post("/api/waitlist", status_code=201)
def waitlist_join(b: WaitJoinIn, account=Depends(current_account)):
    security.LIMITER.check("waitlist:account:%d" % account["id"], 30, 3600)
    return waitlist.join(DB, account, b.service_id, b.staff_id, b.day, b.from_time, b.to_time)


@app.get("/api/my-waitlist")
def my_waitlist(account=Depends(current_account)):
    return waitlist.my_entries(DB, account)


@app.post("/api/waitlist/{entry_id}/accept")
def waitlist_accept(entry_id: int, account=Depends(current_account)):
    security.LIMITER.check("book:account:%d" % account["id"], 30, 3600)
    return waitlist.respond(DB, account, entry_id, True)


@app.post("/api/waitlist/{entry_id}/decline")
def waitlist_decline(entry_id: int, account=Depends(current_account)):
    return waitlist.respond(DB, account, entry_id, False)


@app.post("/api/waitlist/{entry_id}/leave")
def waitlist_leave(entry_id: int, account=Depends(current_account)):
    waitlist.leave(DB, account, entry_id)
    return {"status": "left"}


# ---------- shop owner API ----------
@app.post("/api/timeoff", status_code=201)
def time_off(t: TimeOffIn, account=Depends(current_account)):
    core.add_time_off(DB, account, t.staff_id, t.start_at, t.end_at, t.reason)
    return {"status": "blocked"}


@app.get("/api/day")
def day(day: str, account=Depends(current_account)):
    return core.day_view(DB, account, day)


@app.get("/api/owner/waitlist")
def owner_waitlist(account=Depends(current_account)):
    return waitlist.owner_list(DB, account)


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


# ---------- site admin API (private) ----------
@app.post("/api/admin/login")
def admin_login(b: AdminLoginIn, request: Request, response: Response):
    if not ADMIN_ENABLED: raise core.NotFound("not found")
    token = admin.login(DB, b.username, b.password, b.code, ADMIN_TOTP_SECRET or None, ip_of(request))
    response.set_cookie("admin_session", token, httponly=True, samesite="strict",
                        secure=security.is_https(request.headers, request.url.scheme), max_age=admin.SESSION_HOURS * 3600)
    return {"status": "ok"}


@app.post("/api/admin/logout")
def admin_logout(response: Response, admin_session: Optional[str] = Cookie(default=None)):
    if admin_session: admin.logout(DB, admin_session)
    response.delete_cookie("admin_session")
    return {"status": "signed out"}


@app.get("/api/admin/overview", dependencies=[Depends(current_admin)])
def admin_overview():
    return admin.overview(DB)


@app.get("/api/admin/shops", dependencies=[Depends(current_admin)])
def admin_shops():
    return admin.list_shops(DB)


@app.get("/api/admin/accounts", dependencies=[Depends(current_admin)])
def admin_accounts():
    return admin.list_accounts(DB)


@app.post("/api/admin/shops/{business_id}/suspend", dependencies=[Depends(current_admin)])
def admin_suspend_shop(business_id: int, f: FlagIn):
    admin.set_shop_suspended(DB, business_id, f.value)
    return {"status": "ok"}


@app.post("/api/admin/accounts/{account_id}/disable", dependencies=[Depends(current_admin)])
def admin_disable_account(account_id: int, f: FlagIn):
    admin.set_account_disabled(DB, account_id, f.value)
    return {"status": "ok"}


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
