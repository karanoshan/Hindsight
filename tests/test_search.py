import copy

from hindsight.ingest import ingest
from hindsight.search import Filters, authors, get_bookmark, search, stats


def ids(r):
    return [x["id"] for x in r["results"]]


def test_ingest_counts_and_incremental(conn, sample_items):
    st = stats(conn)
    assert st["bookmarks"] == 7 and st["chains"] == 1 and st["quotes"] == 1 and st["promo_tweets"] == 1
    again = ingest(conn, sample_items)
    assert again["unchanged"] == 7 and again["added"] == 0
    changed = copy.deepcopy(sample_items)
    changed[1]["tweets"][0]["text"] += " 新内容"
    r = ingest(conn, changed[:5] + changed[6:], prune=True)
    assert r["updated"] == 1 and r["removed"] == 1 and r["total"] == 6
    assert ids(search(conn, "新内容")) == ["200"]
    assert search(conn, "alimentos")["total"] == 0          # pruned bookmark is gone from the index too


def test_term_in_later_tweet_of_chain(conn):
    r = search(conn, "allicin")
    assert ids(r) == ["100"] and "<mark>allicin</mark>" in r["results"][0]["snippet_html"]


def test_and_across_tweets_of_one_chain(conn):
    # 'pumpkin' is in tweet 1 and 'garlic' in tweet 3 of the same bookmark
    r = search(conn, "pumpkin garlic")
    assert ids(r) == ["100"] and not r["relaxed"]


def test_relaxed_when_no_bookmark_has_every_term(conn):
    r = search(conn, "garlic alimentos")
    assert r["relaxed"] and set(ids(r)) == {"100", "600"}


def test_multilingual(conn):
    assert ids(search(conn, "一杯")) == ["200"]           # 2 chars -> LIKE path
    assert ids(search(conn, "一杯水")) == ["200"]         # 3 chars -> trigram path
    assert ids(search(conn, "दिल्ली")) == ["300"]
    assert ids(search(conn, "nitrico")) == ["600"]        # accent-insensitive (Óxido nítrico)


def test_author_and_phrase_search(conn):
    assert ids(search(conn, "@peyton")) == ["400"]
    assert ids(search(conn, '"papaya seeds"')) == ["100"]
    assert search(conn, '"seeds papaya"')["total"] == 0


def test_quote_text_is_searchable(conn):
    assert ids(search(conn, "this time last year")) == ["400"]


def test_promo_ranks_lower(conn):
    # 'bromelain' appears in a normal tweet of 400 and a normal tweet of 100; 'order' only in 100's promo tail
    r = search(conn, "order")
    assert ids(r) == ["100"]
    r2 = search(conn, "bromelain")
    assert set(ids(r2)) == {"100", "400"}


def test_filters_and_facets(conn):
    r = search(conn, "", Filters(media=True))
    assert set(ids(r)) == {"100", "300", "700"}
    assert r["facets"]["flags"]["media"] == 3
    r = search(conn, "", Filters(video=True))
    assert ids(r) == ["300"]
    r = search(conn, "", Filters(chains=True))
    assert ids(r) == ["100"]
    r = search(conn, "", Filters(quotes=True))
    assert ids(r) == ["400"]
    r = search(conn, "", Filters(langs=["zh", "hi"]))
    assert set(ids(r)) == {"200", "300"}
    r = search(conn, "", Filters(authors=["FOODGUY"]))          # without @, any case
    assert ids(r) == ["100"]
    # the author facet ignores the author filter itself, so other authors stay selectable
    assert len(r["facets"]["authors"]) == 7
    r = search(conn, "", Filters(since="2026-10-01", until="2026-11-20"))
    assert set(ids(r)) == {"100", "300", "400"}


def test_sorting_and_paging(conn):
    r = search(conn, "", sort="newest", page_size=3)
    assert ids(r) == ["200", "300", "100"] and r["has_more"] and r["total"] == 7
    r2 = search(conn, "", sort="newest", page=3, page_size=3)
    assert ids(r2) == ["700"] and not r2["has_more"]
    assert ids(search(conn, "", sort="bookmarked", page_size=2)) == ["100", "200"]
    assert ids(search(conn, "", sort="oldest", page_size=1)) == ["700"]


def test_hostile_text_is_escaped_in_snippets(conn):
    r = search(conn, "borax")
    s = r["results"][0]["snippet_html"]
    assert "<script" not in s and "<img" not in s and "&lt;script&gt;" in s


def test_get_bookmark_structure(conn):
    b = get_bookmark(conn, "100")
    assert [t["position"] for t in b["tweets"]] == [0, 1, 2, 3, 4]
    assert b["tweets"][-1]["is_promo"] and not b["tweets"][0]["is_promo"]
    assert b["tweets"][0]["media"][0]["file"] == "100_0.jpg" and b["gallery"][0]["index"] == 0
    q = get_bookmark(conn, "400")
    assert q["quote"]["text"].startswith("Think back") and q["quote"]["url"].endswith("/401")
    assert get_bookmark(conn, "nope") is None


def test_image_only_bookmark_found_by_author(conn):
    assert ids(search(conn, "@farm")) == ["700"]


def test_authors_list(conn):
    a = authors(conn)
    assert len(a) == 7 and all(x["count"] == 1 for x in a)
