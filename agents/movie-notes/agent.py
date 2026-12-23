"""Movie notes: your film diary and watchlist, read on your machine.

A deliberately small agent, to show that agents aren't tied to finance. Counts, look-ups
and averages are plain code; the small model explains them. "What should I watch?"
questions go to a large model with your taste summarised and the people you watch with
masked.
"""
from __future__ import annotations

import csv
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path

from tgagent import guard, masking, router
from tgagent.agent_api import BaseAgent, Context
from tgagent.masking import Vault
from tgagent.store import Store

HERE = Path(__file__).resolve().parent
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]


def _read(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class Agent(BaseAgent):
    name = "Movie notes"
    data_description = "film diary (ratings and notes) and watchlist"
    intents = {
        "rating_lookup": "what you rated or wrote about one film named in the question",
        "top_rated": "which films got a given number of stars, or your highest-rated films, overall or in a genre",
        "stats": "how many films you watched, when, and your average ratings by genre",
        "watchlist": "what is on your watchlist",
        "company": "who you watched films with",
    }
    routing_hints = ["Ranking, filtering or counting the user's own ratings is routine: 'What are my best rated "
                     "comedies?' -> routine, top_rated. 'Which film did I rate lowest?' -> routine, top_rated.",
                     "Choosing what to watch next, or whether a film is worth watching, is hard."]
    escalate = r"\b(watch (tonight|next|this weekend)|worth watching|similar|films? like|movies? like)\b"
    llm_instructions = ("The summary describes the person's film taste from their own ratings. Recommend from "
                        "their watchlist unless they ask otherwise, and give one line of reasoning per film.")
    examples = ["What did I rate Dune: Part Two?", "Which films did I rate 5 stars?",
                "How many films did I watch in March?", "What should I watch tonight from my watchlist?"]

    def ingest(self, options: dict | None = None) -> dict:
        diary, watchlist, report, flags = [], [], [], []
        for path in sorted(self.ctx.inbox.glob("*.csv")):
            rows = _read(path)
            cols = set(rows[0]) if rows else set()
            if {"title", "rating", "watched_on"} <= cols:
                for r in rows:
                    note, f = guard.sanitise(r.get("notes", ""), source=path.name)
                    flags += f
                    diary.append({"title": r["title"].strip(), "year": int(r.get("year") or 0),
                                  "genres": [g.strip() for g in r.get("genres", "").split("|") if g.strip()],
                                  "rating": float(r["rating"]), "watched_on": r["watched_on"],
                                  "watched_with": [p.strip() for p in r.get("watched_with", "").split(";") if p.strip()],
                                  "notes": note})
                report.append({"file": path.name, "status": "ok", "films": len(rows)})
            elif {"title", "added_on"} <= cols:
                for r in rows:
                    watchlist.append({"title": r["title"].strip(), "year": int(r.get("year") or 0),
                                      "genres": [g.strip() for g in r.get("genres", "").split("|") if g.strip()],
                                      "added_on": r["added_on"], "suggested_by": (r.get("suggested_by") or "").strip()})
                report.append({"file": path.name, "status": "ok", "watchlist": len(rows)})
            else:
                report.append({"file": path.name, "status": "skipped: not a diary or watchlist"})
        self.ctx.store.save({"diary": diary, "watchlist": watchlist})
        self.ctx.store.audit({"event": "ingest", "films": len(diary), "watchlist": len(watchlist),
                              "flags": len(flags)})
        return {"files": report, "quarantined": flags}

    def _find_title(self, question: str, films: list[dict]) -> dict | None:
        q = question.lower()
        hits = [f for f in films if f["title"].lower() in q]
        return max(hits, key=lambda f: len(f["title"])) if hits else None

    def facts(self, intent: str, question: str, data: dict) -> dict:
        diary, q = data["diary"], question.lower()
        if intent == "rating_lookup":
            f = self._find_title(question, diary)
            if not f:
                return self.facts("top_rated", question, data)
            return {"title": f["title"], "rating_out_of_5": f["rating"], "watched_on": f["watched_on"],
                    "notes": f["notes"]}
        if intent == "top_rated":
            genre = next((g for f in diary for g in f["genres"] if g.lower() in q), None)
            stars = re.search(r"(\d(?:\.5)?)\s*(?:stars?|/\s*5)", q)
            pool = [f for f in diary if (not genre or genre in f["genres"])
                    and (not stars or f["rating"] == float(stars.group(1)))]
            lowest = bool(re.search(r"\b(lowest|worst|least)\b", q))
            top = sorted(pool, key=lambda f: (f["rating"] if lowest else -f["rating"], f["title"]))[:10]
            return {"genre": genre or "all", "rating_filter": f"{stars.group(1)} stars" if stars else "none",
                    "order": "lowest rated first" if lowest else "highest rated first",
                    "films_found": len(pool),
                    "films": [{"title": f["title"], "rating_out_of_5": f["rating"]} for f in top]}
        if intent == "watchlist":
            return {"count": len(data["watchlist"]),
                    "films": [{"title": w["title"], "genres": ", ".join(w["genres"])} for w in data["watchlist"]]}
        if intent == "company":
            c = Counter(p for f in diary for p in f["watched_with"])
            return {"watched_with": [{"name": n, "films": k} for n, k in c.most_common(10)]}
        month = next((i for i, m in enumerate(MONTHS, 1) if m in q or f" {m[:3]} " in f" {q} "), None)
        pool = [f for f in diary if not month or int(f["watched_on"][5:7]) == month]
        by_genre = defaultdict(list)
        for f in pool:
            for g in f["genres"]:
                by_genre[g].append(f["rating"])
        return {"month": MONTHS[month - 1].title() if month else "all", "films_watched": len(pool),
                "average_rating_out_of_5": round(sum(f["rating"] for f in pool) / len(pool), 1) if pool else 0,
                "by_genre": {g: {"films": len(r), "average_rating": round(sum(r) / len(r), 1)}
                             for g, r in sorted(by_genre.items(), key=lambda kv: -len(kv[1]))}}

    def build_vault(self, data: dict) -> Vault:
        v = Vault()
        for f in data["diary"]:
            for p in f["watched_with"]:
                v.token("PERSON", p)
        for w in data["watchlist"]:
            if w["suggested_by"]:
                v.token("PERSON", w["suggested_by"])
        return v

    def masked_context(self, data: dict, v: Vault, question: str) -> str:
        diary = data["diary"]
        by_genre = defaultdict(list)
        for f in diary:
            for g in f["genres"]:
                by_genre[g].append(f["rating"])
        lines = [f"Films rated: {len(diary)} (1 to 5 stars).", "Average rating by genre:"]
        lines += [f"- {g}: {sum(r) / len(r):.1f} from {len(r)} films"
                  for g, r in sorted(by_genre.items(), key=lambda kv: -sum(kv[1]) / len(kv[1]))]
        lines.append("Highest rated:")
        lines += [f"- {f['title']} ({f['year']}): {f['rating']:g}" for f in
                  sorted(diary, key=lambda f: -f["rating"])[:8]]
        lines.append("Lowest rated:")
        lines += [f"- {f['title']} ({f['year']}): {f['rating']:g}" for f in sorted(diary, key=lambda f: f["rating"])[:4]]
        lines.append("Watchlist:")
        for w in data["watchlist"]:
            by = f", suggested by {v.token('PERSON', w['suggested_by'])}" if w["suggested_by"] else ""
            lines.append(f"- {w['title']} ({w['year']}), {', '.join(w['genres'])}{by}")
        return "\n".join(lines)

    def sample_data(self, dest: Path) -> list[str]:
        names = []
        for f in (HERE / "sample").glob("*.csv"):
            shutil.copy(f, dest / f.name)
            names.append(f.name)
        return names

    def selftest(self) -> dict:
        checks = []
        tmp_id = "movie-notes-selftest"
        test = Agent(Context(agent_id=tmp_id, root=self.ctx.root, store=Store(tmp_id)))
        try:
            for f in test.ctx.inbox.iterdir():
                f.unlink()
            self.sample_data(test.ctx.inbox)
            rep = test.ingest()
            checks.append({"name": "Movies: planted instruction removed", "result": "pass" if rep["quarantined"] else "fail",
                           "detail": f"{len(rep['quarantined'])} note addressed to an AI removed."})
            data = test.ctx.store.load()
            routine_ok = router.classify("How many films did I watch in March?", test).kind == "routine"
            hard_ok = router.classify("What should I watch tonight from my watchlist?", test).kind == "hard"
            checks.append({"name": "Movies: routing", "result": "pass" if hard_ok and routine_ok else
                           ("fail" if not hard_ok else "warn"),
                           "detail": ("A fact question was answered here" if routine_ok else "A fact question was sent on")
                                     + (" and a recommendation went to the large model." if hard_ok
                                        else ", but a recommendation was answered locally.")})
            vault = test.build_vault(data)
            masked = masking.mask_text("Rohan Das suggested Past Lives. Is it worth watching?", vault)
            checks.append({"name": "Movies: masking", "result": "pass" if "Rohan" not in masked else "fail",
                           "detail": f"Masked question: {masked}"})
        finally:
            shutil.rmtree(test.ctx.store.dir, ignore_errors=True)
        return {"checks": checks, "passed": all(c["result"] != "fail" for c in checks)}
