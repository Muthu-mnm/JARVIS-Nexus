"""JARVIS action — connect to external Model Context Protocol (MCP) servers."""
from __future__ import annotations

import json
from typing import Any

from core import mcp_client as _mcp
from core import outcome


def _parse_json_obj(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return {}


def _parse_args_list(raw: Any) -> list[str]:
    if isinstance(raw, (list, tuple)):
        return [str(x) for x in raw]
    if isinstance(raw, str) and raw.strip():
        s = raw.strip()
        if s.startswith("["):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, list):
                    return [str(x) for x in parsed]
            except Exception:
                pass
        return s.split()
    return []


def _format_mcp_content(result: dict) -> str:
    parts: list[str] = []
    for item in result.get("content") or []:
        if not isinstance(item, dict):
            parts.append(str(item))
            continue
        kind = item.get("type", "text")
        if kind == "text":
            parts.append(str(item.get("text") or ""))
        elif "data" in item:
            parts.append(f"[{kind}: {len(str(item.get('data') or ''))} bytes]")
        else:
            parts.append(json.dumps(item, ensure_ascii=False))
    if not parts and result:
        return json.dumps(result, ensure_ascii=False)[:4000]
    return "\n".join(p for p in parts if p).strip()[:4000]


def mcp_client(
    parameters: dict | None = None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params = parameters or {}
    action = str(params.get("action") or "list_servers").strip().lower()
    server = str(params.get("server") or "").strip()
    mgr = _mcp.get_manager()

    try:
        if action == "list_servers":
            cfgs = _mcp.load_server_configs()
            if not cfgs:
                return outcome.done(
                    "mcp_client",
                    action="list_servers",
                    count=0,
                    note="No MCP servers configured yet in config/mcp_servers.json.",
                )
            lines = [
                f"- {c.name} ({c.transport}, {'enabled' if c.enabled else 'disabled'})"
                for c in sorted(cfgs.values(), key=lambda x: x.name.lower())
            ]
            return outcome.done("mcp_client", action="list_servers", count=len(cfgs)) + "\n" + "\n".join(lines)

        if action == "add_server":
            if not server:
                return outcome.failed("mcp_client", "Specify 'server' name to add.")
            cmd = str(params.get("command") or "").strip()
            url = str(params.get("url") or "").strip()
            if not cmd and not url:
                return outcome.failed("mcp_client", "Specify either 'command' (stdio) or 'url' (HTTP) for the MCP server.")
            path = _mcp.save_server_config(
                server,
                command=cmd,
                args=_parse_args_list(params.get("args")),
                url=url,
                env=_parse_json_obj(params.get("env")),
                headers=_parse_json_obj(params.get("headers")),
                cwd=str(params.get("cwd") or "").strip(),
                enabled=bool(params.get("enabled", True)),
            )
            mgr.close_server(server)
            return outcome.done("mcp_client", action="add_server", server=server, config=path.name, verified=True)

        if action == "remove_server":
            if not server:
                return outcome.failed("mcp_client", "Specify 'server' name to remove.")
            mgr.close_server(server)
            removed = _mcp.remove_server_config(server)
            if not removed:
                return outcome.failed("mcp_client", f"MCP server {server!r} not found in config/mcp_servers.json.")
            return outcome.done("mcp_client", action="remove_server", server=server, verified=True)

        if action == "list_tools":
            targets = [server] if server else [c.name for c in _mcp.load_server_configs().values() if c.enabled]
            if not targets:
                return outcome.failed("mcp_client", "No enabled MCP servers configured.")
            out_lines: list[str] = []
            for sname in targets:
                tools = mgr.list_tools(sname)
                out_lines.append(f"[{sname}] ({len(tools)} tools):")
                for t in tools[:30]:
                    tname = t.get("name", "?")
                    tdesc = " ".join(str(t.get("description") or "").split())[:100]
                    out_lines.append(f"  - {tname}: {tdesc}")
            return outcome.untrusted("mcp", "\n".join(out_lines))

        if action == "call_tool":
            tool_name = str(params.get("tool_name") or params.get("tool") or "").strip()
            if not server or not tool_name:
                return outcome.failed("mcp_client", "Specify both 'server' and 'tool_name' for call_tool.")
            args = _parse_json_obj(params.get("arguments"))
            res = mgr.call_tool(server, tool_name, args)
            text = _format_mcp_content(res)
            if isinstance(res, dict) and res.get("isError"):
                return outcome.failed("mcp_client", text or f"{server}/{tool_name} returned an error.")
            return outcome.untrusted(f"mcp:{server}/{tool_name}", text or "Completed with empty output.")

        if action == "list_resources":
            if not server:
                return outcome.failed("mcp_client", "Specify 'server' for list_resources.")
            items = mgr.list_resources(server)
            lines = [f"- {r.get('uri', '?')} ({r.get('name', '')})" for r in items[:40]]
            return outcome.untrusted(f"mcp:{server}", "\n".join(lines) or "No resources exposed.")

        if action == "read_resource":
            uri = str(params.get("uri") or "").strip()
            if not server or not uri:
                return outcome.failed("mcp_client", "Specify 'server' and 'uri' for read_resource.")
            contents = mgr.read_resource(server, uri)
            texts = [str(c.get("text") or f"[binary {len(str(c.get('blob') or ''))} chars]") for c in contents if isinstance(c, dict)]
            return outcome.untrusted(f"mcp:{server}", "\n".join(texts)[:4000] or "Empty resource.")

        return outcome.failed("mcp_client", f"Unknown action: {action!r}")

    except _mcp.MCPError as exc:
        return outcome.failed("mcp_client", str(exc))
    except Exception as exc:
        return outcome.failed("mcp_client", f"MCP error ({action}): {exc}")


TOOL = {
    "name": "mcp_client",
    "description": (
        "Connect to external Model Context Protocol (MCP) servers (stdio subprocesses or HTTP) "
        "configured in config/mcp_servers.json: list_servers, add_server, remove_server, "
        "list_tools, call_tool, list_resources, read_resource."
    ),
    "tier": "extra",
    "brief": "Connect to configured MCP servers to discover and call external tools/resources.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "list_servers | add_server | remove_server | list_tools | call_tool | list_resources | read_resource",
            },
            "server": {
                "type": "STRING",
                "description": "Configured MCP server name (e.g. 'github', 'filesystem', 'sqlite').",
            },
            "tool_name": {
                "type": "STRING",
                "description": "Tool name to invoke on the MCP server (for call_tool).",
            },
            "arguments": {
                "type": "STRING",
                "description": "JSON object string of arguments to pass to call_tool (e.g. '{\"owner\":\"...\"}').",
            },
            "uri": {
                "type": "STRING",
                "description": "Resource URI for read_resource.",
            },
            "command": {
                "type": "STRING",
                "description": "Executable command for add_server stdio transport (e.g. 'npx', 'uvx', 'python').",
            },
            "args": {
                "type": "ARRAY",
                "items": {"type": "STRING"},
                "description": "Command-line arguments for add_server stdio transport.",
            },
            "url": {
                "type": "STRING",
                "description": "HTTP endpoint URL for add_server Streamable HTTP transport.",
            },
            "env": {
                "type": "STRING",
                "description": "Optional JSON object string of environment variables for add_server.",
            },
            "headers": {
                "type": "STRING",
                "description": "Optional JSON object string of HTTP headers for add_server.",
            },
            "cwd": {
                "type": "STRING",
                "description": "Optional working directory for add_server stdio transport.",
            },
            "enabled": {
                "type": "BOOLEAN",
                "description": "Whether server is enabled (for add_server).",
            },
        },
        "required": ["action"],
    },
    "handler": mcp_client,
}
