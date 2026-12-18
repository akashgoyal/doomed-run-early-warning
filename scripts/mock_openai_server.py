"""Minimal OpenAI-compatible chat server with scripted tool calls, for testing the runner's
litellm path (tool calls, usage, seeds) without a GPU.

The script: list files, run the same listing again (an exact repeat), apply the task's gold patch
(read from GOLD_PATCH), then submit. Token usage is reported as characters / 4.

Usage: GOLD_PATCH=/path/to/patch python scripts/mock_openai_server.py 8011
"""
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def script():
    gold = open(os.environ["GOLD_PATCH"]).read()
    return ["ls src | head -20", "ls src | head -20",
            "cat <<'EOF' > /tmp/gold.patch\n" + gold + "EOF\ngit apply /tmp/gold.patch && git status --short",
            "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && git add -A && git diff --cached"]


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        msgs = body.get("messages", [])
        k = sum(m.get("role") == "assistant" for m in msgs)
        cmds = script()
        cmd = cmds[min(k, len(cmds) - 1)]
        prompt = sum(len(json.dumps(m)) for m in msgs) // 4
        resp = {
            "id": f"mock-{time.time_ns()}", "object": "chat.completion", "created": int(time.time()), "model": body.get("model"),
            "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                "role": "assistant", "content": f"THOUGHT: step {k} (seed={body.get('seed')})",
                "tool_calls": [{"id": f"call_{k}", "type": "function",
                                "function": {"name": "bash", "arguments": json.dumps({"command": cmd})}}]}}],
            "usage": {"prompt_tokens": prompt, "completion_tokens": 20 + len(cmd) // 4, "total_tokens": prompt + 20 + len(cmd) // 4},
        }
        out = json.dumps(resp).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):  # /health and /v1/models, as vLLM serves them
        out = json.dumps({"object": "list", "data": [{"id": "mock-gpt-oss-20b", "object": "model", "max_model_len": 131072}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
