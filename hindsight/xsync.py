"""Sync bookmarks from X inside the app.

How it works (no password ever passes through this app):
  1. "Connect X account" opens a real browser window (Chrome/Edge, driven by Playwright) with its own
     profile in data/x-profile. You sign in to X yourself in that window, including any 2FA. The login
     stays in that profile, like any browser.
  2. A sync reopens that profile, loads x.com, runs scripts/export_inpage.js (threads, media, English
     translations), reads the result straight from the page, then runs finalise -> ingest -> embed.
     - "Get new bookmarks" (mode new): only bookmarks not already saved; the listing stops once it reaches
       ones you have. Saved as export/raw_new_<time>.json and merged; nothing is removed.
     - "Full sync" (mode full): the complete list. Bookmarks you removed on X are deleted from the app,
       but only after the whole sync succeeds; on any failure the old bookmarks stay.

Jobs run in a background thread; the web UI polls job() for progress.
"""
from __future__ import annotations

import json
import shutil
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

from hindsight import config, db, vectors
from hindsight.finalise import finalise, raw_parts
from hindsight.ingest import ingest_file

LOGIN_TIMEOUT = 600          # seconds to wait for you to sign in
EXPORT_TIMEOUT = 6 * 3600    # a few thousand bookmarks can take hours at X-friendly speed

_lock = threading.Lock()
_stop = threading.Event()
_job: dict = {"state": "idle", "kind": None, "step": "", "log": [], "started": None, "finished": None, "result": None,
              "phase": None, "stopping": False}
INCOMPLETE_KEY = "sync_incomplete"   # ids saved by a Get new bookmarks that was stopped early (see _known_for_new)


def request_stop() -> tuple[bool, str]:
    """Stop a running sync early. Bookmarks finished so far are saved end to end (images, search, meaning
    search, image text); a stopped Full sync removes nothing. Only possible while bookmarks are being
    exported; once saving has started it finishes by itself (seconds to a few minutes)."""
    with _lock:
        if _job["state"] != "running" or not (_job["kind"] or "").startswith("sync"):
            return False, "No sync is running."
        if _job.get("phase") == "save":
            return False, "Saving has already started; it will finish shortly."
        _stop.set()
        _job["stopping"] = True
    _log("Stop requested: finishing the bookmark in progress, then saving everything done so far …")
    return True, "Stopping"


def job() -> dict:
    with _lock:
        return {**_job, "log": list(_job["log"][-60:])}


def _set(**kw) -> None:
    with _lock:
        _job.update(kw)


def _log(msg: str) -> None:
    with _lock:
        _job["log"].append(f"{datetime.now():%H:%M:%S}  {msg}")
        _job["step"] = msg


def playwright_status() -> tuple[bool, str]:
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return False, "Playwright isn't installed. Run: py -m pip install playwright"
    return True, "ok"


def profile_dir(s: config.Settings) -> Path:
    return s.root / "data" / "x-profile"


def is_connected(s: config.Settings) -> bool:
    """A profile exists that has signed in before (we record this after a successful login)."""
    return (profile_dir(s) / ".hindsight-connected").exists()


def _launch(p, s: config.Settings, headless: bool):
    browser = s.x.get("browser", "chrome")
    kwargs = dict(user_data_dir=str(profile_dir(s)), headless=headless, viewport={"width": 1280, "height": 900},
                  args=["--disable-blink-features=AutomationControlled"])
    if browser in ("chrome", "msedge"):
        kwargs["channel"] = browser
    return p.chromium.launch_persistent_context(**kwargs)


def _logged_in(ctx) -> bool:
    return any(c["name"] == "auth_token" and "x.com" in c["domain"] for c in ctx.cookies())


def _start(kind: str, target, *args) -> bool:
    with _lock:
        if _job["state"] == "running":
            return False
        _job.update(state="running", kind=kind, step="starting", log=[], started=datetime.now().isoformat(timespec="seconds"),
                    finished=None, result=None, phase=None, stopping=False)
        _stop.clear()

    def run():
        try:
            result = target(*args)
            _set(state="done", result=result, finished=datetime.now().isoformat(timespec="seconds"))
        except Exception as e:  # report any failure to the UI
            _log(f"Failed: {e}")
            _set(state="error", result={"error": str(e), "trace": traceback.format_exc()[-1500:]},
                 finished=datetime.now().isoformat(timespec="seconds"))
    threading.Thread(target=run, daemon=True).start()
    return True


# ---------------------------------------------------------------- connect
def _connect(s: config.Settings) -> dict:
    from playwright.sync_api import sync_playwright
    profile_dir(s).mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        ctx = _launch(p, s, headless=False)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://x.com/i/flow/login" if not _logged_in(ctx) else "https://x.com/home")
        _log("A browser window has opened. Sign in to X there (the app never sees your password).")
        deadline = time.monotonic() + LOGIN_TIMEOUT
        while not _logged_in(ctx):
            if time.monotonic() > deadline:
                ctx.close()
                raise TimeoutError("Timed out waiting for sign-in (10 minutes). Try Connect again.")
            page.wait_for_timeout(2000)
        (profile_dir(s) / ".hindsight-connected").write_text(datetime.now().isoformat(), encoding="utf-8")
        _log("Signed in. The window closes by itself in a moment.")
        page.wait_for_timeout(2000)
        ctx.close()
    return {"connected": True}


def start_connect(s: config.Settings) -> tuple[bool, str]:
    ok, why = playwright_status()
    if not ok:
        return False, why
    return (True, "started") if _start("connect", _connect, s) else (False, "Another sync job is already running.")


def disconnect(s: config.Settings) -> None:
    """Forget the X login by deleting the app's browser profile."""
    if job()["state"] == "running":
        raise RuntimeError("Wait for the running job to finish first.")
    shutil.rmtree(profile_dir(s), ignore_errors=True)


# ---------------------------------------------------------------- sync
MODES = ("new", "full")
MIN_FULL_SHARE = 0.5     # a full sync that finds under half your saved bookmarks is treated as a failed listing
PENDING = "full_pending.json"


def last_sync(conn) -> dict | None:
    raw = db.get_meta(conn, "last_sync")
    try:
        return json.loads(raw) if raw else None
    except json.JSONDecodeError:
        return None


def _record(conn, mode: str, **counts) -> dict:
    info = {"at": datetime.now().isoformat(timespec="seconds"), "mode": mode, **counts}
    with conn:
        db.set_meta(conn, "last_sync", json.dumps(info))
    return info


def _export(s: config.Settings, mode: str, known: list[str]) -> tuple[list[dict], bool]:
    """Run export_inpage.js in the app's browser profile. Returns (exported items, stopped early)."""
    from playwright.sync_api import sync_playwright
    script = (s.root / "scripts" / "export_inpage.js").read_text(encoding="utf-8")
    limit = int(s.x.get("limit", 0) or 0) if mode == "new" else 0     # a full sync always lists everything
    with sync_playwright() as p:
        ctx = _launch(p, s, headless=bool(s.x.get("headless", False)))
        try:
            if not _logged_in(ctx):
                raise RuntimeError("Not signed in to X. Use 'Connect X account' first.")
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            _log("Opening x.com …")
            page.goto("https://x.com/home", wait_until="domcontentloaded")
            page.wait_for_timeout(4000)
            page.evaluate("([m, k]) => { window.__HINDSIGHT_MODE = m; window.__HINDSIGHT_KNOWN = k; }", [mode, known])
            if limit:
                page.evaluate(f"window.__HINDSIGHT_LIMIT = {limit}")
            if not s.x.get("translate", True):
                page.evaluate("window.__HINDSIGHT_NO_TRANSLATE = true")
            # Start the export and return at once: the script runs in the page while we poll its progress
            # and can pass on a Stop. (`;0` makes sure Playwright never waits for the export to finish.)
            page.evaluate(script + "\n;0")
            _log("Export running in the browser window (please leave it open). Stop sync keeps what's done.")
            deadline = time.monotonic() + EXPORT_TIMEOUT
            last = ""
            told = False
            try:
                while True:
                    if _stop.is_set() and not told:
                        page.evaluate("window.__HINDSIGHT_STOP = true")      # the script finishes with what it has
                        told = True
                    st = page.evaluate("({status: window.__hindsight?.status, err: window.__hindsight?.err})")
                    if st["status"] != last:
                        _log(f"X: {st['status']}")
                        last = st["status"]
                    if st["err"]:
                        raise RuntimeError(f"export script error: {st['err'][:300]}")
                    if (st["status"] or "").startswith("done"):
                        break
                    if time.monotonic() > deadline:
                        raise TimeoutError("export took too long")
                    page.wait_for_timeout(1000 if told else 3000)
                data = page.evaluate("window.__hindsight.json")
                stopped = bool(page.evaluate("!!window.__hindsight.stopped"))
            except Exception as e:
                if "closed" in str(e).lower():
                    raise RuntimeError("The X browser window was closed, so the sync ended before anything was "
                                       "saved. Use Stop sync instead to keep what's done. Bookmarks already worked "
                                       "through are remembered, so the next sync is quicker.") from None
                raise
        finally:
            try:
                ctx.close()
            except Exception:
                pass                       # already closed by the user
    return json.loads(data), stopped


def _read_images_later(s: config.Settings, runtime) -> None:
    """After the sync is finished (bookmarks searchable, meaning search built), read the text in any new
    images as a separate background job (Status → Image text), which embeds that text when it's done.
    On a first sync that's every image, so it runs for hours without holding up the sync."""
    from hindsight import ocr
    if not s.ocr.get("after_sync", True) or not ocr.status()[0] or s.ocr.get("provider", "none") == "none":
        return
    if ocr.job()["state"] == "running":
        _log("Image text is already being read; images from this sync will be read on its next run "
             "(Status → Image text).")
        return
    with db.connection(s.db_path) as conn:
        try:
            n = len(ocr.pending(conn, ocr.create(s.ocr)))
        except ocr.OcrError as e:
            _log(f"Image text skipped: {e}")
            return
    if n:
        ok, why = ocr.start(s, runtime)
        _log(f"Reading text in {n} new image(s) in the background (progress on the Status page)." if ok
             else f"Image text not started: {why}")


def _embed(conn, runtime):
    if runtime is not None and runtime.embedder is not None and runtime.embedder_status(refresh=True)[0]:
        _log("Embedding new text …")
        emb = vectors.embed_missing(conn, runtime.embedder)
        _log(f"Embedded {emb['embedded']} chunk(s).")
        return emb
    return None


def apply_new(s: config.Settings, items: list[dict], runtime=None, mode: str = "new", stopped: bool = False) -> dict:
    """Add exported bookmarks without removing anything: saved as their own raw file and merged with
    everything else. Used by Get new bookmarks, and by any sync stopped early (a stopped Full sync
    must not remove anything, because its list is incomplete)."""
    export_dir = s.export_file.parent
    with db.connection(s.db_path) as conn:
        if not items:
            _log("Stopped before any bookmark was finished; nothing to save." if stopped else "No new bookmarks.")
            return {"exported": 0, "ingest": None, "stopped": stopped,
                    "last_sync": _record(conn, mode, added=0, removed=0, stopped=stopped)}
    out = export_dir / f"raw_new_{datetime.now():%Y%m%d-%H%M%S}.json"
    out.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    _log(f"Saved {len(items)} bookmark(s) to {out.name}. Downloading media …")
    fin = finalise(export_dir, log=_log)
    _log("Updating the search index …")
    with db.connection(s.db_path) as conn:
        ing = ingest_file(conn, s.export_file)
        _log(f"Ingest: {ing['added']} added, {ing['updated']} updated.")
        emb = _embed(conn, runtime)
        info = _record(conn, mode, added=ing["added"], removed=0, stopped=stopped)
    return {"exported": len(items), "finalise": fin, "ingest": ing, "embeddings": emb, "last_sync": info,
            "stopped": stopped}


def _incomplete(conn) -> set[str]:
    raw = db.get_meta(conn, INCOMPLETE_KEY)
    try:
        return set(json.loads(raw)) if raw else set()
    except json.JSONDecodeError:
        return set()


def _set_incomplete(conn, ids: set[str]) -> None:
    with conn:
        db.set_meta(conn, INCOMPLETE_KEY, json.dumps(sorted(ids)))


def known_for_new(conn, export_dir: Path) -> list[str]:
    """Bookmarks a Get new bookmarks run treats as already saved. It stops listing after 5 of these in a
    row, so bookmarks saved by a run that was stopped early are left out: otherwise the next run would
    meet them first and stop before reaching the newer ones the stopped run never got to."""
    from hindsight.delete import deleted_ids
    have = [r[0] for r in conn.execute("SELECT id FROM bookmarks")]
    skip = _incomplete(conn)
    known = [i for i in have if i not in skip]
    return known + sorted(deleted_ids(export_dir) - set(have))    # deleted in the app: don't fetch again


def apply_full(s: config.Settings, items: list[dict], runtime=None) -> dict:
    """Replace everything with a complete export and drop un-bookmarked items.

    Nothing is removed unless every step succeeds: old raw files and bookmarks.json are backed up first,
    the export is checked against what you already have, and the database prune runs in one transaction.
    If anything fails, bookmarks.json is restored and the old raw files stay where they are.
    """
    export_dir = s.export_file.parent
    with db.connection(s.db_path) as conn:
        have = conn.execute("SELECT COUNT(*) FROM bookmarks").fetchone()[0]
    if not items:
        raise RuntimeError("The full sync found no bookmarks, so nothing was changed.")
    if have and len(items) < have * MIN_FULL_SHARE:
        raise RuntimeError(f"The full sync listed only {len(items)} of your {have} saved bookmarks, which looks like "
                           "X stopped the listing early. Nothing was removed; try again later.")
    backup = export_dir / "backup" / datetime.now().strftime("%Y%m%d-%H%M%S")
    backup.mkdir(parents=True, exist_ok=True)
    old_parts = raw_parts(export_dir)
    for f in old_parts + [s.export_file]:
        if f.exists():
            shutil.copy2(f, backup / f.name)
    pending = export_dir / PENDING
    pending.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    _log(f"Exported {len(items)} bookmarks (previous files backed up to {backup.relative_to(export_dir)}). "
         "Downloading media …")
    try:
        fin = finalise(export_dir, log=_log, parts=[pending])
        _log("Updating the search index and removing un-bookmarked items …")
        with db.connection(s.db_path) as conn:
            ing = ingest_file(conn, s.export_file, prune=True, skip_deleted=False)
    except Exception:
        if (backup / s.export_file.name).exists():
            shutil.copy2(backup / s.export_file.name, s.export_file)
        pending.unlink(missing_ok=True)
        _log("Full sync failed; your existing bookmarks were kept.")
        raise
    # success: the fresh export becomes the only raw file (older ones are in the backup folder)
    for f in old_parts:
        f.unlink(missing_ok=True)
    pending.replace(export_dir / "raw_sync.json")
    from hindsight.delete import clear_deleted
    clear_deleted(export_dir)          # a Full sync restores bookmarks deleted in the app (if still on X)
    _log(f"Ingest: {ing['added']} added, {ing['updated']} updated, {ing['removed']} removed.")
    with db.connection(s.db_path) as conn:
        emb = _embed(conn, runtime)
        info = _record(conn, "full", added=ing["added"], removed=ing["removed"])
    return {"exported": len(items), "finalise": fin, "ingest": ing, "embeddings": emb, "last_sync": info,
            "backup": str(backup)}


def _sync(s: config.Settings, runtime, mode: str) -> dict:
    known = []
    if mode == "new":
        with db.connection(s.db_path) as conn:
            known = known_for_new(conn, s.export_file.parent)
    _set(phase="export")
    items, stopped = _export(s, mode, known)
    _set(phase="save")
    if stopped:
        # keep everything finished so far, end to end; a stopped Full sync removes nothing
        result = apply_new(s, items, runtime, mode=mode, stopped=True)
        with db.connection(s.db_path) as conn:
            if mode == "new":
                _set_incomplete(conn, _incomplete(conn) | {str(it["id"]) for it in items})
        _log(f"Sync stopped early: {len(items)} bookmark(s) saved." +
             (" Nothing was removed; run Full sync again to finish." if mode == "full" else
              " The next Get new bookmarks carries on from where this one stopped."))
    else:
        result = (apply_new if mode == "new" else apply_full)(s, items, runtime)
        with db.connection(s.db_path) as conn:
            _set_incomplete(conn, set())        # a complete run has caught up
        _log("Sync finished.")
    _read_images_later(s, runtime)
    return result


def start_sync(s: config.Settings, runtime, mode: str = "new") -> tuple[bool, str]:
    if mode not in MODES:
        return False, f"Unknown sync mode {mode!r}."
    ok, why = playwright_status()
    if not ok:
        return False, why
    if not is_connected(s):
        return False, "Connect your X account first."
    started = _start(f"sync-{mode}", _sync, s, runtime, mode)
    return (True, "started") if started else (False, "Another sync job is already running.")
