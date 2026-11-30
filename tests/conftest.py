import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from hindsight import db  # noqa: E402
from hindsight.ingest import ingest  # noqa: E402
from hindsight.providers.base import BaseEmbedder, ProviderError, register_embedder  # noqa: E402

# ---------------------------------------------------------------- deterministic fake embedder
# Each "concept" is one vector dimension; words in several languages map to the same concept,
# so tests can check cross-language meaning matches without downloading a real model.
CONCEPTS = {
    "garlic": 0, "大蒜": 0, "ajo": 0, "allicin": 0,
    "parasite": 1, "worm": 1, "deworm": 1, "寄生虫": 1,
    "tax": 2, "property": 2,
    "水": 3, "water": 3,
    "दिल्ली": 4, "delhi": 4,
    "pineapple": 5, "bromelain": 5, "enzyme": 5,
    "borax": 6,
    "food": 7, "seeds": 7, "papaya": 7, "pumpkin": 7, "alimentos": 7,
}
DIM = 10


@register_embedder("fake")
class FakeEmbedder(BaseEmbedder):
    default_model = "fake-1"
    default_min_similarity = 0.3
    fail = False                      # flip in a test to simulate a provider outage

    def available(self):
        return (False, "fake provider is down") if self.cfg.get("down") else (True, "ok")

    def _embed(self, texts):
        if FakeEmbedder.fail:
            raise ProviderError("fake provider exploded")
        out = []
        for t in texts:
            v = np.zeros(DIM, dtype=np.float32)
            low = t.lower()
            for word, c in CONCEPTS.items():
                if word in low:
                    v[c] += 1.0
            v[DIM - 1] = 0.05            # never all-zero
            out.append(v)
        return np.array(out)


from hindsight.providers.rerank import BaseReranker, register_reranker  # noqa: E402


@register_reranker("fake")
class FakeReranker(BaseReranker):
    """Scores a doc by how often the query's words appear in it; 'fail' simulates an outage."""
    fail = False
    calls = 0

    def _score(self, query, docs):
        FakeReranker.calls += 1
        if FakeReranker.fail:
            raise ProviderError("fake reranker exploded")
        words = [w for w in query.lower().split() if len(w) > 2]
        return [sum(d.lower().count(w) for w in words) for d in docs]


from hindsight.providers.chat import BaseChat, register_chat  # noqa: E402


@register_chat("fake")
class FakeChat(BaseChat):
    """Records every request; answers by citing the first and a non-existent source, or replies with JSON
    to the interpretation prompt."""
    default_model = "fake-chat"
    requests: list = []
    fail = False

    def request(self, system, messages):
        return {"model": self.model, "system": system, "messages": messages}

    def stream(self, system, messages):
        FakeChat.requests.append({"system": system, "messages": messages})
        if FakeChat.fail:
            raise ProviderError("fake chat exploded")
        if "prepare searches" in system:
            yield {"type": "text", "text": 'Sure: {"understood": "garlic as a parasite cleanse", '
                                           '"searches": ["garlic parasites", "allicin worms"]}'}
        else:
            yield {"type": "text", "text": "Garlic is mentioned [1][99] and "}
            yield {"type": "text", "text": "more [1, 2]."}
        yield {"type": "done", "stop_reason": "end_turn", "model": self.model, "usage": {"input": 1, "output": 1},
               "refusal": None, "fallback": None}


@pytest.fixture(autouse=True)
def _reset_fake():
    FakeChat.requests = []
    FakeChat.fail = False
    FakeReranker.fail = False
    FakeReranker.calls = 0
    FakeEmbedder.fail = False
    yield
    FakeEmbedder.fail = False


def tw(id, text, created="2026-11-01T10:00:00.000Z", media=()):
    return {"id": id, "url": f"https://x.com/u/status/{id}", "created": created, "text": text, "media": list(media)}


def item(id, author, tweets, name=None, quoted=None, images=(), created=None):
    d = {
        "url": f"https://x.com/{author.lstrip('@')}/status/{id}", "id": id, "author": author,
        "author_name": name or author.lstrip("@").title(), "created": created or tweets[0]["created"],
        "thread_length": len(tweets), "tweets": tweets, "images": list(images),
        "text": "\n\n".join(t["text"] for t in tweets),
    }
    if quoted:
        d["quoted"] = quoted
    return d


@pytest.fixture
def sample_items():
    return [
        # 0: long chain, key term only in tweet 4, promo tail
        item("100", "@foodguy", [
            tw("100", "7 FOODS THAT PARASITES HATE\n\n1. Pumpkin seeds", "2026-11-05T10:00:00.000Z"),
            tw("101", "2. Papaya seeds help in small studies"),
            tw("102", "3. Garlic contains allicin"),
            tw("103", "4. Pineapple has bromelain, an enzyme"),
            tw("104", "Want the full protocol kit? DM me or order at https://shop.example.com"),
        ], images=[{"tweet": "100", "type": "photo", "file": "media/100_0.jpg", "url": "https://pbs.twimg.com/media/a.jpg"}]),
        # 1: Chinese
        item("200", "@wilton", [tw("200", "老一辈的人传下来这么一句话: 一杯水知一家", "2026-11-23T16:15:00.000Z")]),
        # 2: Hindi with video
        item("300", "@arun", [tw("300", "दिल्ली के जीबी रोड पर स्थित अंदर का नजारा", "2026-11-18T04:37:00.000Z")],
             images=[{"tweet": "300", "type": "video", "file": "media/300_0.jpg", "url": "https://pbs.twimg.com/t.jpg",
                      "video_url": "https://video.twimg.com/v.mp4"}]),
        # 3: quote tweet; mentions bromelain only as a promo-free single tweet
        item("400", "@peyton", [tw("400", "A year ago we started with pineapple and bromelain", "2026-10-01T00:00:00.000Z")],
             quoted={"id": "401", "url": "https://x.com/indian_bronson/status/401", "created": "2026-09-30T00:00:00.000Z",
                     "text": "Think back to this time last year", "media": []}),
        # 4: hostile content: must always be escaped
        item("500", "@hacker", [tw("500", "<script>alert(1)</script> borax <img src=x onerror=alert(2)>",
                                   "2026-08-01T00:00:00.000Z")]),
        # 5: Spanish with accents
        item("600", "@nox", [tw("600", "8 alimentos que convierten a hombres corrientes. 1. Ajo crudo. Óxido nítrico",
                                "2026-06-01T00:00:00.000Z")]),
        # 6: image only
        item("700", "@farm", [tw("700", "", "2026-05-01T00:00:00.000Z")],
             images=[{"tweet": "700", "type": "photo", "file": "media/700_0.jpg", "url": "https://pbs.twimg.com/b.jpg"}]),
    ]


@pytest.fixture
def conn(sample_items):
    c = db.connect(":memory:")
    ingest(c, sample_items)
    yield c
    c.close()
