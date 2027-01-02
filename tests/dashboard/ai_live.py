"""How often the real model reads a question right. Run by hand, with your own key; never by CI.

    GEMINI_API_KEY=... uv run python tests/dashboard/ai_live.py            # the questions the rules can't read
    ... --all --limit 20 --wait 7                                          # every question, 20 at a time

Asks Google each question in ai_questions.json once, waiting between calls to stay in the free tier, and keeps the replies in
data/ai_replies.json, so a run that stops at the daily limit carries on where it was. Nothing in the replies is trusted:
each goes through the same checks as on the page."""

import argparse
import collections
import json
import os
import sys
import time
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dashboard"))
os.environ.setdefault("GRIDIRON_DATA_SOURCE", "snapshot")
SAVED = ROOT / "data" / "ai_replies.json"


def verdict(x: dict, form, ctx) -> str:
    """right, refused (the visitor keeps the rules' answer) or WRONG (an answer to another question)."""
    import ai
    wanted = [x["expect"], *x["also_ok"]]
    try:
        r = ai.check(form, x["q"], ctx)
    except ai.Unusable as why:
        return "right" if any("missing" in w for w in wanted) else f"refused: {why}"
    if r.query is None:
        return "right" if any("missing" in w for w in wanted) else f"refused: {r.missing or r.left_out}"
    q = r.query

    def same(w):
        if "ambiguous" in w:
            return w["ambiguous"].lower() in r.player
        w = w.get("query")
        return bool(w) and (w["level"], w["sort"], w.get("descending", True), w.get("season_type", "REG"), w.get("team", ""), w.get("opponent", "")) == (
            q.level, q.sort, q.descending, q.season_type, q.team, q.opponent) and (w.get("first", 1999), min(w.get("last", 9999), ctx.current_season)) == (
            q.first, min(q.last, ctx.current_season)) and {tuple(f) for f in w.get("filters", [])} == set(q.filters) and (
            w["who"] == q.who or bool(r.player)) and bool(w.get("player")) == bool(r.player)
    return "right" if any(same(w) for w in wanted) else f"WRONG: {q}"


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument("--all", action="store_true"), args.add_argument("--limit", type=int, default=100), args.add_argument("--wait", type=float, default=7)
    args = args.parse_args()
    import ai
    import warehouse
    from studio.sources import search_context
    ctx = search_context(warehouse.data_version(), warehouse)
    key = os.environ.get(ai.KEY) or sys.exit(f"Set {ai.KEY} first.")
    saved = json.loads(SAVED.read_text()) if SAVED.exists() else {}
    questions = [x for x in json.loads(Path(__file__).with_name("ai_questions.json").read_text()) if args.all or x["read_by"] == "ai"]
    for x in [x for x in questions if x["q"] not in saved][:args.limit]:
        try:
            saved[x["q"]] = ai.ask(x["q"], ctx, key)
        except urllib.error.HTTPError as err:
            print(f"Google answered {err.code}: stopping, run again later.")
            break
        SAVED.parent.mkdir(exist_ok=True)
        SAVED.write_text(json.dumps(saved, indent=1))
        time.sleep(args.wait)
    done = [(x, verdict(x, saved[x["q"]], ctx)) for x in questions if x["q"] in saved]
    for x, v in done:
        if v != "right":
            print(f"{v}\n    {x['q']}")
    print(dict(collections.Counter(v.split(":")[0] for _, v in done)), f"of {len(done)} asked, {len(questions)} in the set")


if __name__ == "__main__":
    main()
