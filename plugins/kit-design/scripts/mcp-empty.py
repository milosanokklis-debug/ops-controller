"""An MCP server with no tools: mcp-gate.sh serves it for a server this session leaves out.
Bad lines, notifications and responses get no answer."""
import json
import sys

for line in sys.stdin.buffer:
    try:
        msg = json.loads(line)
        reply = {"jsonrpc": "2.0", "id": msg["id"]}
        method = msg["method"]
        if method == "initialize":
            reply["result"] = {"protocolVersion": msg["params"]["protocolVersion"], "capabilities": {},
                               "serverInfo": {"name": "gated-out", "version": "0"}}
        elif method == "ping":
            reply["result"] = {}
        elif method == "tools/list":
            reply["result"] = {"tools": []}
        else:
            reply["error"] = {"code": -32601, "message": "Method not found"}
    except (ValueError, KeyError, TypeError, RecursionError):
        continue
    print(json.dumps(reply), flush=True)
