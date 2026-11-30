"""Split a bookmark (one tweet or a whole chain) into search chunks.

Chunks group consecutive tweets up to ~TARGET characters (sized for embedding models). Promotional tail tweets get
their own chunk (flagged) so they can be ranked lower. Very long single posts are split
on paragraph/sentence boundaries. Chunk text holds the body only; hindsight.vectors adds the
thread's opening line as context when embedding later chunks of a thread.
"""
from __future__ import annotations

import re

# Sized for embedding models: small multilingual models read ~128 tokens (~500-600 chars).
# Bump CHUNKER_VERSION whenever chunking changes so ingest rebuilds every bookmark's chunks.
CHUNKER_VERSION = 2
TARGET = 600
MAX_PIECE = 800


def _split_long(text: str) -> list[str]:
    text = text.strip()
    if len(text) <= MAX_PIECE:
        return [text] if text else []
    parts = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    pieces: list[str] = []
    for p in parts:
        if len(p) <= MAX_PIECE:
            pieces.append(p.strip())
            continue
        sentences = re.split(r"(?<=[.!?。！？])\s+", p)
        buf = ""
        for s in sentences:
            while len(s) > MAX_PIECE:            # no sentence breaks at all
                pieces.append(s[:MAX_PIECE])
                s = s[MAX_PIECE:]
            if buf and len(buf) + len(s) + 1 > TARGET:
                pieces.append(buf.strip())
                buf = ""
            buf = f"{buf} {s}" if buf else s
        if buf.strip():
            pieces.append(buf.strip())
    # merge small neighbouring pieces back up towards TARGET
    merged: list[str] = []
    for p in pieces:
        if merged and len(merged[-1]) + len(p) + 2 <= TARGET:
            merged[-1] = merged[-1] + "\n\n" + p
        else:
            merged.append(p)
    return merged


def build_chunks(tweets: list[dict], quoted: dict | None = None) -> list[dict]:
    """tweets: [{'text': str, 'is_promo': bool}, ...] in chain order.

    Returns [{'tweet_from': int, 'tweet_to': int, 'text': str, 'is_promo': int}, ...].
    tweet_from/to are 0-based chain positions; -1 marks the quoted tweet.
    """
    chunks: list[dict] = []
    buf: list[str] = []
    buf_len = 0
    buf_from = buf_to = 0

    def flush():
        nonlocal buf, buf_len
        if buf:
            chunks.append({"tweet_from": buf_from, "tweet_to": buf_to, "text": "\n\n".join(buf), "is_promo": 0})
        buf, buf_len = [], 0

    for i, t in enumerate(tweets):
        text = (t.get("text") or "").strip()
        if t.get("is_promo"):
            flush()
            if text:
                chunks.append({"tweet_from": i, "tweet_to": i, "text": text, "is_promo": 1})
            continue
        for piece in _split_long(text):
            if buf and buf_len + len(piece) > TARGET:
                flush()
            if not buf:
                buf_from = i
            buf.append(piece)
            buf_len += len(piece) + 2
            buf_to = i
    flush()

    if quoted and (quoted.get("text") or "").strip():
        handle = quoted.get("author") or ""
        prefix = f"[Quoting {handle}] " if handle else "[Quoting] "
        chunks.append({"tweet_from": -1, "tweet_to": -1, "text": prefix + quoted["text"].strip(), "is_promo": 0})

    if not chunks:  # image-only post: keep one empty chunk so author searches still find it
        chunks.append({"tweet_from": 0, "tweet_to": 0, "text": "", "is_promo": 0})
    return chunks
