#!/usr/bin/env python3
"""
Habit Garden — FastAPI backend.

Serves the single-page frontend (index.html) and a small JSON API backed by a
single SQLite file. Meant to run locally (or on a machine you control) as your
own private habit tracker.

Config comes from habit-garden-config.json, overridable by a git-ignored
habit-garden-config.local.json (e.g. to bind 0.0.0.0 on a home server).

There is no authentication — this is designed to run on localhost or a trusted
network. Every API route lives under /api and the app object below has a single
commented hook where a password dependency could be wired in without touching
the routes.

Run:   python3 server.py     (or: ./launch.command)
"""

import csv
import io
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from database import Database, streaks

SCRIPT_DIR = Path(__file__).parent.resolve()
CONFIG_PATH = SCRIPT_DIR / "habit-garden-config.json"
CONFIG_LOCAL_PATH = SCRIPT_DIR / "habit-garden-config.local.json"
INDEX_PATH = SCRIPT_DIR / "index.html"


def load_config() -> dict:
    cfg = json.loads(CONFIG_PATH.read_text())
    if CONFIG_LOCAL_PATH.exists():
        cfg.update(json.loads(CONFIG_LOCAL_PATH.read_text()))
    return cfg


cfg = load_config()
db = Database(cfg["db_path"])

app = FastAPI(title="Habit Garden")

# --- Auth hook (intentionally unused for now) ----------------------------
# When you want a password gate, define a dependency here and add
# `dependencies=[Depends(require_password)]` to the routers/routes below.
# Everything is already namespaced under /api to make that a one-liner.


def today_str() -> str:
    return date.today().isoformat()


def valid_date(s: str) -> str:
    try:
        date.fromisoformat(s)
    except ValueError:
        raise HTTPException(400, f"Invalid date: {s!r} (expected YYYY-MM-DD)")
    return s


# ---- Models -------------------------------------------------------------

class HabitCreate(BaseModel):
    name: str
    type: str  # "boolean" | "numeric"
    unit: Optional[str] = None
    step: Optional[float] = None


class HabitUpdate(BaseModel):
    name: Optional[str] = None
    unit: Optional[str] = None
    step: Optional[float] = None
    archived: Optional[bool] = None


class ReorderBody(BaseModel):
    ordered_ids: list[int]


class EntryBody(BaseModel):
    habit_id: int
    date: str
    value: Optional[float] = None  # None deletes the entry (sparse storage)


class NoteBody(BaseModel):
    date: str
    note: str = ""


class SettingsBody(BaseModel):
    neglect_threshold_days: Optional[int] = None
    fire_threshold_days: Optional[int] = None


# Default number of days without a logged entry before a habit is "neglected".
DEFAULT_NEGLECT_THRESHOLD = 7


def neglect_threshold() -> int:
    raw = db.get_setting("neglect_threshold_days")
    return int(raw) if raw is not None else DEFAULT_NEGLECT_THRESHOLD


# Default streak length before a habit shows the fire effect.
DEFAULT_FIRE_THRESHOLD = 7


def fire_threshold() -> int:
    raw = db.get_setting("fire_threshold_days")
    return int(raw) if raw is not None else DEFAULT_FIRE_THRESHOLD


# ---- Frontend -----------------------------------------------------------

@app.get("/")
def index():
    return FileResponse(INDEX_PATH)


# ---- Habits -------------------------------------------------------------

@app.get("/api/habits")
def get_habits(include_archived: bool = False):
    return db.list_habits(include_archived=include_archived)


@app.post("/api/habits")
def post_habit(body: HabitCreate):
    if body.type not in ("boolean", "numeric"):
        raise HTTPException(400, "type must be 'boolean' or 'numeric'")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "name is required")
    unit = body.unit.strip() if body.unit else None
    if body.type == "boolean":
        unit = None
    return db.create_habit(name, body.type, unit, body.step)


@app.patch("/api/habits/{habit_id}")
def patch_habit(habit_id: int, body: HabitUpdate):
    if db.get_habit(habit_id) is None:
        raise HTTPException(404, "habit not found")
    fields = body.model_dump(exclude_unset=True)
    if "name" in fields and fields["name"] is not None:
        fields["name"] = fields["name"].strip()
    if "archived" in fields and fields["archived"] is not None:
        fields["archived"] = 1 if fields["archived"] else 0
    return db.update_habit(habit_id, fields)


@app.post("/api/habits/reorder")
def reorder(body: ReorderBody):
    db.reorder_habits(body.ordered_ids)
    return {"ok": True}


# ---- Daily entry --------------------------------------------------------

@app.get("/api/day/{day}")
def get_day(day: str):
    return db.get_day(valid_date(day))


@app.put("/api/entries")
def put_entry(body: EntryBody):
    valid_date(body.date)
    habit = db.get_habit(body.habit_id)
    if habit is None:
        raise HTTPException(404, "habit not found")
    db.set_entry(body.habit_id, body.date, body.value)
    return {"ok": True}


@app.put("/api/notes")
def put_note(body: NoteBody):
    db.set_note(valid_date(body.date), body.note)
    return {"ok": True}


# ---- History grid -------------------------------------------------------

@app.get("/api/history")
def get_history(start: str = Query(...), end: str = Query(...)):
    return db.history(valid_date(start), valid_date(end))


# ---- Settings -----------------------------------------------------------

@app.get("/api/settings")
def get_settings():
    return {
        "neglect_threshold_days": neglect_threshold(),
        "fire_threshold_days": fire_threshold(),
    }


@app.put("/api/settings")
def put_settings(body: SettingsBody):
    if body.neglect_threshold_days is not None:
        if body.neglect_threshold_days < 1:
            raise HTTPException(400, "neglect_threshold_days must be >= 1")
        db.set_setting("neglect_threshold_days", body.neglect_threshold_days)
    if body.fire_threshold_days is not None:
        if body.fire_threshold_days < 1:
            raise HTTPException(400, "fire_threshold_days must be >= 1")
        db.set_setting("fire_threshold_days", body.fire_threshold_days)
    return get_settings()


# ---- Neglected ----------------------------------------------------------

@app.get("/api/neglected")
def get_neglected(threshold_days: Optional[int] = None):
    """Active habits not logged within `threshold_days`, most neglected first.

    days_since is the number of days since the habit's most recent entry;
    None means it has never been logged (the most neglected of all).
    """
    threshold = threshold_days if threshold_days is not None else neglect_threshold()
    if threshold < 1:
        threshold = 1

    today = date.today()
    last = db.last_done_dates()
    out = []
    for habit in db.list_habits(include_archived=False):
        last_done = last.get(habit["id"])
        if last_done is None:
            out.append({"habit": habit, "last_done": None, "days_since": None})
            continue
        days_since = (today - date.fromisoformat(last_done)).days
        if days_since >= threshold:
            out.append({"habit": habit, "last_done": last_done,
                        "days_since": days_since})

    # Most neglected first: never-logged ahead of the rest, then by days_since.
    out.sort(key=lambda x: (x["days_since"] is not None, -(x["days_since"] or 0)))
    return {"threshold_days": threshold, "neglected": out}


# ---- Streaks ------------------------------------------------------------

@app.get("/api/streaks")
def get_streaks():
    """Current streak for every active habit."""
    today = today_str()
    all_dates = db.all_done_dates_by_habit()
    result = {
        h["id"]: streaks(all_dates.get(h["id"], []), today)["current"]
        for h in db.list_habits(include_archived=False)
    }
    return {"streaks": result, "fire_threshold_days": fire_threshold()}


# ---- Insights -----------------------------------------------------------

def _daterange(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def _rolling_avg(series: list[dict], window: int) -> list[dict]:
    """Trailing N-calendar-day average over the value at each logged date.

    Averages only the values that exist within the trailing window (missing
    days are not treated as zero — they're simply absent measurements).
    """
    by_date = {datetime.fromisoformat(p["date"]).date(): p["value"]
               for p in series}
    out = []
    for p in series:
        d = datetime.fromisoformat(p["date"]).date()
        lo = d - timedelta(days=window - 1)
        vals = [v for dd, v in by_date.items() if lo <= dd <= d]
        out.append({"date": p["date"],
                    "value": round(sum(vals) / len(vals), 2) if vals else None})
    return out


@app.get("/api/insights/{habit_id}")
def insights(habit_id: int, start: str = Query(...), end: str = Query(...)):
    habit = db.get_habit(habit_id)
    if habit is None:
        raise HTTPException(404, "habit not found")
    start = valid_date(start)
    end = valid_date(end)

    if habit["type"] == "numeric":
        series = db.entry_series(habit_id, start, end)
        values = [p["value"] for p in series]
        summary = {
            "count": len(values),
            "total": round(sum(values), 2) if values else 0,
            "average": round(sum(values) / len(values), 2) if values else None,
            "min": min(values) if values else None,
            "max": max(values) if values else None,
        }
        return {
            "habit": habit,
            "kind": "numeric",
            "series": series,
            "avg7": _rolling_avg(series, 7),
            "avg30": _rolling_avg(series, 30),
            "summary": summary,
        }

    # Boolean: bucketed completion counts + overall rate + streaks.
    # Denominator is every calendar day in range, bounded by the habit's
    # creation date and today (we don't count days before it existed or
    # the future as misses).
    done_dates = [d for d in db.all_done_dates(habit_id) if start <= d <= end]
    done_set = set(done_dates)

    created = date.fromisoformat(habit["created_at"])
    eff_start = max(date.fromisoformat(start), created)
    eff_end = min(date.fromisoformat(end), date.today())

    # Bucket weekly for short ranges, monthly for long ones.
    span_days = (date.fromisoformat(end) - date.fromisoformat(start)).days
    granularity = "week" if span_days <= 92 else "month"

    buckets: dict[str, dict] = {}

    def bucket_key(d: date) -> tuple[str, str]:
        if granularity == "week":
            monday = d - timedelta(days=d.weekday())
            return monday.isoformat(), monday.strftime("%b %-d")
        return d.strftime("%Y-%m"), d.strftime("%b %Y")

    if eff_start <= eff_end:
        for d in _daterange(eff_start, eff_end):
            key, label = bucket_key(d)
            b = buckets.setdefault(key, {"label": label, "done": 0, "total": 0})
            b["total"] += 1
            if d.isoformat() in done_set:
                b["done"] += 1

    bucket_list = [
        {**v, "key": k, "rate": round(100 * v["done"] / v["total"])
         if v["total"] else 0}
        for k, v in sorted(buckets.items())
    ]

    total_days = (eff_end - eff_start).days + 1 if eff_start <= eff_end else 0
    done_in_range = sum(1 for d in done_set
                        if eff_start <= date.fromisoformat(d) <= eff_end)
    rate = round(100 * done_in_range / total_days) if total_days else 0

    return {
        "habit": habit,
        "kind": "boolean",
        "granularity": granularity,
        "buckets": bucket_list,
        "summary": {
            "done": done_in_range,
            "total_days": total_days,
            "rate": rate,
            **streaks(db.all_done_dates(habit_id), today_str()),
        },
    }


# ---- CSV export ---------------------------------------------------------

@app.get("/api/export.csv")
def export_csv():
    rows = db.export_rows()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "habit", "type", "unit", "value"])
    for r in rows:
        w.writerow([r["date"], r["habit"], r["type"], r["unit"] or "", r["value"]])
    buf.seek(0)
    fname = f"habit-garden-export-{today_str()}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/api/health")
def health():
    return {"ok": True, "today": today_str()}


if __name__ == "__main__":
    host = cfg.get("host", "127.0.0.1")
    port = int(cfg.get("port", 8769))
    print(f"Habit Garden running at http://{host}:{port}", flush=True)
    uvicorn.run(app, host=host, port=port, log_level="info")
