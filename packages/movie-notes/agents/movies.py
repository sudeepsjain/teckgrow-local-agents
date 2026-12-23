"""Movie notes: answers from your film diary and watchlist.

A deliberately small agent, to show that agents aren't tied to finance. It reads the "films"
and "watchlist" records that the film diary connector brings in. Counts, look-ups
and averages are plain code; the small model explains them. "What should I watch?"
questions go to a large model with your taste summarised and the people you watch with
masked.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from tgagent import masking
from tgagent.agent_api import BaseAgent
from tgagent.masking import Vault

MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]


class Agent(BaseAgent):
    name = "Movie notes"
    data_description = "film diary (ratings and notes) and watchlist"
    intents = {
        "rating_lookup": "what you rated or wrote about one film named in the question",
        "top_rated": "which films got a given number of stars, or your highest- or lowest-rated films, overall or in a genre",
        "stats": "how many films you watched, when, and your average ratings by genre",
        "watchlist": "what is on your watchlist",
        "company": "who you watched films with",
    }
    routing_hints = ["Ranking, filtering or counting the user's own ratings is routine: 'What are my best rated "
                     "comedies?' -> routine, movies.top_rated. 'Which film did I rate lowest?' -> routine, movies.top_rated.",
                     "Choosing what to watch next, or whether a film is worth watching, is hard."]
    escalate = r"\b(watch (tonight|next|this weekend)|worth watching|similar|films? like|movies? like)\b"
    llm_instructions = ("The summary describes the person's film taste from their own ratings. Recommend from "
                        "their watchlist unless they ask otherwise, and give one line of reasoning per film.")
    stale_days = None                      # a diary is as old as your last film, not out of date
    routing_tests = [("How many films did I watch in March?", "routine"),
                     ("What should I watch tonight from my watchlist?", "hard")]
    examples = ["What did I rate Dune: Part Two?", "Which films did I rate 5 stars?",
                "How many films did I watch in March?", "What should I watch tonight from my watchlist?"]

    correctable = {"films": {"rating": [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0]}}

    def snapshot(self, rows: dict, totals: dict) -> dict:
        films = sorted(rows.get("diary", []), key=lambda f: f.get("watched_on", ""), reverse=True)
        return {"summary": [["Films", str(len(totals.get("diary", [])))],
                            ["On your watchlist", str(len(totals.get("watchlist", [])))]],
                "sections": [
                    {"title": "Diary", "type": "films", "rows": films,
                     "columns": [["watched_on", "Watched"], ["title", "Title"], ["year", "Year"],
                                 ["rating", "Rating"], ["watched_with", "With"]]},
                    {"title": "Watchlist", "type": "watchlist", "rows": rows.get("watchlist", []),
                     "columns": [["title", "Title"], ["year", "Year"], ["added_on", "Added"],
                                 ["suggested_by", "Suggested by"]]}]}

    def view(self, data: dict) -> dict:
        return {"diary": data.get("films", []), "watchlist": data.get("watchlist", [])}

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

    def selftest(self, sample: dict) -> dict:
        data = self.view(sample)
        held = [f for f in data["diary"] if f.get("note_held_back")]
        checks = [{"name": "Movies: planted instruction removed", "result": "pass" if held else "fail",
                   "detail": f"{len(held)} note addressed to an AI removed when the diary was read."}]
        march = self.facts("stats", "How many films did I watch in March?", data)["films_watched"]
        checks.append({"name": "Movies: counting in plain code", "result": "pass" if march == 5 else "fail",
                       "detail": f"{march} films in March in the sample diary (expected 5)."})
        vault = self.build_vault(data)
        masked = masking.mask_text("Rohan Das suggested Past Lives. Is it worth watching?", vault)
        checks.append({"name": "Movies: masking", "result": "pass" if "Rohan" not in masked else "fail",
                       "detail": f"Masked question: {masked}"})
        return {"checks": checks, "passed": all(c["result"] != "fail" for c in checks)}
