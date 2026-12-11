"""Talk to the MCP server by hand, so you can see the protocol.

Starts the server as a child process, does the MCP handshake, lists tools,
calls a few of them, and prints every message that goes over the wire.

    python client/demo_client.py
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent / "server" / "devops_mcp.py"


class StdioClient:
    def __init__(self, cmd):
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True)
        self.next_id = 1

    def send(self, method, params=None, notify=False, show=True):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            msg["id"] = self.next_id
            self.next_id += 1
        if show:
            print(f"\n--> {json.dumps(msg)}")
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        if notify:
            return None
        reply = json.loads(self.proc.stdout.readline())
        if show:
            print(f"<-- {json.dumps(reply)[:300]}{'...' if len(json.dumps(reply)) > 300 else ''}")
        return reply

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=5)


def main():
    c = StdioClient([sys.executable, str(SERVER)])
    print("== 1. Handshake")
    c.send("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                          "clientInfo": {"name": "demo-client", "version": "0.1"}})
    c.send("notifications/initialized", notify=True)

    print("\n== 2. What tools does the server offer?")
    tools = c.send("tools/list", show=False)["result"]["tools"]
    for t in tools:
        print(f"  - {t['name']}: {t['description']}")

    print("\n== 3. Call tools")
    for name, args in [
        ("tail_file", {"path": "app.log", "lines": 4}),
        ("check_port", {"host": "127.0.0.1", "port": 1}),
        ("tail_file", {"path": "../../../etc/passwd"}),   # blocked on purpose
    ]:
        r = c.send("tools/call", {"name": name, "arguments": args}, show=False)["result"]
        flag = "ERROR" if r["isError"] else "ok"
        print(f"\n  {name}({json.dumps(args)}) -> {flag}")
        for line in r["content"][0]["text"].splitlines():
            print(f"    {line}")

    print("\n== 4. Prompts the server ships")
    p = c.send("prompts/get", {"name": "incident-summary", "arguments": {"log_file": "app.log"}}, show=False)
    print("  " + p["result"]["messages"][0]["content"]["text"])
    c.close()


if __name__ == "__main__":
    main()
