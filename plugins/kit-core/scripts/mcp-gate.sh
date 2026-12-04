#!/bin/sh
# Starts a plugin MCP server only when OPS_MCP_SERVERS allows it (a contract with ops-controller's listener).
# Usage: sh mcp-gate.sh <server name> <command> [args...]
# OPS_MCP_SERVERS unset: exec the command (interactive sessions). Set: exec it only when <server name> is in the
# comma-separated list ("" = none); otherwise exit 0 at once, so the server shows as failed and uses no memory.
name="$1"; shift
if [ -n "${OPS_MCP_SERVERS+set}" ]; then
  case ",$OPS_MCP_SERVERS," in
    *",$name,"*) ;;
    *) exit 0 ;;
  esac
fi
exec "$@"
