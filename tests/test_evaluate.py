import pytest

from hindsight import evaluate as E


def test_score_metrics():
    s = E.score(["a", "b", "c", "d", "e", "f"], ["c", "z"])
    assert s["first_rank"] == 3 and s["hit@1"] == 0 and s["hit@5"] == 1 and s["hit@10"] == 1
    assert s["rr"] == pytest.approx(1 / 3) and s["recall@10"] == 0.5
    miss = E.score(["a"] * 10 + ["c"], ["c"])            # beyond the top 10
    assert miss["first_rank"] is None and miss["rr"] == 0 and miss["hit@10"] == 0
    many = E.score([str(i) for i in range(10)], [str(i) for i in range(15)])
    assert many["recall@10"] == 1.0                     # capped at 10 expected


def test_load_questions_validates(tmp_path):
    f = tmp_path / "q.toml"
    f.write_text('[[q]]\nid="a"\ncategory="keyword"\nquery="x"\nexpected=["1"]\n'
                 '[[q]]\nid="a"\ncategory="keyword"\nquery="y"\nexpected=["2"]\n', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        E.load_questions(f)
    f.write_text('[[q]]\nid="a"\ncategory="nope"\nquery="x"\nexpected=["1"]\n', encoding="utf-8")
    with pytest.raises(ValueError, match="unknown category"):
        E.load_questions(f)


def test_example_question_files_are_valid():
    from pathlib import Path
    from hindsight import eval_answers
    ev = Path(__file__).resolve().parent.parent / "eval"
    qs = E.load_questions(ev / "questions.example.toml")
    assert {q.category for q in qs} == set(E.CATEGORIES)
    assert len(eval_answers.load(ev / "answer_questions.example.toml")) >= 3


def test_run_end_to_end_with_fake_embedder(conn, tmp_path):
    qs = [E.Question("k", "keyword", "garlic", ["100"]),
          E.Question("m", "paraphrase", "deworm", ["100"]),
          E.Question("x", "cross_lang", "大蒜", ["600"])]
    report = E.run(conn, f"mem-{id(conn)}", tmp_path, qs, [{"provider": "fake"}], log=lambda *_: None)
    by = {s["label"]: s for s in report["summaries"]}
    assert by["keyword only (mode A)"]["hit@5"] == pytest.approx(1 / 3)      # only the exact word query
    assert by["hybrid · fake-1"]["hit@5"] == 1.0 and by["meaning · fake-1"]["hit@10"] == 1.0
    assert "fake:fake-1" in report["similarity"]
    md = E.to_markdown(report, qs)
    assert "| hybrid · fake-1 | " in md and "Misses" in md
    md_path, js_path = E.save(report, qs, tmp_path / "out")
    assert md_path.exists() and js_path.exists()


def test_run_rejects_unknown_expected_ids(conn, tmp_path):
    with pytest.raises(ValueError, match="not in the database"):
        E.run(conn, "k", tmp_path, [E.Question("k", "keyword", "x", ["999"])], [], log=lambda *_: None)
