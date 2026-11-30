"""Choosing a model by name: kev (default), qwen, apple, or a custom .gguf."""
import hashlib
import subprocess
from pathlib import Path

import pytest

import classify
import route
import setup


def _smart(tmp_path, text):
    rules = tmp_path / "rules.toml"
    rules.write_text(text)
    return route.load_config(rules, None).smart


@pytest.mark.parametrize("text, backend, path", [
    ("", "llama.cpp", "~/models/Kev-4B-Q4_K_M.gguf"),  # nothing set: KEV
    ('[smart_sort]\nmodel = "qwen"\nmodels_dir = "/m"\n', "llama.cpp", "/m/Qwen_Qwen3.5-9B-Q4_K_M.gguf"),
    ('[smart_sort]\nmodel = "apple"\nmodel_path = "/x.gguf"\n', "apple", None),
    ('[smart_sort]\nmodel_path = "/x.gguf"\n', "llama.cpp", "/x.gguf"),  # older configs
    ('[smart_sort]\nbackend = "apple"\n', "apple", None),
    ('[smart_sort]\nmodel = "kev"\nbackend = "apple"\n', "llama.cpp", "~/models/Kev-4B-Q4_K_M.gguf"),
])
def test_model_names_resolve(tmp_path, text, backend, path):
    smart = _smart(tmp_path, text)
    assert smart.backend == backend
    assert smart.model_path == (Path(path).expanduser() if path else None)


def test_unknown_model_name_fails_before_routing(tmp_path):
    with pytest.raises(ValueError, match="kev, qwen, apple, custom"):
        _smart(tmp_path, '[smart_sort]\nmodel = "gpt"\n')


def _fake_kev(monkeypatch, data=b"GGUF"):
    m = classify.Gguf("kev.gguf", "https://example.invalid/kev.gguf",
                      hashlib.sha256(data).hexdigest(), len(data))
    monkeypatch.setitem(classify.MODELS, "kev", m)
    return m


def test_fetch_model_downloads_checks_and_renames(tmp_path, monkeypatch):
    _fake_kev(monkeypatch)
    calls = []

    def curl(cmd, check):
        calls.append(cmd)
        Path(cmd[cmd.index("-o") + 1]).write_bytes(b"GGUF")

    path = setup.fetch_model("kev", tmp_path / "models", run=curl)
    assert path == tmp_path / "models/kev.gguf" and path.read_bytes() == b"GGUF"
    assert "-C" in calls[0] and calls[0][-1] == "https://example.invalid/kev.gguf"
    assert setup.fetch_model("kev", tmp_path / "models", run=None) == path  # present: no download


def test_fetch_model_rejects_a_corrupted_download(tmp_path, monkeypatch):
    _fake_kev(monkeypatch)
    curl = lambda cmd, check: Path(cmd[cmd.index("-o") + 1]).write_bytes(b"EVIL")
    with pytest.raises(SystemExit, match="corrupted"):
        setup.fetch_model("kev", tmp_path, run=curl)
    assert list(tmp_path.iterdir()) == []


def test_choose_model_by_name_sets_only_the_name(tmp_path, monkeypatch):
    _fake_kev(monkeypatch)
    monkeypatch.setattr(setup, "REPO", tmp_path)
    (tmp_path / "rules.local.default.toml").write_text("[smart_sort]\n")
    local = tmp_path / "rules.local.toml"
    local.write_text(f'[smart_sort]\nmodels_dir = "{tmp_path}"\nthreshold = 0.5\n')
    (tmp_path / "kev.gguf").write_bytes(b"GGUF")
    setup.choose_model("kev", local)
    assert 'model = "kev"' in local.read_text() and "threshold = 0.5" in local.read_text()
    smart = route.load_config(tmp_path / "rules.local.default.toml", local).smart
    assert smart.model_path == tmp_path / "kev.gguf"


def test_choose_model_rejects_an_unknown_name(tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "REPO", tmp_path)
    with pytest.raises(SystemExit, match="kev, qwen, apple"):
        setup.choose_model("gpt", tmp_path / "rules.local.toml")
    assert not (tmp_path / "rules.local.toml").exists()


def test_apple_defaults_to_its_own_threshold_and_accepts_topics():
    seen = []

    def runner(cmd, **kw):
        seen.append(kw.get("input"))
        return subprocess.CompletedProcess(cmd, 0, '{"folder": "Taxes", "confidence": 0.85}', "")

    cands = [classify.Candidate(name="Taxes", path=Path("/d/Taxes"), examples=())]
    ai = classify.AppleIntelligence(runner=runner)
    assert ai.classify("w2", cands, [], None, topics=("Taxes",)).folder is None  # 0.85 < 0.9
    assert ai.classify("w2", cands, [], 0.8).folder == "Taxes"
