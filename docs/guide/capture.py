"""Take the user-guide screenshots from the demo server (fictional data only).

    python docs/guide/capture.py <demo root> --base http://127.0.0.1:8770 [--welcome http://127.0.0.1:8771]

Writes PNGs to docs/images/. Needs the demo server running with --ai (see demo_server.py).
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "images"
H = {"X-Requested-With": "hindsight", "Content-Type": "application/json"}


def post(base, path, body=None):
    req = urllib.request.Request(base + path, data=json.dumps(body or {}).encode(), headers=H, method="POST")
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def ids(root: Path) -> dict:
    c = sqlite3.connect(root / "data" / "hindsight.db")
    q = lambda sql: c.execute(sql).fetchone()[0]
    first = "SELECT b.id FROM bookmarks b JOIN tweets t ON t.bookmark_id=b.id AND t.position=0 AND t.is_quote=0 WHERE "
    return {
        "sourdough": q(first + "t.text LIKE 'Sourdough starter%'"),
        "tortilla": q(first + "t.text LIKE 'Receta fácil%'"),
        "tokyo": q(first + "t.text LIKE '东京%'"),
        "tomatoes": q(first + "t.text LIKE 'Tomatoes:%'"),
        "packing": q(first + "t.text LIKE 'My carry-on%'"),
        "quote": q("SELECT bookmark_id FROM tweets WHERE is_quote=1"),
        "strength": q(first + "t.text LIKE 'A beginner strength%'"),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--base", default="http://127.0.0.1:8770")
    ap.add_argument("--welcome", default="")
    a = ap.parse_args()
    root, base = Path(a.root).resolve(), a.base.rstrip("/")
    OUT.mkdir(parents=True, exist_ok=True)
    B = ids(root)
    post(base, "/__demo/sync/idle")

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)

        def new(theme="light", w=1280, h=820, mobile=False):
            ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1.5,
                                      is_mobile=mobile, has_touch=mobile, color_scheme=theme)
            ctx.add_init_script(f"try{{localStorage.setItem('hindsight-theme','{theme}')}}catch(e){{}}")
            pg = ctx.new_page()
            pg.set_default_timeout(60000)
            return pg

        def shot(pg, name, full=False, el=None, pad=0):
            pg.wait_for_timeout(400)
            if full or el is not None:   # sticky bars would repeat or cover parts of long captures
                pg.evaluate("""() => { for (const e of document.querySelectorAll('body *')) {
                    if (e.id === 'lightbox') continue;
                    const p = getComputedStyle(e).position;
                    if (p === 'sticky' || p === 'fixed') e.style.setProperty('position', 'static', 'important'); } }""")
            path = OUT / f"{name}.png"
            if el is not None:
                pg.locator(el).first.screenshot(path=str(path))
            else:
                pg.screenshot(path=str(path), full_page=full)
            print("saved", path.name)

        pg = new()
        # ---- welcome (empty collection)
        if a.welcome:
            pg.goto(a.welcome + "/")
            shot(pg, "01-welcome")
        # ---- search
        pg.goto(base + "/")
        shot(pg, "02-home")
        pg.goto(base + "/?q=sourdough")
        shot(pg, "03-search-keyword")
        pg.goto(base + "/?q=" + urllib.request.quote("easy egg and potato dish"))
        shot(pg, "04-search-meaning-crosslang")
        pg.goto(base + "/?q=" + urllib.request.quote("Tokyo temples itinerary") + "&lang=zh")
        shot(pg, "05-search-filter-language")
        pg.goto(base + "/?q=toothbrush")
        shot(pg, "06-search-image-text")
        pg.goto(base + "/?view=grid")
        shot(pg, "07-grid-view")
        # ---- bookmark pages
        pg.goto(base + f"/b/{B['sourdough']}?hl=starter")
        shot(pg, "08-bookmark-thread", full=True)
        pg.goto(base + f"/b/{B['tortilla']}")
        pg.locator("details.original summary").first.click()
        shot(pg, "09-bookmark-translation")
        pg.goto(base + f"/b/{B['tomatoes']}?hl=soil")
        shot(pg, "10-bookmark-image-text", el="details.img-text")
        pg.locator("[data-lb]").first.click()
        pg.wait_for_timeout(500)
        shot(pg, "11-image-viewer")
        pg.keyboard.press("Escape")
        pg.goto(base + f"/b/{B['packing']}")
        pg.locator("section.related").first.scroll_into_view_if_needed()
        shot(pg, "12-related", el="section.related")
        pg.goto(base + f"/b/{B['quote']}")
        shot(pg, "13-quote-post")
        # ---- Ask: a second saved conversation first, so the sidebar shows history
        r = json.loads(post(base, "/api/ask/search", {"query": "beginner strength plan"}))
        sids = [x["id"] for x in r["results"][:2]]
        post(base, "/api/ask/answer", {"question": "What's a good beginner workout plan?", "source_ids": sids,
                                       "query": "beginner strength plan", "filters": {}})
        pg.goto(base + "/ask")
        shot(pg, "14-ask-start")
        pg.fill("#ask-query", "sourdough starter")
        pg.click("#ask-search-go")
        pg.wait_for_selector(".src-pick li")
        rows = pg.locator(".src-pick li")
        for i in range(rows.count()):   # keep only the bread-related results ticked
            box = rows.nth(i).locator("input[type=checkbox]")
            want = bool(re.search(r"sourdough|starter|flour|bread", rows.nth(i).inner_text(), re.I))
            if box.is_checked() != want:
                box.click()
        pg.fill("#ask-q", "How do I start a sourdough starter?")
        shot(pg, "15-ask-results", full=True)
        pg.click("#ask-go")
        pg.wait_for_selector(".turn .answer:not(.answer-streaming)")
        pg.wait_for_timeout(600)
        shot(pg, "16-ask-answer", full=True)
        pg.locator("details.sent summary").last.click()
        shot(pg, "17-ask-sent", el="details.sent[open]")
        pg.reload()
        pg.wait_for_selector(".turn .answer")
        pg.fill("#ask-q", "How should I store it once it's ready?")
        pg.click("#ask-go")
        pg.wait_for_function("document.querySelectorAll('.turn .answer:not(.answer-streaming)').length >= 2")
        pg.wait_for_timeout(600)
        shot(pg, "18-ask-followup", full=True)
        pg.click("#search-again")
        shot(pg, "19-ask-search-again")
        # ---- authors, status
        pg.goto(base + "/authors")
        shot(pg, "20-authors")
        pg.goto(base + "/status")
        shot(pg, "21-status-top")
        pg.locator("#ocr-panel").scroll_into_view_if_needed()
        shot(pg, "22-status-panels", full=True)
        # ---- settings: sync states
        pg.goto(base + "/settings")
        shot(pg, "23-settings-sync", el="#sync-panel")
        post(base, "/__demo/sync/running")
        pg.goto(base + "/settings")
        shot(pg, "24-settings-sync-running", el="#sync-panel")
        post(base, "/__demo/sync/stopped")
        pg.goto(base + "/settings")
        shot(pg, "25-settings-sync-stopped", el="#sync-panel")
        post(base, "/__demo/sync/idle")
        pg.goto(base + "/settings")
        for sec, name in (("embeddings", "26-settings-meaning"), ("rerank", "27-settings-rerank"),
                          ("chat", "28-settings-ai"), ("ask", "29-settings-ask"), ("ocr", "30-settings-image-text"),
                          ("x", "31-settings-x-sync")):
            shot(pg, name, el=f"fieldset#{sec}")
        pg.context.close()
        # ---- dark theme and phone width
        dk = new(theme="dark")
        dk.goto(base + "/?q=sourdough")
        shot(dk, "32-dark-theme")
        dk.context.close()
        ph = new(w=390, h=844, mobile=True)
        ph.goto(base + "/?q=garden")
        shot(ph, "33-phone")
        ph.context.close()
        browser.close()


if __name__ == "__main__":
    main()
