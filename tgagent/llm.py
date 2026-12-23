"""The large model, on call: the only component that sends anything off the device.

It receives the masked summary and the masked question, nothing else. Every payload is
written to the answering agent's outbox before anything is sent, so you can see exactly what would
leave. Sending is off until you turn it on, and then happens only when you approve a
specific request.
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from . import audit, paths

CORE_SYSTEM = (
    "You help a person think through a question about their own data. You see a masked summary: names "
    "and identifiers are tokens such as PERSON_1. Keep every token exactly as given and never guess real "
    "names. Lay out the realistic options and the trade-offs of each, say what you can't know from this "
    "summary, and leave the decision to the person. Be concise: at most about 250 words."
)


def build(agent, masked_context: str, masked_question: str) -> dict:
    cfg = paths.load()
    system = CORE_SYSTEM + (" " + agent.llm_instructions if agent.llm_instructions else "")
    return {"model": cfg["large_model"]["model"], "system": system,
            "messages": [{"role": "user", "content": f"<summary>\n{masked_context}\n</summary>\n\n"
                                                     f"<question>{masked_question}</question>"}]}


def save_outbox(agent, payload: dict) -> Path:
    out = agent.ctx.store.outbox
    out.mkdir(parents=True, exist_ok=True)
    p = out / f"{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.json"
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    audit.log("outbox", agent=agent.ctx.agent_id, file=p.name, chars=len(json.dumps(payload)))
    return p


def send(agent, payload_file: Path) -> dict:
    """Send one saved payload, exactly as saved. Returns {"text"} or {"error"}."""
    cfg = paths.load()
    if not cfg["large_model"].get("enabled"):
        return {"error": "Sending to a large model is turned off in Settings."}
    payload = json.loads(payload_file.read_text(encoding="utf-8"))
    try:
        import anthropic
    except ImportError:
        return {"error": "The Anthropic SDK isn't installed. Install the 'cloud' extra to enable sending."}
    client = anthropic.Anthropic()
    t0 = time.perf_counter()
    try:
        resp = client.beta.messages.create(
            model=payload["model"], max_tokens=16000, system=payload["system"], messages=payload["messages"],
            output_config={"effort": "high"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        )
    except anthropic.AuthenticationError:
        return {"error": "No Claude credentials. Run `ant auth login`, or set ANTHROPIC_API_KEY."}
    except anthropic.APIStatusError as e:
        return {"error": f"The API returned an error ({e.status_code})."}
    except anthropic.APIConnectionError:
        return {"error": "Couldn't reach the API."}
    audit.log("sent", agent=agent.ctx.agent_id, file=payload_file.name, model=payload["model"],
              seconds=round(time.perf_counter() - t0, 1), input_tokens=resp.usage.input_tokens,
              output_tokens=resp.usage.output_tokens)
    if resp.stop_reason == "refusal":
        return {"error": "The model declined this question."}
    return {"text": "".join(b.text for b in resp.content if b.type == "text")}
