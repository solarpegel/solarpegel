"""Read a Solakon ONE and answer an AI assistant over MCP.

Runs without a hub and without any cloud. Never writes to the device. Opens its
own Modbus connection.

    solarpegel --ip <address of the ONE>
"""
import argparse
import asyncio
import hashlib
import logging
import os
import secrets
from pathlib import Path

from solarpegel.mcp_server import DEFAULT_PORT, McpHttpServer, McpService, own_address
from solarpegel.modbus_reader import ModbusReader
from solarpegel.plant_store import PlantStore
from solarpegel.plant_view import PlantView

log = logging.getLogger("solarpegel")


class ReadOnlyDevice:
    def __init__(self, reader):
        self.reader = reader

    async def read_settings(self):
        result = await self.reader.read_settings()
        return {k: v for k, v in result.items() if k not in self.reader.settings_missing}

    async def device_info(self):
        return await self.reader.read_device_info()

    def link_info(self):
        return {"failed_groups": self.reader.failed_groups, "reconnects": self.reader.reconnects,
                "last_error": self.reader.last_error or None}


def token_hash(args) -> str:
    """Von einem erzeugten Token bleibt nur der Hash auf der Platte."""
    path = Path(args.data) / "token.sha256"
    if args.token:
        return hashlib.sha256(args.token.encode()).hexdigest()
    if path.exists() and not args.new_token:
        return path.read_text().strip()
    secret = "sp1_" + secrets.token_urlsafe(32)
    digest = hashlib.sha256(secret.encode()).hexdigest()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(digest)
    if Path("/.dockerenv").exists():
        address = "<address-of-this-machine>"
    else:
        address = "127.0.0.1" if args.host == "127.0.0.1" else own_address()
    print("Shown only once. Run this where Claude Code runs:\n\n"
          f"claude mcp add --transport http solarpegel http://{address}:{args.port}/mcp "
          f'--header "Authorization: Bearer {secret}"\n', flush=True)
    return digest


async def run(args):
    Path(args.data).mkdir(parents=True, exist_ok=True)
    reader = ModbusReader(args.ip, args.modbus_port)
    store = PlantStore(Path(args.data) / "history.db")
    view = PlantView(store.add_minute)
    answers = {"yes": True, "no": False, None: None}
    plant = {"has_meter": answers[args.meter], "multiphase": answers[args.multiphase]}
    if args.name:
        plant["name"] = args.name
    service = McpService(view, store, ReadOnlyDevice(reader), plant)
    token = {"name": "local", "sha256": token_hash(args), "rights": ["read", "manage"]}
    server = McpHttpServer(service, [token], args.host, args.port)
    await server.start()
    connected = None
    try:
        while True:
            reading = await reader.poll()
            if reading:
                # Der ONE zaehlt Einspeisung positiv, intern ist positiv = Bezug
                if reading.get("meter_active_power") is not None:
                    reading["meter_active_power"] *= -1
                reading["meter_modbus_power"] = reading.get("meter_active_power")
                view.note(reading)
            if connected != bool(reading):
                connected = bool(reading)
                log.info("Reading the ONE at %s", args.ip) if connected else log.warning(
                    "No answer from %s. Check the address and that Modbus TCP is reachable.", args.ip)
            await service.watch()
            await asyncio.sleep(args.interval)
    finally:
        server.stop()
        store.close()
        await reader.disconnect()


def parse(argv=None):
    env = os.environ.get
    default_data = Path(env("XDG_DATA_HOME") or Path.home() / ".local/share") / "solarpegel"
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ip", default=env("SOLARPEGEL_IP"), help="address of the ONE")
    parser.add_argument("--modbus-port", type=int, default=502)
    parser.add_argument("--host", default=env("SOLARPEGEL_HOST", "127.0.0.1"),
                        help="0.0.0.0 to answer other machines in your home network")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--data", default=env("SOLARPEGEL_DATA", str(default_data)), help="folder for the history")
    parser.add_argument("--name", default=env("SOLARPEGEL_NAME"), help="name of the plant, useful with several")
    parser.add_argument("--meter", choices=("yes", "no"), default=env("SOLARPEGEL_METER"),
                        help="is a meter paired with the ONE?")
    parser.add_argument("--multiphase", choices=("yes", "no"), default=env("SOLARPEGEL_MULTIPHASE"),
                        help="is the ONE part of a multi-phase system?")
    parser.add_argument("--interval", type=float, default=5.0, help="seconds between two readings")
    parser.add_argument("--new-token", action="store_true", help="replace the access token")
    parser.add_argument("--token", default=env("SOLARPEGEL_TOKEN"), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if not args.ip:
        parser.error("--ip is missing: the address of the ONE in your home network")
    return args


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("pymodbus").setLevel(logging.CRITICAL)
    try:
        asyncio.run(run(parse()))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
