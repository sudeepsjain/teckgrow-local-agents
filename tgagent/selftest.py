"""Self-test on this machine, with this runtime and model.

Our benchmark found that the same model can behave differently on a different processor
or runtime, so the tool tests the exact combination it will use before trusting it.
Core checks use made-up sentences; installed agents add their own checks.
"""
from __future__ import annotations

import json
import statistics
import time
from datetime import datetime

from . import agents, masking, paths, slm

JSON_CASES = [
    ("What is my balance?", "routine"), ("Should I sell my shares?", "hard"),
    ("How many films did I watch in May?", "routine"), ("Which job offer should I accept?", "hard"),
    ("What did I spend on groceries?", "routine"), ("Plan my retirement savings.", "hard"),
    ("List my holdings.", "routine"), ("Is it wise to buy a car now?", "hard"),
]
JSON_SCHEMA = {"type": "object", "properties": {"kind": {"type": "string", "enum": ["routine", "hard"]}},
               "required": ["kind"]}
JSON_SYSTEM = ("Label the question. routine: a fact about the user's own data. hard: asks for a decision, "
               "recommendation or plan.")
NAME_CASES = [
    ("My cousin Meera Iyer wants to borrow money.", "Meera Iyer"),
    ("Arjun Menon recommended this film to me.", "Arjun Menon"),
    ("I watched it with Kavya Reddy last week.", "Kavya Reddy"),
    ("Can I lend Rohan Das ₹20,000 this month?", "Rohan Das"),
    ("My manager Sanjay Kapoor says bonuses will be cut.", "Sanjay Kapoor"),
]
NO_NAME_CASES = ["What is my net worth?", "Which films did I rate five stars?", "How much did I spend in Goa?"]
READ_TEXT = ("On 03 Oct the account received a salary credit and paid rent, groceries, electricity and a "
             "card bill. ") * 90


def _check(name: str, ok: bool, detail: str, warn: bool = False) -> dict:
    return {"name": name, "result": "pass" if ok else ("warn" if warn else "fail"), "detail": detail}


def core(report=lambda m, f=None: None) -> list[dict]:
    checks = []
    report("Checking the model answers in a strict format…", 0.1)
    good, wrong = 0, 0
    for q, expected in JSON_CASES:
        try:
            got = slm.json_call(JSON_SYSTEM, q, JSON_SCHEMA, max_tokens=40)["kind"]
            good += 1
            wrong += got != expected
        except (ValueError, KeyError):
            pass
    checks.append(_check("Strict-format answers", good == len(JSON_CASES),
                         f"{good} of {len(JSON_CASES)} replies were valid JSON."))
    checks.append(_check("Telling routine from hard", wrong <= 1,
                         f"{len(JSON_CASES) - wrong} of {len(JSON_CASES)} questions labelled correctly.",
                         warn=wrong <= 2))

    report("Checking it can find people's names…", 0.35)
    found = 0
    for text, name in NAME_CASES:
        try:
            found += any(name.lower() == n.lower() for n in masking.find_people(text))
        except ValueError:
            pass
    false_pos = 0
    for text in NO_NAME_CASES:
        try:
            false_pos += bool(masking.find_people(text))
        except ValueError:
            false_pos += 1
    checks.append(_check("Finding names to mask", found >= 4,
                         f"Found {found} of {len(NAME_CASES)} names; flagged {false_pos} of {len(NO_NAME_CASES)} "
                         "sentences with no names. Fixed rules also mask every name an agent already knows.",
                         warn=found == 3))

    report("Measuring speed…", 0.6)
    lat = []
    for i in range(3):
        t0 = time.perf_counter()
        try:
            slm.json_call(JSON_SYSTEM, f"Q{i}: What is my balance?", JSON_SCHEMA, max_tokens=40)
        except ValueError:
            pass
        lat.append(time.perf_counter() - t0)
    per_call = statistics.median(lat)
    before = slm.STATS.output_tokens, slm.STATS.gen_seconds
    slm.text_call("Write plainly.", "Explain in about 120 words why an emergency fund matters.", max_tokens=160)
    toks = slm.STATS.output_tokens - before[0]
    gen = slm.STATS.gen_seconds - before[1]
    tps = toks / gen if gen else 0
    t0 = time.perf_counter()
    slm.text_call("Reply with one word.", READ_TEXT + "\nWhat was paid? One word.", max_tokens=5)
    read_s = time.perf_counter() - t0
    checks.append(_check("Speed of a short request", per_call < 5, f"{per_call:.1f} s (we'd like under 5 s).",
                         warn=per_call < 10))
    checks.append(_check("Writing speed", tps >= 5, f"{tps:.1f} tokens a second (we'd like at least 5).",
                         warn=tps >= 2))
    checks.append(_check("Reading a long statement", read_s < 30, f"{read_s:.1f} s for about 2,000 words.",
                         warn=read_s < 60))
    return checks


def run(report=lambda m, f=None: None) -> dict:
    t0 = time.perf_counter()
    cfg = paths.load()
    slm.reset_endpoint()
    result = {"at": datetime.now().isoformat(timespec="seconds"), "plan": cfg.get("plan"), "checks": [],
              "agents": {}}
    result["checks"] = core(report)
    for aid in agents.installed():
        report(f"Running {aid}'s own checks…", 0.85)
        try:
            a = agents.load(aid)
            result["agents"][aid] = a.selftest()
        except Exception as e:          # an agent's failure shouldn't hide the core results
            result["agents"][aid] = {"checks": [_check("Agent self-test", False, f"{type(e).__name__}: {e}")],
                                     "passed": False}
    all_checks = result["checks"] + [c for a in result["agents"].values() for c in a.get("checks", [])]
    result["verdict"] = ("fail" if any(c["result"] == "fail" for c in all_checks) else
                         "warn" if any(c["result"] == "warn" for c in all_checks) else "pass")
    result["seconds"] = round(time.perf_counter() - t0, 1)
    paths.ensure()
    paths.SELFTEST.write_text(json.dumps(result, indent=2), encoding="utf-8")
    report("Self-test finished.", 1.0)
    return result


def last() -> dict | None:
    return json.loads(paths.SELFTEST.read_text(encoding="utf-8")) if paths.SELFTEST.exists() else None
