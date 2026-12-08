"""Print the MCP config for THIS machine: Claude Desktop JSON and the Claude Code command."""

import json
import shlex
import sys

cfg = {"command": sys.executable, "args": ["-m", "app.mcp_server.server"]}
print("# Claude Desktop: paste into claude_desktop_config.json")
print(json.dumps({"mcpServers": {"ipolens": cfg}}, indent=2))
print()
print("# Claude Code: run once from any folder")
print(f"claude mcp add --scope user ipolens -- {shlex.quote(sys.executable)} -m app.mcp_server.server")
