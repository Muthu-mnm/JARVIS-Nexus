"""Pure-Python Model Context Protocol (MCP) client supporting stdio and HTTP transports.

Reads server configs from ``config/mcp_servers.json`` (Claude/Cursor/Antigravity
``mcpServers`` format) and optionally ``config_manager.load_api_keys()['mcp_servers']``.
Zero external dependencies beyond stdlib and ``httpx`` (already in requirements.txt).
"""
from __future__ import annotations

import json
import os
import platform
import queue
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

_WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW} if platform.system() == "Windows" else {}
_PROTOCOL_VERSION = "2024-11-05"


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


DEFAULT_SERVERS_PATH = _base_dir() / "config" / "mcp_servers.json"


@dataclass
class MCPServerConfig:
    name: str
    command: str = ""
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    cwd: str = ""
    url: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    enabled: bool = True
    timeout_s: float = 20.0

    @property
    def transport(self) -> str:
        return "http" if self.url else "stdio"


def load_server_configs(config_path: Path | None = None) -> dict[str, MCPServerConfig]:
    """Load configured MCP servers from config/mcp_servers.json and api_keys.json."""
    path = config_path or DEFAULT_SERVERS_PATH
    raw_map: dict[str, Any] = {}

    if path.exists():
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(doc, dict):
                servers = doc.get("mcpServers", doc.get("servers", doc))
                if isinstance(servers, dict):
                    raw_map.update(servers)
        except Exception:
            pass

    if config_path is None:
        try:
            from memory.config_manager import load_api_keys
            extra = load_api_keys().get("mcp_servers")
            if isinstance(extra, dict):
                for k, v in extra.items():
                    raw_map.setdefault(k, v)
        except Exception:
            pass

    out: dict[str, MCPServerConfig] = {}
    for name, entry in raw_map.items():
        if not isinstance(entry, dict):
            continue
        cmd = str(entry.get("command") or "").strip()
        url = str(entry.get("url") or entry.get("serverUrl") or "").strip()
        if not cmd and not url:
            continue
        args = [str(a) for a in (entry.get("args") or [])]
        env = {str(k): str(v) for k, v in (entry.get("env") or {}).items() if v is not None}
        headers = {str(k): str(v) for k, v in (entry.get("headers") or {}).items() if v is not None}
        out[str(name)] = MCPServerConfig(
            name=str(name),
            command=cmd,
            args=args,
            env=env,
            cwd=str(entry.get("cwd") or "").strip(),
            url=url,
            headers=headers,
            enabled=bool(entry.get("enabled", True)),
            timeout_s=max(2.0, float(entry.get("timeout_s", 20.0) or 20.0)),
        )
    return out


def save_server_config(
    name: str,
    *,
    command: str = "",
    args: list[str] | None = None,
    url: str = "",
    env: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    cwd: str = "",
    enabled: bool = True,
    config_path: Path | None = None,
) -> Path:
    """Create or update one MCP server entry in config/mcp_servers.json."""
    path = config_path or DEFAULT_SERVERS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    doc: dict[str, Any] = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                doc = loaded
        except Exception:
            doc = {}
    servers = doc.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}

    entry: dict[str, Any] = {"enabled": bool(enabled)}
    if url:
        entry["url"] = url.strip()
        if headers:
            entry["headers"] = dict(headers)
    else:
        entry["command"] = command.strip()
        if args:
            entry["args"] = [str(a) for a in args]
        if env:
            entry["env"] = dict(env)
        if cwd:
            entry["cwd"] = cwd.strip()

    servers[name.strip()] = entry
    doc["mcpServers"] = servers
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def remove_server_config(name: str, config_path: Path | None = None) -> bool:
    """Remove an MCP server entry from config/mcp_servers.json."""
    path = config_path or DEFAULT_SERVERS_PATH
    if not path.exists():
        return False
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return False
    servers = doc.get("mcpServers")
    if not isinstance(servers, dict) or name not in servers:
        return False
    del servers[name]
    doc["mcpServers"] = servers
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    return True


class MCPError(RuntimeError):
    """Raised when an MCP transport or server returns an error."""


class _StdioSession:
    """Thread-safe newline-delimited JSON-RPC 2.0 MCP client over stdio."""

    def __init__(self, cfg: MCPServerConfig):
        self.cfg = cfg
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._rx_queue: queue.Queue[dict] = queue.Queue()
        self._next_id = 1
        self._initialized = False

    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None and self._initialized

    def _reader_loop(self, pipe) -> None:
        try:
            for raw_line in iter(pipe.readline, ""):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                    if isinstance(msg, dict):
                        self._rx_queue.put(msg)
                except Exception:
                    # Ignore non-JSON diagnostic lines printed to stdout by badly behaved servers.
                    continue
        except Exception:
            pass

    def _start(self) -> None:
        env = os.environ.copy()
        env.update(self.cfg.env)
        cmd = [self.cfg.command, *self.cfg.args]
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self.cfg.cwd or None,
            env=env,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **_WIN_HIDE,
        )
        self._rx_queue = queue.Queue()
        t = threading.Thread(
            target=self._reader_loop,
            args=(self._proc.stdout,),
            daemon=True,
            name=f"mcp-stdio-{self.cfg.name}",
        )
        t.start()
        self._handshake()

    def _send_raw(self, payload: dict) -> None:
        if self._proc is None or self._proc.stdin is None or self._proc.poll() is not None:
            raise MCPError(f"MCP server {self.cfg.name!r} process is not running.")
        self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._proc.stdin.flush()

    def _wait_response(self, req_id: int, timeout_s: float) -> dict:
        deadline = time.monotonic() + timeout_s
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise MCPError(f"MCP server {self.cfg.name!r} timed out after {timeout_s:.1f}s.")
            try:
                msg = self._rx_queue.get(timeout=min(0.25, rem))
            except queue.Empty:
                if self._proc is not None and self._proc.poll() is not None:
                    stderr_tail = ""
                    try:
                        if self._proc.stderr:
                            stderr_tail = self._proc.stderr.read()[-300:].strip()
                    except Exception:
                        pass
                    raise MCPError(
                        f"MCP server {self.cfg.name!r} exited ({self._proc.returncode})"
                        + (f": {stderr_tail}" if stderr_tail else "")
                    )
                continue
            if msg.get("id") == req_id:
                if "error" in msg and msg["error"]:
                    err = msg["error"]
                    detail = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                    raise MCPError(detail)
                return msg.get("result") or {}

    def _handshake(self) -> None:
        req_id = self._next_id
        self._next_id += 1
        self._send_raw(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": _PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "JARVIS", "version": "1.0"},
                },
            }
        )
        self._wait_response(req_id, min(12.0, self.cfg.timeout_s))
        self._send_raw({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self._initialized = True

    def request(self, method: str, params: dict | None = None) -> dict:
        with self._lock:
            if not self.is_alive():
                self.close()
                self._start()
            req_id = self._next_id
            self._next_id += 1
            payload: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
            if params is not None:
                payload["params"] = params
            self._send_raw(payload)
            return self._wait_response(req_id, self.cfg.timeout_s)

    def close(self) -> None:
        self._initialized = False
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        for pipe in (proc.stdin,):
            try:
                if pipe:
                    pipe.close()
            except Exception:
                pass
        try:
            proc.terminate()
            proc.wait(timeout=1.5)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=1.0)
            except Exception:
                pass
        for pipe in (proc.stdout, proc.stderr):
            try:
                if pipe:
                    pipe.close()
            except Exception:
                pass


def _parse_http_json_or_sse(text: str, req_id: int) -> dict:
    raw = (text or "").strip()
    if not raw:
        return {}
    if raw.startswith("{"):
        msg = json.loads(raw)
        if "error" in msg and msg["error"]:
            err = msg["error"]
            raise MCPError(err.get("message", str(err)) if isinstance(err, dict) else str(err))
        return msg.get("result") or {}
    # Streamable HTTP / SSE ("event: message\ndata: {...}\n\n")
    last_result: dict = {}
    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        chunk = line[5:].strip()
        if not chunk or chunk == "[DONE]":
            continue
        try:
            msg = json.loads(chunk)
        except Exception:
            continue
        if isinstance(msg, dict) and msg.get("id") == req_id:
            if "error" in msg and msg["error"]:
                err = msg["error"]
                raise MCPError(err.get("message", str(err)) if isinstance(err, dict) else str(err))
            return msg.get("result") or {}
        if isinstance(msg, dict) and "result" in msg:
            last_result = msg["result"] or {}
    return last_result


class _HttpSession:
    """MCP JSON-RPC client over Streamable HTTP (application/json or SSE responses)."""

    def __init__(self, cfg: MCPServerConfig, transport=None):
        self.cfg = cfg
        self._lock = threading.Lock()
        self._next_id = 1
        self._session_id = ""
        self._initialized = False
        self._transport = transport

    def is_alive(self) -> bool:
        return self._initialized

    def _post(self, payload: dict) -> tuple[int, dict, str]:
        import httpx

        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            **self.cfg.headers,
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id

        kwargs: dict[str, Any] = {"timeout": self.cfg.timeout_s}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        with httpx.Client(**kwargs) as client:
            resp = client.post(self.cfg.url, json=payload, headers=headers)
        sid = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id")
        if sid:
            self._session_id = sid
        return resp.status_code, dict(resp.headers), resp.text

    def _handshake(self) -> None:
        req_id = self._next_id
        self._next_id += 1
        status, _hdrs, body = self._post(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": _PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "JARVIS", "version": "1.0"},
                },
            }
        )
        if status >= 400:
            raise MCPError(f"HTTP {status} from {self.cfg.url}: {body[:200]}")
        _parse_http_json_or_sse(body, req_id)
        try:
            self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except Exception:
            pass
        self._initialized = True

    def request(self, method: str, params: dict | None = None) -> dict:
        with self._lock:
            if not self._initialized:
                self._handshake()
            req_id = self._next_id
            self._next_id += 1
            payload: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
            if params is not None:
                payload["params"] = params
            status, _hdrs, body = self._post(payload)
            if status >= 400:
                raise MCPError(f"HTTP {status} from {self.cfg.url}: {body[:200]}")
            return _parse_http_json_or_sse(body, req_id)

    def close(self) -> None:
        self._initialized = False
        self._session_id = ""


class MCPManager:
    """Manages active MCP server sessions and exposes high-level tool/resource calls."""

    def __init__(self, config_path: Path | None = None):
        self._config_path = config_path
        self._lock = threading.Lock()
        self._sessions: dict[str, _StdioSession | _HttpSession] = {}

    def _get_session(self, server_name: str) -> _StdioSession | _HttpSession:
        configs = load_server_configs(self._config_path)
        cfg = configs.get(server_name)
        if cfg is None:
            avail = ", ".join(sorted(configs)) or "(none)"
            raise MCPError(f"MCP server {server_name!r} is not configured. Available: {avail}")
        if not cfg.enabled:
            raise MCPError(f"MCP server {server_name!r} is disabled.")
        with self._lock:
            sess = self._sessions.get(server_name)
            if sess is not None and sess.cfg == cfg:
                return sess
            if sess is not None:
                sess.close()
            sess = _HttpSession(cfg) if cfg.transport == "http" else _StdioSession(cfg)
            self._sessions[server_name] = sess
            return sess

    def list_tools(self, server_name: str) -> list[dict]:
        res = self._get_session(server_name).request("tools/list")
        tools = res.get("tools") if isinstance(res, dict) else []
        return tools if isinstance(tools, list) else []

    def call_tool(self, server_name: str, tool_name: str, arguments: dict | None = None) -> dict:
        return self._get_session(server_name).request(
            "tools/call",
            {"name": tool_name, "arguments": arguments or {}},
        )

    def list_resources(self, server_name: str) -> list[dict]:
        res = self._get_session(server_name).request("resources/list")
        items = res.get("resources") if isinstance(res, dict) else []
        return items if isinstance(items, list) else []

    def read_resource(self, server_name: str, uri: str) -> list[dict]:
        res = self._get_session(server_name).request("resources/read", {"uri": uri})
        items = res.get("contents") if isinstance(res, dict) else []
        return items if isinstance(items, list) else []

    def close_server(self, server_name: str) -> None:
        with self._lock:
            sess = self._sessions.pop(server_name, None)
        if sess is not None:
            sess.close()

    def close_all(self) -> None:
        with self._lock:
            items = list(self._sessions.values())
            self._sessions.clear()
        for sess in items:
            sess.close()


_DEFAULT_MANAGER = MCPManager()


def get_manager() -> MCPManager:
    return _DEFAULT_MANAGER
