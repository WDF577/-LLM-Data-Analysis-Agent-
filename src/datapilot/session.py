# -*- coding: utf-8 -*-
"""会话目录管理：每次分析一个隔离目录，产物不互相污染。"""
from __future__ import annotations

import datetime as _dt
import re
import uuid
from pathlib import Path

_SLUG_STRIP = re.compile(r"[^\w\u4e00-\u9fff-]+")


def slugify(text: str, max_len: int = 24) -> str:
    """把用户需求压缩成可读的目录片段（保留中文）。"""
    cleaned = _SLUG_STRIP.sub("-", (text or "").strip())
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-")
    return cleaned[:max_len] or "session"


def create_session_dir(base: str | Path, query: str, name: str | None = None) -> Path:
    """创建 ``<base>/<timestamp>-<slug>-<rand>`` 目录并返回。"""
    base_path = Path(base).expanduser().resolve()
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    suffix = uuid.uuid4().hex[:6]
    folder = Path(name) if name else Path(f"{stamp}-{slugify(query)}-{suffix}")
    session_dir = base_path / folder
    session_dir.mkdir(parents=True, exist_ok=True)
    return session_dir
