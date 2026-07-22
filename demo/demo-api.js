/*
 * Habit Garden — demo API shim.
 *
 * This is what makes the hosted demo work with NO backend. It overrides
 * window.fetch so every "/api/..." request the app makes is answered from the
 * visitor's own browser localStorage instead of a server. On first load it
 * seeds a private sandbox with clearly-fake sample habits and randomized
 * history, so each visitor gets their own resettable copy that never touches
 * any server or anyone's real data.
 *
 * The real self-hosted app (../server.py + ../database.py) is the source of
 * truth for behavior; the logic here (streaks, insights, neglected, history)
 * is a faithful JS port of that Python.
 */
(function () {
  'use strict';

  var STORE_KEY = 'habitGardenDemo.v1';

  // ---- date helpers (local-midnight, ISO YYYY-MM-DD) ---------------------
  function fromISO(s) { var p = s.split('-'); return new Date(+p[0], +p[1] - 1, +p[2]); }
  function toISO(d) { return d.toLocaleDateString('en-CA'); } // YYYY-MM-DD, local
  function addDays(d, n) { var x = new Date(d); x.setDate(x.getDate() + n); return x; }
  function todayISO() { return toISO(new Date()); }
  function diffDays(aISO, bISO) { return Math.round((fromISO(aISO) - fromISO(bISO)) / 86400000); }
  function round2(n) { return Math.round(n * 100) / 100; }

  // ---- storage -----------------------------------------------------------
  function load() {
    var raw = null;
    try { raw = localStorage.getItem(STORE_KEY); } catch (e) {}
    if (raw) { try { return JSON.parse(raw); } catch (e) {} }
    var seeded = seed();
    save(seeded);
    return seeded;
  }
  function save(db) {
    try { localStorage.setItem(STORE_KEY, JSON.stringify(db)); } catch (e) {}
  }
  var DB = null;
  function db() { if (!DB) DB = load(); return DB; }
  function commit() { save(DB); }

  // ---- seed data ---------------------------------------------------------
  var SEED_HABITS = [
    { name: 'Drink water',  type: 'boolean', unit: null,    step: 1,   p: 0.85 },
    { name: 'Exercise',     type: 'boolean', unit: null,    step: 1,   p: 0.55 },
    { name: 'Meditate',     type: 'boolean', unit: null,    step: 1,   p: 0.6  },
    { name: 'Read',         type: 'boolean', unit: null,    step: 1,   p: 0.7  },
    { name: 'Stretch',      type: 'boolean', unit: null,    step: 1,   p: 0.5  },
    { name: 'No junk food', type: 'boolean', unit: null,    step: 1,   p: 0.45 },
    { name: 'Steps',        type: 'numeric', unit: 'steps', step: 500, lo: 3000, hi: 12000, dp: 0.85 },
    { name: 'Push-ups',     type: 'numeric', unit: 'reps',  step: 1,   lo: 10,   hi: 50,    dp: 0.6 },
    { name: 'Pages read',   type: 'numeric', unit: 'pages', step: 1,   lo: 5,    hi: 40,    dp: 0.7 },
    { name: 'Weight',       type: 'numeric', unit: 'lbs',   step: 0.5, weight: true, dp: 0.4 }
  ];

  function seed() {
    var today = todayISO();
    var createdAt = toISO(addDays(fromISO(today), -90));
    var habits = [];
    var entries = [];
    var notes = {};
    var DAYS = 75; // generate ~2.5 months of history

    SEED_HABITS.forEach(function (h, i) {
      var id = i + 1;
      habits.push({
        id: id, name: h.name, type: h.type, unit: h.unit, step: h.step,
        sort_order: i, archived: 0, created_at: createdAt
      });

      var weightVal = 172;
      for (var d = DAYS; d >= 0; d--) {
        var day = toISO(addDays(fromISO(today), -d));
        if (h.type === 'boolean') {
          // Slightly higher completion on recent days so streaks are visible.
          var prob = h.p + (d < 6 ? 0.2 : 0);
          if (Math.random() < prob) entries.push({ habit_id: id, date: day, value: 1 });
        } else if (h.weight) {
          weightVal += (Math.random() - 0.5) * 0.8; // gentle drift
          if (Math.random() < h.dp) entries.push({ habit_id: id, date: day, value: round2(weightVal) });
        } else {
          if (Math.random() < h.dp) {
            var v = Math.round(h.lo + Math.random() * (h.hi - h.lo));
            if (h.step >= 500) v = Math.round(v / 100) * 100;
            entries.push({ habit_id: id, date: day, value: v });
          }
        }
      }
    });

    notes[toISO(addDays(fromISO(today), -1))] = 'Sample note — good day overall.';
    notes[toISO(addDays(fromISO(today), -4))] = 'Traveling, kept it light.';

    return {
      habits: habits,
      entries: entries,
      notes: notes,
      settings: { neglect_threshold_days: 7, fire_threshold_days: 7 },
      nextId: SEED_HABITS.length + 1
    };
  }

  // ---- shared stat logic (ported from database.py / server.py) -----------
  function streaks(doneDates, today) {
    var done = {};
    doneDates.forEach(function (d) { done[d] = true; });
    var keys = Object.keys(done);
    if (!keys.length) return { current: 0, best: 0 };

    var sorted = keys.slice().sort();
    var best = 0, run = 0, prevISO = null;
    sorted.forEach(function (ds) {
      if (prevISO && ds === toISO(addDays(fromISO(prevISO), 1))) run += 1; else run = 1;
      if (run > best) best = run;
      prevISO = ds;
    });

    var cursor = done[today] ? today : toISO(addDays(fromISO(today), -1));
    var current = 0;
    while (done[cursor]) { current += 1; cursor = toISO(addDays(fromISO(cursor), -1)); }
    return { current: current, best: best };
  }

  function rollingAvg(series, window) {
    return series.map(function (p) {
      var lo = toISO(addDays(fromISO(p.date), -(window - 1)));
      var vals = series.filter(function (q) { return q.date >= lo && q.date <= p.date; })
                       .map(function (q) { return q.value; });
      var avg = vals.length ? round2(vals.reduce(function (a, b) { return a + b; }, 0) / vals.length) : null;
      return { date: p.date, value: avg };
    });
  }

  function label(d, fmt) {
    if (fmt === 'monthDay') return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
    return d.toLocaleDateString('en-US', { month: 'short', year: 'numeric' }); // monthYear
  }

  // ---- query helpers over DB ---------------------------------------------
  function sortedHabits(includeArchived) {
    return db().habits
      .filter(function (h) { return includeArchived || !h.archived; })
      .sort(function (a, b) { return a.sort_order - b.sort_order || a.id - b.id; });
  }
  function getHabit(id) {
    var m = db().habits.filter(function (h) { return h.id === id; });
    return m.length ? m[0] : null;
  }
  function entriesFor(id) {
    return db().entries.filter(function (e) { return e.habit_id === id; });
  }
  function doneDates(id, start, end) {
    return entriesFor(id)
      .filter(function (e) { return (!start || e.date >= start) && (!end || e.date <= end); })
      .map(function (e) { return e.date; })
      .sort();
  }
  function lastDoneMap() {
    var m = {};
    db().entries.forEach(function (e) {
      if (!m[e.habit_id] || e.date > m[e.habit_id]) m[e.habit_id] = e.date;
    });
    return m;
  }

  // ---- endpoint handlers -------------------------------------------------
  function neglectThreshold() { return db().settings.neglect_threshold_days || 7; }
  function fireThreshold() { return db().settings.fire_threshold_days || 7; }

  function getNeglected(threshold) {
    var t = threshold != null ? threshold : neglectThreshold();
    if (t < 1) t = 1;
    var today = todayISO();
    var last = lastDoneMap();
    var out = [];
    sortedHabits(false).forEach(function (h) {
      var ld = last[h.id];
      if (ld == null) { out.push({ habit: h, last_done: null, days_since: null }); return; }
      var ds = diffDays(today, ld);
      if (ds >= t) out.push({ habit: h, last_done: ld, days_since: ds });
    });
    out.sort(function (a, b) {
      var ax = a.days_since != null, bx = b.days_since != null;
      if (ax !== bx) return (ax ? 1 : 0) - (bx ? 1 : 0); // never-logged first
      return (b.days_since || 0) - (a.days_since || 0);
    });
    return { threshold_days: t, neglected: out };
  }

  function getStreaks() {
    var today = todayISO();
    var result = {};
    sortedHabits(false).forEach(function (h) {
      result[h.id] = streaks(doneDates(h.id), today).current;
    });
    return { streaks: result, fire_threshold_days: fireThreshold() };
  }

  function getInsights(id, start, end) {
    var habit = getHabit(id);
    if (!habit) return { __status: 404, error: 'habit not found' };

    if (habit.type === 'numeric') {
      var series = entriesFor(id)
        .filter(function (e) { return e.date >= start && e.date <= end; })
        .sort(function (a, b) { return a.date < b.date ? -1 : 1; })
        .map(function (e) { return { date: e.date, value: e.value }; });
      var values = series.map(function (p) { return p.value; });
      var sum = values.reduce(function (a, b) { return a + b; }, 0);
      return {
        habit: habit, kind: 'numeric', series: series,
        avg7: rollingAvg(series, 7), avg30: rollingAvg(series, 30),
        summary: {
          count: values.length,
          total: values.length ? round2(sum) : 0,
          average: values.length ? round2(sum / values.length) : null,
          min: values.length ? Math.min.apply(null, values) : null,
          max: values.length ? Math.max.apply(null, values) : null
        }
      };
    }

    // boolean
    var done = {};
    doneDates(id, start, end).forEach(function (d) { done[d] = true; });
    var created = habit.created_at;
    var effStart = start > created ? start : created;
    var today = todayISO();
    var effEnd = end < today ? end : today;

    var span = diffDays(end, start);
    var granularity = span <= 92 ? 'week' : 'month';
    var buckets = {};

    function bucketKey(d) {
      if (granularity === 'week') {
        var wd = (d.getDay() + 6) % 7; // Monday=0
        var monday = addDays(d, -wd);
        return [toISO(monday), label(monday, 'monthDay')];
      }
      return [d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0'), label(d, 'monthYear')];
    }

    if (effStart <= effEnd) {
      for (var cur = fromISO(effStart); toISO(cur) <= effEnd; cur = addDays(cur, 1)) {
        var kl = bucketKey(cur);
        var b = buckets[kl[0]] || (buckets[kl[0]] = { label: kl[1], done: 0, total: 0 });
        b.total += 1;
        if (done[toISO(cur)]) b.done += 1;
      }
    }

    var bucketList = Object.keys(buckets).sort().map(function (k) {
      var v = buckets[k];
      return { label: v.label, done: v.done, total: v.total, key: k,
        rate: v.total ? Math.round(100 * v.done / v.total) : 0 };
    });

    var totalDays = effStart <= effEnd ? diffDays(effEnd, effStart) + 1 : 0;
    var doneInRange = Object.keys(done).filter(function (d) {
      return d >= effStart && d <= effEnd;
    }).length;
    var rate = totalDays ? Math.round(100 * doneInRange / totalDays) : 0;
    var s = streaks(doneDates(id), todayISO());

    return {
      habit: habit, kind: 'boolean', granularity: granularity, buckets: bucketList,
      summary: { done: doneInRange, total_days: totalDays, rate: rate, current: s.current, best: s.best }
    };
  }

  function getHistory(start, end) {
    var grid = {};
    db().entries.forEach(function (e) {
      if (e.date >= start && e.date <= end) {
        (grid[e.date] || (grid[e.date] = {}))[String(e.habit_id)] = e.value;
      }
    });
    var notes = {};
    Object.keys(db().notes).forEach(function (d) {
      if (d >= start && d <= end) notes[d] = db().notes[d];
    });
    return { grid: grid, notes: notes };
  }

  function getDay(day) {
    var entries = {};
    db().entries.forEach(function (e) {
      if (e.date === day) entries[String(e.habit_id)] = e.value;
    });
    return { date: day, entries: entries, note: db().notes[day] || '' };
  }

  function setEntry(body) {
    var id = body.habit_id;
    if (!getHabit(id)) return { __status: 404, error: 'habit not found' };
    var list = db().entries;
    var idx = -1;
    for (var i = 0; i < list.length; i++) {
      if (list[i].habit_id === id && list[i].date === body.date) { idx = i; break; }
    }
    if (body.value == null) { if (idx >= 0) list.splice(idx, 1); }
    else if (idx >= 0) list[idx].value = body.value;
    else list.push({ habit_id: id, date: body.date, value: body.value });
    commit();
    return { ok: true };
  }

  function setNote(body) {
    if (body.note && body.note.trim()) db().notes[body.date] = body.note;
    else delete db().notes[body.date];
    commit();
    return { ok: true };
  }

  function createHabit(body) {
    if (body.type !== 'boolean' && body.type !== 'numeric') return { __status: 400, error: "type must be 'boolean' or 'numeric'" };
    var name = (body.name || '').trim();
    if (!name) return { __status: 400, error: 'name is required' };
    var unit = body.type === 'boolean' ? null : (body.unit ? body.unit.trim() : null);
    var nextOrder = db().habits.reduce(function (m, h) { return Math.max(m, h.sort_order); }, -1) + 1;
    var habit = {
      id: db().nextId++, name: name, type: body.type, unit: unit,
      step: body.step == null ? 1 : body.step, sort_order: nextOrder,
      archived: 0, created_at: todayISO()
    };
    db().habits.push(habit);
    commit();
    return habit;
  }

  function updateHabit(id, body) {
    var h = getHabit(id);
    if (!h) return { __status: 404, error: 'habit not found' };
    if ('name' in body && body.name != null) h.name = body.name.trim();
    if ('unit' in body && body.unit !== undefined) h.unit = body.unit;
    if ('step' in body && body.step != null) h.step = body.step;
    if ('archived' in body && body.archived != null) h.archived = body.archived ? 1 : 0;
    commit();
    return h;
  }

  function reorder(ids) {
    ids.forEach(function (id, i) { var h = getHabit(id); if (h) h.sort_order = i; });
    commit();
    return { ok: true };
  }

  function updateSettings(body) {
    if (body.neglect_threshold_days != null) {
      if (body.neglect_threshold_days < 1) return { __status: 400, error: 'neglect_threshold_days must be >= 1' };
      db().settings.neglect_threshold_days = body.neglect_threshold_days;
    }
    if (body.fire_threshold_days != null) {
      if (body.fire_threshold_days < 1) return { __status: 400, error: 'fire_threshold_days must be >= 1' };
      db().settings.fire_threshold_days = body.fire_threshold_days;
    }
    commit();
    return { neglect_threshold_days: neglectThreshold(), fire_threshold_days: fireThreshold() };
  }

  // ---- router ------------------------------------------------------------
  function route(method, path, params, body) {
    // /api/habits
    if (path === '/api/habits' && method === 'GET') {
      return sortedHabits(params.get('include_archived') === 'true');
    }
    if (path === '/api/habits' && method === 'POST') return createHabit(body);
    if (path === '/api/habits/reorder' && method === 'POST') return reorder(body.ordered_ids || []);
    var mHabit = path.match(/^\/api\/habits\/(\d+)$/);
    if (mHabit && method === 'PATCH') return updateHabit(+mHabit[1], body);

    // /api/day/{day}
    var mDay = path.match(/^\/api\/day\/(.+)$/);
    if (mDay && method === 'GET') return getDay(mDay[1]);

    if (path === '/api/entries' && method === 'PUT') return setEntry(body);
    if (path === '/api/notes' && method === 'PUT') return setNote(body);

    if (path === '/api/history' && method === 'GET') return getHistory(params.get('start'), params.get('end'));

    if (path === '/api/settings' && method === 'GET') {
      return { neglect_threshold_days: neglectThreshold(), fire_threshold_days: fireThreshold() };
    }
    if (path === '/api/settings' && method === 'PUT') return updateSettings(body);

    if (path === '/api/neglected' && method === 'GET') {
      var t = params.get('threshold_days');
      return getNeglected(t != null ? +t : null);
    }
    if (path === '/api/streaks' && method === 'GET') return getStreaks();

    var mIns = path.match(/^\/api\/insights\/(\d+)$/);
    if (mIns && method === 'GET') return getInsights(+mIns[1], params.get('start'), params.get('end'));

    if (path === '/api/health' && method === 'GET') return { ok: true, today: todayISO() };

    return { __status: 404, error: 'not found' };
  }

  // ---- fetch override ----------------------------------------------------
  var realFetch = window.fetch ? window.fetch.bind(window) : null;

  window.fetch = function (input, init) {
    var url = typeof input === 'string' ? input : (input && input.url) || '';
    var u;
    try { u = new URL(url, window.location.origin); } catch (e) { u = null; }

    if (u && u.pathname.indexOf('/api/') === 0) {
      var method = (init && init.method) || (typeof input !== 'string' && input.method) || 'GET';
      method = method.toUpperCase();
      var body = null;
      if (init && init.body) { try { body = JSON.parse(init.body); } catch (e) { body = null; } }

      var result;
      try { result = route(method, u.pathname, u.searchParams, body); }
      catch (err) { result = { __status: 500, error: String(err) }; }

      var status = 200;
      if (result && result.__status) { status = result.__status; result = { error: result.error }; }

      return Promise.resolve(new Response(JSON.stringify(result), {
        status: status,
        headers: { 'Content-Type': 'application/json' }
      }));
    }

    // Non-API requests (CDN scripts don't come through here) fall back.
    if (realFetch) return realFetch(input, init);
    return Promise.reject(new Error('fetch unavailable in demo'));
  };

  // ---- client-side CSV export (replaces GET /api/export.csv) --------------
  window.__demoExportCsv = function () {
    var byId = {};
    db().habits.forEach(function (h) { byId[h.id] = h; });
    var rows = db().entries.slice().sort(function (a, b) {
      if (a.date !== b.date) return a.date < b.date ? -1 : 1;
      return (byId[a.habit_id].sort_order) - (byId[b.habit_id].sort_order);
    });
    var lines = ['date,habit,type,unit,value'];
    rows.forEach(function (e) {
      var h = byId[e.habit_id];
      var cells = [e.date, h.name, h.type, h.unit || '', e.value].map(function (c) {
        c = String(c);
        return /[",\n]/.test(c) ? '"' + c.replace(/"/g, '""') + '"' : c;
      });
      lines.push(cells.join(','));
    });
    var blob = new Blob([lines.join('\n')], { type: 'text/csv' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'habit-garden-demo-export-' + todayISO() + '.csv';
    a.click();
    URL.revokeObjectURL(a.href);
  };

  // ---- demo banner + reset button ----------------------------------------
  function injectDemoUI() {
    var bar = document.createElement('div');
    // Float above the fixed bottom nav (≈72px tall) so it never covers the
    // Today tab; keep clear of the safe-area inset on phones.
    bar.style.cssText = 'position:fixed;left:12px;bottom:calc(72px + env(safe-area-inset-bottom) + 12px);' +
      'z-index:9999;display:flex;gap:8px;max-width:calc(100vw - 24px);' +
      'align-items:center;font:500 12px/1.4 system-ui,sans-serif;background:rgba(20,20,20,.82);' +
      'color:#fff;padding:7px 11px;border-radius:999px;box-shadow:0 4px 14px rgba(0,0,0,.28);' +
      'backdrop-filter:blur(4px);';
    var label = document.createElement('span');
    label.textContent = '🌱 Demo — data is stored only in your browser';
    var btn = document.createElement('button');
    btn.textContent = '↺ Reset';
    btn.style.cssText = 'cursor:pointer;border:0;border-radius:999px;padding:4px 10px;' +
      'font:600 12px system-ui,sans-serif;background:#22c55e;color:#04310f;';
    btn.onclick = function () {
      if (!confirm('Reset the demo? This clears your sample data in this browser and reloads with a fresh set.')) return;
      try { localStorage.removeItem(STORE_KEY); } catch (e) {}
      location.reload();
    };
    bar.appendChild(label);
    bar.appendChild(btn);
    document.body.appendChild(bar);
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', injectDemoUI);
  } else {
    injectDemoUI();
  }
})();
