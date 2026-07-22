# Habit Garden

By [Aaron Gorman](https://aarongorman.dev) · read more about this project at
[aarongorman.dev/work/habit-tracker](https://aarongorman.dev/work/habit-tracker/)

A self-hosted daily habit tracker. It's a single-page app over a small FastAPI +
SQLite backend: check off boolean habits, log numeric ones (steps, reps, weight),
keep a daily note, and see streaks, completion rates, neglected habits, and
per-habit insight charts. Your data lives in one SQLite file you fully control.

## Try the demo (no install)

There's a **client-only demo** in [`demo/`](./demo/) that runs entirely in your
browser — no backend, no account, no data leaves your machine. It replaces the
server API with a `localStorage`-backed shim seeded with fake sample habits, so
you get a private, resettable sandbox to click around in.

- **Hosted:** point GitHub Pages (or any static host) at the `demo/` folder.
- **Locally:** serve that folder and open it, e.g.
  ```bash
  cd demo && python3 -m http.server 8000   # then open http://localhost:8000
  ```
  (Open it through a web server, not the `file://` path, so the browser lets the
  scripts run.)

Hit **Reset** in the bottom-left to wipe your sandbox and reseed fresh sample
data.

## Run the real app (self-hosted)

The full app persists to SQLite so your history survives restarts.

**Requirements:** Python 3.10+

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
./venv/bin/python server.py
```

Then open <http://127.0.0.1:8769>. On macOS you can also just double-click
`launch.command`, which creates the virtualenv on first run and starts the
server.

A fresh database is seeded with a handful of example habits (Drink water,
Exercise, Steps, …). Edit, archive, delete, and add your own from the **Manage**
tab — nothing about the seed set is special.

### Configuration

`habit-garden-config.json`:

| Key | Default | Description |
|-----|---------|-------------|
| `host` | `127.0.0.1` | Bind address |
| `port` | `8769` | Port |
| `db_path` | `habits.db` | SQLite file location (`~` is expanded) |

To run on a home server on your LAN without editing the tracked file, drop a
`habit-garden-config.local.json` with `{ "host": "0.0.0.0" }` — it's merged over
the defaults and is git-ignored. There is no authentication, so only expose this
on a network you trust.

## Data model & what's interesting about it

- **Sparse storage.** A boolean habit only gets a row on days it was done; a day
  with no row *is* a miss. Numeric habits store the real number (including a
  logged `0`, which is distinct from "not logged"). This keeps the database tiny
  and makes completion math unambiguous.
- **Streaks and insights are computed, not stored.** Current/best streaks,
  trailing 7- and 30-day rolling averages, and weekly-or-monthly completion
  buckets are derived on the fly from the entry log (see `database.py` and the
  `/api/insights` endpoint).
- **"Neglected" surfacing.** The app ranks active habits you haven't logged in a
  while, so things you're quietly dropping float to the top.
- **One-file backup.** The entire database is a single SQLite file you can copy.
  There's also a CSV export of every logged entry.
- **The demo mirrors the server in the browser.** [`demo/demo-api.js`](./demo/demo-api.js)
  is a faithful JavaScript port of the Python API over `localStorage` — the same
  streak/insight/neglected logic, no server required.

## Project layout

```
server.py        FastAPI app + JSON API
database.py      SQLite schema, queries, and stat helpers
index.html       single-page frontend (Alpine.js + Chart.js via CDN)
demo/            client-only build (localStorage shim) for a hostable demo
```

## License

[MIT](./LICENSE) © 2026 Aaron Gorman
