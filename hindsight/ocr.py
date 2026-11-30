"""Image text (OCR): read the text inside your bookmarks' images, locally, and make it searchable.

Engine: RapidOCR with PaddleOCR's PP-OCRv5 models (ONNX, CPU; ~20 MB of models). The default 'ch'
recognition model reads Chinese, English and Japanese; [ocr] lang_models maps other bookmark languages
to their PP-OCRv5 model (default: Hindi -> devanagari, Korean -> korean, Spanish -> latin). See README
"Image text" for adding languages.

How it fits in:
  - results are cached per image file + engine in `ocr_cache`, and copied to export/image_text.json so
    they survive a database rebuild and move with your export; re-ingests and syncs never redo work;
  - each bookmark's image text becomes extra search chunks (chunks.kind = 'image', prefixed
    "[Image text]") in keyword search and, after embedding, meaning search; Ask sends it with the source;
  - the bookmark page shows it under each image (media.ocr_text).
Running it is a background job (Status page, or `py -m hindsight ocr`); the model is loaded only while it runs.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from hindsight.chunk import TARGET

IMAGE_PREFIX = "[Image text]"
MIN_SCORE = 0.5            # drop low-confidence lines (noise from photos)
MIN_CHARS = 3              # ignore images whose text is shorter than this (stray letters)
CACHE_FILE = "image_text.json"   # in the export folder, next to translations.json
SAVE_EVERY = 25            # images between saves of CACHE_FILE during a run
# bookmark language -> PP-OCRv5 recognition model; everything else uses 'ch' (Chinese + English + Japanese).
# Override with [ocr] lang_models = "hi:devanagari,ko:korean,es:latin" (README: adding languages).
DEFAULT_LANG_MODELS = "hi:devanagari,ko:korean,es:latin"
# PP-OCRv5 recognition models RapidOCR offers ('arabic' also needs: py -m pip install "rapidocr[rtl]")
KNOWN_MODELS = ("ch", "en", "latin", "cyrillic", "eslav", "devanagari", "arabic", "korean", "japan", "chinese_cht",
                "ta", "te", "ka", "th", "el")


def parse_lang_models(spec: str | None) -> dict[str, str]:
    """'hi:devanagari, ko:korean' -> {'hi': 'devanagari', 'ko': 'korean'}. Raises OcrError on a bad entry."""
    out = {}
    for part in (spec if spec is not None else DEFAULT_LANG_MODELS).split(","):
        part = part.strip()
        if not part:
            continue
        lang, _, model = part.partition(":")
        lang, model = lang.strip().lower(), model.strip().lower()
        if not lang or model not in KNOWN_MODELS:
            raise OcrError(f"'{part}': use language:model, with a model from {', '.join(KNOWN_MODELS)}")
        out[lang] = model
    return out


class OcrError(RuntimeError):
    pass


def status() -> tuple[bool, str]:
    try:
        import rapidocr  # noqa: F401
    except ImportError:
        return False, "RapidOCR isn't installed (py -m pip install rapidocr)."
    return True, "ok"


class RapidOcr:
    name = "rapidocr"

    def __init__(self, cfg: dict):
        self.model_type = cfg.get("model_type") if cfg.get("model_type") in ("mobile", "server") else "mobile"
        self.threads = max(1, int(cfg.get("threads") or 2))
        self.lang_models = parse_lang_models(cfg.get("lang_models"))
        self._engines: dict[str, object] = {}
        self._lock = threading.Lock()

    def engine_key(self, lang_model: str) -> str:
        return f"rapidocr:PP-OCRv5-{self.model_type}:{lang_model}"

    def describe(self) -> str:
        return f"RapidOCR · PP-OCRv5 {self.model_type} · {self.threads} thread{'s' if self.threads > 1 else ''}"

    def _get(self, lang_model: str):
        with self._lock:
            if lang_model not in self._engines:
                try:
                    from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
                    self._engines[lang_model] = RapidOCR(params={
                        "Det.ocr_version": OCRVersion.PPOCRV5, "Rec.ocr_version": OCRVersion.PPOCRV5,
                        "Det.model_type": ModelType(self.model_type), "Rec.model_type": ModelType(self.model_type),
                        "Rec.lang_type": LangRec(lang_model),
                        "EngineConfig.onnxruntime.intra_op_num_threads": self.threads,
                        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                        "Global.log_level": "warning",
                    })
                except Exception as e:
                    raise OcrError(f"could not load RapidOCR ({lang_model}): {e}") from None
            return self._engines[lang_model]

    def read(self, path: Path, lang_model: str = "ch") -> str:
        try:
            out = self._get(lang_model)(str(path))
        except OcrError:
            raise
        except Exception as e:
            raise OcrError(f"{path.name}: {e}") from None
        lines = [t.strip() for t, s in zip(out.txts or (), out.scores or ()) if t and t.strip() and s >= MIN_SCORE]
        text = "\n".join(lines)
        return text if len(text.replace("\n", "")) >= MIN_CHARS else ""

    def close(self) -> None:
        with self._lock:
            self._engines.clear()       # frees the models; loaded again on the next run


ENGINES = {"rapidocr": RapidOcr}


def create(cfg: dict | None):
    name = (cfg or {}).get("provider", "none") or "none"
    if name == "none":
        return None
    if name not in ENGINES:
        raise OcrError(f"Unknown OCR provider '{name}'. Options: none, {', '.join(ENGINES)}.")
    return ENGINES[name](cfg or {})


def lang_model(lang: str | None, mapping: dict[str, str] | None = None) -> str:
    return (mapping if mapping is not None else parse_lang_models(None)).get(lang or "", "ch")


# ---------------------------------------------------------------- export/image_text.json
def save_cache_file(conn, export_dir: Path) -> int:
    """Write every cached result to export/image_text.json (atomically). Returns the number of entries."""
    rows = [{"file": r[0], "engine": r[1], "text": r[2], "created": r[3]}
            for r in conn.execute("SELECT file, engine, text, created FROM ocr_cache ORDER BY file, engine")]
    path = Path(export_dir) / CACHE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=0), encoding="utf-8")
    tmp.replace(path)
    return len(rows)


def load_cache_file(conn, export_dir: Path) -> int:
    """Add results from export/image_text.json that the database doesn't have (e.g. after a rebuild).
    Returns how many were added."""
    path = Path(export_dir) / CACHE_FILE
    if not path.exists():
        return 0
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    with conn:
        before = conn.total_changes
        conn.executemany("INSERT OR IGNORE INTO ocr_cache (file, engine, text, created) VALUES (?,?,?,?)",
                         [(r["file"], r["engine"], r.get("text") or "", r.get("created") or "")
                          for r in rows if isinstance(r, dict) and r.get("file") and r.get("engine")])
        return conn.total_changes - before


# ---------------------------------------------------------------- cache -> media + chunks
def cached_text(conn, file: str, engine) -> str | None:
    r = conn.execute("SELECT text FROM ocr_cache WHERE file = ? AND engine LIKE ? ORDER BY created DESC LIMIT 1",
                     (file, f"{engine}%")).fetchone()
    return r[0] if r else None


def _split(text: str, size: int = TARGET) -> list[str]:
    parts, cur = [], ""
    for line in text.split("\n"):
        if cur and len(cur) + len(line) + 1 > size:
            parts.append(cur)
            cur = ""
        cur = f"{cur}\n{line}" if cur else line
    if cur:
        parts.append(cur)
    return parts


def apply_to_bookmark(conn, bid: str, engine_prefix: str = "rapidocr") -> int:
    """Copy cached image text onto the bookmark's media rows and rebuild its image-text search chunks.
    Returns the number of image chunks. Call inside a transaction."""
    media = conn.execute("SELECT id, file, position FROM media WHERE bookmark_id = ? ORDER BY position", (bid,)).fetchall()
    texts = []
    for m in media:
        t = cached_text(conn, m["file"], engine_prefix) if m["file"] else None
        conn.execute("UPDATE media SET ocr_text = ?, ocr_provider = ? WHERE id = ?",
                     (t or None, engine_prefix if t is not None else None, m["id"]))
        if t:
            texts.append(t if len(media) == 1 else f"(image {m['position'] + 1}) {t}")
    old = [r[0] for r in conn.execute("SELECT id FROM chunks WHERE bookmark_id = ? AND kind = 'image'", (bid,))]
    if old:
        q = ",".join("?" * len(old))
        conn.execute(f"DELETE FROM chunks_fts WHERE chunk_id IN ({q})", old)
        conn.execute(f"DELETE FROM chunks WHERE id IN ({q})", old)     # cascades to vectors
    if not texts:
        return 0
    b = conn.execute("SELECT author, author_name FROM bookmarks WHERE id = ?", (bid,)).fetchone()
    author_field = f"{b['author']} {b['author_name'] or ''}".strip() if b else ""
    n = 0
    for part in _split("\n".join(texts)):
        text = f"{IMAGE_PREFIX} {part}"
        cur = conn.execute("INSERT INTO chunks (bookmark_id, tweet_from, tweet_to, text, is_promo, kind) "
                           "VALUES (?,?,?,?,0,'image')", (bid, None, None, text))
        conn.execute("INSERT INTO chunks_fts (text, author, bookmark_id, chunk_id, is_promo) VALUES (?,?,?,?,0)",
                     (text, author_field, bid, cur.lastrowid))
        n += 1
    return n


def pending(conn, engine) -> list[dict]:
    """Images with a file on disk-to-be-checked that have no cached result for this engine yet."""
    rows = conn.execute(
        "SELECT m.file, m.bookmark_id, b.lang FROM media m JOIN bookmarks b ON b.id = m.bookmark_id "
        "WHERE m.file IS NOT NULL ORDER BY b.bookmark_rank, m.position").fetchall()
    done = {r[0] for r in conn.execute("SELECT file FROM ocr_cache WHERE engine LIKE ?",
                                       (f"rapidocr:PP-OCRv5-{engine.model_type}:%",))}
    seen, out = set(), []
    for r in rows:
        if r["file"] not in done and r["file"] not in seen:
            seen.add(r["file"])
            out.append({"file": r["file"], "bookmark_id": r["bookmark_id"], "lang": r["lang"]})
    return out


def coverage(conn, model_type: str = "mobile") -> dict:
    total = conn.execute("SELECT COUNT(DISTINCT file) FROM media WHERE file IS NOT NULL").fetchone()[0]
    done = conn.execute(
        "SELECT COUNT(DISTINCT m.file), COUNT(DISTINCT CASE WHEN c.text <> '' THEN m.file END) FROM media m "
        "JOIN ocr_cache c ON c.file = m.file AND c.engine LIKE ?", (f"rapidocr:PP-OCRv5-{model_type}:%",)).fetchone()
    return {"images": total, "read": done[0], "with_text": done[1], "complete": total > 0 and done[0] >= total}


def run(conn, engine, media_dir: Path, progress=None, stop: threading.Event | None = None,
        export_dir: Path | None = None) -> dict:
    """Read every image that has no cached text yet. Saves after each image (database) and every
    SAVE_EVERY images (export/image_text.json), so it can be stopped and resumed at any time."""
    export_dir = Path(export_dir) if export_dir else Path(media_dir).parent
    load_cache_file(conn, export_dir)
    todo = pending(conn, engine)
    mapping = getattr(engine, "lang_models", None)
    total, done, with_text, missing, failed = len(todo), 0, 0, 0, 0
    t0 = time.perf_counter()
    touched: set[str] = set()
    for item in todo:
        if stop is not None and stop.is_set():
            break
        path = Path(media_dir) / item["file"]
        model = lang_model(item["lang"], mapping)
        if not path.exists():
            missing += 1
            done += 1
            continue
        try:
            text = engine.read(path, model)
        except OcrError as e:
            failed += 1
            done += 1
            if progress:
                progress(done, total, f"failed: {e}")
            continue
        with conn:
            conn.execute("INSERT OR REPLACE INTO ocr_cache (file, engine, text, created) VALUES (?,?,?,?)",
                         (item["file"], engine.engine_key(model), text,
                          datetime.now(timezone.utc).isoformat(timespec="seconds")))
            for (bid,) in conn.execute("SELECT DISTINCT bookmark_id FROM media WHERE file = ?", (item["file"],)).fetchall():
                apply_to_bookmark(conn, bid)
                touched.add(bid)
        done += 1
        with_text += bool(text)
        if done % SAVE_EVERY == 0:
            save_cache_file(conn, export_dir)
        if progress:
            progress(done, total, None)
    if total:
        save_cache_file(conn, export_dir)
    engine.close()
    return {"images": total, "read": done, "with_text": with_text, "missing_files": missing, "failed": failed,
            "bookmarks_updated": len(touched), "seconds": round(time.perf_counter() - t0),
            "stopped": bool(stop is not None and stop.is_set() and done < total)}


# ---------------------------------------------------------------- background job (Status page)
_lock = threading.Lock()
_stop = threading.Event()
_job: dict = {"state": "idle", "done": 0, "total": 0, "started": None, "finished": None, "result": None,
              "error": None, "last": None}


def job() -> dict:
    with _lock:
        return dict(_job)


def start(settings, runtime=None) -> tuple[bool, str]:
    """Run OCR in a background thread, then embed the new image-text chunks (if meaning search is on)."""
    ok, why = status()
    if not ok:
        return False, why
    engine = create(settings.ocr)
    if engine is None:
        return False, "Image text is off: choose RapidOCR in Settings → Image text."
    with _lock:
        if _job["state"] == "running":
            return False, "Image text is already being read."
        _stop.clear()
        _job.update(state="running", done=0, total=0, started=datetime.now().isoformat(timespec="seconds"),
                    finished=None, result=None, error=None, last=None)

    def progress(done, total, note):
        with _lock:
            _job.update(done=done, total=total, last=note or _job["last"])

    def work():
        from hindsight import db, vectors
        try:
            with db.connection(settings.db_path) as conn:
                res = run(conn, engine, settings.media_dir, progress, _stop, export_dir=settings.export_file.parent)
                if runtime is not None and runtime.embedder is not None and runtime.embedder_status(refresh=True)[0]:
                    res["embedded"] = vectors.embed_missing(conn, runtime.embedder)["embedded"]
            with _lock:
                _job.update(state="stopped" if res["stopped"] else "done", result=res,
                            finished=datetime.now().isoformat(timespec="seconds"))
        except Exception as e:  # report to the UI
            with _lock:
                _job.update(state="error", error=str(e), finished=datetime.now().isoformat(timespec="seconds"))
    threading.Thread(target=work, daemon=True, name="ocr").start()
    return True, "started"


def stop() -> None:
    _stop.set()
