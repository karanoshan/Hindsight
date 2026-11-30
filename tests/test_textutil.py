from hindsight.chunk import TARGET, build_chunks
from hindsight.textutil import detect_lang, highlight, is_promo, make_snippet, parse_terms, render_tweet


def test_detect_lang():
    assert detect_lang("The quick brown fox and the dog are in the garden with you") == "en"
    assert detect_lang("8 alimentos que convierten a hombres corrientes en bestias para el día") == "es"
    assert detect_lang("老一辈的人传下来这么一句话: 一杯水知一家") == "zh"
    assert detect_lang("ちょっと不思議な話をするね。仲のいい友だちが少ない人って") == "ja"
    assert detect_lang("인간의 뇌에 기생충이 있다면 우울증") == "ko"
    assert detect_lang("दिल्ली के जीबी रोड पर स्थित अंदर का नजारा") == "hi"
    assert detect_lang("") == "other"
    assert detect_lang("🤫🤫👀👀") == "other"
    # katakana middle-dot bullets in English text must not make it Japanese
    assert detect_lang("Manager: We are putting you on a PIP.\n・Panic\n・Argue\n・Sign\n・Cry\n・Quit\nthe end") == "en"


def test_is_promo():
    assert is_promo("Want the kit? DM me or order at https://shop.example.com", 4, 5)
    assert is_promo("BE SURE FOLLOW MY RUMBLE CHANNEL: https://rumble.com/x", 1, 2)
    assert is_promo("If you need a dosage protocol kit DM or email doc@example.com", 1, 2)
    assert not is_promo("Want the kit? DM me https://shop.example.com", 0, 1)        # single tweet
    assert not is_promo("Want the kit? DM me https://shop.example.com", 2, 5)        # not last
    assert not is_promo("7. Ginger helps with nausea. Food supports you.", 4, 5)     # no link
    assert not is_promo("Order matters: " + "x" * 450 + " https://a.b", 1, 2)        # too long


def test_highlight_escapes_and_marks():
    out = highlight("<b>Garlic</b> & garlic", ["garlic"])
    assert out == "&lt;b&gt;<mark>Garlic</mark>&lt;/b&gt; &amp; <mark>garlic</mark>"
    assert "<script" not in highlight("<script>x</script>", [])


def test_render_tweet_links_and_safety():
    html = render_tweet('See https://example.com/a?b=1&c=2. Thanks @someone #Borax\nnext <i>x</i>', ["borax"])
    assert '<a href="https://example.com/a?b=1&amp;c=2" target="_blank" rel="noopener noreferrer">' in html
    assert html.count("</a>.") == 1                      # trailing full stop left outside the link
    assert 'href="https://x.com/someone"' in html
    assert 'href="/?q=%23Borax"' in html and "<mark>Borax</mark>" in html
    assert "<br>" in html and "&lt;i&gt;" in html and "<i>" not in html
    js = render_tweet('javascript:alert(1) <a href="javascript:x">y</a>')
    assert "<a" not in js and "&lt;a href=" in js         # only http(s) URLs ever become links


def test_snippet_centres_on_match():
    text = "lorem " * 60 + "needle here " + "ipsum " * 60
    s = make_snippet(text, ["needle"], width=120)
    assert s.startswith("… ") and s.endswith(" …") and "<mark>needle</mark>" in s


def test_content_terms_and_meaningful_chars():
    from hindsight.textutil import content_terms, meaningful_chars
    assert content_terms(["trouble", "with", "my", "boss", "at", "work"]) == ["trouble", "boss", "work"]
    assert content_terms(["the", "and"]) == ["the", "and"]          # all stopwords: keep them
    assert content_terms(["in the"]) == ["in the"]                  # phrases kept
    assert meaningful_chars("🤫🤫👀👀 !!") == 0 and meaningful_chars("一杯水 ok") == 5


def test_initial():
    from hindsight.textutil import initial
    assert initial("@_Healthyorg") == "H" and initial("@9lives") == "9" and initial("@___") == "?"


def test_parse_terms():
    assert parse_terms('"baking soda" borax, Borax?') == ["baking soda", "borax"]
    assert parse_terms("   ") == []


def test_build_chunks_groups_and_flags_promo():
    size = TARGET // 2 - 20                     # two of these fit in one chunk
    tweets = [{"text": "a" * size, "is_promo": False} for _ in range(5)] + [{"text": "DM me https://x.y", "is_promo": True}]
    chunks = build_chunks(tweets, {"text": "quoted words", "author": "@q"})
    body = [c for c in chunks if not c["is_promo"] and c["tweet_from"] >= 0]
    assert [(c["tweet_from"], c["tweet_to"]) for c in body] == [(0, 1), (2, 3), (4, 4)]
    assert all(len(c["text"]) <= TARGET for c in body)
    assert chunks[-2]["is_promo"] == 1 and chunks[-1]["text"].startswith("[Quoting @q]")


def test_build_chunks_splits_very_long_post_and_keeps_empty():
    from hindsight.chunk import MAX_PIECE
    long = "\n\n".join(["Sentence number %d is here." % i * 10 for i in range(30)])
    chunks = build_chunks([{"text": long, "is_promo": False}])
    assert len(chunks) > 1 and all(len(c["text"]) <= MAX_PIECE for c in chunks)
    assert build_chunks([{"text": "", "is_promo": False}]) == [{"tweet_from": 0, "tweet_to": 0, "text": "", "is_promo": 0}]
