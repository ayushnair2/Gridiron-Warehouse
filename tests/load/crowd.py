"""Sixteen people at once, in real browsers: eight opening pages, eight making graphics.

    python tests/load/crowd.py http://127.0.0.1:8501

Nobody pauses between pages, so this is far harsher than sixteen real visitors. A page counts as
failed after 60 seconds. Run by .github/workflows/load-test.yml, on a machine doing nothing else.
"""

import asyncio
import random
import statistics
import sys
import time

from playwright.async_api import async_playwright

BASE = sys.argv[1].rstrip("/")
READY = "()=>document.querySelector('[data-testid=\"stApp\"]')?.dataset.testScriptState=='notRunning'"
PAGES = [f"games?season={y}&week=1" for y in range(1999, 2027)] + [f"teams?team=BUF&season={y}" for y in range(1999, 2027)] + [
    "", "search?q=top+target+share+2024", "search?q=mahomes+third+down+2023", "explorer", "awards", "methods", "stat-finder",
    "records", "defenders", "kickers", "season", "matchups", "draft", "compare?pos=QB&p=00-0034857:2024,00-0033873:2023"] * 4
QUESTIONS = [
    "src=finder&who=QB&level=game&f=passing_yards.gte.300", "src=finder&who=DEF&level=career", "src=finder&who=K&level=career",
    "src=player&player=00-0033873&season=2023&t=map", "src=player&player=00-0010346&season=2004&t=trend",
    "src=compare&p=00-0034857:2024,00-0033873:2023", "src=game&game=2016_21_NE_ATL", "src=teams&season=1999&t=scatter",
    "src=awards&award=MVP", "src=defenders&season=2021&group=DL&by=sacks", "src=season&season=2025", "src=draft&season=2017"]
GRAPHICS = [f"studio?{q}&size={size}&mode={mode}" for q in QUESTIONS for size in ("square", "wide", "story") for mode in ("dark", "light")]


async def visitor(browser, queue: list[str], wait_for: str, times: list[float], failed: list[tuple]) -> None:
    while queue:
        path = queue.pop()
        context = await browser.new_context()
        page = await context.new_page()
        start = time.time()
        try:
            await page.goto(f"{BASE}/{path}", timeout=60000)
            await page.wait_for_selector(wait_for, timeout=60000)
            await page.wait_for_function(READY, timeout=60000)
            if await page.locator('[data-testid="stException"]').count():
                failed.append((path, "error on the page"))
            times.append(time.time() - start)
        except Exception as err:
            failed.append((path, str(err).splitlines()[0]))
        await context.close()


async def main() -> int:
    failed, start = [], time.time()
    pages, graphics = PAGES.copy(), GRAPHICS.copy()
    random.Random(1).shuffle(pages), random.Random(1).shuffle(graphics)
    seconds = {"pages": [], "graphics": []}
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        await asyncio.gather(*[visitor(browser, pages, ".gw-foot", seconds["pages"], failed) for _ in range(8)],
                             *[visitor(browser, graphics, ".st-key-gs_preview img", seconds["graphics"], failed) for _ in range(8)])
        await browser.close()
    for kind, t in seconds.items():
        t.sort()
        print(f"{kind}: {len(t)} opened, median {statistics.median(t):.1f} s, 95th percentile {t[int(.95 * len(t))]:.1f} s, slowest {t[-1]:.1f} s")
    print(f"{len(PAGES) + len(GRAPHICS)} asked for in {time.time() - start:.0f} s, {len(failed)} failed", failed[:5])
    return len(failed)


if __name__ == "__main__":
    sys.exit(1 if asyncio.run(main()) else 0)
