"""
SQLite layer for Habit Garden.

Owns the schema, connection helper, first-run seeding, and all the queries the
HTTP layer needs. Everything is keyed off a single SQLite file whose location
comes from habit-garden-config.json (db_path), so the whole database is one file
you can copy to back up.

Storage model (decided up front, painful to change later):
  - Entries are stored SPARSELY. A boolean habit only gets a row on days it was
    done (value = 1). A day with no row = "not done" = a miss for completion %
    and streaks. We never store a boolean 0.
  - Numeric habits store the actual number, including a real 0 (0 push-ups is a
    logged value, distinct from "not logged" = no row). Clearing a numeric input
    deletes the row.
"""

import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

# (name, type, unit, step) in display order. step is the +/- increment used by
# the daily view's steppers; ignored for boolean habits.
SEED_HABITS = [
    # A small set of example habits so a fresh database isn't empty. Edit,
    # archive, or delete these in the app and add your own — nothing here is
    # special. Booleans are "did it / didn't"; numerics log a value + unit.
    # Boolean habits
    ("Drink water",  "boolean", None, 1),
    ("Exercise",     "boolean", None, 1),
    ("Meditate",     "boolean", None, 1),
    ("Read",         "boolean", None, 1),
    ("Stretch",      "boolean", None, 1),
    ("No junk food", "boolean", None, 1),
    # Numeric habits
    ("Steps",        "numeric", "steps", 500),
    ("Push-ups",     "numeric", "reps",  1),
    ("Pages read",   "numeric", "pages", 1),
    ("Weight",       "numeric", "lbs",   0.5),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS habits (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    type        TEXT    NOT NULL CHECK (type IN ('boolean', 'numeric')),
    unit        TEXT,
    step        REAL    NOT NULL DEFAULT 1,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    archived    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT    NOT NULL DEFAULT (date('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS entries (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    habit_id  INTEGER NOT NULL REFERENCES habits(id) ON DELETE CASCADE,
    date      TEXT    NOT NULL,
    value     REAL,
    UNIQUE (habit_id, date)
);

CREATE TABLE IF NOT EXISTS daily_notes (
    date  TEXT PRIMARY KEY,
    note  TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT
);

CREATE INDEX IF NOT EXISTS idx_entries_date     ON entries(date);
CREATE INDEX IF NOT EXISTS idx_entries_habit    ON entries(habit_id);
CREATE INDEX IF NOT EXISTS idx_habits_sort      ON habits(sort_order);
"""


class Database:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path).expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            count = conn.execute("SELECT COUNT(*) FROM habits").fetchone()[0]
            if count == 0:
                self._seed(conn)

    def _seed(self, conn: sqlite3.Connection) -> None:
        for i, (name, type_, unit, step) in enumerate(SEED_HABITS):
            conn.execute(
                "INSERT INTO habits (name, type, unit, step, sort_order) "
                "VALUES (?, ?, ?, ?, ?)",
                (name, type_, unit, step, i),
            )

    # ---- Habits ---------------------------------------------------------

    def list_habits(self, include_archived: bool = False) -> list[dict]:
        sql = "SELECT * FROM habits"
        if not include_archived:
            sql += " WHERE archived = 0"
        sql += " ORDER BY sort_order, id"
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(sql).fetchall()]

    def get_habit(self, habit_id: int) -> Optional[dict]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM habits WHERE id = ?", (habit_id,)
            ).fetchone()
            return dict(row) if row else None

    def create_habit(self, name: str, type_: str, unit: Optional[str],
                     step: Optional[float]) -> dict:
        if step is None:
            step = 1
        with self.connect() as conn:
            next_order = conn.execute(
                "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM habits"
            ).fetchone()[0]
            cur = conn.execute(
                "INSERT INTO habits (name, type, unit, step, sort_order) "
                "VALUES (?, ?, ?, ?, ?)",
                (name, type_, unit, step, next_order),
            )
            habit_id = cur.lastrowid
        return self.get_habit(habit_id)

    def update_habit(self, habit_id: int, fields: dict) -> Optional[dict]:
        allowed = {"name", "unit", "step", "archived"}
        sets = {k: v for k, v in fields.items() if k in allowed}
        if not sets:
            return self.get_habit(habit_id)
        cols = ", ".join(f"{k} = ?" for k in sets)
        with self.connect() as conn:
            conn.execute(
                f"UPDATE habits SET {cols} WHERE id = ?",
                (*sets.values(), habit_id),
            )
        return self.get_habit(habit_id)

    def reorder_habits(self, ordered_ids: list[int]) -> None:
        with self.connect() as conn:
            for i, hid in enumerate(ordered_ids):
                conn.execute(
                    "UPDATE habits SET sort_order = ? WHERE id = ?", (i, hid)
                )

    # ---- Entries --------------------------------------------------------

    def set_entry(self, habit_id: int, day: str, value) -> None:
        """Upsert one entry. value=None deletes the row (sparse storage)."""
        with self.connect() as conn:
            if value is None:
                conn.execute(
                    "DELETE FROM entries WHERE habit_id = ? AND date = ?",
                    (habit_id, day),
                )
            else:
                conn.execute(
                    "INSERT INTO entries (habit_id, date, value) VALUES (?, ?, ?) "
                    "ON CONFLICT(habit_id, date) DO UPDATE SET value = excluded.value",
                    (habit_id, day, value),
                )

    def get_day(self, day: str) -> dict:
        """All entries + the note for a single date, keyed by habit_id."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT habit_id, value FROM entries WHERE date = ?", (day,)
            ).fetchall()
            note_row = conn.execute(
                "SELECT note FROM daily_notes WHERE date = ?", (day,)
            ).fetchone()
        return {
            "date": day,
            "entries": {str(r["habit_id"]): r["value"] for r in rows},
            "note": note_row["note"] if note_row else "",
        }

    def set_note(self, day: str, note: str) -> None:
        with self.connect() as conn:
            if note and note.strip():
                conn.execute(
                    "INSERT INTO daily_notes (date, note) VALUES (?, ?) "
                    "ON CONFLICT(date) DO UPDATE SET note = excluded.note",
                    (day, note),
                )
            else:
                conn.execute("DELETE FROM daily_notes WHERE date = ?", (day,))

    def history(self, start: str, end: str) -> dict:
        """Grid data: every entry + note between start and end (inclusive)."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT habit_id, date, value FROM entries "
                "WHERE date BETWEEN ? AND ?",
                (start, end),
            ).fetchall()
            notes = conn.execute(
                "SELECT date, note FROM daily_notes WHERE date BETWEEN ? AND ?",
                (start, end),
            ).fetchall()
        grid: dict[str, dict[str, float]] = {}
        for r in rows:
            grid.setdefault(r["date"], {})[str(r["habit_id"])] = r["value"]
        return {
            "grid": grid,
            "notes": {n["date"]: n["note"] for n in notes},
        }

    def entry_series(self, habit_id: int, start: str, end: str) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT date, value FROM entries "
                "WHERE habit_id = ? AND date BETWEEN ? AND ? ORDER BY date",
                (habit_id, start, end),
            ).fetchall()
        return [{"date": r["date"], "value": r["value"]} for r in rows]

    def all_done_dates(self, habit_id: int) -> list[str]:
        """Every date a boolean habit was done (value present), ascending."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT date FROM entries WHERE habit_id = ? ORDER BY date",
                (habit_id,),
            ).fetchall()
        return [r["date"] for r in rows]

    def all_done_dates_by_habit(self) -> dict[int, list[str]]:
        """Every logged date per active habit, ascending. Used to compute streaks."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT h.id, e.date "
                "FROM habits h JOIN entries e ON e.habit_id = h.id "
                "WHERE h.archived = 0 "
                "ORDER BY h.id, e.date"
            ).fetchall()
        result: dict[int, list[str]] = {}
        for r in rows:
            result.setdefault(r["id"], []).append(r["date"])
        return result

    def last_done_dates(self) -> dict:
        """Most recent logged date per habit_id (across all entries)."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT habit_id, MAX(date) AS last FROM entries GROUP BY habit_id"
            ).fetchall()
        return {r["habit_id"]: r["last"] for r in rows}

    # ---- Settings (simple key/value store) ------------------------------

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    def sync_created_at(self) -> None:
        """Backdate each habit's created_at to its earliest entry when that's
        earlier than the stored value. Used after a historical import so the
        completion-% / streak denominator covers the backfilled days instead of
        starting at the habit's seed date."""
        with self.connect() as conn:
            conn.execute(
                "UPDATE habits SET created_at = ("
                "  SELECT MIN(date) FROM entries WHERE entries.habit_id = habits.id"
                ") "
                "WHERE EXISTS (SELECT 1 FROM entries WHERE entries.habit_id = habits.id) "
                "  AND (SELECT MIN(date) FROM entries WHERE entries.habit_id = habits.id) < created_at"
            )

    # ---- Export ---------------------------------------------------------

    def export_rows(self):
        """Long-format rows for CSV export: one row per logged entry."""
        with self.connect() as conn:
            return conn.execute(
                "SELECT e.date, h.name AS habit, h.type, h.unit, e.value "
                "FROM entries e JOIN habits h ON h.id = e.habit_id "
                "ORDER BY e.date, h.sort_order"
            ).fetchall()


# ---- Stats helpers (pure functions over date strings) -------------------

def _d(s: str) -> date:
    return date.fromisoformat(s)


def streaks(done_dates: list[str], today: str) -> dict:
    """Current and best streak for a boolean habit.

    A streak is consecutive calendar days that were done. The current streak
    counts back from today; if today isn't done yet it counts back from
    yesterday (so an unfinished today doesn't read as a broken streak).
    """
    done = set(done_dates)
    if not done:
        return {"current": 0, "best": 0}

    # Best streak: longest run of consecutive days anywhere in the history.
    best = 0
    run = 0
    prev = None
    for ds in sorted(done):
        d = _d(ds)
        if prev is not None and d == prev + timedelta(days=1):
            run += 1
        else:
            run = 1
        best = max(best, run)
        prev = d

    # Current streak: walk backwards from today (or yesterday).
    t = _d(today)
    cursor = t if today in done else t - timedelta(days=1)
    current = 0
    while cursor.isoformat() in done:
        current += 1
        cursor -= timedelta(days=1)
    return {"current": current, "best": best}
