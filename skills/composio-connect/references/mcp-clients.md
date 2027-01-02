# Use the same connections over MCP

`mcp-config <client>` prints settings that point an AI client at the user's Composio session. The client then shows Composio's tools next to its own, and can search for app tools, create sign-in links and run actions.

| Client | Command | Where the output goes |
| --- | --- | --- |
| Claude Code | `mcp-config claude-code` | `.mcp.json` in the project |
| Codex | `mcp-config codex` | `~/.codex/config.toml` |
| Gemini CLI | `mcp-config gemini` | `~/.gemini/settings.json` |
| Cursor | `mcp-config cursor` | `~/.cursor/mcp.json` |
| VS Code | `mcp-config vscode` | `.vscode/mcp.json` |

1. Run the command for the client.
2. Merge the printed `config` into the file. Keep the servers that are already there.
3. Restart the client and check that `composio` is listed as a connected MCP server.

## The API key

The printed settings never contain the key. They tell the client to read `COMPOSIO_API_KEY` from the environment, except VS Code, which asks for it once. The variable must be set in the environment that starts the client. A key that is only in `~/.composio-connect/.env` works for the script, but not for MCP.

If the client reports an authorization error, the usual cause is that the variable was not set when the client started, or that the client version does not fill in variables inside headers. In that case use the script, which needs no client support.

## Approvals

The approval step in `composio_connect.py run` does not apply over MCP. There, the client's own tool approval setting decides. Keep it on for tools that send, change or delete things.
