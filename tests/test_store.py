from datetime import datetime
from zoneinfo import ZoneInfo

from solarpegel.plant_store import PlantStore

BERLIN = ZoneInfo("Europe/Berlin")


def at(*args):
    return datetime(*args, tzinfo=BERLIN).timestamp()


def fill(store, start, minutes, kwh=0.0, per_minute=0.0, **values):
    for i in range(minutes):
        total = kwh + i * per_minute
        store.add_minute(int(start // 60) + i, {
            "pv_w": 100, "output_w": 100, "battery_w": 0, "meter_w": 50, **values,
            "c_pv": total, "c_charge": 0, "c_discharge": 0, "c_output": total, "c_input": 0})
        if i % 1000 == 999:
            store.flush()
    store.flush()


def test_history_survives_a_restart(tmp_path):
    store = PlantStore(tmp_path / "h.db", BERLIN)
    fill(store, at(2026, 12, 1), 60)
    store.close()
    result = PlantStore(tmp_path / "h.db", BERLIN).history(at(2026, 12, 1), at(2026, 12, 1, 2), 12)
    assert result["available_minutes"] == 60 and result["missing_reason"] == "gap"


def test_damaged_file_is_kept(tmp_path):
    (tmp_path / "h.db").write_bytes(b"broken" * 1000)
    assert PlantStore(tmp_path / "h.db").persistent
    assert len(list(tmp_path.glob("h.db.defekt-*"))) == 1


def test_energy_per_day_across_the_clock_change():
    store = PlantStore(":memory:", BERLIN)
    fill(store, at(2026, 10, 24), 73 * 60, kwh=10, per_minute=0.01)
    days = store.energy(at(2026, 10, 24), at(2026, 10, 27), "day")
    assert [d["pv_kwh"] for d in days] == [14.39, 15.0, 14.4]
    assert len(store.energy(at(2026, 10, 25), at(2026, 10, 26), "hour")) == 25


def test_counter_reset_and_missing_data():
    store = PlantStore(":memory:", BERLIN)
    fill(store, at(2026, 12, 1), 60, kwh=100)
    fill(store, at(2026, 12, 2), 60, kwh=5)
    first, second, third = store.energy(at(2026, 12, 1), at(2026, 12, 4), "day")
    assert first["complete"] is False and second["counter_reset"] and third["no_data"]


def test_losses():
    store = PlantStore(":memory:", BERLIN)
    start = at(2026, 12, 1)
    fill(store, start, 60, pv_w=0, output_w=-400, battery_w=-380)
    fill(store, start + 3600, 60, pv_w=0, output_w=0, battery_w=18)
    result = store.losses(start, start + 7200)
    assert result["recharge_from_grid"] == {"kwh": 0.4, "minutes": 60}
    assert result["standby_from_battery"] == {"kwh": 0.018, "minutes": 60}


def test_gaps_and_export():
    store = PlantStore(":memory:", BERLIN)
    start = at(2026, 12, 1)
    fill(store, start, 10)
    fill(store, start + 1800, 10)
    assert [g["minutes"] for g in store.gaps(start, start + 3600, 5)] == [20]
    header, rows, following = store.export(start, start + 3600, 15)
    assert len(rows) == 15 and len(header) == len(rows[0]) and following == "2026-12-01T00:35:00+01:00"
