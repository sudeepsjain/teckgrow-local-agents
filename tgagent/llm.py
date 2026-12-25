"""The large model, on call: the only component that sends anything off the device.

It receives the masked summary and the masked question, nothing else. Every payload is
written to the answering agent's outbox before anything is sent, so you can see exactly what would
leave. Sending is off until you turn it on in Setup; then a hard question goes once it has been
masked and has passed the leak check.
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from . import audit, paths, providers

CORE_SYSTEM = (
    "You help a person think through a question about their own data. You see a masked summary: names "
    "and identifiers are tokens such as PERSON_1. Keep every token exactly as given and never guess real "
    "names. Lay out the realistic options and the trade-offs of each, say what you can't know from this "
    "summary, and leave the decision to the person. Be concise: at most about 250 words."
)


def build(agent, masked_context: str, masked_question: str) -> dict:
    """The request exactly as it will go out, to the provider chosen now. Saved before anything is sent."""
    lm = providers.settings(paths.load())
    p = providers.get(lm["provider"])
    system = CORE_SYSTEM + (" " + agent.llm_instructions if agent.llm_instructions else "")
    user = f"<summary>\n{masked_context}\n</summary>\n\n<question>{masked_question}</question>"
    return {"provider": p.id, "provider_name": p.name, "model": lm["models"].get(p.id) or p.default_model,
            "system": system, "messages": [{"role": "user", "content": user}]}


def save_outbox(agent, payload: dict) -> Path:
    out = agent.ctx.store.outbox
    out.mkdir(parents=True, exist_ok=True)
    p = out / f"{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.json"
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    audit.log("outbox", agent=agent.ctx.agent_id, file=p.name, chars=len(json.dumps(payload)))
    return p


def _ask(provider, system: str, user: str, model: str, who: str, report) -> dict:
    t0 = time.perf_counter()
    try:
        res = provider.ask(system, user, model, report)
    except providers.ToolAttempt as e:
        audit.log("provider_tool_blocked", provider=provider.id, by=who, detail=str(e))
        return {"error": f"{provider.name} was stopped because {e}. Its answer was discarded. It is only allowed "
                         "to read the masked text and reply.", "provider": provider.name}
    except OSError as e:
        return {"error": f"Couldn't start {provider.name}: {e}", "provider": provider.name}
    res["provider"] = provider.name
    res["seconds"] = round(time.perf_counter() - t0, 1)
    return res


def send(agent, payload_file: Path, report=lambda m, f=None: None) -> dict:
    """Send one saved payload, exactly as saved, to the provider it was prepared for."""
    if not paths.load()["large_model"].get("enabled"):
        return {"error": "Sending to a large model is turned off in Settings."}
    payload = json.loads(payload_file.read_text(encoding="utf-8"))
    lm = providers.settings(paths.load())
    if payload.get("provider") != lm["provider"]:
        # the provider was changed after this was prepared: the masked text is unchanged,
        # only where it goes; the saved file is updated so it still shows what was sent, and where
        provider = providers.get(lm["provider"])
        audit.log("provider_switched", agent=agent.ctx.agent_id, file=payload_file.name,
                  was=payload.get("provider"), now=provider.id)
        payload.update(provider=provider.id, provider_name=provider.name,
                       model=lm["models"].get(provider.id) or provider.default_model)
        payload_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    provider = providers.get(payload.get("provider"))
    report(f"Sending to {provider.name}…")
    res = _ask(provider, payload["system"], payload["messages"][0]["content"], payload.get("model", ""),
               agent.ctx.agent_id, report)
    usage = res.get("usage") or {}
    audit.log("sent" if "text" in res else "send_failed", agent=agent.ctx.agent_id, file=payload_file.name,
              provider=provider.id, model=payload.get("model"), seconds=res.get("seconds"),
              input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens"))
    return res


TEST_SYSTEM = "Answer in one short sentence. Keep tokens such as PERSON_1 exactly as given."
TEST_USER = ("<summary>\nPERSON_1 holds 3 mutual funds and 2 shares. Everything here is made up.\n</summary>\n\n"
             "<question>How many holdings does PERSON_1 have in total?</question>")


def test(provider_id: str, model: str = "", report=lambda m, f=None: None) -> dict:
    """A made-up, already-masked question, to check a provider works before real use."""
    provider = providers.get(provider_id)
    ok, detail = provider.available()
    if not ok:
        return {"error": detail, "provider": provider.name}
    report(f"Asking {provider.name} a made-up question…")
    res = _ask(provider, TEST_SYSTEM, TEST_USER, model or (provider.default_model if provider.kind == "api" else ""),
               "test", report)
    audit.log("provider_tested", provider=provider.id, ok="text" in res, seconds=res.get("seconds"))
    res["sent"] = TEST_USER
    return res
