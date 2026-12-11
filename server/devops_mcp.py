"""A small, dependency-free MCP server over stdio.

It speaks the Model Context Protocol (JSON-RPC 2.0, one JSON message per line)
so you can see every moving part. Claude Desktop, Claude Code, or any MCP
client can launch it and use its tools.

Tools:      check_port, disk_usage, tail_file, add_note, search_notes
Resources:  notes://all
Prompts:    incident-summary

Rule #1 of stdio servers: stdout is the protocol channel. Logs go to stderr.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List

SERVER_INFO = {"name": "devops-toolbox", "version": "0.1.0"}
SUPPORTED_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]

HERE = Path(__file__).resolve().parent
ALLOWED_DIR = Path(os.environ.get("MCP_ALLOWED_DIR", HERE.parent / "sample-data")).resolve()
NOTES_FILE = Path(os.environ.get("MCP_NOTES_FILE", HERE.parent / "notes.json"))


def log(msg: str) -> None:
    print(f"[devops-toolbox] {msg}", file=sys.stderr, flush=True)


class ToolError(Exception):
    """Raised by a tool: reported to the model as a tool error, not a protocol error."""


# --------------------------------------------------------------------------- tools

def check_port(host: str, port: int, timeout_s: float = 2.0) -> str:
    start = time.perf_counter()
    try:
        with socket.create_connection((host, int(port)), timeout=float(timeout_s)):
            ms = (time.perf_counter() - start) * 1000
            return f"{host}:{port} is OPEN (connected in {ms:.1f} ms)"
    except (socket.timeout, OSError) as exc:
        return f"{host}:{port} is CLOSED or unreachable ({exc.__class__.__name__}: {exc})"


def disk_usage(path: str = "/") -> str:
    try:
        total, used, free = shutil.disk_usage(path)
    except FileNotFoundError:
        raise ToolError(f"path not found: {path}")
    gb = 1024 ** 3
    return (f"{path}: {used / gb:.1f} GB used of {total / gb:.1f} GB "
            f"({used / total:.0%}), {free / gb:.1f} GB free")


def _safe_path(path: str) -> Path:
    """Only allow files inside ALLOWED_DIR. Blocks ../ tricks and absolute paths elsewhere."""
    p = (ALLOWED_DIR / path).resolve()
    if p != ALLOWED_DIR and ALLOWED_DIR not in p.parents:
        raise ToolError(f"access denied: {path} is outside the allowed directory")
    if not p.is_file():
        raise ToolError(f"file not found: {path}")
    return p


def tail_file(path: str, lines: int = 20) -> str:
    p = _safe_path(path)
    lines = max(1, min(int(lines), 500))
    content = p.read_text(errors="replace").splitlines()
    return "\n".join(content[-lines:])


def _load_notes() -> List[Dict[str, str]]:
    if NOTES_FILE.exists():
        return json.loads(NOTES_FILE.read_text())
    return []


def add_note(text: str) -> str:
    text = text.strip()
    if not text:
        raise ToolError("note text is empty")
    notes = _load_notes()
    notes.append({"text": text, "at": time.strftime("%Y-%m-%d %H:%M:%S")})
    NOTES_FILE.write_text(json.dumps(notes, indent=2))
    return f"saved note #{len(notes)}"


def search_notes(query: str) -> str:
    words = [w.lower() for w in query.split() if w]
    hits = [n for n in _load_notes() if all(w in n["text"].lower() for w in words)]
    if not hits:
        return f"no notes match '{query}'"
    return "\n".join(f"- [{n['at']}] {n['text']}" for n in hits)


TOOLS: Dict[str, Dict[str, Any]] = {
    "check_port": {
        "fn": check_port,
        "description": "Check whether a TCP port is reachable from this machine.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "host": {"type": "string", "description": "Hostname or IP"},
                "port": {"type": "integer", "minimum": 1, "maximum": 65535},
                "timeout_s": {"type": "number", "default": 2.0},
            },
            "required": ["host", "port"],
        },
        "annotations": {"readOnlyHint": True},
    },
    "disk_usage": {
        "fn": disk_usage,
        "description": "Show used and free disk space for a path.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string", "default": "/"}},
        },
        "annotations": {"readOnlyHint": True},
    },
    "tail_file": {
        "fn": tail_file,
        "description": "Read the last N lines of a log file in the allowed log directory.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File name relative to the log directory, e.g. app.log"},
                "lines": {"type": "integer", "default": 20, "minimum": 1, "maximum": 500},
            },
            "required": ["path"],
        },
        "annotations": {"readOnlyHint": True},
    },
    "add_note": {
        "fn": add_note,
        "description": "Save a short incident or ops note for later.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
    "search_notes": {
        "fn": search_notes,
        "description": "Find saved notes that contain all the given words.",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
        "annotations": {"readOnlyHint": True},
    },
}

PROMPTS = {
    "incident-summary": {
        "description": "Summarise an incident from a log file into cause, impact and next steps.",
        "arguments": [{"name": "log_file", "description": "Log file name, e.g. app.log", "required": True}],
    }
}


# ------------------------------------------------------------------ JSON-RPC methods

def handle_initialize(params: Dict[str, Any]) -> Dict[str, Any]:
    asked = params.get("protocolVersion")
    version = asked if asked in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[0]
    client = params.get("clientInfo", {}).get("name", "unknown")
    log(f"initialize from {client}, protocol {version}")
    return {
        "protocolVersion": version,
        "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
        "serverInfo": SERVER_INFO,
        "instructions": "DevOps helper tools. tail_file only reads files in the configured log directory.",
    }


def handle_tools_list(_: Dict[str, Any]) -> Dict[str, Any]:
    tools = []
    for name, spec in TOOLS.items():
        tool = {"name": name, "description": spec["description"], "inputSchema": spec["inputSchema"]}
        if "annotations" in spec:
            tool["annotations"] = spec["annotations"]
        tools.append(tool)
    return {"tools": tools}


def handle_tools_call(params: Dict[str, Any]) -> Dict[str, Any]:
    name = params.get("name")
    if name not in TOOLS:
        raise RpcError(-32602, f"unknown tool: {name}")
    args = params.get("arguments") or {}
    log(f"tools/call {name} {json.dumps(args)}")
    try:
        text = TOOLS[name]["fn"](**args)
        return {"content": [{"type": "text", "text": text}], "isError": False}
    except ToolError as exc:
        return {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True}
    except TypeError as exc:  # wrong / missing arguments
        return {"content": [{"type": "text", "text": f"Error: bad arguments: {exc}"}], "isError": True}


def handle_resources_list(_: Dict[str, Any]) -> Dict[str, Any]:
    return {"resources": [{
        "uri": "notes://all", "name": "All ops notes",
        "description": "Every saved note as JSON", "mimeType": "application/json",
    }]}


def handle_resources_read(params: Dict[str, Any]) -> Dict[str, Any]:
    if params.get("uri") != "notes://all":
        raise RpcError(-32002, f"resource not found: {params.get('uri')}")
    return {"contents": [{"uri": "notes://all", "mimeType": "application/json",
                          "text": json.dumps(_load_notes(), indent=2)}]}


def handle_prompts_list(_: Dict[str, Any]) -> Dict[str, Any]:
    return {"prompts": [{"name": n, **p} for n, p in PROMPTS.items()]}


def handle_prompts_get(params: Dict[str, Any]) -> Dict[str, Any]:
    if params.get("name") != "incident-summary":
        raise RpcError(-32602, f"unknown prompt: {params.get('name')}")
    log_file = (params.get("arguments") or {}).get("log_file", "app.log")
    text = (f"Use the tail_file tool to read the last 50 lines of {log_file}. "
            "Then write a short incident summary with three headings: Cause, Impact, Next steps.")
    return {"description": PROMPTS["incident-summary"]["description"],
            "messages": [{"role": "user", "content": {"type": "text", "text": text}}]}


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


METHODS: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {
    "initialize": handle_initialize,
    "ping": lambda _: {},
    "tools/list": handle_tools_list,
    "tools/call": handle_tools_call,
    "resources/list": handle_resources_list,
    "resources/read": handle_resources_read,
    "prompts/list": handle_prompts_list,
    "prompts/get": handle_prompts_get,
}


def handle_message(msg: Dict[str, Any]) -> Dict[str, Any] | None:
    """Return the response for a request, or None for a notification."""
    method = msg.get("method")
    if "id" not in msg:  # notification, e.g. notifications/initialized: no reply allowed
        log(f"notification {method}")
        return None
    reply: Dict[str, Any] = {"jsonrpc": "2.0", "id": msg["id"]}
    try:
        if method not in METHODS:
            raise RpcError(-32601, f"method not found: {method}")
        reply["result"] = METHODS[method](msg.get("params") or {})
    except RpcError as exc:
        reply["error"] = {"code": exc.code, "message": exc.message}
    except Exception as exc:  # never crash the server on one bad request
        log(f"internal error in {method}: {exc!r}")
        reply["error"] = {"code": -32603, "message": "internal error"}
    return reply


def main() -> None:
    log(f"ready on stdio (log dir: {ALLOWED_DIR})")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            reply = handle_message(msg)
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
