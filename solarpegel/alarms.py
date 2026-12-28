"""Alarm bits and events. The meaning of single bits is not published, so they are only numbered."""
from __future__ import annotations

REGISTERS = ("alarm_1", "alarm_2", "alarm_3")
EVENTS = {
    "inverter_offline": ("Wechselrichter antwortet nicht", "Inverter not answering"),
    "soc_low": ("Ladestand niedrig", "Battery low"),
    "battery_hot": ("Speicher sehr warm", "Battery very warm"),
    "settings_changed": ("Einstellung am Gerät geändert", "Setting changed on the device"),
}


def active(reading: dict) -> dict[str, dict]:
    return {f"{register}_bit_{bit}": {"register": register, "bit": bit}
            for register in REGISTERS for bit in range(16) if (reading.get(register) or 0) & 1 << bit}


def text(code: str, language: str = "de") -> str:
    if code in EVENTS:
        return EVENTS[code][language == "en"]
    number, _, bit = code.removeprefix("alarm_").partition("_bit_")
    if language == "en":
        return f"The device reports alarm {number}, bit {bit}. The manufacturer's app shows the details"
    return f"Das Gerät meldet Alarm {number}, Bit {bit}. Näheres zeigt die App des Herstellers"
