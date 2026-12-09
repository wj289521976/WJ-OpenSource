import importlib

from speakbook import config


def test_strips_label_prefix(monkeypatch):
    monkeypatch.setenv("TENCENT_SECRET_ID", "SecretId: AKIDexample")
    monkeypatch.setenv("TENCENT_SECRET_KEY", "SecretKey: examplekey")
    assert config.get("TENCENT_SECRET_ID") == "AKIDexample"
    assert config.get("TENCENT_SECRET_KEY") == "examplekey"


def test_strips_quotes(monkeypatch):
    monkeypatch.setenv("VOLC_API_KEY", '"abc"')
    assert config.get("VOLC_API_KEY") == "abc"


def test_empty(monkeypatch):
    monkeypatch.delenv("ALIYUN_API_KEY", raising=False)
    assert config.get("ALIYUN_API_KEY") == ""
