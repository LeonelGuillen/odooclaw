#!/usr/bin/env python3
"""Deterministic OpenAI-compatible stub used to drive the gateway end to end
without a real model (lab only, never for production).

The user message carries the script:  CALL <tool-suffix> <json-arguments>
  - the stub calls the first offered tool whose name ends with <tool-suffix>;
    if none is offered it still asks for <tool-suffix> verbatim, which is how a
    model would try a tool that was denied or never registered;
  - after the tool result arrives it answers "RESULT: <tool output>".
Every request is appended to FAKE_LLM_LOG (offered tool names, messages).
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

LOG = os.environ.get("FAKE_LLM_LOG", "/tmp/fake_llm.jsonl")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        offered = [t.get("function", {}).get("name") for t in body.get("tools", [])]
        messages = body.get("messages", [])
        last = messages[-1] if messages else {}
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"offered": offered, "last_role": last.get("role"), "n_messages": len(messages)}) + "\n")
        if last.get("role") == "tool":
            message = {"role": "assistant", "content": "RESULT: " + str(last.get("content"))[:1500]}
        else:
            text = last.get("content") if isinstance(last.get("content"), str) else json.dumps(last.get("content"))
            script = text[text.find("CALL "):] if "CALL " in text else ""
            if not script:
                message = {"role": "assistant", "content": "NO SCRIPT"}
            else:
                _, suffix, *rest = script.split(" ", 2)
                args = rest[0] if rest else "{}"
                name = next((n for n in offered if n and n.endswith(suffix)), suffix)
                message = {"role": "assistant", "content": None, "tool_calls": [
                    {"id": "call_1", "type": "function", "function": {"name": name, "arguments": args}}]}
        out = {"id": "stub", "object": "chat.completion", "model": body.get("model", "stub"),
               "choices": [{"index": 0, "message": message,
                            "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}],
               "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18081
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
