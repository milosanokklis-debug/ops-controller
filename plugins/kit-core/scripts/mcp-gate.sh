#!/bin/sh
# Starts a plugin MCP server only when OPS_MCP_SERVERS allows it (a contract with ops-controller's listener).
# Usage: sh mcp-gate.sh <server name> <command> [args...]
# OPS_MCP_SERVERS unset: exec the command (interactive sessions). Set: exec it only when <server name> is in the
# comma-separated list ("" = none); otherwise serve mcp-empty.py, a server with no tools. Never just exit: Claude Code
# caches that as a failure, and for 15 minutes every other session of the user skips the server.
name="$1"; shift
if [ -n "${OPS_MCP_SERVERS+set}" ]; then
  case ",$OPS_MCP_SERVERS," in
    *",$name,"*) ;;
    *) exec python3 -I -S "${0%/*}/mcp-empty.py" ;;
  esac
fi
exec "$@"
