import asyncio
import hashlib
import json
import re
import time

import pytest

from solarpegel import __main__ as cli
from solarpegel.mcp_server import McpHttpServer
from solarpegel.mcp_tools import TOOLS, McpService, redact
from solarpegel.plant_store import PlantStore
from solarpegel.plant_view import PlantView

SECRET = "secret"
PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
READING = {"grid_power": 500, "pv_power_total": 600, "bat_power": -100, "bat_soc": 50, "bat_temp": 25.0,
           "meter_active_power": 5, "alarm_1": 0, "alarm_2": 0, "alarm_3": 0, "serial": "ABC0000000K0001",
           "energy_pv_total": 100.0}


class FakeOne:
    def __init__(self):
        self.reads = 0
        self.settings = {"work_mode": 0, "min_soc": 10, "min_soc_ongrid": 20, "max_discharge_current": 40.0,
                         "export_power_limit": 800}

    async def read_settings(self):
        self.reads += 1
        return dict(self.settings)

    async def device_info(self):
        return {"model_name": "ONE", "serial": "ABC0000000K0001", "fw_master": 1, "rated_power": 800}

    def link_info(self):
        return {"last_error": "192.0.2.20:502 not reachable"}


def service(**reading):
    store = PlantStore(":memory:")
    view = PlantView(store.add_minute)
    view.note({**READING, **reading, "ts": time.time()})
    one = FakeOne()
    return McpService(view, store, one, {"name": "Test"}), one


async def send(port, message, token=SECRET, method="POST", path="/mcp", extra=""):
    body = b"" if message is None else json.dumps(message).encode()
    auth = f"Authorization: Bearer {token}\r\n" if token else ""
    head = f"{method} {path} HTTP/1.1\r\nHost: x\r\n{auth}{extra}Content-Length: {len(body)}\r\n\r\n"
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(head.encode() + body)
    await writer.drain()
    answer = await asyncio.wait_for(reader.read(), 5)
    writer.close()
    head, _, body = answer.partition(b"\r\n\r\n")
    return int(head.split()[1]), json.loads(body) if body else None


def serve(test, target=None):
    async def run():
        token = {"name": "t", "sha256": hashlib.sha256(SECRET.encode()).hexdigest(), "rights": ["read", "manage"]}
        server = McpHttpServer(target or service()[0], [token], "127.0.0.1", 0)
        await server.start()
        try:
            await test(server.port)
        finally:
            server.stop()
    asyncio.run(run())


def call(name, **arguments):
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}


def test_access():
    async def check(port):
        assert (await send(port, PING))[0] == 200
        assert (await send(port, PING, token=None))[0] == 401
        assert (await send(port, PING, token="wrong"))[0] == 401
        assert (await send(port, PING, extra="Origin: https://evil.example\r\n"))[0] == 403
        assert (await send(port, PING, path="/"))[0] == 404
        assert (await send(port, None, method="GET"))[0] == 405
        assert (await send(port, {**PING, "x": "y" * 70_000}))[0] == 413
    serve(check)


def test_handshake_says_read_only():
    async def check(port):
        _, body = await send(port, {**PING, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
        text = body["result"]["instructions"]
        assert body["result"]["protocolVersion"] == "2025-06-18"
        assert "cannot change settings" in text and "{" not in text
    serve(check)


def test_every_tool_answers_without_serial_and_address():
    needed = {"export_data": {"from": "2026-12-01"}, "set_preferences": {"soc_low_percent": 20}}

    async def check(port):
        for tool in TOOLS:
            status, body = await send(port, call(tool["name"], **needed.get(tool["name"], {})))
            assert status == 200 and not body["result"]["isError"], (tool["name"], body)
            assert "ABC0000000K0001" not in str(body) and "192.0.2" not in str(body)
            assert "error" not in str(body["result"]["structuredContent"]).replace("last_error", "")
    serve(check)


def test_nothing_writes_to_the_device():
    assert not {"apply_change", "preview_change"} & {t["name"] for t in TOOLS}
    assert [t["name"] for t in TOOLS if not t["annotations"]["readOnlyHint"]] == ["set_preferences"]


@pytest.mark.parametrize("name, arguments", [
    ("write_register", {}), ("get_history", {"minutes": 0}), ("get_history", {"minutes": True}),
    ("get_history", {"fields": ["pv_w; DROP"]}), ("get_history", {"from": "yesterday"}), ("export_data", {}),
    ("set_preferences", {}), ("get_energy", {"from": "2026-01-01", "period": "hour"}),
])
def test_bad_arguments(name, arguments):
    async def check(port):
        assert (await send(port, call(name, **arguments)))[1]["error"]["code"] == -32602
    serve(check)


def test_settings_are_read_once_a_minute():
    target, one = service()

    async def run():
        await asyncio.gather(*(target.call("status", {}) for _ in range(20)))
    asyncio.run(run())
    assert one.reads == 1


def test_events():
    target, one = service()

    async def run():
        target.view.reading["alarm_1"] = 4
        await target.watch()
        await target.watch()
        target.view.reading["alarm_1"] = 0
        await target.watch()
        await target._fresh_settings()
        one.settings["min_soc"] = 40
        await target._fresh_settings()
        events = {e["code"]: e for e in (await target.call("get_events", {"language": "en"}))["events"]}
        assert events["alarm_1_bit_2"]["end"] is not None
        assert events["settings_changed"]["detail"] == {"min_soc_percent": {"from": 10, "to": 40}}
    asyncio.run(run())


def test_silent_device_is_not_shown_as_current():
    target, _ = service()
    target.view.reading["ts"] -= 300
    status = asyncio.run(target.call("status", {}))
    assert not status["online"] and "now" not in status and status["explanation"]["code"] == "no_data"


@pytest.mark.parametrize("text, clean", [
    ("wlan0 192.0.2.5 ok", "wlan0 <ip> ok"), ("02:00:00:01:02:03", "<mac>"), ("SN=ABC0000000K0001", "SN=<serial>"),
    ("Authorization: Bearer abc.def-g", "Authorization: Bearer <token>"),
])
def test_redaction(text, clean):
    assert redact(text) == clean


def test_token_is_shown_once_and_stored_as_hash(tmp_path, capsys):
    args = cli.parse(["--ip", "192.0.2.7", "--data", str(tmp_path)])
    digest = cli.token_hash(args)
    secret = re.search(r"Bearer (sp1_[\w-]+)", capsys.readouterr().out).group(1)
    path = tmp_path / "token.sha256"
    assert path.read_text() == digest == hashlib.sha256(secret.encode()).hexdigest()
    assert cli.token_hash(args) == digest and not capsys.readouterr().out


def test_address_is_required(monkeypatch):
    monkeypatch.delenv("SOLARPEGEL_IP", raising=False)
    with pytest.raises(SystemExit):
        cli.parse([])
