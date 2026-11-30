"""Ask: search first, ask about the ticked results, follow-ups on the same sources, history."""
import pytest

from hindsight import ask, config, db
from hindsight.ingest import ingest
from hindsight.runtime import Runtime
from conftest import FakeChat


@pytest.fixture
def rt(tmp_path):
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "none"\n[chat]\nprovider = "fake"\n', encoding="utf-8")
    return Runtime(config.load(tmp_path))


def _run(conn, rt, question, query=None, conv_id=None, ask_cfg=None, k=8):
    """Search (unless it's a follow-up with no query), tick the top k, ask."""
    cards = ask.source_cards(conn, ask.top_ids(conn, rt, query, None, k)) if query else []
    info = {"query": query, "filters": {}} if query else None
    events = list(ask.answer(conn, rt.chat, ask_cfg or {}, conv_id, question, cards, info))
    return cards, events


def test_mode_c_with_chat_even_without_meaning_search(conn, rt):
    mode, reason = rt.mode(conn)
    assert mode == "C" and "Ask on" in reason and "keyword" in reason


def test_search_step_is_plain_search_with_no_ai(conn, rt):
    r = ask.find_results(conn, rt, "bromelain")
    assert {x["id"] for x in r["results"]} == {"100", "400"} and "snippet_html" in r["results"][0]
    assert FakeChat.requests == []                                    # searching never calls the AI
    assert ask.top_ids(conn, rt, "bromelain", None, 1) == [r["results"][0]["id"]]


def test_ask_sends_exactly_the_shown_request_and_checks_citations(conn, rt):
    cards, events = _run(conn, rt, "What does garlic do?", query="garlic allicin")
    assert [c["id"] for c in cards] == ["100"]
    start = events[0]
    sent = FakeChat.requests[-1]
    assert start["request"]["messages"] == sent["messages"] and start["request"]["system"] == sent["system"]
    assert sent["system"] == ask.DEFAULT_SYSTEM_PROMPT                      # nothing added behind the scenes
    user = sent["messages"][-1]["content"]
    assert user.startswith("Sources from my bookmarks:") and user.endswith("Question: What does garlic do?")
    assert "[1] @foodguy" in user and "x.com" in user
    done = events[-1]
    assert done["type"] == "done" and "[99]" not in done["text"] and "[1]" in done["text"]
    assert 99 in done["citations"]["removed"] and done["citations"]["has_citations"]
    turn = ask.history(conn, done["conversation_id"])[0]
    assert turn["search"] == {"query": "garlic allicin", "filters": {}}


def test_follow_up_uses_the_same_sources_and_search_again_adds_more(conn, rt):
    _, ev1 = _run(conn, rt, "Tell me about bromelain", query="bromelain")
    cid = ev1[-1]["conversation_id"]
    first = {s["id"] for s in ev1[0]["sources"]}
    # a plain follow-up: no search, no new sources, the earlier ones are in the history
    _, ev2 = _run(conn, rt, "Which one is a thread?", conv_id=cid)
    assert ev2[0]["sources"] == [] and ev2[-1]["conversation_id"] == cid
    sent = FakeChat.requests[-1]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    assert sent[0]["content"].startswith("Sources from my bookmarks:")      # earlier sources resent as-is
    assert sent[-1]["content"] == "Question: Which one is a thread?"
    # search again: new bookmarks continue the numbering, ones already given keep theirs
    _, ev3 = _run(conn, rt, "And garlic?", query="garlic pineapple", conv_id=cid)
    new_ns = {s["n"] for s in ev3[0]["sources"]}
    assert not new_ns & {s["n"] for s in ev1[0]["sources"]}
    assert {s["id"] for s in ev3[0]["again"]} <= first
    assert FakeChat.requests[-1]["messages"][-1]["content"].startswith(("More sources", "Also relevant"))
    hist = ask.history(conn, cid)
    assert len(hist) == 6 and hist[2]["search"] is None and ask.conversations(conn)[0]["turns"] == 3


def test_old_conversations_still_show_their_searches():
    assert ask.search_of({"understood": "x", "searches": ["a", "b"], "by": "ai"}) == {"query": "a · b", "filters": {}}
    assert ask.search_of(None) is None


def test_saved_sources_survive_bookmark_removal_and_delete(conn, rt):
    _, ev = _run(conn, rt, "pineapple?", query="pineapple bromelain")
    cid = ev[-1]["conversation_id"]
    with conn:
        conn.execute("DELETE FROM bookmarks")                                   # e.g. a Full sync prune
    assert ask.conversation(conn, cid)["messages"][0]["sources"][0]["text"]
    assert ask.delete_conversation(conn, cid) and ask.conversation(conn, cid) is None
    assert conn.execute("SELECT COUNT(*) FROM conv_messages").fetchone()[0] == 0


def test_settings_prompt_disagree_switch_and_source_limit(conn, rt):
    _run(conn, rt, "garlic?", query="garlic", ask_cfg={"system_prompt": "MY OWN PROMPT", "show_disagreeing": True})
    sys = FakeChat.requests[-1]["system"]
    assert sys.startswith("MY OWN PROMPT") and "Other views in your bookmarks" in sys
    _run(conn, rt, "garlic?", query="garlic", ask_cfg={"system_prompt": "  "})
    assert FakeChat.requests[-1]["system"] == ask.DEFAULT_SYSTEM_PROMPT
    assert ask.n_sources({"sources": 50}) == ask.MAX_SOURCES and ask.n_sources({}) == ask.DEFAULT_SOURCES


def test_provider_failure_is_reported_not_saved(conn, rt):
    FakeChat.fail = True
    _, ev = _run(conn, rt, "garlic?", query="garlic")
    assert ev[-1]["type"] == "error" and "exploded" in ev[-1]["message"]
    assert ask.conversations(conn) == []


def test_check_citations_ranges_and_lists():
    c = ask.check_citations("a [1-3] b [2, 7] c [4]", {1, 2, 3, 4})
    assert c["text"] == "a [1][2][3] b [2] c [4]" and c["removed"] == [7] and c["used"] == [1, 2, 3, 4]
    assert not ask.check_citations("no cites", {1})["has_citations"]


def test_thread_text_skips_promo_and_adds_translation(conn):
    t = ask.thread_text(conn, "100")
    assert "Pumpkin seeds" in t and "shop.example.com" not in t and t.startswith("1/ ")
    with conn:
        conn.execute("UPDATE tweets SET text_en = 'An old saying: a cup of water' WHERE bookmark_id = '200'")
    assert "[English translation] An old saying" in ask.thread_text(conn, "200")
    assert "[Quoting @indian_bronson]" in ask.thread_text(conn, "400")


def test_answer_eval_compares_providers_without_saving(conn, rt, tmp_path):
    from hindsight import eval_answers
    flags = eval_answers.neutrality_flags("Some say X. However, this is a debunked conspiracy theory, experts agree.")
    assert [f["phrase"] for f in flags] == ["debunked", "conspiracy theor", "experts agree"]
    assert not eval_answers.neutrality_flags("@a says the footage was staged [1].")
    qs = [{"id": "g", "question": "What about garlic?", "search": "garlic allicin", "kind": "general"},
          {"id": "n", "question": "pineapple bromelain", "search": "pineapple bromelain", "kind": "neutrality"}]
    report = eval_answers.run(conn, rt, [rt.chat], qs, {}, judge_chat=rt.chat, log=lambda *_: None)
    s = report["results"]["fake · fake-chat"]["summary"]
    assert s["answered"] == 2 and s["errors"] == 0 and s["neutrality_questions"] == 1 and s["neutrality_flagged"] == 0
    assert s["removed_citations"] >= 2                     # the fake always cites a non-existent [99]
    assert ask.conversations(conn) == []                   # evaluations never touch your Ask history
    md, js = eval_answers.save(report, tmp_path)
    assert "Side by side" in md.read_text(encoding="utf-8") and js.exists()


def test_cli_ask_end_to_end(tmp_path, sample_items, capsys):
    from hindsight.cli import main
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "none"\n[chat]\nprovider = "fake"\n', encoding="utf-8")
    s = config.load(tmp_path)
    with db.connection(s.db_path) as c:
        ingest(c, sample_items)
    assert main(["--root", str(tmp_path), "ask", "--search", "garlic allicin", "What", "does", "garlic", "do?"]) == 0
    out = capsys.readouterr().out
    assert "Search “garlic allicin”: 1 source(s)" in out and "Garlic is mentioned [1]" in out
    assert "removed citations that matched no source:" in out and "--conversation 1" in out
    assert main(["--root", str(tmp_path), "ask", "--conversation", "1", "and", "pineapple?"]) == 0
    assert "Follow-up, using the sources already in this conversation." in capsys.readouterr().out
    assert main(["--root", str(tmp_path), "ask", "--sources-only", "zzzz-nothing"]) == 1
    with db.connection(s.db_path) as c:
        assert len(ask.history(c, 1)) == 4
