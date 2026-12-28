import asyncio

import pytest
from pymodbus.server import ModbusTcpServer

from solarpegel import modbus_reader, registers
from solarpegel.modbus_reader import ModbusReader
from tools.simulator import Simulator


def with_device(test):
    async def run():
        simulator = Simulator()
        server = ModbusTcpServer(simulator.context, address=("127.0.0.1", 0))
        await server.serve_forever(background=True)
        port = server.transport.sockets[0].getsockname()[1]
        reader = ModbusReader("127.0.0.1", port)
        try:
            await test(reader, simulator, server)
        finally:
            await reader.disconnect()
            await server.shutdown()
    asyncio.run(run())


def test_values_signs_and_scales():
    async def check(reader, simulator, _server):
        simulator.set(bat_power=-250, grid_power=-120, grid_frequency=49.98, energy_pv_total=700.25, bat_soc=39)
        reading = await reader.poll()
        assert (reading["bat_power"], reading["grid_power"], reading["bat_soc"]) == (-250, -120, 39)
        assert reading["grid_frequency"] == 49.98 and reading["energy_pv_total"] == 700.25
        assert reading.keys() == {"ts", *registers.LIVE}
        assert reader.failed_groups == 0 and reader.last_error == ""
    with_device(check)


def test_settings_and_device_info():
    async def check(reader, _simulator, _server):
        settings = await reader.read_settings()
        assert settings["min_soc_ongrid"] == 20 and settings["max_discharge_current"] == 40
        assert settings["remote_control_active"] is False and settings["export_power_limit"] == 800
        info = await reader.read_device_info()
        assert info["model_name"] == "SIMULATOR" and info["max_power"] == 1200
    with_device(check)


def test_implausible_values_are_dropped():
    async def check(reader, simulator, _server):
        simulator.set(bat_soc=11597)
        reading = await reader.poll()
        assert "bat_soc" not in reading and "grid_power" in reading
    with_device(check)


def test_outage_backs_off_and_recovers(monkeypatch):
    monkeypatch.setattr(modbus_reader, "TIMEOUT_S", 0.3)

    async def check(reader, simulator, server):
        assert await reader.poll()
        port = reader.port
        await server.shutdown()
        assert await reader.poll() is None and reader.last_error
        again = ModbusTcpServer(simulator.context, address=("127.0.0.1", port))
        await again.serve_forever(background=True)
        try:
            assert await reader.poll() is None, "waits before the next attempt"
            reader._retry_at = 0
            assert await reader.poll() and reader.reconnects == 1
        finally:
            await reader.disconnect()
            await again.shutdown()
    with_device(check)


def test_parallel_requests_share_one_connection():
    async def check(reader, _simulator, _server):
        polls = await asyncio.gather(reader.poll(), reader.read_settings(), reader.poll(), reader.read_device_info())
        assert polls[0]["pv_power_total"] == polls[2]["pv_power_total"] and polls[1]["max_soc"] == 100
        assert reader.reconnects == 0
    with_device(check)


@pytest.mark.parametrize("group", [registers.STATIC, registers.LIVE, registers.SETTINGS])
def test_blocks_cover_every_register(group):
    found = {}
    for start, words, fields in registers.blocks(group):
        assert words <= registers.MAX_WORDS
        assert all(start <= f[0] and f[0] + f[1] <= start + words for f in fields.values())
        found |= fields
    assert found == group


def test_reader_cannot_write():
    assert not [name for name in dir(ModbusReader) if "write" in name]
