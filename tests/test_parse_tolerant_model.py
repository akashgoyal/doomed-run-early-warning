"""llama.cpp's parse error becomes a format error in the run; other server errors stay server errors."""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import litellm
import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ["MSWEA_MODEL_RETRY_STOP_AFTER_ATTEMPT"] = "2"

import minisweagent  # noqa: E402
from minisweagent.exceptions import FormatError  # noqa: E402

from drw.parse_tolerant_model import ParseTolerantModel  # noqa: E402

PARSE = "The model produced output that does not match the expected peg-native format"


def server(plan):
    """Answer requests in order from plan: 'parse', 'crash', or a bash command."""
    seen = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            step = plan[min(len(seen), len(plan) - 1)]
            seen.append(step)
            if step in ("parse", "crash"):
                code, body = 500, {"error": {"code": 500, "type": "server_error",
                                             "message": PARSE if step == "parse" else "slot crashed"}}
            else:
                code, body = 200, {"id": "x", "object": "chat.completion", "created": 0, "model": "m",
                                   "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                                       "role": "assistant", "content": "ok", "tool_calls": [{
                                           "id": "c", "type": "function", "function": {
                                               "name": "bash", "arguments": json.dumps({"command": step})}}]}}],
                                   "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
            out = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, seen


def model(port):
    cfg = yaml.safe_load((Path(minisweagent.__file__).parent / "config/benchmarks/swebench.yaml").read_text())["model"]
    cfg.update(model_name="openai/m", cost_tracking="ignore_errors",
               model_kwargs={"api_base": f"http://127.0.0.1:{port}/v1", "api_key": "x"})
    return ParseTolerantModel(**cfg)


def test_parse_error_is_format_error_without_resampling():
    srv, seen = server(["parse", "echo hi"])
    m = model(srv.server_port)
    with pytest.raises(FormatError) as e:
        m.query([{"role": "user", "content": "go"}])
    msg = e.value.messages[0]
    assert msg["role"] == "user" and msg["extra"]["server_parse_error"] is True
    assert "could not be parsed into a tool call" in msg["content"]
    assert len(seen) == 1  # no silent resample
    assert m.query([{"role": "user", "content": "go"}])["extra"]["actions"][0]["command"] == "echo hi"
    srv.shutdown()


def test_other_server_errors_stay_server_errors():
    srv, seen = server(["crash"])
    with pytest.raises(litellm.exceptions.InternalServerError):
        model(srv.server_port).query([{"role": "user", "content": "go"}])
    assert len(seen) == 2  # retried as before (MSWEA_MODEL_RETRY_STOP_AFTER_ATTEMPT=2)
    srv.shutdown()


def test_three_parse_errors_end_the_run():
    from minisweagent.agents.default import DefaultAgent
    from minisweagent.environments.local import LocalEnvironment

    cfg = yaml.safe_load((Path(minisweagent.__file__).parent / "config/benchmarks/swebench.yaml").read_text())["agent"]
    srv, seen = server(["echo a", "parse", "parse", "parse", "echo never"])
    agent = DefaultAgent(model(srv.server_port), LocalEnvironment(), **{**cfg, "step_limit": 10, "cost_limit": 0})
    info = agent.run("task")
    assert info["exit_status"] == "RepeatedFormatError"
    assert seen == ["echo a", "parse", "parse", "parse"]
    assert sum(bool(m.get("extra", {}).get("server_parse_error")) for m in agent.messages) == 3
    srv.shutdown()
