"""Registers of the Solakon ONE.

Addresses, types and scales come from the official Home Assistant integration
(https://github.com/solakon-de/solakon-one-homeassistant, const.py, MIT). Please add
only registers that are published there.
"""

# name: (address, words, type, divisor, unit)
STATIC = {
    "model_name": (30000, 16, "str", 1, ""),
    "serial": (30016, 16, "str", 1, ""),
    "fw_master": (36001, 1, "u16", 1, ""),
    "fw_slave": (36002, 1, "u16", 1, ""),
    "fw_manager": (36003, 1, "u16", 1, ""),
    "rated_power": (39053, 2, "i32", 1, "W"),
    "max_power": (39055, 2, "i32", 1, "W"),
}

LIVE = {
    "bat_bms_temp": (37611, 1, "i16", 10, "°C"),
    "bat_temp": (37617, 1, "i16", 10, "°C"),
    "bat_temp_min": (37618, 1, "i16", 10, "°C"),
    "bat_cell_v_max": (37619, 1, "u16", 1, "mV"),
    "bat_cell_v_min": (37620, 1, "u16", 1, "mV"),
    "bat_soh": (37624, 1, "u16", 1, "%"),
    "status_1": (39063, 1, "u16", 1, ""),
    "status_3": (39065, 2, "u32", 1, ""),
    "alarm_1": (39067, 1, "u16", 1, ""),
    "alarm_2": (39068, 1, "u16", 1, ""),
    "alarm_3": (39069, 1, "u16", 1, ""),
    "pv1_voltage": (39070, 1, "i16", 10, "V"),
    "pv1_current": (39071, 1, "i16", 100, "A"),
    "pv2_voltage": (39072, 1, "i16", 10, "V"),
    "pv2_current": (39073, 1, "i16", 100, "A"),
    "pv3_voltage": (39074, 1, "i16", 10, "V"),
    "pv3_current": (39075, 1, "i16", 100, "A"),
    "pv4_voltage": (39076, 1, "i16", 10, "V"),
    "pv4_current": (39077, 1, "i16", 100, "A"),
    "pv_power_total": (39118, 2, "i32", 1, "W"),
    "grid_r_voltage": (39123, 1, "i16", 10, "V"),
    "inv_r_current": (39126, 2, "i32", 1000, "A"),
    "grid_power": (39134, 2, "i32", 1, "W"),
    "reactive_power": (39136, 2, "i32", 1000, "kvar"),
    "power_factor": (39138, 1, "i16", 1000, ""),
    "grid_frequency": (39139, 1, "i16", 100, "Hz"),
    "internal_temp": (39141, 1, "i16", 10, "°C"),
    "meter_active_power": (39168, 2, "i32", 1, "W"),
    "bat_voltage": (39227, 1, "i16", 10, "V"),
    "bat_power": (39230, 2, "i32", 1, "W"),
    "pv1_power": (39279, 2, "i32", 1, "W"),
    "pv2_power": (39281, 2, "i32", 1, "W"),
    "pv3_power": (39283, 2, "i32", 1, "W"),
    "pv4_power": (39285, 2, "i32", 1, "W"),
    "bat_soc": (39424, 1, "i16", 1, "%"),
    "energy_pv_total": (39601, 2, "u32", 100, "kWh"),
    "energy_pv_today": (39603, 2, "u32", 100, "kWh"),
    "energy_bat_charge": (39605, 2, "u32", 100, "kWh"),
    "energy_bat_discharge": (39609, 2, "u32", 100, "kWh"),
    "inverter_output_total": (39621, 2, "u32", 100, "kWh"),
    "inverter_output_today": (39623, 2, "u32", 100, "kWh"),
    "inverter_input_total": (39625, 2, "u32", 100, "kWh"),
    "inverter_input_today": (39627, 2, "u32", 100, "kWh"),
}

SETTINGS = {
    "remote_control": (46001, 1, "u16", 1, ""),
    "max_charge_current": (46607, 1, "i16", 10, "A"),
    "max_discharge_current": (46608, 1, "i16", 10, "A"),
    "min_soc": (46609, 1, "u16", 1, "%"),
    "max_soc": (46610, 1, "u16", 1, "%"),
    "min_soc_ongrid": (46611, 1, "u16", 1, "%"),
    "eps_mode": (46613, 1, "u16", 1, ""),
    "export_power_limit": (46616, 2, "i32", 1, "W"),
    "work_mode": (49203, 1, "u16", 1, ""),
}

# The integration counts charging as positive here, this server discharging
INVERTED = ("bat_power",)

MAX_WORDS = 125
MAX_GAP = 10
# Ranges the integration reads in one request, including the registers in between
SPANS = ((39053, 39153), (39201, 39287))


def blocks(registers: dict) -> list[tuple[int, int, dict]]:
    """Group registers into requests of (start, words, fields)."""
    result = []
    for name, spec in sorted(registers.items(), key=lambda item: item[1][0]):
        address, end = spec[0], spec[0] + spec[1]
        if result:
            start, words, fields = result[-1]
            near = address - (start + words) <= MAX_GAP or any(a <= start and end <= b for a, b in SPANS)
            if near and end - start <= MAX_WORDS:
                fields[name] = spec
                result[-1] = (start, end - start, fields)
                continue
        result.append((address, spec[1], {name: spec}))
    return result


def decode(words: list[int], kind: str):
    if kind == "str":
        raw = b"".join(w.to_bytes(2, "big") for w in words)
        return raw.decode("ascii", errors="replace").replace("\x00", "").strip()
    value = 0
    for word in words:
        value = value << 16 | word
    bits = 16 * len(words)
    return value - (1 << bits) if kind[0] == "i" and value >> (bits - 1) else value


def encode(value, words: int, kind: str) -> list[int]:
    if kind == "str":
        raw = value.encode("ascii")[: words * 2].ljust(words * 2, b"\0")
        return [int.from_bytes(raw[i:i + 2], "big") for i in range(0, len(raw), 2)]
    raw = int(value) & (1 << 16 * words) - 1
    return [raw >> 16 * i & 0xFFFF for i in reversed(range(words))]
