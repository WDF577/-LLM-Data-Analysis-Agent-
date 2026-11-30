# -*- coding: utf-8 -*-
"""LLM 客户端工厂：按配置选择真实模型或离线基线。"""
from __future__ import annotations

from typing import Optional

from ..config import PROVIDER_OFFLINE, Settings
from .base import ACTION_CODE, ACTION_COLLECT, ACTION_DONE, Figure, LLMClient, LLMError, Step, parse_step, resolve_figures
from .offline import OfflinePlanner, Profile
from .openai_compat import OpenAICompatClient

__all__ = [
    "ACTION_CODE",
    "ACTION_COLLECT",
    "ACTION_DONE",
    "Figure",
    "LLMClient",
    "LLMError",
    "Step",
    "OfflinePlanner",
    "OpenAICompatClient",
    "Profile",
    "create_client",
    "parse_step",
    "resolve_figures",
]


def create_client(settings: Optional[Settings] = None) -> LLMClient:
    """根据 ``Settings.resolved_provider()`` 返回客户端实例。"""
    settings = settings or Settings.from_env()
    if settings.resolved_provider() == PROVIDER_OFFLINE:
        return OfflinePlanner()
    return OpenAICompatClient(
        primary=settings.primary,
        fallback=settings.fallback,
        timeout=settings.request_timeout,
    )
