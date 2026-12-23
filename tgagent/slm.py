"""The small language model, running locally through llama.cpp or FastFlowLM.

Both speak the OpenAI-style chat API on 127.0.0.1. Calls that need structure pass a JSON
schema, and the runtime constrains the output to match it. Qwen3's "thinking" is turned
off: for short, structured jobs it spends the whole token budget reasoning instead of answering.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

import httpx

from . import runtime


@dataclass
class Stats:
    calls: int = 0
    seconds: float = 0.0
    prompt_tokens: int = 0
    output_tokens: int = 0
    gen_seconds: float = 0.0
    log: list = field(default_factory=list)

    def tokens_per_second(self) -> float:
        return self.output_tokens / self.gen_seconds if self.gen_seconds else 0.0


STATS = Stats()
_http = httpx.Client(timeout=300)
_ep: dict | None = None


def endpoint() -> dict:
    global _ep
    if _ep is None:
        _ep = runtime.endpoint()
    return _ep


def reset_endpoint() -> None:
    global _ep
    _ep = None


def _record(dt, prompt_n, out_n, gen_s):
    STATS.calls += 1
    STATS.seconds += dt
    STATS.prompt_tokens += prompt_n or 0
    STATS.output_tokens += out_n or 0
    STATS.gen_seconds += gen_s or 0
    STATS.log.append({"seconds": round(dt, 2), "out_tokens": out_n})


def chat(system: str, user: str, schema: dict | None = None, max_tokens: int = 400) -> str:
    ep = endpoint()
    body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0, "seed": 7, "max_tokens": max_tokens}
    if schema:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "out", "schema": schema}}
    if ep["backend"] == "flm":
        body["model"] = ep["model"]
        body["think"] = False
    else:
        body["chat_template_kwargs"] = {"enable_thinking": False}
    t0 = time.perf_counter()
    r = _http.post(ep["url"] + "/v1/chat/completions", json=body, headers=ep["headers"])
    r.raise_for_status()
    j = r.json()
    dt = time.perf_counter() - t0
    t = j.get("timings")
    if t:
        _record(dt, t.get("prompt_n"), t.get("predicted_n"), (t.get("predicted_ms") or 0) / 1000)
    else:
        u = j.get("usage") or {}
        _record(dt, u.get("prompt_tokens"), u.get("completion_tokens"), u.get("decoding_duration") or dt)
    return j["choices"][0]["message"]["content"] or ""


def json_call(system: str, user: str, schema: dict, max_tokens: int = 512) -> dict:
    """JSON matching `schema`; one retry if it doesn't parse, then ValueError."""
    for attempt in range(2):
        raw = chat(system, user, schema, max_tokens)
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            if attempt:
                raise ValueError("The small model returned unreadable output")
    raise ValueError("unreachable")


def text_call(system: str, user: str, max_tokens: int = 400) -> str:
    return chat(system, user, None, max_tokens).strip()
