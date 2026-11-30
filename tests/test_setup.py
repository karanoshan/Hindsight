"""Setup: the example config is used on first run, model status, and `hindsight setup` with stand-ins."""
import pytest

from hindsight import config, setup


def test_first_run_copies_the_example_config(tmp_path):
    (tmp_path / "config.example.toml").write_text('[ocr]\nprovider = "none"\n[embeddings]\nprovider = "none"\n',
                                                  encoding="utf-8")
    s = config.load(tmp_path)
    assert (tmp_path / "config.toml").exists() and s.embeddings["provider"] == "none"
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "fake"\n', encoding="utf-8")
    assert config.load(tmp_path).embeddings["provider"] == "fake"          # never overwritten afterwards


def test_shipped_example_config_is_valid_and_sensible():
    import tomllib
    from pathlib import Path
    from hindsight import settings_store as ss
    cfg = tomllib.loads((Path(__file__).resolve().parent.parent / "config.example.toml").read_text(encoding="utf-8"))
    assert cfg["embeddings"]["provider"] == "fastembed" and cfg["chat"]["provider"] == "none"
    assert cfg["rerank"]["use_for"] == "ask" and cfg["ocr"]["provider"] == "rapidocr"
    known = {sec: {k: v for k, v in vals.items() if k in ss.SCHEMA.get(sec, {})} for sec, vals in cfg.items()}
    assert ss.validate(known)[1] == []                                     # every value passes Settings checks


def test_status_lists_local_models_only(tmp_path):
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "none"\n[rerank]\nprovider = "none"\n'
                                          '[ocr]\nprovider = "none"\n', encoding="utf-8")
    assert setup.status(config.load(tmp_path)) == []
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "fastembed"\ncache_dir = "nowhere"\n', encoding="utf-8")
    rows = setup.status(config.load(tmp_path))
    assert rows and rows[0]["part"] == "Meaning search" and rows[0]["downloaded"] is False


def test_setup_run_loads_each_model_and_reports_failures(tmp_path, monkeypatch):
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "fake"\n[rerank]\nprovider = "fake"\n'
                                          '[ocr]\nprovider = "none"\n', encoding="utf-8")
    from conftest import FakeReranker
    res = setup.run(config.load(tmp_path), log=lambda *_: None, browser=False)
    assert res == {"Reranker (" + FakeReranker.default_model + ")": "ok"} or all(v == "ok" for v in res.values())
    FakeReranker.fail = True
    res = setup.run(config.load(tmp_path), log=lambda *_: None, browser=False)
    assert any("exploded" in v for v in res.values())


def test_setup_reads_an_image_with_every_ocr_model(tmp_path, monkeypatch):
    """RapidOCR only downloads a model when it first reads an image, so setup must read one per model."""
    pytest.importorskip("cv2")
    from hindsight import ocr
    reads = []

    class Eng:
        model_type = "mobile"
        lang_models = {"hi": "devanagari", "es": "latin"}

        def _get(self, model):
            return lambda img: reads.append((model, img.shape))

        def close(self):
            reads.append("closed")
    monkeypatch.setattr(ocr, "create", lambda cfg: Eng())
    monkeypatch.setattr(ocr, "status", lambda: (True, "ok"))
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "none"\n[rerank]\nprovider = "none"\n'
                                          '[ocr]\nprovider = "rapidocr"\n', encoding="utf-8")
    res = setup.run(config.load(tmp_path), log=lambda *_: None, browser=False)
    assert all(v == "ok" for v in res.values())
    assert [r[0] for r in reads[:-1]] == ["ch", "devanagari", "latin"] and reads[-1] == "closed"
    assert reads[0][1] == (80, 420, 3)


def test_cli_setup(tmp_path, capsys):
    from hindsight.cli import main
    (tmp_path / "config.toml").write_text('[embeddings]\nprovider = "none"\n[rerank]\nprovider = "none"\n'
                                          '[ocr]\nprovider = "none"\n', encoding="utf-8")
    assert main(["--root", str(tmp_path), "setup", "--skip-browser"]) == 0
    assert "All set" in capsys.readouterr().out
