"""Read-only probe 2: select a tile (no save), dump selected markup, test scroll virtualisation, look at the cover
step, close WITHOUT saving (Escape / Close). Never clicks Done/Fertig/Add."""

import asyncio
import re
import sys
from pathlib import Path

from jarvis.uptik.runners import LocalRunner
from jarvis.uptik.sessions import SessionVault

BASE = Path.home() / "Library/Application Support/Jarvis/uptik"
AID = "49302e01-f378-4829-88ba-efe780d2c385"
OUT = Path(sys.argv[1])
TILE = 'div[role="dialog"] div[role="button"][aria-disabled]'


def clean(h: str) -> str:
    h = re.sub(r' class="[^"]*"', "", h)
    h = re.sub(r"background-image: url\([^)]*\)", "bg", h)
    return re.sub(r"<path [^>]*>", "<path/>", h)


async def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    state = SessionVault(BASE / "sessions").load(AID)
    s = await LocalRunner("").open(state, headless=True, mobile=False)
    page = s.page  # type: ignore[attr-defined]
    try:
        await page.goto("https://www.instagram.com/pje_systems/", wait_until="domcontentloaded")
        await page.wait_for_timeout(5000)
        await page.locator('main li:has(svg[aria-label="Plus icon"]) div[role="button"]').first.click()
        await page.wait_for_timeout(2500)
        await page.locator('div[role="dialog"] input[name="highlightName"]').click()
        await page.keyboard.insert_text("Probe")
        await page.locator('div[role="dialog"] div[role="button"]:text-is("Next")').click()
        await page.wait_for_timeout(4000)
        tiles = page.locator(TILE)
        print("tiles", await tiles.count())
        print("texts", (await tiles.all_inner_texts())[:12])
        await tiles.nth(1).click()
        await page.wait_for_timeout(1000)
        print("tile1 selected:", clean(await tiles.nth(1).evaluate("e => e.outerHTML")))
        print("tile2 unselected:", clean(await tiles.nth(2).evaluate("e => e.outerHTML")))
        print("next btn:", clean(await page.locator('div[role="dialog"] div[role="button"]:text-is("Next")').evaluate("e => e.outerHTML")))
        await page.screenshot(path=str(OUT / "p2-01-selected.png"))
        # scroll test
        sc = page.locator('div[role="dialog"] div[style*="overflow: hidden auto"]').first
        for k in range(4):
            await sc.evaluate("e => e.scrollBy(0, 700)")
            await page.wait_for_timeout(1200)
            t = await tiles.all_inner_texts()
            pad = await page.locator('div[role="dialog"] div[style*="padding-top"]').first.get_attribute("style")
            print("after scroll", k, "count", len(t), "pad", pad, "badges", [x for x in t if x.strip()][:6])
        await sc.evaluate("e => e.scrollTo(0, 0)")
        await page.wait_for_timeout(1200)
        print("back to top count", await tiles.count(), (await tiles.all_inner_texts())[:3])
        await page.locator('div[role="dialog"] div[role="button"]:text-is("Next")').click()
        await page.wait_for_timeout(3000)
        await page.screenshot(path=str(OUT / "p2-02-cover.png"))
        (OUT / "cover.html").write_text(clean(await page.locator('div[role="dialog"]').last.inner_html()))
        print("file inputs", await page.locator('div[role="dialog"] input[type="file"]').count(),
              await page.locator('input[type="file"]').count())
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(1500)
        await page.screenshot(path=str(OUT / "p2-03-closed.png"))
        print("dialogs left", await page.locator('div[role="dialog"]').count())
    finally:
        await s.close()


asyncio.run(main())
