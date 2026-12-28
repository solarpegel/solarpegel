"""Lokaler MCP-Server (Streamable HTTP). Die Werkzeuge stehen in mcp_tools.py."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import socket
import ssl
from urllib.parse import urlsplit

from solarpegel.mcp_tools import BadArgument, McpService, ToolError, visible_tools
from solarpegel.version import AGENT_VERSION

log = logging.getLogger(__name__)

DEFAULT_PORT = 8765
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
MAX_HEADER = 16 * 1024
MAX_BODY = 64 * 1024
REQUEST_TIMEOUT_S = 15
ANSWER_TIMEOUT_S = 90
MAX_CONNECTIONS = 8
LINGER_S = 2

INSTRUCTIONS = (
    "Solarpegel {does} one Solakon ONE balcony battery on the local network. Start with `status`. "
    "Use `explain_state` for any question about why the plant does or does not deliver power, and quote its text "
    "instead of guessing. `certainty: likely` marks a pattern, not a proven cause: say so. Use `get_energy` for kWh, "
    "never add up power values yourself, and mention missing data. {change}Values describe one device; if several "
    "devices share a house, the meter value belongs to the whole house."
)


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


async def handle_rpc(service: McpService, message, rights=("read",), who: str = "local") -> dict | None:
    """Antwort auf eine JSON-RPC-Nachricht, None bei Benachrichtigungen."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(None, -32600, "Invalid Request")
    if "id" not in message or not isinstance(message.get("method"), str):
        return None
    request_id = message["id"]
    params = message.get("params") or {}
    if not isinstance(params, dict):
        return _error(request_id, -32602, "params must be an object")
    try:
        result = await _dispatch(service, message["method"], params, rights, who)
    except RpcError as e:
        return _error(request_id, e.code, str(e))
    except Exception:
        log.exception("MCP: Anfrage fehlgeschlagen")
        return _error(request_id, -32603, "Internal error")
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


async def _dispatch(service: McpService, method: str, params: dict, rights, who: str) -> dict:
    if method == "initialize":
        wanted = params.get("protocolVersion")
        name = service.plant.get("name")
        return {
            "protocolVersion": wanted if wanted in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "solarpegel", "title": f"Solarpegel {name}" if name else "Solarpegel",
                           "version": AGENT_VERSION},
            "instructions": INSTRUCTIONS.format(
                does="reads", change="This server cannot change settings. "),
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": visible_tools(rights, service.hidden)}
    if method == "tools/call":
        try:
            data = await service.call(params.get("name"), params.get("arguments") or {}, rights, who)
        except BadArgument as e:
            raise RpcError(-32602, str(e)) from e
        except ToolError as e:
            return {"content": [{"type": "text", "text": f"{e.code}: {e}"}], "isError": True}
        return {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                "structuredContent": data, "isError": False}
    raise RpcError(-32601, f"Method not found: {method}")


def _error(request_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


class McpHttpServer:
    def __init__(self, service: McpService, tokens: list[dict], host: str = "0.0.0.0", port: int = DEFAULT_PORT,
                 tls: ssl.SSLContext | None = None):
        self.service = service
        self.tokens = tokens
        self.host = host
        self.port = port
        self.tls = tls
        self._server: asyncio.AbstractServer | None = None
        self._open = 0

    async def start(self):
        self._server = await asyncio.start_server(
            self._client, self.host, self.port, limit=MAX_HEADER, ssl=self.tls)
        self.port = self._server.sockets[0].getsockname()[1]
        log.info(f"MCP-Server auf Port {self.port} ({'TLS' if self.tls else 'ohne TLS, nur lesen und verwalten'})")

    def stop(self):
        if self._server:
            self._server.close()

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self._open += 1
        try:
            if self._open > MAX_CONNECTIONS:
                status, headers, body = 503, {}, None
            else:
                peer = writer.get_extra_info("peername") or ("",)
                status, headers, body = await self._respond(reader, peer[0])
            writer.write(_http(status, headers, body))
            await asyncio.wait_for(writer.drain(), REQUEST_TIMEOUT_S)
            if status not in (200, 202):
                await asyncio.wait_for(_discard_rest(reader, writer), LINGER_S)
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError):
            pass
        except Exception:
            log.exception("MCP: Verbindung abgebrochen")
        finally:
            self._open -= 1
            writer.close()

    async def _respond(self, reader, peer: str) -> tuple[int, dict, dict | None]:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), REQUEST_TIMEOUT_S)
        except asyncio.LimitOverrunError:
            return 431, {}, None
        lines = head.decode("latin-1").split("\r\n")
        parts = lines[0].split(" ")
        if len(parts) != 3:
            return 400, {}, None
        method, target = parts[0], parts[1]
        headers = {}
        for line in lines[1:]:
            name, sep, value = line.partition(":")
            if sep:
                headers[name.strip().lower()] = value.strip()

        if target.split("?")[0] != "/mcp":
            return 404, {}, None
        if not _origin_ok(headers):
            return 403, {}, None
        token = self._token(headers.get("authorization", ""))
        if token is None:
            return 401, {"WWW-Authenticate": "Bearer"}, None
        if method != "POST":
            # Kein eigener Stream und keine Sitzung: GET und DELETE entfallen
            return 405, {"Allow": "POST"}, None
        version = headers.get("mcp-protocol-version")
        if version and version not in PROTOCOL_VERSIONS:
            return 400, {}, _error(None, -32600, "Unsupported protocol version")

        length = headers.get("content-length", "")
        if not length.isdigit():
            return 411, {}, None
        if int(length) > MAX_BODY:
            return 413, {}, None
        try:
            message = json.loads(await asyncio.wait_for(reader.readexactly(int(length)), REQUEST_TIMEOUT_S))
        except (ValueError, RecursionError):
            return 400, {}, _error(None, -32700, "Parse error")
        answer = await asyncio.wait_for(
            handle_rpc(self.service, message, self._rights(token, peer), token["name"]), ANSWER_TIMEOUT_S)
        return (202, {}, None) if answer is None else (200, {}, answer)

    def _token(self, value: str) -> dict | None:
        scheme, _, secret = value.partition(" ")
        digest = hashlib.sha256(secret.strip().encode()).hexdigest()
        found = None
        for token in self.tokens:
            if hmac.compare_digest(digest, token["sha256"]):
                found = token
        return found if scheme.lower() == "bearer" else None

    def _rights(self, token: dict, peer: str) -> tuple[str, ...]:
        """Schreibrechte nur verschluesselt oder lokal."""
        safe = self.tls is not None or peer in ("127.0.0.1", "::1")
        return tuple(r for r in token["rights"] if r != "control" or safe)


async def _discard_rest(reader, writer) -> None:
    """Mit ungelesenen Daten schliesst der Socket per RST, und der Client saehe
    statt der Ablehnung nur einen Verbindungsabbruch."""
    if writer.can_write_eof():
        writer.write_eof()
    while await reader.read(MAX_BODY):
        pass


def _origin_ok(headers: dict) -> bool:
    """Browserseiten von fremden Adressen abweisen (DNS-Rebinding)."""
    origin = headers.get("origin")
    if not origin:
        return True
    try:
        return urlsplit(origin).hostname in ("localhost", "127.0.0.1", "::1")
    except ValueError:
        return False


_REASONS = {200: "OK", 202: "Accepted", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden",
            404: "Not Found", 405: "Method Not Allowed", 411: "Length Required",
            413: "Content Too Large", 431: "Request Header Fields Too Large", 503: "Service Unavailable"}


def _http(status: int, headers: dict, body: dict | None) -> bytes:
    payload = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
    lines = [f"HTTP/1.1 {status} {_REASONS[status]}", "Connection: close", "Cache-Control: no-store",
             f"Content-Length: {len(payload)}"]
    if payload:
        lines.append("Content-Type: application/json")
    lines += [f"{k}: {v}" for k, v in headers.items()]
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + payload


def own_address() -> str:
    # Verbindet nicht, liefert nur die Adresse der Standardroute
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"
