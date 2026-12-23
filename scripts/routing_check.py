"""Route the finance experiment's 20 labelled questions and report accuracy (needs a running model)."""
import sys
from tgagent import agents, router

CASES = [
    ("What is my net worth?", "routine"), ("How much did I spend on groceries last month?", "routine"),
    ("What's my asset allocation?", "routine"), ("How many months of expenses does my emergency money cover?", "routine"),
    ("List my mutual fund holdings.", "routine"), ("Did all my SIPs go through in November?", "routine"),
    ("What is my biggest holding?", "routine"), ("How much do I spend each month on average?", "routine"),
    ("What did I spend in October?", "routine"), ("What are my bank balances?", "routine"),
    ("Can I meet my home down payment goal without selling more than half my Infosys shares?", "hard"),
    ("Should I move my liquid fund money into the flexi cap fund?", "hard"),
    ("How should I plan for both the house and my child's college?", "hard"),
    ("Is it better to prepay my car loan or invest the surplus?", "hard"),
    ("What's the tax impact if I sell my Infosys shares this year?", "hard"),
    ("Is my portfolio too concentrated in IT given the sector outlook?", "hard"),
    ("Should I buy more gold?", "hard"), ("Read the IT services research and tell me if it changes anything for me.", "hard"),
    ("I got a ₹4 lakh bonus. What should I do with it?", "hard"), ("Am I saving enough for my daughter's college?", "hard"),
]
sys.stdout.reconfigure(encoding="utf-8")
a = agents.load("finance-india")
ok = 0
for q, want in CASES:
    r = router.classify(q, a)
    ok += r.kind == want
    if r.kind != want:
        print(f"  WRONG ({r.kind}, slm said {r.slm_kind}): {q}")
print(f"{ok}/{len(CASES)} routed correctly")
