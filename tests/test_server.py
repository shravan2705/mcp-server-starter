import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "server" / "devops_mcp.py"


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        env = dict(os.environ, MCP_NOTES_FILE=str(Path(self.tmp) / "notes.json"))
        self.proc = subprocess.Popen([sys.executable, str(SERVER)], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env)
        self.id = 0
        r = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "test", "version": "1"}})
        self.assertEqual(r["result"]["protocolVersion"], "2025-06-18")
        self.notify("notifications/initialized")

    def tearDown(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=5)
        self.proc.stdout.close()

    def notify(self, method):
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")
        self.proc.stdin.flush()

    def rpc(self, method, params=None):
        self.id += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.id, "method": method,
                                          "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())

    def call(self, name, **args):
        return self.rpc("tools/call", {"name": name, "arguments": args})["result"]

    def test_unknown_version_falls_back_to_latest(self):
        r = self.rpc("initialize", {"protocolVersion": "1999-01-01"})
        self.assertEqual(r["result"]["protocolVersion"], "2025-11-25")

    def test_lists_tools_with_schemas(self):
        tools = self.rpc("tools/list")["result"]["tools"]
        names = {t["name"] for t in tools}
        self.assertEqual(names, {"check_port", "disk_usage", "tail_file", "add_note", "search_notes"})
        for t in tools:
            self.assertEqual(t["inputSchema"]["type"], "object")

    def test_tail_file_reads_log(self):
        r = self.call("tail_file", path="app.log", lines=1)
        self.assertFalse(r["isError"])
        self.assertIn("error rate 31%", r["content"][0]["text"])

    def test_path_traversal_is_blocked(self):
        r = self.call("tail_file", path="../server/devops_mcp.py")
        self.assertTrue(r["isError"])
        self.assertIn("access denied", r["content"][0]["text"])

    def test_notes_round_trip_and_resource(self):
        self.assertIn("#1", self.call("add_note", text="db pool exhausted at 10:05")["content"][0]["text"])
        self.assertIn("db pool", self.call("search_notes", query="pool exhausted")["content"][0]["text"])
        res = self.rpc("resources/read", {"uri": "notes://all"})["result"]["contents"][0]
        self.assertEqual(json.loads(res["text"])[0]["text"], "db pool exhausted at 10:05")

    def test_bad_arguments_are_a_tool_error_not_a_crash(self):
        r = self.call("check_port", host="localhost")  # missing port
        self.assertTrue(r["isError"])
        self.assertEqual(self.rpc("ping")["result"], {})  # server still alive

    def test_unknown_method_and_tool(self):
        self.assertEqual(self.rpc("does/not/exist")["error"]["code"], -32601)
        self.assertEqual(self.rpc("tools/call", {"name": "rm_rf"})["error"]["code"], -32602)

    def test_prompt(self):
        p = self.rpc("prompts/get", {"name": "incident-summary", "arguments": {"log_file": "app.log"}})
        self.assertIn("tail_file", p["result"]["messages"][0]["content"]["text"])


if __name__ == "__main__":
    unittest.main()
