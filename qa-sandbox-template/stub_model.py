#!/usr/bin/env python3
"""A tiny OpenAI-compatible model stub for chain tests.

Scenario file: {"models": {"<model>": [<reply>, ...]}}
Each reply is an OpenAI chat message: {"role":"assistant","content":...} or
{"role":"assistant","content":null,"tool_calls":[...]}. Replies are served per
model in order, so a test scripts a tool call followed by a final answer.

Every request is appended to the event log as JSON lines with the model, the
tool calls it was given and the messages it saw. The log is the chain
evidence. Secret-looking fields and Bearer values are replaced before the
write, so a token in a tool argument does not land in the log.
"""
from __future__ import annotations

import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LOCK = threading.Lock()
SCENARIO: dict[str, list[dict]] = {}
COUNTERS: dict[str, int] = {}
LOG_PATH: Path | None = None

_SECRET_FIELD = re.compile(
    r"(authorization|api[_-]?key|token|secret|password|passwd|credential)",
    re.I,
)
_BEARER = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]{6,}", re.I)
_AUTH_LINE = re.compile(r"(authorization\s*:\s*)\S+", re.I)


def redact(value):
    """Return a copy with secret-looking fields and values replaced."""
    if isinstance(value, dict):
        return {
            key: "<redacted>" if _SECRET_FIELD.search(str(key)) else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return _AUTH_LINE.sub(r"\1<redacted>", _BEARER.sub(r"\1<redacted>", value))
    return value


def redact_tool_calls(tool_calls: list[dict]) -> list[dict]:
    """Redact tool-call arguments, which is where a secret usually rides."""
    out = []
    for call in tool_calls:
        # Accept the flat shape the stub logs and the OpenAI shape with a
        # "function" wrapper.
        function = dict(call.get("function") or call)
        raw = function.get("arguments")
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = raw
            if isinstance(parsed, (dict, list)):
                function["arguments"] = json.dumps(redact(parsed), ensure_ascii=False)
            else:
                function["arguments"] = redact(parsed)
        out.append({"name": function.get("name"), "arguments": function.get("arguments")})
    return redact(out)


def load(path: Path) -> None:
    global SCENARIO
    SCENARIO = json.loads(path.read_text(encoding="utf-8")).get("models", {})


def log(record: dict) -> None:
    if LOG_PATH is None:
        return
    with LOCK:
        with LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def next_reply(model: str) -> dict:
    replies = SCENARIO.get(model) or SCENARIO.get("default") or [
        {"role": "assistant", "content": "I do not have a scripted reply for this model."}
    ]
    with LOCK:
        count = COUNTERS.get(model, 0)
        COUNTERS[model] = count + 1
    return replies[count % len(replies)]


def completion(reply: dict, model: str) -> dict:
    return {
        "id": "stub",
        "object": "chat.completion",
        "created": 0,
        "model": model,
        "choices": [{"index": 0, "message": reply, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def _send_json(self, body: bytes, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("content-length", 0))
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            payload = {}
        model = payload.get("model", "default")
        messages = payload.get("messages", [])
        tool_calls = []
        for message in messages:
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                tool_calls.append({"name": function.get("name"), "arguments": function.get("arguments")})
        log({"model": model, "path": self.path, "messages": len(messages),
             "tools": len(payload.get("tools") or []),
             "tool_calls_in": redact_tool_calls(tool_calls)})
        if not self.path.startswith("/v1/chat/completions"):
            self._send_json(b'{"error":"not found"}', 404)
            return
        reply = next_reply(model)
        if payload.get("stream"):
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("cache-control", "no-cache")
            self.end_headers()
            delta = {k: v for k, v in reply.items() if k != "role"}
            chunk = {"id": "stub", "object": "chat.completion.chunk", "created": 0,
                     "model": model, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            done = {"id": "stub", "object": "chat.completion.chunk", "created": 0,
                    "model": model, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
            self.wfile.write(f"data: {json.dumps(done)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        self._send_json(json.dumps(completion(reply, model)).encode())


def main() -> int:
    if len(sys.argv) != 4:
        print("usage: stub_model.py SCENARIO.json PORT LOG.jsonl", file=sys.stderr)
        return 2
    global LOG_PATH
    load(Path(sys.argv[1]))
    LOG_PATH = Path(sys.argv[3])
    server = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2])), Handler)
    print(f"stub on {sys.argv[2]}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
