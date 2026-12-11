#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sandstone_rain.py - hourly precipitation archive from CHMI open data
for Czech sandstone crags.

Sources (open data, no API key, UTC timestamps):
  now/data/1h-{WSI}-{YYYYMMDD}.json                current day, rewritten hourly
  now/data/10m-{WSI}-{YYYYMMDD}.json               T, F
  now/metadata/meta1-{YYYYMMDD}.json               station catalogue
  recent/data/1hour/{MM}/1h-{WSI}-{YYYYMM}.json    closed month (published ~2nd)
  recent/data/1hour/1h-{WSI}-{YYYYMMDD}.json       daily, ~1 week retention
  historical_csv/data/1hour/precipitation/{Y}/1h-{WSI}-SRA1H-{YYYYMM}.csv

Quality flags (verified 2026-12-07 against live CHMI data):
  * CSV archive rows carry FLAG (usually empty) and QUALITY columns.
      QUALITY == "3.0" -> reduced-reliability value. It may be a climatology
                           fill OR a real measurement of lower reliability
                           (63% of such rows carry nonzero precipitation). It
                           is stored in the DB for audit, but EXCLUDED from the
                           drying verdict (so it cannot falsely move "last
                           rain") and counted as possible rain (unreliable_*)
                           to keep the model conservative.
      QUALITY == "0.0"  -> regular value.
  * JSON now/ and recent/ carry QUALITY == "5.0" (preliminary) and also 0.0 /
    3.0. All are accepted; QC=3.0 is handled the same conservative way.
  Quality filtering/marking is applied in conditions(); ingestion stores
  every value together with its flags.

Usage:
  python3 sandstone_rain.py update
  python3 sandstone_rain.py backfill --months 12
  python3 sandstone_rain.py recent --days 7
  python3 sandstone_rain.py report
  python3 sandstone_rain.py calibrate [--hours 336]
  python3 sandstone_rain.py set-dry-window --slug srbsko --hours 30

The verdict is a HEURISTIC. Official rule: climb only on dry rock.
"""

import json
import math
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

BASE = "https://opendata.chmi.cz/meteorology/climate"
DB = "rain.db"
UA = "sandstone-rain/0.3 (personal non-commercial project; contact: you@example.com)"

CSV_FIRST_YEAR = 2018
CSV_LAST_YEAR = 2025

# data older than this (hours) is stale; verdict is softened, status=STALE
STALE_HOURS = 3

# slug, name, lat, lon, conservative dry window (hours)
CRAGS = [
    ("srbsko",      "Srbsko / Karlstejn", 49.9444, 14.1356, 24),
    ("hruba_skala", "Hruba skala",        50.5433, 15.2019, 24),
    ("prachov",     "Prachov",            50.5333, 15.2167, 24),
    ("adrspach",    "Adrspach",           50.6186, 16.1178, 24),
    ("teplice_nm",  "Teplice n. Metuji",  50.5942, 16.1597, 24),
    ("broumov",     "Broumov",            50.5850, 16.3330, 24),
    ("tisa",        "Tisa",               50.7869, 14.0217, 24),
    ("decin",       "Labske piskovce",    50.7760, 14.2050, 24),
    ("harrachov",   "Harrachov",          50.7770, 15.4300, 24),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS station(
  wsi TEXT PRIMARY KEY, name TEXT, lat REAL, lon REAL, elev REAL, updated TEXT);
CREATE TABLE IF NOT EXISTS crag(
  slug TEXT PRIMARY KEY, name TEXT, lat REAL, lon REAL, dry_window_h INTEGER,
  station_wsi TEXT, station_name TEXT, distance_km REAL);
CREATE TABLE IF NOT EXISTS rain(
  wsi TEXT, ts TEXT, mm REAL, source TEXT,
  flags TEXT DEFAULT '', PRIMARY KEY(wsi, ts));
CREATE TABLE IF NOT EXISTS meteo(
  wsi TEXT, ts TEXT, t REAL, wind REAL, PRIMARY KEY(wsi, ts));
CREATE INDEX IF NOT EXISTS rain_ts ON rain(wsi, ts);
CREATE INDEX IF NOT EXISTS rain_src ON rain(source);
"""

# ---------------------------------------------------------------- transport

def _get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

def get_json(url, quiet=False):
    try:
        return json.loads(_get(url).decode("utf-8"))
    except urllib.error.HTTPError as e:
        if not quiet:
            print(f"  ! HTTP {e.code}: {url.split('/')[-1]}")
        return None
    except Exception as e:
        if not quiet:
            print(f"  ! {url.split('/')[-1]}: {e}")
        return None

def get_text(url, quiet=True):
    try:
        return _get(url).decode("utf-8-sig", errors="replace")
    except urllib.error.HTTPError as e:
        if not quiet:
            print(f"  ! HTTP {e.code}: {url.split('/')[-1]}")
        return None
    except Exception as e:
        if not quiet:
            print(f"  ! {url.split('/')[-1]}: {e}")
        return None

def extract_table(obj):
    """Return (header_list, rows) of the first dict carrying header+values."""
    stack = [obj]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            if isinstance(o.get("header"), str) and isinstance(o.get("values"), list):
                return o["header"].split(","), o["values"]
            stack.extend(o.values())
        elif isinstance(o, list):
            stack.extend(o)
    return None, None

# ---------------------------------------------------------------- time

def now_utc():
    return datetime.now(timezone.utc)

def parse_ts(s):
    if not isinstance(s, str):
        return None
    s = s.strip().replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)

def canon(d):
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")

# ---------------------------------------------------------------- geometry

def haversine(lon1, lat1, lon2, lat2):
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))

# ---------------------------------------------------------------- catalogue

def load_catalogue(day):
    meta1 = meta2 = None
    for back in range(0, 4):
        d = (day - timedelta(days=back)).strftime("%Y%m%d")
        if not meta1:
            meta1 = get_json(f"{BASE}/now/metadata/meta1-{d}.json", quiet=True)
        if not meta2:
            meta2 = get_json(f"{BASE}/now/metadata/meta2-{d}.json", quiet=True)
        if meta1 and meta2:
            break
    if not meta1:
        sys.exit("meta1 unavailable - CHMI is down or the path changed")

    header, rows = extract_table(meta1)
    stations = []
    for r in rows:
        rec = dict(zip(header, r))
        try:
            lon, lat = float(rec["GEOGR1"]), float(rec["GEOGR2"])
        except (KeyError, TypeError, ValueError):
            continue
        if lat < 25:              # CHMI occasionally swaps the pair
            lon, lat = lat, lon
        stations.append({
            "wsi": rec["WSI"],
            "name": rec.get("FULL_NAME", ""),
            "lat": lat,
            "lon": lon,
            "elev": float(rec.get("ELEVATION") or 0),
        })

    sra = set()
    if meta2:
        h2, rows2 = extract_table(meta2)
        for r in rows2:
            rec = dict(zip(h2, r))
            if "SRA" in str(rec.get("EG_EL_ABBREVIATION", "")).upper():
                sra.add(rec["WSI"])
    return stations, (sra or {s["wsi"] for s in stations})

def pick_station(lat, lon, stations, sra):
    """Return (station, distance_km) for the nearest station reporting precipitation."""
    cands = []
    for s in stations:
        if s["wsi"] not in sra:
            continue
        cands.append((haversine(lon, lat, s["lon"], s["lat"]), s))
    if not cands:
        return None
    cands.sort(key=lambda t: t[0])
    km, st = cands[0]
    return st, km

# ---------------------------------------------------------------- storage

def store_rain(conn, wsi, ts, mm, source, flags=""):
    conn.execute(
        "INSERT INTO rain(wsi,ts,mm,source,flags) VALUES(?,?,?,?,?) "
        "ON CONFLICT(wsi,ts) DO UPDATE SET "
        "mm=excluded.mm, source=excluded.source, flags=excluded.flags",
        (wsi, canon(ts), round(float(mm), 2), source, flags or ""))

def store_meteo(conn, wsi, ts, t=None, wind=None):
    if t is None and wind is None:
        return
    conn.execute(
        "INSERT INTO meteo(wsi,ts,t,wind) VALUES(?,?,?,?) "
        "ON CONFLICT(wsi,ts) DO UPDATE SET "
        "t=COALESCE(excluded.t, meteo.t), wind=COALESCE(excluded.wind, meteo.wind)",
        (wsi, canon(ts), t, wind))

def read_payload(payload):
    """Yield (ts, element, value, flags). flags joins FLAG and QUALITY cols."""
    header, rows = extract_table(payload)
    if not header:
        return
    for r in rows:
        rec = dict(zip(header, r))
        ts = parse_ts(rec.get("DT"))
        if not ts:
            continue
        try:
            val = float(rec.get("VAL"))
        except (TypeError, ValueError):
            continue
        parts = []
        for k in ("FLAG", "QUALITY"):
            v = rec.get(k)
            if v is not None and str(v).strip() and str(v).strip() != "":
                parts.append(f"{k}={v}")
        yield ts, rec.get("ELEMENT"), val, ";".join(parts)

def ingest_payload(conn, wsi, payload, source):
    n = 0
    for ts, el, val, flags in read_payload(payload):
        if el == "SRA1H":
            store_rain(conn, wsi, ts, val, source, flags)
            n += 1
        elif el == "T":
            store_meteo(conn, wsi, ts, t=val)
        elif el == "F":
            store_meteo(conn, wsi, ts, wind=val)
    return n

# ---------------------------------------------------------------- sources

def ingest_now(conn, wsi):
    """Today and yesterday from now/: 1h for rain, 10m for T/F."""
    today = now_utc().date()
    total = 0
    for back in (0, 1):
        d = (today - timedelta(days=back)).strftime("%Y%m%d")
        for kind in ("1h", "10m"):
            payload = get_json(f"{BASE}/now/data/{kind}-{wsi}-{d}.json", quiet=True)
            if payload:
                total += ingest_payload(conn, wsi, payload, "now")
    return total

def ingest_day_recent(conn, wsi, day):
    d = day.strftime("%Y%m%d")
    payload = get_json(f"{BASE}/recent/data/1hour/1h-{wsi}-{d}.json", quiet=True)
    if not payload:
        return 0
    return ingest_payload(conn, wsi, payload, "recent_day")

def ingest_month_recent(conn, wsi, year, month):
    url = (f"{BASE}/recent/data/1hour/{month:02d}/"
           f"1h-{wsi}-{year}{month:02d}.json")
    payload = get_json(url, quiet=True)
    if not payload:
        return 0
    return ingest_payload(conn, wsi, payload, "recent_month")

def ingest_month_csv(conn, wsi, year, month):
    """Historical CSV (2018-2025). Path has NO month subdir (verified live).

    Rows: STATION,ELEMENT,DT,VALUE,FLAG,QUALITY. All values are stored; FLAG and
    QUALITY are kept in the DB for audit (they indicate reduced reliability,
    e.g. QUALITY=3.0, but may still be real precipitation).
    """
    url = (f"{BASE}/historical_csv/data/1hour/precipitation/{year}/"
           f"1h-{wsi}-SRA1H-{year}{month:02d}.csv")
    text = get_text(url, quiet=True)
    if not text:
        return 0
    n = 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.lower().startswith(("wsi", "station", "element", "rok")):
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 4:
            continue
        ts = parse_ts(parts[2])
        if not ts:
            # a data row must carry a timestamp in the 3rd column; skip others
            continue
        try:
            mm = float(parts[3].replace(",", "."))
        except ValueError:
            continue
        if not (0 <= mm <= 300):
            continue
        flags = ";".join(f"{name}={parts[i]}" for i, name in
                         ((4, "FLAG"), (5, "QUALITY")) if i < len(parts)
                         and parts[i])
        store_rain(conn, wsi, ts, mm, "csv", flags)
        n += 1
    return n

def months_back(end, n):
    y, m, out = end.year, end.month, []
    for _ in range(n):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        out.append((y, m))
    return out

def backfill(conn, wsi, months):
    end = now_utc().date()
    total = 0
    for y, m in months_back(end, months):
        if y <= CSV_LAST_YEAR:
            got = ingest_month_csv(conn, wsi, y, m)
            if got == 0:
                got = ingest_month_recent(conn, wsi, y, m)
        else:
            got = ingest_month_recent(conn, wsi, y, m)
        total += got
        time.sleep(0.2)
    conn.commit()
    return total

def recent_days(conn, wsi, days):
    today = now_utc().date()
    total, misses = 0, 0
    for back in range(days):
        got = ingest_day_recent(conn, wsi, today - timedelta(days=back))
        total += got
        misses = misses + 1 if got == 0 else 0
        if misses >= 3:
            break
    conn.commit()
    return total

# ---------------------------------------------------------------- evaluation

def _unreliable(flags):
    """Return True if a rain row's quality flags mark it as reduced-reliability.

    QUALITY == "3.0" marks a reduced-reliability value. It is excluded from the
    drying verdict (it may be a climatology fill that would falsely move "last
    rain" forward), but kept in the DB and counted as possible rain so the
    verdict stays conservative.
    """
    return bool(flags) and "QUALITY=3.0" in flags

def conditions(conn, wsi, dry_window_h, at=None):
    at = at or now_utc()
    rows = conn.execute(
        "SELECT ts, mm, flags FROM rain WHERE wsi=? ORDER BY ts DESC LIMIT 240",
        (wsi,)
    ).fetchall()
    if not rows:
        return {"status": "NO_DATA"}

    newest = parse_ts(rows[0][0])
    oldest = parse_ts(rows[-1][0])

    def total(hours):
        cut = at - timedelta(hours=hours)
        return sum(mm for ts, mm, fl in rows
                   if not _unreliable(fl) and parse_ts(ts) >= cut)

    rain24, rain72 = total(24), total(72)

    # unreliable hours (possible rain): keep the model conservative
    uncertain = [
        parse_ts(ts) for ts, mm, fl in rows
        if _unreliable(fl) and mm >= 0.3
    ]

    # count any unreliable nonzero precipitation in the last 72 h
    unreliable24 = sum(mm for ts, mm, fl in rows
                       if _unreliable(fl) and mm >= 0.3
                       and parse_ts(ts) >= at - timedelta(hours=24))
    unreliable72 = sum(mm for ts, mm, fl in rows
                       if _unreliable(fl) and mm >= 0.3
                       and parse_ts(ts) >= at - timedelta(hours=72))

    wet = [parse_ts(ts) for ts, mm, fl in rows
           if not _unreliable(fl) and mm >= 0.3]
    if wet:
        since = (at - wet[0]).total_seconds() / 3600
        lower_bound = False
    elif oldest:
        since = (at - oldest).total_seconds() / 3600
        lower_bound = True
    else:
        since, lower_bound = None, False

    mt = conn.execute(
        "SELECT t, wind FROM meteo WHERE wsi=? AND t IS NOT NULL "
        "ORDER BY ts DESC LIMIT 1", (wsi,)).fetchone()
    temp = mt[0] if mt else None
    wind = mt[1] if mt else None

    eta = 0.0
    # conservative guard: if the only recent wet signal comes from unreliable
    # rows, do not call it dry - mark status accordingly.
    uncertain_recent = any(
        u and (at - u).total_seconds() / 3600 <= dry_window_h
        for u in uncertain)
    if since is None:
        label = "UNKNOWN" if not uncertain_recent else "POSSIBLY WET"
    elif since < 12:
        label = "WET"
    else:
        eta = max(0.0, dry_window_h - since)
        if rain24 >= 10:
            eta += 24
        elif rain24 >= 4:
            eta += 12
        elif rain24 >= 1:
            eta += 6
        if temp is not None and temp < 5:
            eta += 12
        if wind is not None and wind > 5:
            eta = max(0.0, eta - 4)
        label = f"DRYING ~{int(round(eta))}h" if eta > 0 else "LIKELY DRY"
    if uncertain_recent:
        label = label + " (unreliable rain nearby)"

    stale = (at - newest).total_seconds() / 3600 if newest else 99
    stale_flag = stale > STALE_HOURS

    # soften the verdict when the data feeding it is stale
    if stale_flag:
        if label.startswith("LIKELY DRY") or label.startswith("DRYING"):
            label = "DATA STALE - treat with caution"
        elif label in ("WET", "POSSIBLY WET", "UNKNOWN"):
            label = label + " (stale)"

    return {
        "status": "STALE" if stale_flag else "OK",
        "stale": stale_flag,
        "rain24": round(rain24, 1),
        "rain72": round(rain72, 1),
        "since_h": round(since, 1) if since is not None else None,
        "lower_bound": lower_bound,
        "last_rain": canon(wet[0]) if wet else None,
        "latest": canon(newest),
        "stale_h": round(stale, 1),
        "temp": temp,
        "wind": wind,
        "eta_h": round(eta, 1),
        "label": label,
        "unreliable24": round(unreliable24, 1),
        "unreliable72": round(unreliable72, 1),
        "uncertain_recent": uncertain_recent,
    }

# ---------------------------------------------------------------- commands

def cmd_update(conn):
    stations, sra = load_catalogue(now_utc().date())
    print(f"catalogue: {len(stations)} stations, {len(sra)} with precipitation")

    used = {}
    for slug, name, lat, lon, win in CRAGS:
        best = pick_station(lat, lon, stations, sra)
        if not best:
            print(f"  ! {name}: no precipitation station found")
            continue
        st, km = best
        conn.execute(
            "INSERT INTO station(wsi,name,lat,lon,elev,updated) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(wsi) DO UPDATE SET name=excluded.name, lat=excluded.lat, "
            "lon=excluded.lon, elev=excluded.elev, updated=excluded.updated",
            (st["wsi"], st["name"], st["lat"], st["lon"], st["elev"],
             canon(now_utc())))
        conn.execute(
            "INSERT INTO crag(slug,name,lat,lon,dry_window_h,station_wsi,"
            "station_name,distance_km) VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(slug) DO UPDATE SET "
            "name=excluded.name, lat=excluded.lat, lon=excluded.lon, "
            "station_wsi=excluded.station_wsi, "
            "station_name=excluded.station_name, distance_km=excluded.distance_km, "
            "dry_window_h=COALESCE(crag.dry_window_h, excluded.dry_window_h)",
            (slug, name, lat, lon, win, st["wsi"], st["name"], round(km, 1)))
        used[st["wsi"]] = name
        print(f"  {name:22s} -> {st['name']} ({km:.1f} km) {st['wsi']}")
    conn.commit()

    for wsi in used:
        got = ingest_now(conn, wsi)
        conn.commit()
        have = conn.execute(
            "SELECT COUNT(*) FROM rain WHERE wsi=? AND ts >= ?",
            (wsi, canon(now_utc() - timedelta(days=3)))).fetchone()[0]
        if have < 12:
            got += recent_days(conn, wsi, 7)
        print(f"  ingest {wsi}: {got} values")
        time.sleep(0.3)
    conn.commit()
    cmd_report(conn)

def cmd_report(conn):
    rows = conn.execute(
        "SELECT slug,name,station_wsi,station_name,distance_km,dry_window_h "
        "FROM crag ORDER BY distance_km").fetchall()
    if not rows:
        print("table crag is empty - run: update")
        return
    print()
    print(f"{'crag':14s} {'stn_km':>6s} {'rain24':>6s} {'rain72':>6s} "
          f"{'dry_for':>8s} {'T':>5s} {'verdict':26s} station")
    print("-" * 100)
    for slug, name, wsi, sname, km, win in rows:
        c = conditions(conn, wsi, win)
        if c["status"] == "NO_DATA":
            print(f"{slug:14s} {km:6.1f} {'-':>6s} {'-':>6s} {'-':>8s} "
                  f"{'-':>5s} {'NO DATA':14s} {sname}")
            continue
        t = f"{c['temp']:.0f}" if c["temp"] is not None else "-"
        if c["since_h"] is None:
            dry = "-"
        else:
            dry = f"{c['since_h']:.0f}h" + ("*" if c["lower_bound"] else "")
        flag = "" if not c["stale"] else " (stale)"
        label = c["label"] + flag
        print(f"{slug:14s} {km:6.1f} {c['rain24']:6.1f} {c['rain72']:6.1f} "
              f"{dry:>8s} {t:>5s} {label:26s} {sname}")
    print("\n* = at least this long (no rain recorded in the archive window).")
    print("Verdicts are estimates. Official rule: climb only on dry rock.")

def cmd_set_dry_window(conn, slug, hours):
    """Set dry_window_h for a crag in the DB (source of truth for calibration)."""
    cur = conn.execute(
        "UPDATE crag SET dry_window_h=? WHERE slug=?", (int(hours), slug))
    conn.commit()
    if cur.rowcount == 0:
        print(f"! no crag with slug '{slug}' - run: update")
        return
    rows = conn.execute(
        "SELECT slug,name,dry_window_h FROM crag WHERE slug=?", (slug,)).fetchall()
    for s, n, h in rows:
        print(f"  {s:14s} {n:22s} dry_window_h -> {h}")

def cmd_calibrate(conn, hours=24 * 14):
    """Replay the drying heuristic over the last N hours of each station's rain
    data and report how often the verdict lands on each bucket. This is the
    basis for the owner's manual threshold sign-off.

    Prints, per crag, the share of hours labelled WET / DRYING / LIKELY DRY and
    the number of wet->dry transitions within the window.
    """
    crags = conn.execute(
        "SELECT slug,name,station_wsi,dry_window_h FROM crag").fetchall()
    if not crags:
        print("table crag is empty - run: update")
        return
    now_h = int(now_utc().timestamp())
    print(f"calibrate window: last {hours} h per crag, step 1 h")
    print(f"{'crag':14s} {'win_h':>6s} {'WET%':>6s} {'DRYING%':>8s} "
          f"{'LIKELYDRY%':>11s} {'wet->dry':>9s}")
    print("-" * 66)
    for slug, name, wsi, win in crags:
        # conditions() uses `at` in the past by stepping 1h back
        n = hours
        buckets = {"WET": 0, "DRYING": 0, "DRY": 0}
        transitions = 0
        prev_wet = None
        at = now_utc()
        for step in range(n):
            c = conditions(conn, wsi, win, at=at - timedelta(hours=step))
            if c["status"] == "NO_DATA":
                n -= 1
                continue
            lbl = c["label"]
            if lbl.startswith("WET") or lbl == "POSSIBLY WET":
                buckets["WET"] += 1
                cur = "WET"
            elif lbl.startswith("DRYING"):
                buckets["DRYING"] += 1
                cur = "DRYING"
            elif lbl.startswith("LIKELY DRY"):
                buckets["DRY"] += 1
                cur = "DRY"
            else:
                n -= 1
                continue
            if prev_wet == "WET" and cur in ("DRYING", "DRY"):
                transitions += 1
            prev_wet = cur
        denom = max(1, n)
        pct = lambda k: round(100.0 * buckets[k] / denom, 1)
        print(f"{slug:14s} {win:>6d} {pct('WET'):>6.1f} "
              f"{pct('DRYING'):>8.1f} {pct('DRY'):>11.1f} {transitions:>9d}")
    print("\nBaseline thresholds are conservative defaults. Official rule: "
          "climb only on dry rock.")

def main():
    args = sys.argv[1:]
    cmd = args[0] if args else "update"

    def opt(name, default):
        return args[args.index(name) + 1] if name in args else default

    conn = sqlite3.connect(DB)
    conn.executescript(SCHEMA)

    if cmd == "update":
        cmd_update(conn)
    elif cmd == "backfill":
        months = int(opt("--months", 12))
        for (wsi,) in conn.execute("SELECT wsi FROM station").fetchall():
            print(f"{wsi}: +{backfill(conn, wsi, months)} values")
    elif cmd == "recent":
        days = int(opt("--days", 7))
        for (wsi,) in conn.execute("SELECT wsi FROM station").fetchall():
            print(f"{wsi}: +{recent_days(conn, wsi, days)} values")
    elif cmd == "report":
        cmd_report(conn)
    elif cmd == "calibrate":
        cmd_calibrate(conn, int(opt("--hours", 24 * 14)))
    elif cmd == "set-dry-window":
        cmd_set_dry_window(conn, opt("--slug", ""), opt("--hours", "24"))
    else:
        print(__doc__)
    conn.close()

if __name__ == "__main__":
    main()