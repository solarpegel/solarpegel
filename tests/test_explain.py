import pytest

from solarpegel import alarms
from solarpegel.explain import TEXTS, explain, named, work_mode

READING = {"grid_power": 400, "pv_power_total": 500, "bat_power": -100, "bat_soc": 60, "meter_active_power": 80}
SETTINGS = {"min_soc": 10, "min_soc_ongrid": 20, "max_discharge_current": 40.0, "export_power_limit": 800}


@pytest.mark.parametrize("code, reading, settings", [
    ("normal", {}, {}),
    ("alarm", {"alarm_2": 8}, {}),
    ("off_grid", {"status_3": 1}, {}),
    ("incomplete", {"grid_power": None}, {}),
    ("charging_from_grid", {"grid_power": -300, "bat_power": -280}, {}),
    ("lower_limit", {"grid_power": 0, "bat_soc": 20}, {}),
    ("lower_limit", {"grid_power": 0, "bat_soc": 9}, {"min_soc_ongrid": None}),
    ("discharge_blocked", {"grid_power": 0}, {"max_discharge_current": 0}),
    ("no_demand", {"grid_power": 0, "meter_active_power": -30}, {}),
    ("charging", {"grid_power": 0, "meter_active_power": 0}, {}),
    ("idle", {"grid_power": 0, "bat_power": 0}, {}),
    ("limit_reached", {"grid_power": 795}, {}),
])
def test_states(code, reading, settings):
    for language in ("de", "en"):
        result = explain({**READING, **reading}, {**SETTINGS, **settings}, 1.0, False, language)
        assert result["code"] == code and "{" not in result["text"]


def test_no_data_and_languages():
    assert "5 min" in explain(READING, SETTINGS, 300, True, "en")["text"]
    assert explain(None, {}, None, True)["code"] == "no_data"
    assert all(len(pair) == 2 and pair[0] != pair[1] for pair in TEXTS.values())


def test_names():
    assert work_mode(4, "en") == {"code": "mode_4", "name": "mode 4"} and work_mode(None) is None
    assert named({"work_mode": 7, "eps_mode": 2, "min_soc": 10}) == {
        "work_mode": "surplus", "eps_mode": "eps", "min_soc_percent": 10}


def test_alarm_bits_are_numbered():
    assert list(alarms.active({"alarm_1": 0b101, "alarm_3": None})) == ["alarm_1_bit_0", "alarm_1_bit_2"]
    assert "alarm 1, bit 2" in alarms.text("alarm_1_bit_2", "en")
