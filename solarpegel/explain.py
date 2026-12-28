"""Says in one sentence what the plant is doing, from readings and settings.

"measured" follows directly from the values, "likely" is a conclusion.
"""
from __future__ import annotations

# As named by the official integration
WORK_MODES = {
    0: ("self_consumption", "Selbstverbrauch", "self-consumption"),
    1: ("feed_in", "Einspeisung", "feed-in"),
    2: ("backup", "Backup-Reserve", "backup reserve"),
    7: ("surplus", "Überschuss", "surplus"),
}
EPS_MODES = {"off": 0, "eps": 2, "ups": 3}
NAMES = {"export_power_limit": "output_limit_w", "min_soc": "min_soc_percent", "max_soc": "max_soc_percent",
         "min_soc_ongrid": "min_soc_ongrid_percent", "max_charge_current": "max_charge_a",
         "max_discharge_current": "max_discharge_a"}

IDLE_W = 20
ACTIVE_W = 50

TEXTS = {
    "no_data": ("Seit {age} kommen keine Messwerte vom Wechselrichter.",
                "No readings from the inverter for {age}."),
    "incomplete": ("Der Wechselrichter antwortet nur teilweise, die Ausgangsleistung fehlt gerade.",
                   "The inverter answers only partly, the output power is missing right now."),
    "alarm": ("Der Wechselrichter meldet einen Alarm ({alarms}). Näheres zeigt die App des Herstellers.",
              "The inverter reports an alarm ({alarms}). The manufacturer's app shows the details."),
    "off_grid": ("Der Wechselrichter ist nicht mit dem Stromnetz verbunden und speist nicht ins Haus ein.",
                 "The inverter is not connected to the grid and does not feed the house."),
    "charging_from_grid": ("Der Wechselrichter zieht {input} W aus der Steckdose und lädt damit den Speicher ({soc} %).",
                           "The inverter draws {input} W from the socket and charges the battery with it ({soc} %)."),
    "lower_limit": ("Es wird nichts abgegeben. Der Speicher steht bei {soc} %, die eingestellte Untergrenze ist "
                    "{floor} %.",
                    "Nothing is delivered. The battery is at {soc} %, the configured lower limit is {floor} %."),
    "discharge_blocked": ("Es wird nichts abgegeben. Der eingestellte Entladestrom ist 0 A.",
                          "Nothing is delivered. The configured discharge current is 0 A."),
    "no_demand": ("Es wird nichts abgegeben. Der Zähler zeigt {meter} W, das Haus braucht gerade nichts.",
                  "Nothing is delivered. The meter reads {meter} W, the house needs nothing right now."),
    "charging": ("Es wird nichts abgegeben. {charge} W gehen in den Speicher ({soc} %).",
                 "Nothing is delivered. {charge} W go into the battery ({soc} %)."),
    "idle": ("Es wird nichts abgegeben, die Messwerte zeigen keinen Grund.",
             "Nothing is delivered and the readings show no reason."),
    "limit_reached": ("Die Anlage gibt {output} W ab, das ist die eingestellte Grenze von {limit} W.",
                      "The plant delivers {output} W, which is the configured limit of {limit} W."),
    "normal": ("Die Anlage gibt {output} W ans Haus ab.", "The plant delivers {output} W to the house."),
}


def work_mode(raw: int | None, language: str = "de") -> dict | None:
    if raw is None:
        return None
    code, de, en = WORK_MODES.get(raw, (f"mode_{raw}", f"Modus {raw}", f"mode {raw}"))
    return {"code": code, "name": en if language == "en" else de}


def named(fields: dict) -> dict:
    """Setting names and values as the client sees them."""
    shown = {}
    for key, value in fields.items():
        if key == "work_mode":
            value = work_mode(value)["code"]
        elif key == "eps_mode":
            value = next((name for name, raw in EPS_MODES.items() if raw == value), value)
        shown[NAMES.get(key, key)] = value
    return shown


def floor_soc(settings: dict) -> int | None:
    return settings.get("min_soc_ongrid") or settings.get("min_soc")


def explain(reading: dict | None, settings: dict, age: float | None, stale: bool, language: str = "de") -> dict:
    code, certainty, values = _classify(reading or {}, settings, stale)
    if age is None:
        values["age"] = "the start" if language == "en" else "dem Start"
    else:
        values["age"] = f"{age:.0f} s" if age < 120 else f"{age / 60:.0f} min"
    shown = {k: "?" if v is None else int(round(v)) if isinstance(v, float) else v for k, v in values.items()}
    return {"code": code, "certainty": certainty, "text": TEXTS[code][language == "en"].format(**shown)}


def _classify(r: dict, s: dict, stale: bool) -> tuple[str, str, dict]:
    if stale:
        return "no_data", "measured", {}
    raised = [f"{name} = {r[name]}" for name in ("alarm_1", "alarm_2", "alarm_3") if r.get(name)]
    if raised:
        return "alarm", "measured", {"alarms": ", ".join(raised)}
    if (r.get("status_3") or 0) & 1:
        return "off_grid", "measured", {}
    output = r.get("grid_power")
    if output is None:
        return "incomplete", "measured", {}

    battery, meter, soc = r.get("bat_power") or 0, r.get("meter_active_power"), r.get("bat_soc")
    if output < -ACTIVE_W and battery < 0:
        return "charging_from_grid", "measured", {"input": -output, "soc": soc}
    if output <= IDLE_W:
        floor = floor_soc(s)
        if soc is not None and floor is not None and soc <= floor:
            return "lower_limit", "likely", {"soc": soc, "floor": floor}
        if s.get("max_discharge_current") == 0:
            return "discharge_blocked", "likely", {}
        # 0 can also mean that no meter is paired
        if meter and meter <= ACTIVE_W:
            return "no_demand", "likely", {"meter": meter}
        if battery < -IDLE_W:
            return "charging", "measured", {"charge": -battery, "soc": soc}
        return "idle", "measured", {}
    limit = s.get("export_power_limit")
    if limit and abs(output - limit) <= IDLE_W:
        return "limit_reached", "measured", {"output": output, "limit": limit}
    return "normal", "measured", {"output": output}
