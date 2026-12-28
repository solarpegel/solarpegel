"""Werkzeuge des MCP-Servers. Transport und Anmeldung stehen in mcp_server.py.

Rechte: read = ansehen, manage = Warnschwellen und Bericht.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import re
import time
from datetime import datetime

from solarpegel import alarms
from solarpegel.explain import explain, floor_soc, named, work_mode
from solarpegel.plant_store import COUNTERS, ENERGY_KEYS, POWER
from solarpegel.version import AGENT_VERSION

log = logging.getLogger(__name__)

SETTINGS_TTL_S = 60
FLUSH_EVERY_S = 300
OFFLINE_AFTER_S = 60
EXPORT_ROWS = 1500
DEFAULT_PREFS = {
    "soc_low_percent": 15, "battery_hot_c": 50,
}

_LANGUAGE = {"type": "string", "enum": ["de", "en"], "default": "de", "description": "Language of the texts"}
_FROM = {"type": "string", "maxLength": 40, "description": "Start as ISO date or time, e.g. 2026-12-01. "
         "Without offset: local time of the plant"}
_TO = {"type": "string", "maxLength": 40, "description": "End (exclusive) as ISO date or time. Default: now"}
_INT = "integer"


def _tool(name, right, title, description, properties=None, required=(), writes=False, destructive=False,
          idempotent=None):
    return {
        "name": name, "title": title, "description": description, "right": right,
        "inputSchema": {"type": "object", "properties": properties or {}, "required": list(required),
                        "additionalProperties": False},
        "annotations": {"title": title, "readOnlyHint": not writes, "destructiveHint": destructive,
                        "idempotentHint": not writes if idempotent is None else idempotent, "openWorldHint": False},
    }


TOOLS = [
    _tool("status", "read", "Current state",
          "Starting point: live power values, battery, energy today, open alarms and a short explanation. "
          "Signs: battery_w positive = discharging, meter_w positive = import from the grid, "
          "output_w positive = delivered to the house, negative = drawn from the socket.",
          {"language": _LANGUAGE}),
    _tool("explain_state", "read", "Why is the plant doing this?",
          "Explains the current state with the measured values behind it, e.g. why nothing is delivered although "
          "there is sun or charge. certainty is `measured` or `likely`.",
          {"language": _LANGUAGE}),
    _tool("get_readings", "read", "All live values",
          "Every value of the last reading: each PV input, battery voltage, current and cells, temperatures, grid "
          "voltage and frequency, reactive power, meter, lifetime counters."),
    _tool("get_device", "read", "Device information",
          "Model, firmware, rated and maximum power, whether a meter is paired and whether it is part of a "
          "multi-phase system, and what this connection is allowed to do."),
    _tool("get_history", "read", "History",
          "Averages over a time range, with min, max and average. Give `minutes` or `from`/`to`. Check "
          "missing_minutes before drawing conclusions: recording starts when this server is switched on.",
          {"minutes": {"type": _INT, "minimum": 5, "maximum": 5270400, "description": "Look back from now, default 180"},
           "from": _FROM, "to": _TO,
           "max_points": {"type": _INT, "minimum": 1, "maximum": 500, "default": 96},
           "fields": {"type": "array", "items": {"type": "string", "enum": list(POWER)}, "maxItems": len(POWER),
                      "description": "Default: pv_w, output_w, battery_w, meter_w, soc"}}),
    _tool("get_energy", "read", "Energy in kWh",
          "Energy per hour, day, week, month, year or in total from the lifetime counters of the device. total without "
          "a range also returns lifetime: everything since the device was installed. If "
          "complete is false, the values only cover counted_from to counted_to: say so.",
          {"from": _FROM, "to": _TO,
           "period": {"type": "string", "enum": ["hour", "day", "week", "month", "year", "total"], "default": "day"}}),
    _tool("find_losses", "read", "Where does energy get lost?",
          "Adds up recharging from the grid, standby consumption from the battery, import while the sun charges the "
          "battery, and conversion losses. Default: the last 7 days.",
          {"from": _FROM, "to": _TO}),
    _tool("get_data_gaps", "read", "Gaps in the recording", "Lists missing periods, longest first.",
          {"from": _FROM, "to": _TO, "min_minutes": {"type": _INT, "minimum": 2, "maximum": 1440, "default": 5}}),
    _tool("get_events", "read", "Alarms and events",
          "Device alarms, connection losses, low battery, high battery temperature and settings changed outside this "
          "server. end is null while the event is still going on.",
          {"days": {"type": _INT, "minimum": 1, "maximum": 3650, "default": 7},
           "only_open": {"type": "boolean", "default": False},
           "limit": {"type": _INT, "minimum": 1, "maximum": 200, "default": 50}, "language": _LANGUAGE}),
    _tool("get_settings", "read", "Settings of the device",
          "Operating mode, charge limits, currents, output limit, EPS mode and remote control as stored in the device.",
          {"language": _LANGUAGE}),
    _tool("get_preferences", "read", "Warning levels", "Stored thresholds for events."),
    _tool("export_data", "read", "Export as CSV",
          f"Raw minute values as CSV, at most {EXPORT_ROWS} rows per call. Continue with next_from.",
          {"from": _FROM, "to": _TO, "rows": {"type": _INT, "minimum": 1, "maximum": EXPORT_ROWS, "default": 1440}},
          required=("from",)),
    _tool("diagnose", "read", "Connection check",
          "Health of the inverter connection and of the history."),
    _tool("set_preferences", "manage", "Store warning levels",
          "Stores the levels for events. Does not touch the device.",
          {
           "soc_low_percent": {"type": _INT, "minimum": 5, "maximum": 100},
           "battery_hot_c": {"type": _INT, "minimum": 30, "maximum": 80}}, writes=True, idempotent=True),
    _tool("create_report", "manage", "Report for support",
          "Collects device, state, settings, events and gaps in one report. Addresses, serial numbers "
          "and tokens are removed."),
]
_BY_NAME = {t["name"]: t for t in TOOLS}


class BadArgument(Exception):
    pass


class ToolError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def visible_tools(rights, hidden=()) -> list[dict]:
    return [{k: v for k, v in t.items() if k != "right"} for t in TOOLS
            if t["right"] in rights and t["name"] not in hidden]


class McpService:
    """device liefert read_settings(), device_info() und link_info()."""

    def __init__(self, view, store, device, plant: dict | None = None, hidden=()):
        self.view, self.store, self.device = view, store, device
        self.hidden = frozenset(hidden)
        self.plant = plant or {}
        self._settings: dict = {}
        self._settings_at: float | None = None
        self._settings_tried = 0.0
        self._settings_lock = asyncio.Lock()
        self._info: dict | None = None
        self._last_flush = time.monotonic()
        self._seen_alarms: set[str] = set()

    # -- Hintergrund ---------------------------------------------------------

    async def watch(self) -> None:
        """Etwa alle zehn Sekunden: Ereignisse fuehren, Minutenwerte sichern."""
        reading = self.view.reading
        age = self.view.age()
        open_kinds = await asyncio.to_thread(self.store.open_kinds)
        if time.time() - self.view.started_at > OFFLINE_AFTER_S and (age is None or age > OFFLINE_AFTER_S):
            await self._track("inverter_offline", True, open_kinds, ts=reading["ts"] if reading else None)
        elif reading and not self.view.is_stale():
            await self._track("inverter_offline", False, open_kinds)
            await self._watch_reading(reading, open_kinds)
        if time.monotonic() - self._last_flush >= FLUSH_EVERY_S:
            self._last_flush = time.monotonic()
            await asyncio.to_thread(self.store.flush)
            if not self.view.is_stale():
                await self.settings()

    async def _watch_reading(self, reading: dict, open_kinds: set) -> None:
        # Zweimal hintereinander gesetzt: ein einzelner kaputter Frame ist kein Alarm
        now = alarms.active(reading)
        for code in now.keys() & self._seen_alarms:
            await self._track(code, True, open_kinds, now[code])
        if all(reading.get(r) is not None for r in ("alarm_1", "alarm_2", "alarm_3")):
            for code in open_kinds - alarms.EVENTS.keys() - now.keys():
                await self._track(code, False, open_kinds)
        self._seen_alarms = set(now)

        prefs = await asyncio.to_thread(self._prefs)
        soc, temp = reading.get("bat_soc"), reading.get("bat_temp")
        if soc is not None:
            low = prefs["soc_low_percent"]
            if soc <= low or soc > low + 2:
                await self._track("soc_low", soc <= low, open_kinds, {"soc_percent": soc, "level": low})
        if temp is not None:
            hot = prefs["battery_hot_c"]
            if temp > hot or temp < hot - 2:
                await self._track("battery_hot", temp > hot, open_kinds, {"temp_c": temp, "level": hot})

    async def _track(self, kind, active, open_kinds, detail=None, ts=None) -> None:
        if active and kind not in open_kinds:
            await asyncio.to_thread(self.store.open_event, kind, detail, ts)
        elif not active and kind in open_kinds:
            await asyncio.to_thread(self.store.close_event, kind)

    # -- Zwischenspeicher ----------------------------------------------------

    async def settings(self) -> dict:
        # Auch Fehlversuche zaehlen, sonst haemmert ein Client auf ein stummes Geraet
        async with self._settings_lock:
            now = time.monotonic()
            if not self._settings_tried or now - self._settings_tried >= SETTINGS_TTL_S:
                await self._read_settings()
            return self._settings

    async def _fresh_settings(self) -> dict | None:
        async with self._settings_lock:
            return await self._read_settings()

    async def _read_settings(self) -> dict | None:
        self._settings_tried = time.monotonic()
        try:
            fresh = await self.device.read_settings()
        except Exception as e:
            log.warning(f"MCP: Einstellungen nicht lesbar: {e}")
            fresh = None
        if fresh:
            self._settings, self._settings_at = fresh, time.time()
            await asyncio.to_thread(self._note_settings, fresh)
        return fresh

    def _note_settings(self, fresh: dict) -> None:
        """Aenderungen, die nicht von hier kommen, als Ereignis festhalten."""
        before = self.store.get_pref("last_settings", {})
        changed = {k: [before[k], v] for k, v in fresh.items() if k in before and before[k] != v
                   and k != "work_mode_name"}
        if changed:
            old = named({k: v[0] for k, v in changed.items()})
            new = named({k: v[1] for k, v in changed.items()})
            self.store.add_event("settings_changed", {k: {"from": old[k], "to": new[k]} for k in new})
        if changed or fresh.keys() - before.keys():
            self.store.set_pref("last_settings", {**before, **fresh})

    async def _device_info(self) -> dict | None:
        if not self._info:
            try:
                self._info = await self.device.device_info()
            except Exception as e:
                log.warning(f"MCP: Geraeteinfo nicht lesbar: {e}")
        return self._info

    def _prefs(self) -> dict:
        return {**DEFAULT_PREFS, **self.store.get_pref("preferences", {})}

    # -- Aufruf --------------------------------------------------------------

    async def call(self, name, args, rights=("read",), who: str = "local") -> dict:
        tool = _BY_NAME.get(name) if isinstance(name, str) else None
        if tool is None or name in self.hidden:
            raise BadArgument(f"Unknown tool: {name}")
        if tool["right"] not in rights:
            raise ToolError("right_missing", f"This token has no `{tool['right']}` right.")
        args = check_args(tool["inputSchema"], args)
        if name == "get_device":
            args |= {"who": who, "rights": rights}
        # from ist in Python reserviert
        if "from" in tool["inputSchema"]["properties"]:
            args["start"] = args.pop("from")
            args["end"] = args.pop("to")
        return await getattr(self, f"_{name}")(**args)

    def _range(self, start: str | None, end: str | None, default_s: float) -> tuple[float, float]:
        now = time.time()
        try:
            hi = self.store.parse(end) if end else now
            lo = self.store.parse(start) if start else hi - default_s
        except ValueError as e:
            raise BadArgument(f"Not an ISO date or time: {e}") from e
        hi = min(hi, now)
        if lo >= hi:
            raise BadArgument("from must be before to and not in the future")
        return lo, hi

    # -- Lesen ---------------------------------------------------------------

    async def _explanation(self, language: str) -> dict:
        settings = {} if self.view.is_stale() else await self.settings()
        result = explain(self.view.reading, settings, self.view.age(), self.view.is_stale(), language)
        if self.plant.get("multiphase"):
            result["note"] = (
                "The device is part of a multi-phase system. The manufacturer regulates all devices jointly, so the "
                "cause may lie with another device." if language == "en" else
                "Das Gerät gehört zu einem Mehrphasen-Verbund. Der Hersteller regelt alle Geräte gemeinsam, die "
                "Ursache kann also beim anderen Gerät liegen.")
        return result

    async def _status(self, language: str) -> dict:
        r = self.view.reading or {}
        age, stale = self.view.age(), self.view.is_stale()
        result = {
            "plant": self.plant.get("name"),
            "online": not stale,
            "age_seconds": None if age is None else round(age, 1),
            "explanation": await self._explanation(language),
            "open_events": [alarms.text(k, language)
                            for k in sorted(await asyncio.to_thread(self.store.open_kinds))],
        }
        if r:
            result["last_values" if stale else "now"] = _pick(r, {
                "pv_w": "pv_power_total", "output_w": "grid_power", "battery_w": "bat_power",
                "meter_w": "meter_active_power", "soc_percent": "bat_soc",
                "battery_temp_c": "bat_temp", "device_temp_c": "internal_temp"})
            result["today_kwh"] = _pick(r, {"pv": "energy_pv_today", "output": "inverter_output_today"})
            result["pv_inputs_w"] = [r[f"pv{n}_power"] for n in range(1, 5) if r.get(f"pv{n}_power") is not None]
        return result

    async def _explain_state(self, language: str) -> dict:
        result = await self._explanation(language)
        s = self._settings
        result["evidence"] = _pick(self.view.reading or {}, {
            "pv_w": "pv_power_total", "output_w": "grid_power", "battery_w": "bat_power",
            "meter_w": "meter_active_power", "device_meter_w": "meter_modbus_power",
            "soc_percent": "bat_soc", "battery_temp_c": "bat_temp", "grid_hz": "grid_frequency",
        }) | _pick(s, {"output_limit_w": "export_power_limit", "max_discharge_a": "max_discharge_current"})
        if floor_soc(s) is not None:
            result["evidence"]["lower_limit_percent"] = floor_soc(s)
        mode = work_mode(s.get("work_mode"), language)
        if mode:
            result["evidence"]["work_mode"] = mode["name"]
        return result

    async def _get_readings(self) -> dict:
        r = self.view.reading
        if not r:
            return {"available": False}
        hidden = {"ts", "serial", "mfg_id", "reserve"}
        values = {k: round(v, 3) if isinstance(v, float) else v
                  for k, v in r.items() if k not in hidden and v is not None}
        return {"available": True, "stale": self.view.is_stale(), "time": self.store.iso(r["ts"]), "values": values,
                "units": "power W, voltage V, current A, temperature °C, energy kWh, cell voltage mV"}

    async def _get_device(self, who: str, rights) -> dict:
        info = await self._device_info() or {}
        r = self.view.reading or {}
        return {
            "plant": self.plant.get("name"),
            "model": info.get("model_name") or r.get("model_name"),
            "firmware": ".".join(str(info[k]) for k in ("fw_master", "fw_slave", "fw_manager") if k in info) or None,
            "rated_power_w": info.get("rated_power"), "max_power_w": info.get("max_power"),
            "battery_health_percent": r.get("bat_soh"),
            "meter_paired": self.plant.get("has_meter"), "multiphase": self.plant.get("multiphase"),
            "agent_version": AGENT_VERSION, "connection": {"token": who, "rights": sorted(rights)},
        }

    async def _get_history(self, minutes, start, end, max_points, fields) -> dict:
        if minutes is not None and (start or end):
            raise BadArgument("Give either minutes or from/to")
        lo, hi = self._range(start, end, (minutes or 180) * 60)
        return await asyncio.to_thread(self.store.history, lo, hi, max_points, fields)

    async def _get_energy(self, start, end, period) -> dict:
        midnight = datetime.now(self.store.zone).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        default = {"month": 365 * 86400, "year": 5 * 365 * 86400}
        whole = period == "total" and start is None and end is None
        if period == "hour" and start is None and end is None:
            start = self.store.iso(midnight)
        if whole:
            start = self.store.iso(await asyncio.to_thread(self.store.first_ts))
        lo, hi = self._range(start, end, default.get(period, 7 * 86400))
        try:
            periods = await asyncio.to_thread(self.store.energy, lo, hi, period)
        except ValueError as e:
            raise BadArgument(str(e)) from e
        result = {"period": period, "periods": periods}
        if whole and self.view.reading:
            # Der Verlauf beginnt mit dem Einschalten, die Zaehler mit dem Geraet
            result["lifetime"] = _pick(self.view.reading, {ENERGY_KEYS[c]: COUNTERS[c] for c in COUNTERS})
        return result

    async def _find_losses(self, start, end) -> dict:
        lo, hi = self._range(start, end, 7 * 86400)
        return await asyncio.to_thread(self.store.losses, lo, hi)

    async def _get_data_gaps(self, start, end, min_minutes) -> dict:
        lo, hi = self._range(start, end, 7 * 86400)
        gaps = await asyncio.to_thread(self.store.gaps, lo, hi, min_minutes)
        covered = await asyncio.to_thread(self.store._covered, lo, hi)
        return {"from": self.store.iso(lo), "to": self.store.iso(hi), **covered, "gaps": gaps}

    async def _get_events(self, days, only_open, limit, language) -> dict:
        rows = await asyncio.to_thread(self.store.events, time.time() - days * 86400, limit, only_open)
        return {"events": [{"start": self.store.iso(r["ts"]), "end": self.store.iso(r["end_ts"]), "code": r["kind"],
                            "text": alarms.text(r["kind"], language), "detail": r["detail"]} for r in rows]}

    async def _get_settings(self, language: str) -> dict:
        s = await self.settings()
        if not s:
            return {"available": False}
        result = named({k: v for k, v in s.items() if k != "work_mode_name"})
        return {"available": True, "age_seconds": round(time.time() - self._settings_at, 1), **result,
                "work_mode": work_mode(s.get("work_mode"), language),
                "battery_paused": s.get("max_discharge_current") == 0}

    async def _get_preferences(self) -> dict:
        return await asyncio.to_thread(self._prefs)

    async def _export_data(self, start, end, rows) -> dict:
        lo, hi = self._range(start, end, 0)
        header, data, following = await asyncio.to_thread(self.store.export, lo, hi, rows)
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(data)
        return {"rows": len(data), "next_from": following, "csv": out.getvalue(),
                "counters": f"{', '.join(COUNTERS)}: lifetime counters in kWh"}

    async def _diagnose(self) -> dict:
        age = self.view.age()
        info = dict(self.device.link_info())
        if info.get("last_error"):
            info["last_error"] = redact(info["last_error"])
        return {
            "agent_version": AGENT_VERSION,
            "running_minutes": round((time.time() - self.view.started_at) / 60),
            "online": not self.view.is_stale(),
            "age_seconds": None if age is None else round(age, 1), **info,
            "storage": {"persistent": self.store.persistent, "disk_full": self.store.disk_full,
                        "size_mb": self.store.size_mb()},
        }

    # -- Verwalten -----------------------------------------------------------

    async def _set_preferences(self, **values) -> dict:
        given = {k: v for k, v in values.items() if v is not None}
        if not given:
            raise BadArgument("No value given")

        def save():
            self.store.set_pref("preferences", {**self.store.get_pref("preferences", {}), **given})
            return self._prefs()
        return await asyncio.to_thread(save)

    async def _create_report(self) -> dict:
        report = {"created": self.store.iso(time.time())}
        parts = {
            "device": self._get_device("report", ()), "status": self._status("de"), "readings": self._get_readings(),
            "settings": self._get_settings("de"), "diagnose": self._diagnose(),
            "events": self._get_events(30, False, 100, "de"), "gaps": self._get_data_gaps(None, None, 5),
        }
        for name, part in parts.items():
            try:
                report[name] = await part
            except Exception as e:
                report[name] = {"error": f"{type(e).__name__}: {e}"}
        report["device"].pop("connection", None)
        return json.loads(redact(json.dumps(report, ensure_ascii=False)))


_REDACT = (
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "<ip>"),
    (re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b"), "<mac>"),
    (re.compile(r"(?i)\b(?:fe80|f[cd][0-9a-f]{2}|2[0-9a-f]{3}):[0-9a-f:]*:[0-9a-f:]*"), "<ipv6>"),
    (re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]+"), "<token>"),
    (re.compile(r"\bsp1_[\w-]+"), "<token>"),
    (re.compile(r"(?i)\bbearer\s+[\w.~+/=-]+"), "Bearer <token>"),
    (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"), "<mail>"),
    (re.compile(r"\b[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b"), "<id>"),
    # Seriennummern: Ziffern und Grossbuchstaben gemischt
    (re.compile(r"\b(?=[0-9A-Z]*\d)(?=[0-9A-Z]*[A-Z])[0-9A-Z]{12,20}\b"), "<serial>"),
    (re.compile(r"(?i)(ssid[\"'=: ]+)[^\s,\"']+"), r"\1<ssid>"),
)


def redact(text: str) -> str:
    for pattern, replacement in _REDACT:
        text = pattern.sub(replacement, text)
    return text


def _pick(source: dict, names: dict) -> dict:
    picked = {}
    for out, field in names.items():
        value = source.get(field)
        if value is not None:
            picked[out] = round(value, 2) if isinstance(value, float) else value
    return picked


def check_args(schema: dict, args) -> dict:
    """Prueft gegen das Schema; Fehlendes wird Vorgabe oder None."""
    if not isinstance(args, dict):
        raise BadArgument("arguments must be an object")
    properties = schema["properties"]
    unknown = set(args) - set(properties)
    if unknown:
        raise BadArgument(f"Unknown argument: {', '.join(sorted(map(str, unknown)))}")
    checked = {}
    for name, rule in properties.items():
        value = args.get(name)
        if value is None:
            if name in schema["required"]:
                raise BadArgument(f"{name} is required")
            checked[name] = rule.get("default")
            continue
        _check_value(name, rule, value)
        checked[name] = value
    return checked


def _check_value(name: str, rule: dict, value) -> None:
    kind = rule["type"]
    if kind in ("integer", "number"):
        if isinstance(value, bool) or not isinstance(value, int if kind == "integer" else (int, float)):
            raise BadArgument(f"{name} must be a{'n integer' if kind == 'integer' else ' number'}")
        if not rule["minimum"] <= value <= rule["maximum"]:
            raise BadArgument(f"{name} must be from {rule['minimum']} to {rule['maximum']}")
    elif kind == "boolean":
        if not isinstance(value, bool):
            raise BadArgument(f"{name} must be true or false")
    elif kind == "array":
        if not isinstance(value, list) or not 1 <= len(value) <= rule["maxItems"] or len(set(map(str, value))) != len(value):
            raise BadArgument(f"{name} must be a list without duplicates")
        for item in value:
            _check_value(name, rule["items"], item)
    elif not isinstance(value, str) or ("enum" in rule and value not in rule["enum"]):
        raise BadArgument(f"{name} must be one of {', '.join(rule['enum'])}" if "enum" in rule else f"{name} must be a string")
    elif len(value) > rule.get("maxLength", 200):
        raise BadArgument(f"{name} is too long")
