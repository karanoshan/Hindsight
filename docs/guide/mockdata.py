"""Build a fictional demo collection for the user-guide screenshots.

Everything here is invented: the accounts (all ending in _demo), posts, dates and images. Nothing is
read from a real X account or a real Hindsight folder.

    python docs/guide/mockdata.py <demo root> [--models <folder with downloaded models>]

Creates <demo root>/config.toml, export/ (raw export, images) and data/ (database), then imports,
embeds and reads the image text, exactly as a real sync would.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

FONTS = Path("C:/Windows/Fonts")


def font(size: int, bold: bool = False):
    for name in (("segoeuib.ttf" if bold else "segoeui.ttf"), "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(str(FONTS / name) if (FONTS / name).exists() else name, size)
        except OSError:
            continue
    return ImageFont.load_default()


# ---------------------------------------------------------------- images
def card(path: Path, title: str, lines: list[str], bg=(246, 241, 230), accent=(29, 111, 95)):
    """A clean infographic card with real text on it (for the image-text feature)."""
    w, h = 1000, 140 + 64 * len(lines) + 60
    im = Image.new("RGB", (w, h), bg)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, w, 14], fill=accent)
    d.text((56, 50), title, font=font(46, True), fill=(30, 30, 30))
    y = 140
    for ln in lines:
        d.ellipse([60, y + 18, 76, y + 34], fill=accent)
        d.text((100, y), ln, font=font(34), fill=(45, 45, 45))
        y += 64
    im.save(path, quality=92)


def scene(path: Path, sky, ground, sun=(250, 214, 120), label: str | None = None):
    """A simple illustration with no text (a 'photo')."""
    w, h = 1000, 640
    im = Image.new("RGB", (w, h), sky)
    d = ImageDraw.Draw(im)
    d.ellipse([700, 80, 840, 220], fill=sun)
    d.polygon([(0, 420), (260, 250), (520, 420)], fill=tuple(max(0, c - 40) for c in ground))
    d.polygon([(380, 430), (650, 230), (1000, 430)], fill=tuple(max(0, c - 20) for c in ground))
    d.rectangle([0, 420, w, h], fill=ground)
    if label:
        d.text((40, h - 80), label, font=font(30, True), fill=(255, 255, 255))
    im.save(path, quality=90)


def chart(path: Path, title: str, values: list[int], labels: list[str]):
    w, h = 1000, 620
    im = Image.new("RGB", (w, h), (250, 250, 248))
    d = ImageDraw.Draw(im)
    d.text((50, 36), title, font=font(42, True), fill=(30, 30, 30))
    base, left, bw, gap = 540, 90, 90, 40
    top = max(values)
    for i, (v, lab) in enumerate(zip(values, labels)):
        x = left + i * (bw + gap)
        bh = int(360 * v / top)
        d.rectangle([x, base - bh, x + bw, base], fill=(59, 111, 212))
        d.text((x + 8, base - bh - 40), f"{v}%", font=font(26, True), fill=(30, 30, 30))
        d.text((x + 10, base + 14), lab, font=font(24), fill=(80, 80, 80))
    d.line([left - 20, base, w - 40, base], fill=(150, 150, 150), width=3)
    im.save(path, quality=92)


# ---------------------------------------------------------------- the collection
AUTHORS = {
    "@kitchen_lab_demo": "Kitchen Lab (demo)", "@nomad_notes_demo": "Nomad Notes (demo)",
    "@strong_basics_demo": "Strong Basics (demo)", "@money_simple_demo": "Money, Simply (demo)",
    "@dev_digest_demo": "Dev Digest (demo)", "@garden_notes_demo": "Garden Notes (demo)",
    "@focus_daily_demo": "Focus Daily (demo)", "@cocina_facil_demo": "Cocina Fácil (demo)",
    "@tokyo_walks_demo": "Tokyo Walks (demo)", "@sehat_tips_demo": "Sehat Tips (demo)",
}

# (author, [tweets], images per tweet index, extras). Each tweet: text or (text, english, lang)
POSTS = [
    ("@kitchen_lab_demo", [
        "Sourdough starter in 7 days, no special kit needed 🧵",
        "Day 1-2: mix 50 g wholemeal flour with 50 g water in a clean jar. Cover loosely, leave somewhere warm.",
        "Day 3-6: each morning, discard half and feed 50 g flour + 50 g water. Bubbles and a tangy smell mean it's working.",
        "Day 7: if it doubles within 6 hours of a feed, it's ready to bake with. Keep it in the fridge and feed weekly."],
     {0: ("card", "Sourdough starter: 7 days", ["Day 1: 50 g flour + 50 g water", "Day 3-6: discard half, feed daily",
                                                  "Ready when it doubles in 6 hours", "Store in the fridge, feed weekly"])}, {}),
    ("@kitchen_lab_demo", ["15-minute weeknight pasta: garlic, lemon zest, olive oil, parmesan and a ladle of pasta water. "
                           "The water makes it silky, not oily."],
     {0: ("scene", (250, 228, 196), (214, 120, 76))}, {}),
    ("@cocina_facil_demo", [("Receta fácil: tortilla de patatas en 20 minutos. Patatas finas, cebolla a fuego lento y "
                             "cinco huevos. ¡Dale la vuelta con un plato!",
                             "Easy recipe: Spanish omelette in 20 minutes. Thinly sliced potatoes, onion cooked slowly "
                             "and five eggs. Flip it over with a plate!", "es")],
     {0: ("card", "Tortilla de patatas", ["4 patatas, 1 cebolla", "5 huevos, sal", "Fuego lento 15 min",
                                          "Vuelta con un plato"], (252, 240, 214), (196, 98, 45))}, {}),
    ("@nomad_notes_demo", [
        "My carry-on only packing list for 10 days, tested on 6 trips 🧵",
        "Clothes: 4 tops, 2 bottoms, 1 warm layer, 1 rain jacket. Everything matches everything.",
        "The small stuff that saves trips: universal adapter, foldable tote, spare phone cable, toothbrush and a tiny first-aid kit.",
        "Roll, don't fold. Packing cubes make the bag twice as easy to live out of."],
     {0: ("card", "10-day carry-on list", ["4 tops, 2 bottoms, 1 warm layer", "Rain jacket and comfy shoes",
                                            "Universal adapter, spare cable", "Toothbrush and small first-aid kit"],
          (232, 240, 248), (59, 111, 212))}, {}),
    ("@nomad_notes_demo", ["Flight prices are usually lowest on Tuesdays and Wednesdays, and booking 6-8 weeks ahead beats "
                           "last-minute deals for most short-haul routes."], {}, {}),
    ("@tokyo_walks_demo", [("东京三日游攻略：第一天浅草寺和隅田川，第二天明治神宫和涩谷，第三天筑地场外市场和银座。",
                            "Tokyo 3-day itinerary: day 1 Senso-ji and the Sumida River, day 2 Meiji Shrine and Shibuya, "
                            "day 3 Tsukiji outer market and Ginza.", "zh")],
     {0: ("scene", (255, 214, 220), (120, 160, 110), (255, 245, 245))}, {}),
    ("@strong_basics_demo", [
        "A beginner strength plan: 3 days a week, 45 minutes 🧵",
        "Day A: squat, push-up, row. Day B: deadlift, overhead press, plank. Alternate A and B.",
        "3 sets of 8-10 reps. Add a little weight when the last set feels easy. Rest 2 minutes between sets."],
     {0: ("card", "Beginner plan: 3 days/week", ["Day A: squat, push-up, row", "Day B: deadlift, press, plank",
                                                  "3 sets of 8-10 reps", "Rest 2 minutes between sets"],
          (238, 244, 236), (70, 130, 70))}, {}),
    ("@strong_basics_demo", ["Sleep is the most underrated recovery tool. 7-9 hours does more for your progress than any "
                             "supplement."], {}, {}),
    ("@sehat_tips_demo", [("रोज़ 30 मिनट टहलना दिल के लिए अच्छा है और नींद भी बेहतर होती है।",
                           "Walking 30 minutes a day is good for the heart and improves sleep too.", "hi")], {}, {}),
    ("@money_simple_demo", [
        "Index funds explained in 4 tweets 🧵",
        "An index fund buys every company in a market index, so you own a small slice of all of them.",
        "Low fees matter: over 30 years, a 1% fee can cost you about a quarter of your final pot.",
        "Invest regularly, ignore the noise, and check in once a year. Boring is the point."],
     {1: ("chart", "Average yearly fees", [1, 0.2], ["Active fund", "Index fund"])}, {}),
    ("@money_simple_demo", ["The 50/30/20 budget: 50% needs, 30% wants, 20% saving and paying off debt. "
                            "A simple starting point, not a rule."],
     {0: ("card", "The 50/30/20 budget", ["50% needs: rent, bills, food", "30% wants: eating out, hobbies",
                                          "20% savings and debt"], (244, 238, 250), (110, 80, 170))}, {}),
    ("@dev_digest_demo", ["Python tip: use pathlib instead of os.path. Path('data') / 'notes.txt' reads better and "
                          "works on every OS."],
     {0: ("card", "pathlib, not os.path", ["from pathlib import Path", "p = Path('data') / 'notes.txt'",
                                           "p.read_text(encoding='utf-8')"], (238, 240, 244), (40, 40, 60))}, {}),
    ("@dev_digest_demo", [
        "How I keep notes: a simple second-brain setup 🧵",
        "Everything goes into one inbox first. Once a week I sort it into projects, areas and an archive.",
        "Bookmarks get the same treatment: save freely, then search when you need them. That's half of why I built my own search."],
     {}, {}),
    ("@dev_digest_demo", ["Watch: building a small bookshelf in 60 seconds, from flat-pack to finished."],
     {0: ("video", (220, 228, 236), (150, 110, 80))}, {}),
    ("@garden_notes_demo", [
        "Tomatoes: 6 mistakes to avoid this season 🧵",
        "1. Planting too early. Wait until nights stay above 10°C.",
        "2. Watering the leaves. Water the soil, in the morning.",
        "3. Skipping support. Stake or cage them when you plant, not later."],
     {0: ("card", "Soil pH guide for tomatoes", ["Ideal pH: 6.2 to 6.8", "Below 6: add garden lime",
                                                  "Above 7: add compost or sulphur", "Test every spring"],
          (240, 236, 226), (120, 90, 50))}, {}),
    ("@garden_notes_demo", ["Composting at home without the smell: balance greens and browns about 1:2, keep it as damp "
                            "as a wrung-out sponge, and turn it every week."],
     {0: ("scene", (205, 225, 240), (90, 140, 80))}, {}),
    ("@cocina_facil_demo", [("Cómo cultivar albahaca en maceta: mucho sol, riego cuando la tierra esté seca y corta las "
                             "flores para que siga creciendo.",
                             "How to grow basil in a pot: lots of sun, water when the soil is dry, and pinch off the "
                             "flowers so it keeps growing.", "es")], {}, {}),
    ("@focus_daily_demo", ["The 2-minute rule: if a task takes less than two minutes, do it now. It keeps small things "
                           "from piling up."], {}, {}),
    ("@focus_daily_demo", [
        "Deep work, simply: 3 habits that changed my week 🧵",
        "Block 90 minutes every morning with notifications off.",
        "Write tomorrow's top 3 tasks before you finish today.",
        "Want the full system? My productivity course is half price this week: https://example.com/course"],
     {}, {}),
    ("@nomad_notes_demo", ["Travel insurance tip: check it covers cancellations and medical costs abroad, not just lost "
                           "luggage. Read the excess before you buy."], {}, {}),
    ("@kitchen_lab_demo", ["Meal prep in an hour: roast a tray of vegetables, cook a pot of grains, make one sauce. "
                           "Mix and match all week."],
     {0: ("scene", (245, 236, 210), (170, 120, 60))}, {}),
    ("@strong_basics_demo", ["Mobility in 10 minutes a day: hip openers, thoracic rotations and calf stretches before "
                             "your workout."], {}, {}),
    ("@money_simple_demo", ["Emergency fund first: aim for 3-6 months of essential spending in an easy-access account "
                            "before you invest."], {}, {}),
    ("@dev_digest_demo", ["Keyboard shortcut of the week: Ctrl+Shift+T reopens the last closed browser tab."], {}, {}),
    ("@garden_notes_demo", ["Balcony gardening: start with herbs and salad leaves. They grow fast and forgive mistakes."],
     {0: ("scene", (220, 236, 214), (110, 160, 90))}, {}),
    ("@focus_daily_demo", ["Single-tasking beats multitasking: one tab, one task, one timer."], {}, {}),
    ("@tokyo_walks_demo", ["Tokyo on a budget: buy a Suica card, eat at standing sushi bars, and visit free gardens "
                           "early in the morning."], {}, {}),
    ("@kitchen_lab_demo", ["Knife skills: keep the tip on the board and rock the blade. Curl your fingers on the "
                           "guiding hand."], {}, {}),
]


def build_raw(media_dir: Path) -> list[dict]:
    media_dir.mkdir(parents=True, exist_ok=True)
    start = datetime(2026, 10, 28, 9, 0, tzinfo=timezone.utc)
    items, tid = [], 1990000000000000000
    for n, (author, tweets, imgs, _extra) in enumerate(POSTS):
        handle = author[1:]
        when = start - timedelta(days=n * 3 + (n % 4), hours=n * 5)
        tws = []
        for k, t in enumerate(tweets):
            tid += 1
            text, en, lang = (t if isinstance(t, tuple) else (t, None, None))
            tw = {"id": str(tid), "url": f"https://x.com/{handle}/status/{tid}",
                  "created": (when + timedelta(minutes=k)).isoformat().replace("+00:00", "Z"), "text": text, "media": []}
            if en:
                tw["text_en"], tw["lang_src"] = en, lang
            if k in imgs:
                spec = imgs[k]
                fname = f"{tid}_0.jpg"
                kind = spec[0]
                if kind == "card":
                    card(media_dir / fname, spec[1], spec[2], *spec[3:])
                elif kind == "chart":
                    chart(media_dir / fname, spec[1], [int(v * 100) if v < 1 else v for v in spec[2]], spec[3])
                elif kind in ("scene", "video"):
                    scene(media_dir / fname, *spec[1:])
                m = {"type": "video" if kind == "video" else "photo",
                     "image": f"https://pbs.twimg.com/media/demo{tid}.jpg"}
                if kind == "video":
                    m["video"] = f"https://video.twimg.com/demo/{tid}.mp4"
                tw["media"].append(m)
            tws.append(tw)
        first = tws[0]
        items.append({"url": first["url"], "id": first["id"], "author": author, "author_name": AUTHORS[author],
                      "created": first["created"], "thread_length": len(tws), "tweets": tws})
    # a quote post: quoting the index-funds thread
    q = next(i for i in items if i["author"] == "@money_simple_demo" and i["thread_length"] > 1)
    tid += 1
    items.insert(3, {"url": f"https://x.com/focus_daily_demo/status/{tid}", "id": str(tid), "author": "@focus_daily_demo",
                     "author_name": AUTHORS["@focus_daily_demo"], "created": "2026-10-30T08:15:00Z", "thread_length": 1,
                     "tweets": [{"id": str(tid), "url": f"https://x.com/focus_daily_demo/status/{tid}",
                                 "created": "2026-10-30T08:15:00Z",
                                 "text": "Bookmarking this for the new year. Simple and sensible.", "media": []}],
                     "quoted": {"id": q["id"], "url": q["url"], "created": q["created"], "text": q["tweets"][0]["text"],
                                "media": []}})
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--models", default=str(REPO / "data" / "models"))
    a = ap.parse_args()
    root = Path(a.root).resolve()
    (root / "export").mkdir(parents=True, exist_ok=True)
    models = Path(a.models).resolve().as_posix()
    cfg = (REPO / "config.example.toml").read_text(encoding="utf-8").replace('cache_dir = "data/models"',
                                                                             f'cache_dir = "{models}"')
    cfg = cfg.replace('[rerank]\n', f'[rerank]\ncache_dir = "{models}"\n', 1)
    (root / "config.toml").write_text(cfg, encoding="utf-8")
    items = build_raw(root / "export" / "media")
    (root / "export" / "raw_demo.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")

    from hindsight import config, db, ocr, vectors
    from hindsight.finalise import finalise
    from hindsight.ingest import ingest_file
    from hindsight.runtime import Runtime
    finalise(root / "export", download_media=False, log=lambda *_: None)
    s = config.load(root)
    rt = Runtime(s)
    with db.connection(s.db_path) as conn:
        print("ingest:", ingest_file(conn, s.export_file))
        eng = ocr.create(s.ocr)
        print("image text:", ocr.run(conn, eng, s.media_dir))
        print("embeddings:", vectors.embed_missing(conn, rt.embedder))
    (root / "data" / "x-profile").mkdir(parents=True, exist_ok=True)
    (root / "data" / "x-profile" / ".hindsight-connected").write_text("demo", encoding="utf-8")
    print("demo collection ready:", len(items), "bookmarks in", root)


if __name__ == "__main__":
    main()
