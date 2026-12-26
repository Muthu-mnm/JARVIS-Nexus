"""Unit tests for JARVIS MCP client (stdio subprocess + Streamable HTTP + action tool).

Run with:
    python -m unittest tools.test_mcp_client -v
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from actions import mcp_client as mcp_action
from core import action_loader
from core import mcp_client as mcp_core

_DUMMY_STDIO_SERVER = r"""
import json, sys

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    mid = msg.get("id")
    method = msg.get("method")
    if method == "initialize":
        resp = {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "dummy-mcp", "version": "1.0"},
            },
        }
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()
    elif method == "tools/list":
        resp = {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "tools": [{"name": "echo_upper", "description": "Uppercase text"}],
            },
        }
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()
    elif method == "tools/call":
        args = (msg.get("params") or {}).get("arguments") or {}
        text = str(args.get("text") or "").upper()
        resp = {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {"content": [{"type": "text", "text": text}]},
        }
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()
    elif method == "resources/list":
        resp = {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {"resources": [{"uri": "memo://status", "name": "Status"}]},
        }
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()
    elif method == "resources/read":
        resp = {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {"contents": [{"uri": "memo://status", "text": "MCP_OK"}]},
        }
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()
"""


class MCPClientTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.cfg_path = Path(self._tmp.name) / "mcp_servers.json"
        self.server_py = Path(self._tmp.name) / "dummy_mcp.py"
        self.server_py.write_text(_DUMMY_STDIO_SERVER, encoding="utf-8")
        self.mgr = mcp_core.MCPManager(config_path=self.cfg_path)
        self.addCleanup(self.mgr.close_all)

    def test_stdio_end_to_end_lifecycle(self):
        mcp_core.save_server_config(
            "demo",
            command=sys.executable,
            args=[str(self.server_py)],
            config_path=self.cfg_path,
        )
        with patch("core.mcp_client.DEFAULT_SERVERS_PATH", self.cfg_path), \
             patch("core.mcp_client.get_manager", return_value=self.mgr):
            listed = mcp_action.mcp_client({"action": "list_servers"})
            self.assertIn("demo (stdio, enabled)", listed)

            tools_res = mcp_action.mcp_client({"action": "list_tools", "server": "demo"})
            self.assertIn("echo_upper", tools_res)

            call_res = mcp_action.mcp_client({
                "action": "call_tool",
                "server": "demo",
                "tool_name": "echo_upper",
                "arguments": '{"text": "jarvis mcp"}',
            })
            self.assertIn("JARVIS MCP", call_res)

            res_list = mcp_action.mcp_client({"action": "list_resources", "server": "demo"})
            self.assertIn("memo://status", res_list)

            res_read = mcp_action.mcp_client({"action": "read_resource", "server": "demo", "uri": "memo://status"})
            self.assertIn("MCP_OK", res_read)

            removed = mcp_action.mcp_client({"action": "remove_server", "server": "demo"})
            self.assertTrue(removed.startswith("status=done"), removed)

    def test_http_json_and_sse_transport(self):
        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            mid = body.get("id")
            method = body.get("method")
            if method == "initialize":
                return httpx.Response(
                    200,
                    headers={"Mcp-Session-Id": "sess-42"},
                    json={"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": "2024-11-05"}},
                )
            if method == "tools/call":
                sse = f'event: message\ndata: {json.dumps({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": "SSE_REPLY"}]}})}\n\n'
                return httpx.Response(200, text=sse, headers={"Content-Type": "text/event-stream"})
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": mid, "result": {}})

        cfg = mcp_core.MCPServerConfig(name="http_demo", url="https://mcp.local/rpc")
        sess = mcp_core._HttpSession(cfg, transport=httpx.MockTransport(handler))
        res = sess.request("tools/call", {"name": "ping", "arguments": {}})
        self.assertEqual(sess._session_id, "sess-42")
        self.assertEqual(res["content"][0]["text"], "SSE_REPLY")

    def test_action_loader_validates_mcp_client(self):
        rec = action_loader._validate(mcp_action, "mcp_client.py")
        self.assertTrue(rec.valid, rec.error)
        self.assertEqual(rec.name, "mcp_client")


if __name__ == "__main__":
    unittest.main()
