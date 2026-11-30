"""Download and check every local model Hindsight uses, once, right after installing.

`hindsight setup` (or Status -> Download models) fetches:
  - the meaning-search model   ([embeddings], fastembed; about 1 GB for the default)
  - the reranker               ([rerank], fastembed; about 0.6 GB)
  - the image-text models      ([ocr], RapidOCR PP-OCRv5; about 30 MB, plus 8 MB per extra language)
and checks that the browser used for syncing (Chrome or Edge) can be started. Without it, each model
downloads the first time it's needed, which makes the first search, question or sync slow.
Online providers (Claude, Gemini, OpenAI-compatible, Ollama) need nothing downloaded here.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from hindsight import config


def _hf_dir(cache: Path, repo: str | None) -> Path | None:
    return cache / ("models--" + repo.replace("/", "--")) if repo else None


def _downloaded(folder: Path | None) -> bool:
    snaps = folder / "snapshots" if folder else None
    return bool(snaps and snaps.exists() and any(p.is_file() for p in snaps.rglob("*.onnx")))


def _cache(s: config.Settings, section: dict) -> Path:
    c = Path(section.get("cache_dir") or "data/models")
    return c if c.is_absolute() else s.root / c


def status(s: config.Settings) -> list[dict]:
    """One row per local model the settings use: {part, model, downloaded, note}."""
    rows = []
    if s.embeddings.get("provider") == "fastembed":
        model = s.embeddings.get("model") or "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"
        repo = None
        try:
            from fastembed import TextEmbedding
            repo = next((m.get("sources", {}).get("hf") for m in TextEmbedding.list_supported_models()
                         if m["model"] == model), None)
        except ImportError:
            pass
        rows.append({"part": "Meaning search", "model": model,
                     "downloaded": _downloaded(_hf_dir(_cache(s, s.embeddings), repo))})
    if s.rerank.get("provider") == "fastembed":
        model = s.rerank.get("model") or "BAAI/bge-reranker-v2-m3-int8"
        repo = None
        try:
            from fastembed.rerank.cross_encoder import TextCrossEncoder
            repo = next((m.get("sources", {}).get("hf") for m in TextCrossEncoder.list_supported_models()
                         if m["model"] == model), None)
        except ImportError:
            pass
        rows.append({"part": "Reranker", "model": model, "downloaded": _downloaded(_hf_dir(_cache(s, s.rerank), repo))})
    if s.ocr.get("provider") == "rapidocr":
        size = s.ocr.get("model_type") or "mobile"
        try:
            import rapidocr
            mdir = Path(rapidocr.__file__).parent / "models"
            ok = (mdir / f"ch_PP-OCRv5_det_{size}.onnx").exists() and (mdir / f"ch_PP-OCRv5_rec_{size}.onnx").exists()
        except ImportError:
            ok = False
        rows.append({"part": "Image text", "model": f"RapidOCR PP-OCRv5 {size}", "downloaded": ok})
    return rows


def run(s: config.Settings, log=print, browser: bool = True) -> dict:
    """Download (if needed) and load each local model once, then check the sync browser. Returns
    {part: "ok" | error message}. Safe to run again: anything already downloaded is just checked."""
    from hindsight import ocr, providers
    out: dict[str, str] = {}

    def step(name, fn):
        t = time.perf_counter()
        log(f"{name} …")
        try:
            fn()
            out[name] = "ok"
            log(f"  ready ({time.perf_counter() - t:.0f} s)")
        except Exception as e:   # report and carry on with the rest
            out[name] = str(e)
            log(f"  FAILED: {e}")

    emb = providers.create_embedder(s.embeddings, s.root)
    if emb is not None and emb.name == "fastembed":
        step(f"Meaning-search model ({emb.model})", lambda: emb.embed_query("setup check"))
    elif emb is not None:
        log(f"Meaning search uses {emb.describe()}: nothing to download here.")
    rr = providers.create_reranker(s.rerank, s.root)
    if rr is not None:
        step(f"Reranker ({rr.model})", lambda: rr.score("setup check", ["setup check"]))
    eng = ocr.create(s.ocr) if ocr.status()[0] else None
    if eng is not None:
        def load_ocr():
            # RapidOCR downloads a model the first time it reads an image, so read a small generated one
            img = _test_image()
            for model in ["ch", *sorted(set(eng.lang_models.values()))]:
                eng._get(model)(img)
            eng.close()
        step(f"Image-text models (PP-OCRv5 {eng.model_type}, + {', '.join(sorted(set(eng.lang_models.values()))) or 'no extra languages'})",
             load_ocr)
    elif s.ocr.get("provider", "none") != "none":
        out["Image text"] = ocr.status()[1]
        log(f"Image text: {ocr.status()[1]}")
    if browser:
        step(f"Browser for syncing ({s.x.get('browser', 'chrome')})", lambda: _check_browser(s))
    return out


def _test_image():
    """A small white image with a line of black text, so both text detection and recognition run."""
    import cv2
    import numpy as np
    img = np.full((80, 420, 3), 255, dtype=np.uint8)
    cv2.putText(img, "Hindsight setup check", (12, 52), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 2, cv2.LINE_AA)
    return img


def _check_browser(s: config.Settings) -> None:
    from hindsight import xsync
    ok, why = xsync.playwright_status()
    if not ok:
        raise RuntimeError(why)
    from playwright.sync_api import sync_playwright
    name = s.x.get("browser", "chrome")
    with sync_playwright() as p:
        kw = {"channel": name} if name in ("chrome", "msedge") else {}
        try:
            b = p.chromium.launch(headless=True, **kw)
        except Exception as e:
            raise RuntimeError(f"{name} couldn't be started ({str(e).splitlines()[0]}). Install Google Chrome, "
                               "or choose Edge in Settings → X sync.") from None
        b.close()


# ---------------------------------------------------------------- background job (Status page)
_lock = threading.Lock()
_job: dict = {"state": "idle", "log": [], "result": None}


def job() -> dict:
    with _lock:
        return {**_job, "log": list(_job["log"][-40:])}


def start(s: config.Settings, on_done=None) -> tuple[bool, str]:
    with _lock:
        if _job["state"] == "running":
            return False, "Models are already being downloaded."
        _job.update(state="running", log=[], result=None)

    def log(msg):
        with _lock:
            _job["log"].append(msg)

    def work():
        try:
            res = run(s, log=log, browser=False)
            with _lock:
                _job.update(state="done", result=res)
            if on_done:
                on_done()
        except Exception as e:
            with _lock:
                _job.update(state="error", result={"error": str(e)})
    threading.Thread(target=work, daemon=True, name="setup").start()
    return True, "started"
