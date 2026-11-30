"""The X export script, run in a real (headless) browser on a blank page: starting it must return at
once (so the app can show progress and pass on Stop), and Stop must end it cleanly. Skipped when
Playwright or a browser isn't available."""
import time
from pathlib import Path

import pytest

SCRIPT = (Path(__file__).resolve().parent.parent / "scripts" / "export_inpage.js").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def page():
    sync_api = pytest.importorskip("playwright.sync_api")
    p = sync_api.sync_playwright().start()
    browser = None
    for kw in ({"channel": "chrome"}, {"channel": "msedge"}, {}):
        try:
            browser = p.chromium.launch(headless=True, **kw)
            break
        except Exception:
            continue
    if browser is None:
        p.stop()
        pytest.skip("no browser available for Playwright")
    pg = browser.new_page()
    yield pg
    browser.close()
    p.stop()


def test_starting_the_export_returns_at_once_and_stop_ends_it(page):
    # a normal https page (served locally, no network) so the script can use IndexedDB as it does on x.com
    page.route("https://x.test/**", lambda route: route.fulfill(status=200, content_type="text/html",
                                                                body="<html><body>test</body></html>"))
    page.goto("https://x.test/home")
    page.evaluate("window.__HINDSIGHT_MODE = 'new'; window.__HINDSIGHT_KNOWN = []")
    t = time.perf_counter()
    page.evaluate(SCRIPT + "\n;0")                        # exactly how the app starts it
    assert time.perf_counter() - t < 2                    # did not wait for the export
    page.wait_for_timeout(300)
    assert page.evaluate("window.__hindsight.status") != "done"      # still running (listing bookmarks)
    page.evaluate("window.__HINDSIGHT_STOP = true")
    for _ in range(50):
        if (page.evaluate("window.__hindsight.status") or "").startswith("done"):
            break
        page.wait_for_timeout(200)
    st = page.evaluate("({s: window.__hindsight.status, stopped: !!window.__hindsight.stopped, json: window.__hindsight.json})")
    assert st["s"].startswith("done (stopped early)") and st["stopped"] and st["json"] == "[]"


def test_script_is_started_in_the_background():
    assert "void (async function(){" in SCRIPT
