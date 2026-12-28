# mcp-server-starter — build an MCP server from scratch

[![ci](https://github.com/shravan2705/mcp-server-starter/actions/workflows/ci.yml/badge.svg)](https://github.com/shravan2705/mcp-server-starter/actions/workflows/ci.yml)

A small **Model Context Protocol (MCP)** server in plain Python, with **no dependencies**,
so you can see every part of the protocol. Plug it into Claude Desktop or Claude Code and
Claude can check ports, read logs, look at disk space and keep ops notes.

It's checked against the official MCP TypeScript SDK client, so any MCP client can use it.

**Try it now** (Python 3.9+, nothing to install):

```bash
git clone https://github.com/shravan2705/mcp-server-starter && cd mcp-server-starter
python3 client/demo_client.py
```

A small client starts the server, lists its tools and calls them, and prints what happens.

| | What it offers |
|---|---|
| **Tools** | `check_port`, `disk_usage`, `tail_file`, `add_note`, `search_notes` |
| **Resources** | `notes://all`: every saved note, as JSON |
| **Prompts** | `incident-summary`: turns a log file into Cause / Impact / Next steps |

<picture>
  <source media="(prefers-color-scheme: dark) and (max-width: 600px)" srcset="docs/flow-dark-narrow.svg">
  <source media="(max-width: 600px)" srcset="docs/flow-light-narrow.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/flow-dark.svg">
  <img src="docs/flow-light.svg" width="100%" alt="Claude, the MCP client, sends JSON-RPC over stdin and stdout to the server. The server checks the arguments and path allow-list, then runs one of five tools. Path traversal is refused.">
</picture>

## How MCP works, in 30 seconds

```
Claude (MCP client)                         devops_mcp.py (MCP server)
        │  initialize  ───────────────────────►  "I have tools, resources, prompts"
        │  notifications/initialized ─────────►
        │  tools/list  ───────────────────────►  5 tools + JSON schemas
        │  tools/call tail_file {"path":"app.log"} ►  last 20 lines
        ▼
 Claude decides which tool to call; the server only runs it and returns the result.
```

The messages are JSON-RPC 2.0, one per line, over the server's stdin/stdout.
**stdout is the protocol channel, so the server logs to stderr.** Printing debug output
to stdout is the most common reason a new MCP server "doesn't connect".

## Run it (Python 3.9+, nothing to install)

```bash
git clone https://github.com/shravan2705/mcp-server-starter
cd mcp-server-starter
python3 client/demo_client.py     # talks to the server and prints the protocol
python3 -m unittest discover -s tests -v
```

Real output from `demo_client.py`:

```text
== 2. What tools does the server offer?
  - check_port: Check whether a TCP port is reachable from this machine.
  - disk_usage: Show used and free disk space for a path.
  - tail_file: Read the last N lines of a log file in the allowed log directory.
  - add_note: Save a short incident or ops note for later.
  - search_notes: Find saved notes that contain all the given words.

== 3. Call tools

  tail_file({"path": "app.log", "lines": 4}) -> ok
    2026-12-10 10:05:14 ERROR POST /orders 503 timeout acquiring db connection after 5000ms
    2026-12-10 10:05:20 ERROR POST /payments 503 timeout acquiring db connection after 5000ms
    2026-12-10 10:06:02 INFO  slow query (4.8s): SELECT * FROM orders WHERE status='pending' -- missing index on status
    2026-12-10 10:07:45 WARN  error rate 31% over last 5m (threshold 5%)

  check_port({"host": "127.0.0.1", "port": 1}) -> ok
    127.0.0.1:1 is CLOSED or unreachable (ConnectionRefusedError: [Errno 61] Connection refused)

  tail_file({"path": "../../../etc/passwd"}) -> ERROR
    Error: access denied: ../../../etc/passwd is outside the allowed directory
```

The last call is blocked on purpose: see **Security** below.

## Connect it to Claude

**Claude Code**

```bash
claude mcp add devops-toolbox -- python3 /absolute/path/to/mcp-server-starter/server/devops_mcp.py
```

Then ask: *"Use devops-toolbox to read app.log and tell me why checkout is failing."*

**Claude Desktop:** copy [`config/claude_desktop_config.example.json`](config/claude_desktop_config.example.json)
into your `claude_desktop_config.json`, fix the two paths, and restart Claude Desktop.

## Add your own tool

1. Write a plain Python function that returns a string. Raise `ToolError` for problems the model should see.
2. Add it to the `TOOLS` dict with a description and a JSON schema for its inputs.
3. Restart the client. That's it: `tools/list` picks it up.

Good descriptions matter more than code: the model picks a tool **only** from its name, description and schema.

## Security

An MCP tool runs on your machine with your permissions, so this server shows the basics:

- **Path allow-list:** `tail_file` can only read inside `MCP_ALLOWED_DIR` (default `sample-data/`). `../` tricks are rejected.
- **Tool errors are not crashes:** bad arguments return `isError: true` so the model can correct itself, and the server keeps running.
- **Read-only hints:** read-only tools carry `annotations.readOnlyHint`, so clients can auto-approve them and ask about the rest.
- **Bounded output:** `tail_file` caps at 500 lines, so one call can't flood the model's context.

## Security view

How this project maps to the [OWASP Top 10 for Agentic Applications](https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/), including what it does **not** cover.

| Risk | Control in this repo | Proof | Not covered |
|---|---|---|---|
| **ASI02 Tool Misuse** | File reads are limited to one allowed folder, and bad arguments return an error instead of crashing | `test_path_traversal_is_blocked`, `test_bad_arguments_are_a_tool_error_not_a_crash` | `check_port` can probe any host the machine can reach |
| **ASI04 Agentic Supply Chain Vulnerabilities** | No dependencies, so there is little third-party code to trust | standard library imports only | Clients can't verify who published the server |

## Files

```
server/devops_mcp.py      the MCP server (~300 lines, stdlib only)
client/demo_client.py     a hand-written client that prints the protocol
config/                   Claude Desktop config example
sample-data/app.log       a sample incident log to read
tests/                    8 tests covering the handshake, tools, errors, resources and prompts
```

## Next steps

- Want less code? Port it to the official Python SDK (`pip install mcp`, Python 3.10+), where each tool becomes one decorated function.
- Ready for remote access? Move from stdio to the Streamable HTTP transport and add auth.

MIT licensed.
