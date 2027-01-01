#!/usr/bin/env python3
"""A tiny OpenAI-compatible model stub for chain tests.

Scenario file: {"models": {"<model>": [<reply>, ...]}}
Each reply is an OpenAI chat message: {"role":"assistant","content":...} or
{"role":"assistant","content":null,"tool_calls":[...]}. Replies are served per
model in order, so a test scripts a tool call followed by a final answer.

Every request is appended to the event log as JSON lines with the model, the
tool calls it was given and the messages it saw. The log is the chain evidence.
"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LOCK = threading.Lock()
SCENARIO: dict[str, list[dict]] = {}
COUNTERS: dict[str, int] = {}
LOG_PATH: Path | None = None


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
             "tools": len(payload.get("tools") or []), "tool_calls_in": tool_calls})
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
