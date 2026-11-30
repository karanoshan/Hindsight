"""Text helpers: language detection, promo detection, safe highlighting and tweet rendering.

Every function that returns HTML escapes its input first, so tweet text (other people's
content) can never inject markup.
"""
from __future__ import annotations

import hashlib
import html
import re
from datetime import datetime
from functools import lru_cache
from urllib.parse import quote

URL_RE = re.compile(r"https?://[^\s<>\"]+")
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")

# ---------------------------------------------------------------- language detection
_SCRIPTS = {
    "zh": re.compile(r"[㐀-䶿一-鿿]"),
    "ja": re.compile(r"[぀-ゟ゠-ヺ]"),   # kana, excluding the ・ and ー marks used as bullets
    "ko": re.compile(r"[가-힯ᄀ-ᇿ]"),
    "hi": re.compile(r"[ऀ-ॿ]"),
    "ar": re.compile(r"[؀-ۿ]"),
    "ru": re.compile(r"[Ѐ-ӿ]"),
}
_LATIN = re.compile(r"[A-Za-zÀ-ɏ]")
_WORD = re.compile(r"[a-záéíóúñü]+")
_ES = {"que", "de", "los", "las", "para", "con", "una", "por", "del", "el", "es", "y",
       "en", "se", "lo", "como", "pero", "su", "más", "mas", "muy", "sin", "tu", "te"}
_EN = {"the", "and", "to", "of", "is", "you", "that", "for", "it", "in", "with", "your",
       "this", "are", "on", "be", "not", "have", "my", "we", "they", "was", "can"}

LANG_NAMES = {
    "en": "English", "es": "Spanish", "zh": "Chinese", "ja": "Japanese", "ko": "Korean",
    "hi": "Hindi", "ar": "Arabic", "ru": "Russian", "other": "No text / other",
}


def detect_lang(text: str) -> str:
    """Cheap script-based language guess; good enough for filtering."""
    t = URL_RE.sub(" ", text or "")
    counts = {code: len(rx.findall(t)) for code, rx in _SCRIPTS.items()}
    latin = len(_LATIN.findall(t))
    if counts["ja"] >= 5 and counts["ja"] >= latin * 0.3:   # Japanese mixes kana with Han characters
        return "ja"
    code, n = max(counts.items(), key=lambda kv: kv[1])
    if n >= 5 and n >= latin * 0.3:
        return code
    if latin == 0:
        return code if n else "other"
    words = _WORD.findall(t.lower())
    es = sum(w in _ES for w in words)
    en = sum(w in _EN for w in words)
    return "es" if es > en else "en"


# ---------------------------------------------------------------- promo detection
_PROMO_RE = re.compile(
    r"(\bDM\b|\be-?mail\b|\border|\bbuy\b|\bshop\b|\bstore\b|\bpurchas|\bpharmacy\b|\bdeliver"
    r"|\bdiscount\b|\bcoupon\b|\bpromo code\b|\bsubscribe\b|\bfollow\b|\bgrab\b|\blink in\b"
    r"|\bcheck (?:them|it) out\b|gumroad|patreon|whatsapp|telegram|t\.me/|\bget yours\b"
    r"|\bsign up\b|\bjoin (?:my|our)\b|\bprotocol kit\b)",
    re.IGNORECASE,
)


def is_promo(text: str, position: int, total: int) -> bool:
    """True for a short self-promotional tweet at the end of a chain (sales link, 'DM me', ...)."""
    if total < 2 or position != total - 1:
        return False
    t = text or ""
    has_contact = bool(URL_RE.search(t) or EMAIL_RE.search(t) or re.search(r"\bDM\b", t))
    return has_contact and len(t) <= 400 and bool(_PROMO_RE.search(t))


# ---------------------------------------------------------------- highlighting
@lru_cache(maxsize=256)
def _terms_rx(terms: tuple[str, ...]) -> re.Pattern | None:
    terms = tuple(t for t in terms if t)
    if not terms:
        return None
    alts = sorted({re.escape(t) for t in terms}, key=len, reverse=True)
    return re.compile("|".join(alts), re.IGNORECASE)


def highlight(text: str, terms=()) -> str:
    """Escape text and wrap every term occurrence in <mark>."""
    text = text or ""
    rx = _terms_rx(tuple(terms))
    if rx is None:
        return html.escape(text)
    out, pos = [], 0
    for m in rx.finditer(text):
        out.append(html.escape(text[pos:m.start()]))
        out.append(f"<mark>{html.escape(m.group())}</mark>")
        pos = m.end()
    out.append(html.escape(text[pos:]))
    return "".join(out)


def make_snippet(text: str, terms=(), width: int = 280) -> str:
    """Return an escaped, highlighted excerpt centred on the first match."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return ""
    start = 0
    rx = _terms_rx(tuple(terms))
    if rx is not None:
        m = rx.search(text)
        if m and m.start() > 90:
            start = m.start() - 90
            space = text.find(" ", start)
            if 0 <= space < m.start():
                start = space + 1
    end = start + width
    truncated = end < len(text)
    if truncated:
        space = text.rfind(" ", start + width // 2, end)
        if space > 0:
            end = space
    body = highlight(text[start:end], terms)
    return ("… " if start > 0 else "") + body + (" …" if truncated else "")


# ---------------------------------------------------------------- tweet rendering
_TOKEN_RE = re.compile(
    r"(?P<url>https?://[^\s<>\"]+)"
    r"|(?P<mention>(?<![\w@])@\w{1,15})"
    r"|(?P<tag>(?<![\w#&])#\w+)"
)
_TRAILING = ".,;:!?)]}'\"…"


def render_tweet(text: str, terms=()) -> str:
    """Escape tweet text, linkify URLs/@mentions/#hashtags, highlight terms, keep line breaks."""
    text = text or ""
    out, pos = [], 0
    for m in _TOKEN_RE.finditer(text):
        out.append(highlight(text[pos:m.start()], terms))
        tok = m.group()
        kind = m.lastgroup
        if kind == "url":
            trail = ""
            while tok and tok[-1] in _TRAILING:
                trail = tok[-1] + trail
                tok = tok[:-1]
            shown = re.sub(r"^https?://(www\.)?", "", tok)
            if len(shown) > 48:
                shown = shown[:45] + "…"
            out.append(
                f'<a href="{html.escape(tok, quote=True)}" target="_blank" rel="noopener noreferrer">'
                f"{html.escape(shown)}</a>{html.escape(trail)}"
            )
        elif kind == "mention":
            out.append(
                f'<a href="https://x.com/{quote(tok[1:])}" target="_blank" rel="noopener noreferrer">'
                f"{html.escape(tok)}</a>"
            )
        else:  # hashtag -> search this archive for it
            out.append(f'<a href="/?q={quote(tok)}">{highlight(tok, terms)}</a>')
        pos = m.end()
    out.append(highlight(text[pos:], terms))
    return "".join(out).replace("\n", "<br>")


# ---------------------------------------------------------------- AI answers
_CITE_RE = re.compile(r"\[(\d{1,4})\]")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_ITAL_RE = re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])")
_LINK_RE = re.compile(r"(?<![\"'=])(https?://[^\s<>\")\]]+)")


def _inline(text: str, sources: dict[int, dict]) -> str:
    s = html.escape(text)
    s = _LINK_RE.sub(lambda m: f'<a href="{m.group(1)}" target="_blank" rel="noopener noreferrer">{m.group(1)}</a>', s)
    s = _BOLD_RE.sub(r"<strong>\1</strong>", s)
    s = _ITAL_RE.sub(r"<em>\1</em>", s)

    def cite(m):
        n = int(m.group(1))
        src = sources.get(n)
        if not src:
            return m.group(0)
        title = html.escape(f"{src.get('author', '')} · {(src.get('created') or '')[:10]}", quote=True)
        return f'<a class="cite" href="/b/{quote(str(src["id"]))}" data-n="{n}" title="{title}">{n}</a>'
    return _CITE_RE.sub(cite, s)


def render_answer(text: str, sources: dict[int, dict] | None = None) -> str:
    """AI answer -> safe HTML: everything escaped first, then a little Markdown (headings, bold, italics,
    bullet and numbered lists, paragraphs) and [n] turned into links to the cited bookmark."""
    sources = sources or {}
    out, para, items, kind = [], [], [], None

    def flush_para():
        if para:
            out.append("<p>" + "<br>".join(_inline(l, sources) for l in para) + "</p>")
            para.clear()

    def flush_list():
        nonlocal kind
        if items:
            out.append(f"<{kind}>" + "".join(f"<li>{_inline(i, sources)}</li>" for i in items) + f"</{kind}>")
            items.clear()
        kind = None

    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        h = re.match(r"^(#{1,4})\s+(.*)$", line)
        b = re.match(r"^\s*[-*•]\s+(.*)$", line)
        n = re.match(r"^\s*\d+[.)]\s+(.*)$", line)
        if not line.strip():
            flush_para(); flush_list()
        elif h:
            flush_para(); flush_list()
            level = min(len(h.group(1)) + 2, 6)
            out.append(f"<h{level}>{_inline(h.group(2), sources)}</h{level}>")
        elif b or n:
            flush_para()
            want = "ul" if b else "ol"
            if kind and kind != want:
                flush_list()
            kind = want
            items.append((b or n).group(1))
        else:
            flush_list()
            para.append(line)
    flush_para(); flush_list()
    return "\n".join(out)


# ---------------------------------------------------------------- small display helpers
def fmt_date(iso: str | None, with_time: bool = False) -> str:
    if not iso:
        return ""
    try:
        d = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return iso[:10]
    s = f"{d.day} {d:%b %Y}"
    return f"{s}, {d:%H:%M}" if with_time else s


def initial(handle: str) -> str:
    """First letter/digit of a handle for avatars ('@_Healthyorg' -> 'H')."""
    m = re.search(r"[^\W_]", handle or "")
    return m.group().upper() if m else "?"


def avatar_hue(handle: str) -> int:
    return int(hashlib.md5((handle or "").lower().encode()).hexdigest()[:4], 16) % 360


STOPWORDS = {
    # English
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for", "from", "how", "i", "if", "in",
    "is", "it", "me", "my", "of", "on", "or", "so", "that", "the", "this", "to", "was", "we", "what", "when",
    "where", "which", "who", "why", "with", "you", "your", "about", "any", "did", "get", "has", "have", "into",
    "our", "their", "them", "there", "they", "were", "will", "would", "should", "could", "than", "then",
    # Spanish
    "de", "la", "el", "los", "las", "que", "y", "en", "un", "una", "para", "por", "con", "del", "se", "es", "lo",
}
_MEANINGFUL = re.compile(r"\w", re.UNICODE)


def content_terms(terms: list[str]) -> list[str]:
    """Drop filler words ('with', 'my', 'the', ...) so natural-language queries match sensibly.

    Phrases (with a space) are always kept. If every term is a stopword, the originals are kept.
    """
    kept = [t for t in terms if " " in t or t.casefold() not in STOPWORDS]
    return kept or terms


def meaningful_chars(text: str) -> int:
    """Letters/digits/CJK characters (emoji and punctuation don't count)."""
    return len(_MEANINGFUL.findall(text or ""))


def parse_terms(q: str) -> list[str]:
    """Split a query into terms; "quoted phrases" stay together."""
    q = (q or "").strip()
    phrases = [p.strip() for p in re.findall(r'"([^"]+)"', q) if p.strip()]
    rest = re.sub(r'"[^"]*"?', " ", q)
    words = []
    for w in rest.split():
        w = w.strip(".,;:!?()[]{}'“”‘’")
        if w:
            words.append(w)
    seen, out = set(), []
    for t in phrases + words:
        k = t.casefold()
        if k not in seen:
            seen.add(k)
            out.append(t)
    return out
