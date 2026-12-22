"""Read-only local regression. Report observed no-hit latency separately from blind acceptance."""

import time

from playwright.sync_api import sync_playwright

from . import base as b
from .launch import URL


def check():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 790})
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        started = time.perf_counter()
        page.goto(URL)
        page.locator("#results .box").wait_for()
        load = time.perf_counter() - started
        options = page.locator("#products option").all_text_contents()
        assert options
        page.locator('[data-view="history"]').click()
        total = page.locator("#rows details").count()
        for card in page.locator("#stats button").all():
            card.click()
            assert page.locator("#rows details").count() == int(
                card.locator("strong").inner_text()
            )
        page.locator("#stats button").first.click()
        page.locator("#query").fill("酸枣面")
        page.locator("summary").first.click()
        page.screenshot(path=str(b.HOME / "历史盘点.png"))
        page.locator('[data-view="topics"]').click()
        count = page.locator("#topicRows h2").count()
        page.locator('[data-view="pick"]').click()
        times = []
        for option in options[:51]:
            page.locator("#term").fill(option)
            started = time.perf_counter()
            page.locator("#term").press("Tab")
            page.locator("#results h2").wait_for()
            times.append(round((time.perf_counter() - started) * 1000, 1))
            assert "可直接使用" in page.locator("#results h2").first.inner_text()
        page.screenshot(path=str(b.HOME / "选品检索.png"))
        page.set_viewport_size({"width": 390, "height": 830})
        for tab in ["pick", "history", "topics"]:
            page.locator('[data-view="' + tab + '"]').click()
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            ), tab
        assert not errors, errors
        browser.close()
    report = {
        "at": b.now(),
        "pageMs": round(load * 1000),
        "firstQueryMs": times[0],
        "p95Ms": sorted(times[1:])[47],
        "queriesMs": times[1:],
        "products": len(options),
        "history": total,
        "topics": count,
    }
    b.save(b.HOME / "浏览器回归.json", report)
    print(report)


if __name__ == "__main__":
    check()
