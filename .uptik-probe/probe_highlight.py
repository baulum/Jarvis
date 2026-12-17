"""Read-only probe: open "New highlight", type a name, Next, dump the story picker DOM, close WITHOUT saving."""

import asyncio
import sys
from pathlib import Path

from jarvis.uptik.runners import LocalRunner
from jarvis.uptik.sessions import SessionVault

BASE = Path.home() / "Library/Application Support/Jarvis/uptik"
AID = "49302e01-f378-4829-88ba-efe780d2c385"
OUT = Path(sys.argv[1])


async def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    state = SessionVault(BASE / "sessions").load(AID)
    assert state, "no session"
    s = await LocalRunner("").open(state, headless=True, mobile=False)
    page = s.page  # type: ignore[attr-defined]
    try:
        await page.goto("https://www.instagram.com/pje_systems/", wait_until="domcontentloaded")
        await page.wait_for_timeout(5000)
        await page.screenshot(path=str(OUT / "01.png"))
        (OUT / "profile_highlights.html").write_text(await page.locator("main").first.inner_html())
        new = page.locator('main [role="menuitem"]:has(svg[aria-label="Plus icon"]), main [role="button"]:has(svg[aria-label="Plus icon"]), main li:has(svg[aria-label="Plus icon"])').first
        print("new count", await new.count())
        await new.click()
        await page.wait_for_timeout(2500)
        await page.screenshot(path=str(OUT / "02.png"))
        (OUT / "dialog_name.html").write_text(await page.locator('div[role="dialog"]').last.inner_html())
        inp = page.locator('div[role="dialog"] input').first
        print("input attrs", await inp.evaluate("e => e.outerHTML"))
        await inp.click()
        await page.keyboard.insert_text("Probe")
        await page.wait_for_timeout(800)
        nxt = page.locator('div[role="dialog"] button:has-text("Next"), div[role="dialog"] div[role="button"]:has-text("Next")').first
        print("next", await nxt.evaluate("e => e.outerHTML"))
        await nxt.click()
        await page.wait_for_timeout(4000)
        await page.screenshot(path=str(OUT / "03.png"))
        (OUT / "dialog_stories.html").write_text(await page.locator('div[role="dialog"]').last.inner_html())
        # close without saving: X / Escape
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(1500)
        await page.screenshot(path=str(OUT / "04.png"))
        if await page.locator('div[role="dialog"]').count():
            (OUT / "after_escape.html").write_text(await page.locator('div[role="dialog"]').last.inner_html())
    finally:
        await s.close()


asyncio.run(main())
