"""Translate legacy chat options for the explicitly selected model family."""

import os


def chat_request_parameters(parameters):
    request = dict(parameters)
    if request.get("model", "").startswith("gpt-6"):
        request["max_completion_tokens"] = request.pop("max_tokens", 2048)
        effort = os.environ.get("DBOT_REASONING_EFFORT", "none")
        # extra_body keeps this request compatible with the pinned legacy SDK.
        request["extra_body"] = {"reasoning_effort": effort}
        for name in ("stop", "presence_penalty", "frequency_penalty", "n"):
            request.pop(name, None)
        if effort != "none":
            request.pop("temperature", None)
            request.pop("top_p", None)
    return request
