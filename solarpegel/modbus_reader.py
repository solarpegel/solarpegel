"""Reads the ONE over Modbus TCP. There is no write function."""
from __future__ import annotations

import asyncio
import logging
import time

from pymodbus.client import AsyncModbusTcpClient

from solarpegel.registers import INVERTED, LIVE, SETTINGS, STATIC, blocks, decode

log = logging.getLogger(__name__)

TIMEOUT_S = 3.0
PAUSE_S = 0.05
BACKOFF_START_S = 5.0
BACKOFF_MAX_S = 60.0

LIMITS = {"bat_soc": (0, 100), "bat_soh": (0, 100), "bat_temp": (-40, 120), "bat_temp_min": (-40, 120),
          "bat_bms_temp": (-40, 120), "internal_temp": (-40, 150), "pv_power_total": (-1000, 20000)}


class LinkError(Exception):
    pass


class ModbusReader:
    settings_missing: frozenset = frozenset()

    def __init__(self, host: str, port: int = 502, device_id: int = 1):
        self.host, self.port, self.device_id = host, port, device_id
        self.failed_groups = 0
        self.reconnects = 0
        self.last_error = ""
        self._client = None
        self._linked_before = False
        self._backoff = 0.0
        self._retry_at = 0.0
        # The poll loop and requests of the assistant share one connection
        self._lock = asyncio.Lock()

    async def poll(self) -> dict | None:
        values = await self._read(LIVE)
        if not values:
            return None
        for name, (low, high) in LIMITS.items():
            if name in values and not low <= values[name] <= high:
                log.warning("Ignoring implausible %s=%s", name, values.pop(name))
        return {"ts": time.time(), **values}

    async def read_settings(self) -> dict:
        values = await self._read(SETTINGS)
        if "remote_control" in values:
            values["remote_control_active"] = bool(values.pop("remote_control") & 1)
        return values

    async def read_device_info(self) -> dict:
        return await self._read(STATIC)

    async def disconnect(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    async def _read(self, registers: dict) -> dict:
        async with self._lock:
            values, failed = {}, 0
            groups = blocks(registers)
            if self._client is None and time.monotonic() < self._retry_at:
                self.failed_groups = len(groups)
                return {}
            try:
                await self._connect()
                for start, words, fields in groups:
                    answer = await self._request(start, words)
                    if answer is None:
                        failed += 1
                        continue
                    for name, (address, count, kind, divisor, _unit) in fields.items():
                        value = decode(answer[address - start:address - start + count], kind)
                        value = value / divisor if divisor != 1 else value
                        values[name] = -value if name in INVERTED else value
                    await asyncio.sleep(PAUSE_S)
                self.last_error = f"{failed} blocks rejected" if failed else ""
            except LinkError as e:
                # A late answer would be taken for the next one, so start with a new connection
                await self.disconnect()
                self.last_error = str(e)
                self._backoff = min(self._backoff * 2 or BACKOFF_START_S, BACKOFF_MAX_S)
                self._retry_at = time.monotonic() + self._backoff
                values, failed = {}, len(groups)
            else:
                self._backoff = 0.0
            self.failed_groups = failed
            return values

    async def _connect(self) -> None:
        if self._client is not None:
            return
        client = AsyncModbusTcpClient(self.host, port=self.port, timeout=TIMEOUT_S, retries=0)
        if not await client.connect():
            client.close()
            raise LinkError(f"{self.host}:{self.port} not reachable")
        self._client = client
        self.reconnects += self._linked_before
        self._linked_before = True

    async def _request(self, start: int, words: int) -> list[int] | None:
        """Register values, or None if the device rejects the block."""
        try:
            answer = await self._client.read_holding_registers(address=start, count=words, slave=self.device_id)
        except Exception as e:
            raise LinkError(f"no answer for {start}: {e}") from e
        if answer.isError():
            if getattr(answer, "exception_code", None) is None:
                raise LinkError(f"no answer for {start}")
            return None
        if len(answer.registers) != words:
            raise LinkError(f"short answer for {start}")
        return answer.registers
