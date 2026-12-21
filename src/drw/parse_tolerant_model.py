"""A model that treats llama.cpp's "could not parse the reply" error as a format error inside the run.

llama.cpp parses gpt-oss replies into tool calls itself. When a reply does not fit the expected
format it answers HTTP 500 ("The model produced output that does not match the expected
peg-native format"). litellm turns that into InternalServerError, which mini-swe-agent retries
silently (a fresh sample each time) and the runner then counts as a server failure: it throws the
whole run away and benches the server.

But the server is fine; the model wrote a reply that cannot be parsed. That is the same event as a
reply without a tool call, which mini-swe-agent handles inside the run: the agent is told its reply
was malformed and three in a row end the run (RepeatedFormatError). This class makes the server's
parse error take that path, with a marker so these steps can be counted per arm.

Every other InternalServerError (a crashed or overloaded server) is still a server failure.

The OpenAI client under litellm also resends an HTTP 500 twice by itself, which resampled a parse
error unseen before anything else could look at it. This class turns that off (max_retries=0);
connection errors are still retried, by mini-swe-agent's own retry loop.
"""

from __future__ import annotations

import time

import litellm
from jinja2 import StrictUndefined, Template
from minisweagent.exceptions import FormatError
from minisweagent.models.litellm_model import LitellmModel

PARSE_ERROR_MARKERS = ("does not match the expected", "peg-native")

PARSE_ERROR_TEXT = (
    "Your previous response could not be parsed into a tool call (the server rejected its format). "
    "Every response MUST include exactly one bash tool call with a 'command' argument."
)


class ServerParseError(Exception):
    """The server could not parse the model's reply into a tool call."""


def is_server_parse_error(e: BaseException) -> bool:
    return isinstance(e, litellm.exceptions.InternalServerError) and any(m in str(e) for m in PARSE_ERROR_MARKERS)


class ParseTolerantModel(LitellmModel):
    abort_exceptions = [*LitellmModel.abort_exceptions, ServerParseError]
    policy = "in_run_format_error"

    def __init__(self, **kwargs):
        kwargs["model_kwargs"] = {"max_retries": 0, **(kwargs.get("model_kwargs") or {})}
        super().__init__(**kwargs)

    def _query(self, messages, **kwargs):
        try:
            return super()._query(messages, **kwargs)
        except litellm.exceptions.InternalServerError as e:
            if is_server_parse_error(e):
                raise ServerParseError(str(e)[:500]) from e
            raise

    def query(self, messages, **kwargs) -> dict:
        try:
            return super().query(messages, **kwargs)
        except ServerParseError as e:
            content = Template(self.config.format_error_template, undefined=StrictUndefined).render(
                error=PARSE_ERROR_TEXT, actions=[], has_tool_calls=False)
            raise FormatError({"role": "user", "content": content,
                               "extra": {"interrupt_type": "FormatError", "server_parse_error": True,
                                         "server_error": str(e)[:300], "cost": 0.0,
                                         "timestamp": time.time()}}) from None
