# -*- coding: utf-8 -*-
"""会话目录命名。"""
from __future__ import annotations

from datapilot.session import create_session_dir, slugify


def test_slugify_keeps_chinese_and_strips_symbols():
    assert slugify("分析 贵州茅台/利润表!!!") == "分析-贵州茅台-利润表"
    assert slugify("") == "session"
    assert len(slugify("长" * 100)) <= 24


def test_create_session_dir_unique(tmp_path):
    first = create_session_dir(tmp_path, "看收入趋势")
    second = create_session_dir(tmp_path, "看收入趋势")
    assert first.is_dir() and second.is_dir()
    assert first != second
    assert "看收入趋势" in first.name
