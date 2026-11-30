# -*- coding: utf-8 -*-
"""配置解析与 CLI 冒烟测试。"""
from __future__ import annotations

import pytest

from datapilot.cli import main
from datapilot.config import Endpoint, Settings


def test_auto_provider_falls_back_to_offline(monkeypatch):
    monkeypatch.delenv("DATAPILOT_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    settings = Settings.from_env(provider="auto")
    assert settings.resolved_provider() == "offline"


def test_openai_provider_requires_key():
    settings = Settings.from_env(provider="openai")
    settings.primary = Endpoint(api_key="", base_url="https://api.example.com/v1", model="m")
    with pytest.raises(ValueError):
        settings.validate()


def test_endpoint_masking_hides_secret():
    endpoint = Endpoint(api_key="sk-1234567890abcdef", model="m")
    masked = endpoint.masked()
    assert masked["api_key"].startswith("sk-1")
    assert "1234567890" not in masked["api_key"]


def test_cli_version(capsys):
    assert main(["version"]) == 0
    assert "datapilot" in capsys.readouterr().out


def test_cli_doctor(capsys):
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "Python" in out and "provider" in out


def test_cli_missing_data_returns_error_code(tmp_path, capsys):
    code = main(["run", "-d", str(tmp_path / "nope.csv"), "-q", "分析"])
    assert code == 1
    assert "错误" in capsys.readouterr().err
