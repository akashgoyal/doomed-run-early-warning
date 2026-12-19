"""Minimal OpenAI-compatible chat server with scripted tool calls, for testing the runner's
litellm path (tool calls, usage, seeds) without a GPU.

The script: list files, run the same listing again (an exact repeat), apply the task's gold patch
(read from GOLD_PATCH), then submit. Token usage is reported as characters / 4.

It also answers plain questions "What is A*B?" with the product, and serves vLLM-style /metrics,
so monitor_gpus.py can be tested. MOCK_MODE=bad gives wrong products and no tool calls (a broken
server that still answers).

Usage: GOLD_PATCH=/path/to/patch python scripts/mock_openai_server.py 8011
"""
import re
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


BAD = os.environ.get("MOCK_MODE") == "bad"
STATS = {"requests": 0, "gen_tokens": 0}


class H(BaseHTTPRequestHandler):
    def send(self, out: bytes, ctype="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        msgs = body.get("messages", [])
        STATS["requests"] += 1
        STATS["gen_tokens"] += 25
        q = re.search(r"(\d+)\s*\*\s*(\d+)", str(msgs[-1].get("content", ""))) if msgs else None
        if BAD or (q and not body.get("tools")):  # plain question, or a broken server
            ans = str(int(q.group(1)) * int(q.group(2)) + (1 if BAD else 0)) if q else "I cannot help with that."
            return self.send(json.dumps({"id": "mock", "object": "chat.completion", "created": int(time.time()), "model": body.get("model"),
                                         "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": ans}}],
                                         "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}}).encode())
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

    def do_GET(self):  # /health, /v1/models and /metrics, as vLLM serves them
        if self.path.startswith("/metrics"):
            return self.send((f"vllm:num_requests_running{{model_name=\"m\"}} 0\n"
                              f"vllm:num_requests_waiting{{model_name=\"m\"}} 0\n"
                              f"vllm:gpu_cache_usage_perc{{model_name=\"m\"}} 0.1\n"
                              f"vllm:generation_tokens_total{{model_name=\"m\"}} {STATS['gen_tokens']}\n"
                              f"vllm:prefix_cache_queries_total{{model_name=\"m\"}} 1000\n"
                              f"vllm:prefix_cache_hits_total{{model_name=\"m\"}} 900\n").encode(), "text/plain")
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
