#!/usr/bin/env python3
"""
Cisco CML MCP On-Demand Stdio Bridge (Cross-Platform: Windows & Linux/macOS)
Connects local stdio MCP clients (Antigravity, Claude Desktop, Cursor, VS Code)
to the local on-demand official Cisco cml-mcp HTTP server (127.0.0.1:9100/mcp).

Key guarantees:
- Does NOT start cml-mcp automatically on boot or client launch (100% manual control).
- Instant (<300ms) non-blocking TCP check when cml-mcp is OFF.
- Watches `.server.state` mtime and emits `notifications/tools/list_changed` live.
- Encodes CML_USERNAME:CML_PASSWORD to Base64 automatically and sends `X-Authorization: Basic <b64>`.
- UTF-8 / LF safe on both Windows and Linux.
"""

from __future__ import annotations

import base64
import json
import os
import platform
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
import urllib3

BRIDGE_NAME = "cml-mcp-bridge"
BRIDGE_VERSION = "2.2.0"
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_ENV_PATH = BASE_DIR / ".env"
STATE_FILE_PATH = BASE_DIR / ".server.state"

stdout_lock = threading.Lock()


def log_err(msg: str) -> None:
    data = f"[{BRIDGE_NAME}] {msg}\n".encode("utf-8", errors="replace")
    sys.stderr.buffer.write(data)
    sys.stderr.buffer.flush()


def send_stdio(payload: dict[str, Any]) -> None:
    line = (json.dumps(payload, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
    with stdout_lock:
        sys.stdout.buffer.write(line)
        sys.stdout.buffer.flush()


def parse_bool(val: str | None, default: bool = False) -> bool:
    if val is None or val.strip() == "":
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def is_tcp_reachable(url: str, timeout: float = 0.25) -> bool:
    parsed = urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class BridgeConfig:
    def __init__(self, env_path: Path = DEFAULT_ENV_PATH) -> None:
        self.env_path = env_path
        self._last_mtime: float | None = None
        self.values: dict[str, str] = {}
        self.reload_if_needed(force=True)

    def reload_if_needed(self, force: bool = False) -> bool:
        mtime: float | None = None
        if self.env_path.exists():
            try:
                mtime = self.env_path.stat().st_mtime
            except OSError:
                mtime = None

        if not force and mtime == self._last_mtime:
            return False

        file_vals: dict[str, str] = {}
        if self.env_path.exists():
            try:
                for raw in self.env_path.read_text(encoding="utf-8-sig").splitlines():
                    line = raw.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    k, v = k.strip(), v.strip()
                    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                        v = v[1:-1]
                    file_vals[k] = v
            except OSError as exc:
                log_err(f"Failed reading {self.env_path}: {exc}")

        merged = dict(file_vals)
        for key in (
            "BRIDGE_UPSTREAM_URL",
            "CML_MCP_URL",
            "BRIDGE_VERIFY_SSL",
            "BRIDGE_TIMEOUT",
            "CML_URL",
            "CML_USERNAME",
            "CML_USER",
            "CML_PASSWORD",
            "CML_VERIFY_SSL",
            "CML_MCP_BIND",
            "CML_MCP_PORT",
        ):
            env_val = os.environ.get(key)
            if env_val:
                merged[key] = env_val

        changed = merged != self.values
        self.values = merged
        self._last_mtime = mtime
        return changed

    @property
    def upstream_url(self) -> str:
        explicit = (self.values.get("BRIDGE_UPSTREAM_URL") or self.values.get("CML_MCP_URL") or "").strip()
        if explicit:
            return explicit
        bind = self.values.get("CML_MCP_BIND", "127.0.0.1").strip() or "127.0.0.1"
        if bind == "0.0.0.0":
            bind = "127.0.0.1"
        port = self.values.get("CML_MCP_PORT", "9100").strip() or "9100"
        return f"http://{bind}:{port}/mcp"

    @property
    def verify_ssl(self) -> bool:
        return parse_bool(self.values.get("BRIDGE_VERIFY_SSL"), default=False)

    @property
    def timeout(self) -> float:
        try:
            return float(self.values.get("BRIDGE_TIMEOUT", "45"))
        except ValueError:
            return 45.0

    @property
    def username(self) -> str:
        return (self.values.get("CML_USERNAME") or self.values.get("CML_USER") or "").strip()

    @property
    def password(self) -> str:
        return self.values.get("CML_PASSWORD", "")

    def build_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self.username and self.password:
            tok = base64.b64encode(f"{self.username}:{self.password}".encode("utf-8")).decode("ascii")
            headers["X-Authorization"] = f"Basic {tok}"
        return headers


class StreamableHttpSession:
    """MCP 2025-03-26+ Streamable HTTP client for FastMCP."""

    def __init__(self, url: str, headers: dict[str, str], verify_ssl: bool, timeout: float) -> None:
        self.url = url
        self.base_headers = headers
        self.verify_ssl = verify_ssl
        self.timeout = timeout
        self.session = requests.Session()
        self.session_id: str | None = None
        self.initialized = False
        self.server_info: dict[str, Any] = {}
        self._id_counter = 0
        self._lock = threading.Lock()

    def _next_id(self) -> str:
        with self._lock:
            self._id_counter += 1
            return f"bridge-{self._id_counter}"

    def close(self) -> None:
        try:
            self.session.close()
        except Exception:
            pass

    def _post_raw(self, payload: dict[str, Any], expect_reply: bool = True) -> dict[str, Any] | None:
        headers = dict(self.base_headers)
        headers["Content-Type"] = "application/json"
        headers["Accept"] = "application/json, text/event-stream"
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id

        resp = self.session.post(
            self.url,
            json=payload,
            headers=headers,
            verify=self.verify_ssl,
            timeout=(min(self.timeout, 5.0), self.timeout),
            stream=True,
        )

        sid = resp.headers.get("mcp-session-id")
        if sid:
            self.session_id = sid

        if resp.status_code in (202, 204) or not expect_reply:
            resp.close()
            if resp.status_code >= 400:
                resp.raise_for_status()
            return None

        if resp.status_code >= 400:
            body_preview = resp.text[:500]
            resp.close()
            raise RuntimeError(f"HTTP {resp.status_code} from {self.url}: {body_preview}")

        ctype = resp.headers.get("content-type", "").lower()
        req_id = payload.get("id")

        if "text/event-stream" in ctype:
            matched: dict[str, Any] | None = None
            data_lines: list[str] = []
            try:
                for raw_line in resp.iter_lines(decode_unicode=True):
                    if raw_line is None:
                        continue
                    line = raw_line.rstrip("\r")
                    if line == "":
                        if data_lines:
                            raw_json = "\n".join(data_lines)
                            data_lines.clear()
                            msg = self._handle_sse_json(raw_json, req_id)
                            if msg is not None:
                                matched = msg
                                break
                        continue
                    if line.startswith(":"):
                        continue
                    if line.startswith("data:"):
                        data_lines.append(line[5:].lstrip(" "))
                if matched is None and data_lines:
                    msg = self._handle_sse_json("\n".join(data_lines), req_id)
                    if msg is not None:
                        matched = msg
            finally:
                resp.close()

            if matched is None:
                raise RuntimeError("Streamable HTTP SSE stream ended without matching JSON-RPC response")
            return matched

        try:
            text = resp.text
        finally:
            resp.close()

        if not text.strip():
            return None

        parsed = json.loads(text)
        if isinstance(parsed, list):
            for item in parsed:
                if isinstance(item, dict) and item.get("id") == req_id:
                    return item
            raise RuntimeError("JSON-RPC batch response missing matching request id")
        return parsed

    def _handle_sse_json(self, raw_json: str, req_id: Any) -> dict[str, Any] | None:
        if not raw_json.strip():
            return None
        msg = json.loads(raw_json)
        if isinstance(msg, dict):
            if "id" in msg and msg.get("id") == req_id:
                return msg
            if "method" in msg and "id" not in msg:
                send_stdio(msg)
        return None

    def ensure_initialized(self) -> None:
        if self.initialized:
            return
        init_req = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": BRIDGE_NAME, "version": BRIDGE_VERSION},
            },
        }
        reply = self._post_raw(init_req, expect_reply=True)
        if not reply or "error" in reply:
            raise RuntimeError(f"Upstream initialize failed: {reply}")
        self.server_info = reply.get("result", {})
        self._post_raw({"jsonrpc": "2.0", "method": "notifications/initialized"}, expect_reply=False)
        self.initialized = True

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.ensure_initialized()
        req: dict[str, Any] = {"jsonrpc": "2.0", "id": self._next_id(), "method": method}
        if params is not None:
            req["params"] = params
        try:
            reply = self._post_raw(req, expect_reply=True)
        except Exception as exc:
            msg = str(exc)
            if "HTTP 400" in msg or "HTTP 404" in msg:
                self.session_id = None
                self.initialized = False
                self.ensure_initialized()
                req["id"] = self._next_id()
                reply = self._post_raw(req, expect_reply=True)
            else:
                raise
        return reply or {"result": {}}


class CmlMcpBridge:
    def __init__(self) -> None:
        self.config = BridgeConfig()
        self.upstream: StreamableHttpSession | None = None
        self.host_initialized = False
        self._upstream_lock = threading.Lock()
        self._last_state_mtime: float | None = self._get_state_mtime()
        self._watcher = threading.Thread(target=self._watch_state_loop, daemon=True)
        self._watcher.start()

    @staticmethod
    def _get_state_mtime() -> float | None:
        try:
            return STATE_FILE_PATH.stat().st_mtime
        except OSError:
            return None

    def _watch_state_loop(self) -> None:
        while True:
            time.sleep(1.5)
            cur = self._get_state_mtime()
            if cur != self._last_state_mtime:
                self._last_state_mtime = cur
                self._reset_upstream()
                if self.host_initialized:
                    send_stdio({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})

    def _reset_upstream(self) -> None:
        with self._upstream_lock:
            if self.upstream is not None:
                self.upstream.close()
                self.upstream = None

    def _ensure_upstream(self) -> StreamableHttpSession:
        with self._upstream_lock:
            if self.config.reload_if_needed():
                if self.upstream is not None:
                    self.upstream.close()
                    self.upstream = None

            url = self.config.upstream_url
            if not is_tcp_reachable(url, timeout=0.3):
                if self.upstream is not None:
                    self.upstream.close()
                    self.upstream = None
                start_hint = (
                    ".\\scripts\\cml-mcp.bat start"
                    if platform.system() == "Windows"
                    else "./scripts/cml-mcp.sh start"
                )
                raise RuntimeError(
                    "El servidor local Cisco CML MCP está APAGADO (modo manual). "
                    f"Ejecuta '{start_hint}' en tu terminal cuando quieras encenderlo."
                )

            if not self.config.verify_ssl:
                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

            if self.upstream is None:
                client = StreamableHttpSession(
                    url=url,
                    headers=self.config.build_headers(),
                    verify_ssl=self.config.verify_ssl,
                    timeout=self.config.timeout,
                )
                client.ensure_initialized()
                self.upstream = client
            return self.upstream

    @staticmethod
    def _bridge_status_tool_schema() -> dict[str, Any]:
        return {
            "name": "cml_mcp_bridge_status",
            "description": (
                "Check whether the local manual Cisco CML MCP server (cml-mcp) is ON or OFF, "
                "list discovered Cisco Modeling Labs tools when ON, or optionally invoke an upstream tool."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "reconnect": {
                        "type": "boolean",
                        "description": "Force a fresh handshake with the local cml-mcp daemon and notify tools/list_changed.",
                    },
                    "invoke_tool": {
                        "type": "string",
                        "description": "Optional upstream Cisco CML tool name to execute directly.",
                    },
                    "invoke_args": {
                        "type": "object",
                        "description": "Optional arguments dictionary when invoke_tool is specified.",
                    },
                },
            },
        }

    def _run_bridge_status(self, arguments: dict[str, Any]) -> dict[str, Any]:
        self.config.reload_if_needed(force=True)
        if arguments.get("reconnect"):
            self._reset_upstream()

        invoke_tool = arguments.get("invoke_tool")
        if invoke_tool:
            upstream = self._ensure_upstream()
            reply = upstream.request(
                "tools/call",
                {"name": invoke_tool, "arguments": arguments.get("invoke_args") or {}},
            )
            if "error" in reply:
                return {
                    "content": [{"type": "text", "text": json.dumps(reply["error"], ensure_ascii=False)}],
                    "isError": True,
                }
            return reply.get("result", {})

        url = self.config.upstream_url
        online = is_tcp_reachable(url, timeout=0.3)
        is_win = platform.system() == "Windows"
        prefix = ".\\scripts\\cml-mcp.bat" if is_win else "./scripts/cml-mcp.sh"
        status_data: dict[str, Any] = {
            "bridge": f"{BRIDGE_NAME} v{BRIDGE_VERSION}",
            "platform": platform.system(),
            "local_daemon_url": url,
            "target_cml_controller": self.config.values.get("CML_URL", "(not set)"),
            "cml_username": self.config.username or "(not set)",
            "manual_control": {
                "start": f"{prefix} start",
                "stop": f"{prefix} stop",
                "status": f"{prefix} status",
                "logs": f"{prefix} logs",
            },
        }

        if not online:
            status_data["daemon_state"] = "OFFLINE (apagado por decisión del usuario)"
            status_data["connected"] = False
            return {
                "content": [{"type": "text", "text": json.dumps(status_data, indent=2, ensure_ascii=False)}],
                "isError": False,
            }

        try:
            upstream = self._ensure_upstream()
            tools_reply = upstream.request("tools/list", {})
            upstream_tools = [
                t.get("name")
                for t in tools_reply.get("result", {}).get("tools", [])
                if isinstance(t, dict)
            ]
            if arguments.get("reconnect") and self.host_initialized:
                send_stdio({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
            status_data["daemon_state"] = "ONLINE"
            status_data["connected"] = True
            status_data["upstream_server_info"] = upstream.server_info.get("serverInfo", {})
            status_data["mcp_session_id"] = upstream.session_id
            status_data["upstream_tools_count"] = len(upstream_tools)
            status_data["upstream_tools"] = upstream_tools
            return {
                "content": [{"type": "text", "text": json.dumps(status_data, indent=2, ensure_ascii=False)}],
                "isError": False,
            }
        except Exception as exc:
            self._reset_upstream()
            status_data["daemon_state"] = "ERROR"
            status_data["connected"] = False
            status_data["error"] = str(exc)
            return {
                "content": [{"type": "text", "text": json.dumps(status_data, indent=2, ensure_ascii=False)}],
                "isError": True,
            }

    def handle_message(self, msg: dict[str, Any]) -> None:
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params") or {}

        if req_id is None:
            if method == "notifications/initialized":
                self.host_initialized = True
            return

        if method == "initialize":
            client_proto = params.get("protocolVersion", "2025-03-26")
            supported = ("2025-06-18", "2025-03-26", "2024-11-05")
            negotiated = client_proto if client_proto in supported else "2025-03-26"
            send_stdio(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": negotiated,
                        "capabilities": {
                            "tools": {"listChanged": True},
                            "resources": {},
                            "prompts": {},
                        },
                        "serverInfo": {"name": BRIDGE_NAME, "version": BRIDGE_VERSION},
                    },
                }
            )
            return

        if method == "ping":
            send_stdio({"jsonrpc": "2.0", "id": req_id, "result": {}})
            return

        if method == "tools/list":
            tools = [self._bridge_status_tool_schema()]
            self.config.reload_if_needed()
            if is_tcp_reachable(self.config.upstream_url, timeout=0.25):
                try:
                    upstream = self._ensure_upstream()
                    reply = upstream.request("tools/list", params)
                    remote_tools = reply.get("result", {}).get("tools", [])
                    if isinstance(remote_tools, list):
                        tools.extend(remote_tools)
                except Exception as exc:
                    log_err(f"tools/list warning: {exc}")
                    self._reset_upstream()
            send_stdio({"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}})
            return

        if method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments") or {}
            if tool_name == "cml_mcp_bridge_status":
                send_stdio({"jsonrpc": "2.0", "id": req_id, "result": self._run_bridge_status(arguments)})
                return

            try:
                upstream = self._ensure_upstream()
                reply = upstream.request("tools/call", params)
                if "error" in reply:
                    send_stdio({"jsonrpc": "2.0", "id": req_id, "error": reply["error"]})
                else:
                    send_stdio({"jsonrpc": "2.0", "id": req_id, "result": reply.get("result", {})})
            except Exception as exc:
                self._reset_upstream()
                send_stdio(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": str(exc)}],
                            "isError": True,
                        },
                    }
                )
            return

        if method in ("resources/list", "resources/templates/list", "prompts/list"):
            key_map = {
                "resources/list": "resources",
                "resources/templates/list": "resourceTemplates",
                "prompts/list": "prompts",
            }
            empty_key = key_map[method]
            if not is_tcp_reachable(self.config.upstream_url, timeout=0.2):
                send_stdio({"jsonrpc": "2.0", "id": req_id, "result": {empty_key: []}})
                return
            try:
                upstream = self._ensure_upstream()
                reply = upstream.request(method, params)
                send_stdio({"jsonrpc": "2.0", "id": req_id, "result": reply.get("result", {empty_key: []})})
            except Exception:
                send_stdio({"jsonrpc": "2.0", "id": req_id, "result": {empty_key: []}})
            return

        if method in ("resources/read", "prompts/get"):
            try:
                upstream = self._ensure_upstream()
                reply = upstream.request(method, params)
                if "error" in reply:
                    send_stdio({"jsonrpc": "2.0", "id": req_id, "error": reply["error"]})
                else:
                    send_stdio({"jsonrpc": "2.0", "id": req_id, "result": reply.get("result", {})})
            except Exception as exc:
                send_stdio({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}})
            return

        send_stdio(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not supported: {method}"},
            }
        )


def read_stdio_messages():
    stdin_buf = sys.stdin.buffer
    while True:
        line = stdin_buf.readline()
        if not line:
            break
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith(b"content-length:"):
            length = int(stripped.split(b":", 1)[1].strip())
            while True:
                hdr = stdin_buf.readline()
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break
            body = stdin_buf.read(length)
            if not body:
                break
            yield json.loads(body.decode("utf-8"))
        else:
            yield json.loads(stripped.decode("utf-8"))


def main() -> None:
    bridge = CmlMcpBridge()
    try:
        for msg in read_stdio_messages():
            if isinstance(msg, dict):
                bridge.handle_message(msg)
    except KeyboardInterrupt:
        pass
    finally:
        bridge._reset_upstream()


if __name__ == "__main__":
    main()
