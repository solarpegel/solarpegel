"""Dauerhafter Verlauf auf dem Geraet: Minutenwerte, Ereignisse, Aenderungen.

Minutenwerte sammeln sich im RAM und gehen
alle fuenf Minuten oder vor einer Abfrage auf die Platte. Geloescht wird nichts;
wird der Platz knapp, hoert das Schreiben auf.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

log = logging.getLogger(__name__)

MIN_FREE_BYTES = 100 * 1024 * 1024
MAX_PENDING = 24 * 60
MAX_BUCKETS = 400
# Vor der ersten Zeitsynchronisation steht die Uhr des Pi irgendwo in der Vergangenheit
MIN_TS = 1767225600
COUNTER_LOOKBACK_S = 3 * 86400

POWER = {
    "pv_w": "pv_power_total", "output_w": "grid_power", "battery_w": "bat_power",
    "meter_w": "meter_active_power", "soc": "bat_soc", "battery_temp_c": "bat_temp",
    "device_temp_c": "internal_temp", "pv1_w": "pv1_power", "pv2_w": "pv2_power",
    "pv3_w": "pv3_power", "pv4_w": "pv4_power",
}
# Gesamtzaehler in kWh
COUNTERS = {
    "c_pv": "energy_pv_total", "c_charge": "energy_bat_charge", "c_discharge": "energy_bat_discharge",
    "c_output": "inverter_output_total", "c_input": "inverter_input_total",
}
ENERGY_KEYS = {
    "c_pv": "pv_kwh", "c_output": "output_kwh", "c_input": "drawn_from_socket_kwh",
    "c_charge": "battery_charged_kwh", "c_discharge": "battery_discharged_kwh",
}
_COLUMNS = (*POWER, *COUNTERS)

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS minute (ts INTEGER PRIMARY KEY, {', '.join(c + ' REAL' for c in _COLUMNS)});
CREATE TABLE IF NOT EXISTS event (id INTEGER PRIMARY KEY, ts REAL NOT NULL, end_ts REAL, kind TEXT NOT NULL, detail TEXT);
CREATE INDEX IF NOT EXISTS event_ts ON event (ts);
CREATE TABLE IF NOT EXISTS change (id INTEGER PRIMARY KEY, ts REAL NOT NULL, who TEXT, action TEXT NOT NULL,
    old TEXT, new TEXT, status TEXT NOT NULL, detail TEXT);
CREATE TABLE IF NOT EXISTS pref (key TEXT PRIMARY KEY, value TEXT);
"""


def load_zone(name: str | None):
    try:
        return ZoneInfo(name or "Europe/Berlin")
    except (ZoneInfoNotFoundError, ValueError):
        return datetime.now().astimezone().tzinfo or timezone.utc


class PlantStore:
    def __init__(self, path: Path | str, zone=None):
        self.path = str(path)
        self.zone = zone or load_zone(None)
        self.persistent = self.path != ":memory:"
        self.disk_full = False
        self._pending: list[tuple] = []
        self._lock = threading.RLock()
        try:
            self._db = self._open(self.path)
        except (sqlite3.Error, OSError) as e:
            log.error(f"Verlauf nicht speicherbar ({e}), bleibt im RAM")
            self.persistent = False
            self._db = self._open(":memory:")

    def _open(self, path: str) -> sqlite3.Connection:
        try:
            return self._connect(path)
        except sqlite3.OperationalError:
            raise
        except sqlite3.DatabaseError:
            # Beschaedigt, etwa nach Stromausfall: beiseitelegen, nicht loeschen
            broken = f"{path}.defekt-{int(time.time())}"
            os.replace(path, broken)
            log.error(f"Verlauf beschaedigt, abgelegt als {broken}")
            return self._connect(path)

    @staticmethod
    def _connect(path: str) -> sqlite3.Connection:
        db = sqlite3.connect(path, check_same_thread=False, timeout=5)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.executescript(_SCHEMA)
        except sqlite3.Error:
            db.close()
            raise
        return db

    def close(self) -> None:
        with self._lock:
            try:
                self.flush()
            finally:
                self._db.close()

    # -- Schreiben -----------------------------------------------------------

    def add_minute(self, minute: int, values: dict) -> None:
        ts = minute * 60
        if ts < MIN_TS:
            return
        row = [ts]
        for name in _COLUMNS:
            value = values.get(name)
            row.append(None if value is None else round(value, 2 if name in COUNTERS else 1))
        with self._lock:
            self._pending.append(tuple(row))
            del self._pending[:-MAX_PENDING]

    def flush(self) -> None:
        with self._lock:
            if not self._pending:
                return
            if self.persistent:
                self.disk_full = shutil.disk_usage(os.path.dirname(self.path) or ".").free < MIN_FREE_BYTES
                if self.disk_full:
                    return
            marks = ", ".join("?" * (len(_COLUMNS) + 1))
            with self._db:
                self._db.executemany(f"INSERT OR IGNORE INTO minute VALUES ({marks})", self._pending)
            self._pending.clear()

    def open_event(self, kind: str, detail: dict | None = None, ts: float | None = None) -> None:
        """Beginnt ein Ereignis; laeuft eines dieser Art schon, passiert nichts."""
        with self._lock, self._db:
            if self._db.execute("SELECT 1 FROM event WHERE kind=? AND end_ts IS NULL", (kind,)).fetchone():
                return
            self._db.execute("INSERT INTO event (ts, kind, detail) VALUES (?, ?, ?)",
                             (ts or time.time(), kind, json.dumps(detail or {})))

    def close_event(self, kind: str, ts: float | None = None) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE event SET end_ts=? WHERE kind=? AND end_ts IS NULL", (ts or time.time(), kind))

    def add_event(self, kind: str, detail: dict) -> None:
        now = time.time()
        with self._lock, self._db:
            self._db.execute("INSERT INTO event (ts, end_ts, kind, detail) VALUES (?, ?, ?, ?)",
                             (now, now, kind, json.dumps(detail)))

    def open_kinds(self) -> set[str]:
        with self._lock:
            return {r["kind"] for r in self._db.execute("SELECT kind FROM event WHERE end_ts IS NULL")}

    def add_change(self, who: str, action: str, old: dict, new: dict, status: str, detail: dict | None = None) -> int:
        with self._lock, self._db:
            return self._db.execute(
                "INSERT INTO change (ts, who, action, old, new, status, detail) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (time.time(), who, action, json.dumps(old), json.dumps(new), status, json.dumps(detail or {}))).lastrowid

    def finish_change(self, change_id: int, status: str, detail: dict) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE change SET status=?, detail=? WHERE id=?",
                             (status, json.dumps(detail), change_id))

    def get_pref(self, key: str, default=None):
        with self._lock:
            row = self._db.execute("SELECT value FROM pref WHERE key=?", (key,)).fetchone()
        return default if row is None else json.loads(row["value"])

    def set_pref(self, key: str, value) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO pref VALUES (?, ?)", (key, json.dumps(value)))

    # -- Lesen ---------------------------------------------------------------

    def _rows(self, sql: str, args=()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def iso(self, ts: float | None) -> str | None:
        return None if ts is None else datetime.fromtimestamp(ts, self.zone).isoformat(timespec="seconds")

    def parse(self, text: str) -> float:
        """ISO-Datum oder -Zeit; ohne Zeitzone gilt die Ortszeit der Anlage."""
        moment = datetime.fromisoformat(text)
        return (moment if moment.tzinfo else moment.replace(tzinfo=self.zone)).timestamp()

    def first_ts(self) -> float | None:
        self.flush()
        return self._rows("SELECT MIN(ts) t FROM minute")[0]["t"]

    def _covered(self, start: float, end: float) -> dict:
        total = max(0, int(end // 60) - int(start // 60))
        have = self._rows("SELECT COUNT(*) n FROM minute WHERE ts>=? AND ts<?", (start, end))[0]["n"]
        first = self._rows("SELECT MIN(ts) t FROM minute")[0]["t"]
        missing = max(0, total - have)
        reason = None
        if missing:
            reason = "recording_started_later" if first is None or first > start + 60 else "gap"
        return {"requested_minutes": total, "available_minutes": have, "missing_minutes": missing,
                "missing_reason": reason, "recording_since": self.iso(first)}

    def history(self, start: float, end: float, max_points: int, fields: list[str] | None = None) -> dict:
        self.flush()
        fields = fields or ["pv_w", "output_w", "battery_w", "meter_w", "soc"]
        start, end = start // 60 * 60, end // 60 * 60
        step = max(1, -(-int((end - start) // 60) // max_points)) * 60
        columns = ", ".join(f"ROUND(AVG({f}), 1) {f}" for f in fields)
        rows = self._rows(
            f"SELECT CAST((ts-?)/? AS INTEGER) b, {columns} FROM minute WHERE ts>=? AND ts<? GROUP BY b ORDER BY b",
            (start, step, start, end))
        extremes = ", ".join(f"MIN({f}) lo_{f}, MAX({f}) hi_{f}, AVG({f}) av_{f}" for f in fields)
        total = self._rows(f"SELECT {extremes} FROM minute WHERE ts>=? AND ts<?", (start, end))[0]
        return {
            "from": self.iso(start), "to": self.iso(end), **self._covered(start, end),
            "step_minutes": step // 60,
            "summary": {f: {"min": total[f"lo_{f}"], "max": total[f"hi_{f}"], "avg": round(total[f"av_{f}"], 1)}
                        for f in fields if total[f"av_{f}"] is not None},
            "points": [{"time": self.iso(start + r["b"] * step), **{f: r[f] for f in fields if r[f] is not None}}
                       for r in rows],
        }

    def gaps(self, start: float, end: float, min_minutes: int, limit: int = 100) -> list[dict]:
        self.flush()
        rows = self._rows(
            "SELECT ts, nxt FROM (SELECT ts, LEAD(ts) OVER (ORDER BY ts) nxt FROM minute WHERE ts>=? AND ts<?) "
            "WHERE nxt-ts > ? ORDER BY nxt-ts DESC LIMIT ?", (start, end, min_minutes * 60, limit))
        return [{"from": self.iso(r["ts"] + 60), "to": self.iso(r["nxt"]),
                 "minutes": (r["nxt"] - r["ts"]) // 60 - 1} for r in rows]

    def buckets(self, start: float, end: float, period: str) -> list[tuple[float, float]]:
        moment = datetime.fromtimestamp(start, self.zone).replace(minute=0, second=0, microsecond=0)
        if period != "hour":
            moment = moment.replace(hour=0)
        if period == "week":
            moment -= timedelta(days=moment.weekday())
        if period in ("month", "year"):
            moment = moment.replace(day=1)
        if period == "year":
            moment = moment.replace(month=1)
        if period == "total":
            return [(start, end)]
        result = []
        while moment.timestamp() < end:
            if period == "hour":
                # Ueber UTC, sonst zaehlt die doppelte Stunde im Oktober falsch
                following = (moment.astimezone(timezone.utc) + timedelta(hours=1)).astimezone(self.zone)
            elif period == "day":
                following = moment + timedelta(days=1)
            elif period == "week":
                following = moment + timedelta(days=7)
            elif period == "month":
                following = moment.replace(year=moment.year + moment.month // 12, month=moment.month % 12 + 1)
            else:
                following = moment.replace(year=moment.year + 1)
            result.append((max(start, moment.timestamp()), min(end, following.timestamp())))
            if len(result) > MAX_BUCKETS:
                raise ValueError(f"more than {MAX_BUCKETS} periods, choose a longer period or a shorter range")
            moment = following
        return result

    def _counters_at(self, ts: float) -> sqlite3.Row | None:
        """Letzter Zaehlerstand vor ts, hoechstens drei Tage alt."""
        rows = self._rows(f"SELECT ts, {', '.join(COUNTERS)} FROM minute WHERE ts<? AND ts>=? AND c_pv IS NOT NULL "
                          "ORDER BY ts DESC LIMIT 1", (ts, ts - COUNTER_LOOKBACK_S))
        return rows[0] if rows else None

    def energy(self, start: float, end: float, period: str) -> list[dict]:
        self.flush()
        result = []
        for lo, hi in self.buckets(start, end, period):
            first, last = self._counters_at(lo), self._counters_at(hi)
            if first is None:
                rows = self._rows(f"SELECT ts, {', '.join(COUNTERS)} FROM minute WHERE ts>=? AND ts<? "
                                  "AND c_pv IS NOT NULL ORDER BY ts LIMIT 1", (lo, hi))
                first = rows[0] if rows else None
            covered = self._covered(lo, hi)
            entry = {"from": self.iso(lo), "to": self.iso(hi), "missing_minutes": covered["missing_minutes"]}
            if first is not None and last is not None and last["ts"] >= max(first["ts"], lo):
                entry.update(_energy(first, last))
                # Luecken dazwischen schaden nicht, die Zaehler laufen weiter. Fehlende Raender schon.
                entry["complete"] = first["ts"] <= lo + 300 and last["ts"] >= hi - 600
                if not entry["complete"]:
                    entry["counted_from"], entry["counted_to"] = self.iso(first["ts"]), self.iso(last["ts"] + 60)
            else:
                entry["no_data"] = True
            result.append(entry)
        return result

    def losses(self, start: float, end: float) -> dict:
        self.flush()
        row = self._rows("""
            SELECT SUM(CASE WHEN output_w < -20 AND battery_w < 0 THEN -output_w END) grid_charge,
                   SUM(output_w < -20 AND battery_w < 0) grid_charge_min,
                   SUM(CASE WHEN pv_w < 10 AND ABS(output_w) <= 20 AND battery_w > 0 THEN battery_w END) idle,
                   SUM(pv_w < 10 AND ABS(output_w) <= 20 AND battery_w > 0) idle_min,
                   SUM(CASE WHEN pv_w > 50 AND output_w <= 20 AND meter_w > 50 THEN meter_w END) held,
                   SUM(pv_w > 50 AND output_w <= 20 AND meter_w > 50) held_min
            FROM minute WHERE ts>=? AND ts<?""", (start, end))[0]

        def kwh(value):
            return round((value or 0) / 60000, 3)

        total = self.energy(start, end, "total")[0]
        result = {
            "from": self.iso(start), "to": self.iso(end), **self._covered(start, end),
            "recharge_from_grid": {"kwh": kwh(row["grid_charge"]), "minutes": row["grid_charge_min"] or 0},
            "standby_from_battery": {"kwh": kwh(row["idle"]), "minutes": row["idle_min"] or 0},
            "import_while_sun_goes_to_battery": {"kwh": kwh(row["held"]), "minutes": row["held_min"] or 0},
        }
        if {"pv_kwh", "output_kwh", "drawn_from_socket_kwh", "battery_charged_kwh",
                "battery_discharged_kwh"} <= total.keys():
            in_kwh = total["pv_kwh"] + total["battery_discharged_kwh"] + total["drawn_from_socket_kwh"]
            out_kwh = total["output_kwh"] + total["battery_charged_kwh"]
            result["conversion"] = {"in_kwh": round(in_kwh, 2), "out_kwh": round(out_kwh, 2),
                                    "lost_kwh": round(in_kwh - out_kwh, 2)}
        return result

    def events(self, start: float, limit: int, only_open: bool) -> list[dict]:
        sql = "SELECT * FROM event WHERE (end_ts IS NULL OR end_ts>=?)" + (" AND end_ts IS NULL" if only_open else "")
        return [dict(r) | {"detail": json.loads(r["detail"])}
                for r in self._rows(sql + " ORDER BY ts DESC LIMIT ?", (start, limit))]

    def changes(self, limit: int = 50, change_id: int | None = None) -> list[dict]:
        sql, args = "SELECT * FROM change ORDER BY id DESC LIMIT ?", (limit,)
        if change_id is not None:
            sql, args = "SELECT * FROM change WHERE id=?", (change_id,)
        return [dict(r) | {k: json.loads(r[k]) for k in ("old", "new", "detail")} for r in self._rows(sql, args)]

    def mean(self, start: float, end: float) -> dict | None:
        """Mittel ueber ein kurzes Fenster, fuer die Wirkungskontrolle."""
        self.flush()
        row = self._rows("SELECT COUNT(*) n, AVG(pv_w) pv_w, AVG(output_w) output_w, AVG(battery_w) battery_w "
                         "FROM minute WHERE ts>=? AND ts<?", (start, end))[0]
        return dict(row) if row["n"] else None

    def export(self, start: float, end: float, limit: int) -> tuple[list[str], list[tuple], str | None]:
        self.flush()
        rows = self._rows("SELECT * FROM minute WHERE ts>=? AND ts<? ORDER BY ts LIMIT ?", (start, end, limit + 1))
        following = self.iso(rows[limit]["ts"]) if len(rows) > limit else None
        return ["time", *_COLUMNS], [(self.iso(r["ts"]), *tuple(r)[1:]) for r in rows[:limit]], following

    def size_mb(self) -> float | None:
        return round(os.path.getsize(self.path) / 1e6, 1) if self.persistent else None


def _energy(first, last) -> dict:
    diff = {}
    for name in COUNTERS:
        # Fehlt ein Zaehler, fehlt nur sein Wert. Die uebrigen stimmen trotzdem.
        if first[name] is None or last[name] is None:
            continue
        if last[name] < first[name]:
            # Zaehler zurueckgesprungen: Geraetetausch oder Fehllesung
            return {"counter_reset": True}
        diff[name] = last[name] - first[name]
    result = {key: diff[name] for name, key in ENERGY_KEYS.items() if name in diff}
    return {k: round(v, 2) for k, v in result.items()}
