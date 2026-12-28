"""Pretends to be a Solakon ONE on Modbus TCP, with invented values.

    python tools/simulator.py --host 127.0.0.1 --port 1502
"""
import argparse
import asyncio
import math
import sys
import time
from pathlib import Path

from pymodbus.datastore import ModbusSequentialDataBlock, ModbusServerContext, ModbusSlaveContext
from pymodbus.server import ModbusTcpServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from solarpegel.registers import INVERTED, LIVE, SETTINGS, STATIC, encode

REGISTERS = {**STATIC, **LIVE, **SETTINGS}
FIXED = {
    "model_name": "SIMULATOR", "serial": "SIMTEST00000001", "fw_master": 1, "fw_slave": 1, "fw_manager": 1,
    "rated_power": 800, "max_power": 1200, "bat_soh": 98, "bat_temp": 24, "bat_temp_min": 23, "bat_bms_temp": 25,
    "bat_cell_v_max": 3310, "bat_cell_v_min": 3290, "bat_voltage": 41.2, "grid_r_voltage": 230, "grid_frequency": 50,
    "power_factor": 1, "internal_temp": 31, "energy_pv_total": 123.4, "energy_pv_today": 1.2,
    "energy_bat_charge": 80, "energy_bat_discharge": 75, "inverter_output_total": 150, "inverter_output_today": 1.1,
    "inverter_input_total": 20, "inverter_input_today": 0.2, "work_mode": 0, "min_soc": 10, "min_soc_ongrid": 20,
    "max_soc": 100, "max_charge_current": 40, "max_discharge_current": 40, "export_power_limit": 800,
}


class Simulator:
    def __init__(self):
        # The server looks up address n at n + 1
        self._data = ModbusSequentialDataBlock(30000, [0] * 20000)
        self.context = ModbusServerContext(slaves={1: ModbusSlaveContext(hr=self._data)}, single=False)
        self.set(**FIXED)
        self.sunshine(0)

    def set(self, **values):
        for name, value in values.items():
            address, words, kind, divisor, _unit = REGISTERS[name]
            if kind != "str":
                value = round(value * divisor) * (-1 if name in INVERTED else 1)
            self._data.setValues(address + 1, encode(value, words, kind))

    def sunshine(self, seconds: float):
        pv, house = 300 + 150 * math.sin(seconds / 300), 180
        self.set(pv_power_total=pv, pv1_power=pv / 2, pv2_power=pv / 2, pv1_voltage=38, pv2_voltage=38,
                 pv1_current=pv / 76, pv2_current=pv / 76, grid_power=house, bat_power=house - pv,
                 inv_r_current=house / 230, bat_soc=55 + 5 * math.sin(seconds / 1800))


async def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=1502)
    args = parser.parse_args()
    simulator, started = Simulator(), time.time()
    server = ModbusTcpServer(simulator.context, address=(args.host, args.port))
    await server.serve_forever(background=True)
    print(f"Simulated ONE on {args.host}:{args.port}", flush=True)
    while True:
        simulator.sunshine(time.time() - started)
        await asyncio.sleep(2)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
