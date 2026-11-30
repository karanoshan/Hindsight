"""Turn raw export parts into export/bookmarks.json: merge parts, attach English translations,
rebuild the combined text and download media.

Translations: tweets in other languages get `text_en` (X's own translation). They come from the
export script (raw data) and/or export/translations.json; the two are merged and the file is kept
up to date, so translations survive later re-exports.
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

TRANSLATIONS = "translations.json"


def download(url: str, dest: Path, log=print) -> bool:
    if dest.exists():
        return True
    tries = [url + "?name=orig", url] if "pbs.twimg.com/media/" in url else [url]
    for u in tries:
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
            dest.write_bytes(urllib.request.urlopen(req, timeout=60).read())
            return True
        except Exception:
            pass
    log(f"  ! could not download {url}")
    return False


def load_translations(export_dir: Path) -> dict:
    p = export_dir / TRANSLATIONS
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _apply_translation(t: dict, tr: dict) -> int:
    """Set t['text_en'] from raw data or the translations file; return 1 if the tweet has one."""
    if t.get("text_en"):
        tr.setdefault(str(t["id"]), {"text": t["text_en"], "from": t.get("lang_src", "")})
        return 1
    hit = tr.get(str(t.get("id")))
    if hit and hit.get("text") and hit["text"].strip() != (t.get("text") or "").strip():
        t["text_en"] = hit["text"]
        t["lang_src"] = hit.get("from", "")
        return 1
    return 0


def combined_text(tweets: list[dict], quoted: dict | None, english: bool = False) -> str:
    key = (lambda t: t.get("text_en") or t.get("text", "")) if english else (lambda t: t.get("text", ""))
    parts = [(f"{n}/ " if len(tweets) > 1 else "") + key(t) for n, t in enumerate(tweets, 1)]
    if quoted:
        parts.append(f"[Quoting {quoted['url'].split('/')[3]}]: {key(quoted)}")
    return "\n\n".join(parts)


def raw_parts(export_dir: Path) -> list[Path]:
    """Raw export files, newest first, so a fresh sync's data (and bookmark order) wins over older ones."""
    return sorted(Path(export_dir).glob("raw_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)


def finalise(export_dir: Path, videos: bool = False, download_media: bool = True, log=print,
             parts: list[Path] | None = None) -> dict:
    """parts: merge only these files (in this order) instead of every raw_*.json; used by a full sync,
    whose fresh export replaces everything older."""
    export_dir = Path(export_dir)
    media_dir = export_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    items, seen = [], set()
    for part in (parts if parts is not None else raw_parts(export_dir)):
        for it in json.loads(part.read_text(encoding="utf-8")):
            if it["id"] not in seen:
                seen.add(it["id"])
                items.append(it)

    tr = load_translations(export_dir)
    n_files = failed = translated = 0
    for it in items:
        tws = it["tweets"]
        q = it.get("quoted")
        translated += sum(_apply_translation(t, tr) for t in tws + ([q] if q else []))
        it["text"] = combined_text(tws, q)
        if any(t.get("text_en") for t in tws + ([q] if q else [])):
            it["text_en"] = combined_text(tws, q, english=True)
        else:
            it.pop("text_en", None)

        it["images"] = []
        for t in tws + ([q] if q else []):
            for k, m in enumerate(t["media"]):
                ext = m["image"].rsplit(".", 1)[-1]
                dest = media_dir / f"{t['id']}_{k}.{ext}"
                ok = download(m["image"], dest, log) if download_media else dest.exists()
                entry = {"tweet": t["id"], "type": m["type"], "file": f"media/{dest.name}", "url": m["image"]}
                if "video" in m:
                    entry["video_url"] = m["video"]
                    if videos:
                        vdest = media_dir / f"{t['id']}_{k}.mp4"
                        if download(m["video"], vdest, log):
                            entry["video_file"] = f"media/{vdest.name}"
                            n_files += 1
                it["images"].append(entry)
                n_files += ok
                failed += not ok

    (export_dir / "bookmarks.json").write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    (export_dir / TRANSLATIONS).write_text(json.dumps(tr, indent=1, ensure_ascii=False), encoding="utf-8")
    stats = {"bookmarks": len(items), "chains": sum(i["thread_length"] > 1 for i in items),
             "media_files": n_files, "media_failed": failed, "translated_tweets": translated}
    log(f"{stats['bookmarks']} bookmarks, {stats['chains']} chains, {translated} translated tweets, "
        f"{n_files} media files saved, {failed} failed -> {export_dir}")
    return stats
