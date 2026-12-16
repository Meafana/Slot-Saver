"""Slot Saver prototype server. Run:  python main.py   (opens http://127.0.0.1:8000)"""
import threading
import webbrowser
from pathlib import Path
from typing import Literal, Optional

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

import core

BASE = Path(__file__).parent
DB = str(BASE / "scheduler.db")  # delete this file to reset the demo data
core.init_db(DB)

app = FastAPI(title="Slot Saver prototype")
for exc, code in [(core.SlotTaken, 409), (core.CancelTooLate, 403), (core.NotFound, 404), (ValueError, 400)]:
    app.add_exception_handler(exc, lambda request, e, c=code: JSONResponse({"detail": str(e)}, status_code=c))


class BookIn(BaseModel):
    service_id: int
    staff_id: Optional[int] = None  # None = any available
    start_at: str                   # "YYYY-MM-DD HH:MM"
    customer_name: str = Field(min_length=1, max_length=80)


class CancelIn(BaseModel):
    by: Literal["customer", "owner"] = "customer"


class TimeOffIn(BaseModel):
    staff_id: int
    start_at: str
    end_at: str
    reason: str = Field(default="Blocked", max_length=80)


@app.get("/")
def index():
    return FileResponse(BASE / "static" / "index.html")


@app.get("/api/business")
def business():
    return core.business_info(DB)


@app.get("/api/slots")
def slots(service_id: int, day: str, staff_id: Optional[int] = None):
    return core.availability(DB, service_id, day, staff_id)


@app.post("/api/appointments", status_code=201)
def create_appointment(b: BookIn):
    return core.book(DB, b.service_id, b.staff_id, b.start_at, b.customer_name)


@app.post("/api/appointments/{appt_id}/cancel")
def cancel_appointment(appt_id: int, c: CancelIn):
    core.cancel(DB, appt_id, c.by)
    return {"status": "cancelled"}


@app.post("/api/timeoff", status_code=201)
def time_off(t: TimeOffIn):
    core.add_time_off(DB, t.staff_id, t.start_at, t.end_at, t.reason)
    return {"status": "blocked"}


@app.get("/api/day")
def day(day: str):
    return core.day_view(DB, day)


if __name__ == "__main__":
    threading.Timer(1.0, lambda: webbrowser.open("http://127.0.0.1:8000")).start()
    uvicorn.run(app, host="127.0.0.1", port=8000)
