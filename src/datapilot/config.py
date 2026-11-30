# -*- coding: utf-8 -*-
"""运行时配置：从环境变量 / .env 读取模型端点与执行参数。

设计要点
--------
1. 端点与运行参数分离，方便 CLI 覆盖、方便测试注入；
2. 主端点不可用时可自动切换备用端点（多供应商容灾）；
3. 没有 API Key 时自动降级到 ``offline`` 规划器，保证仓库 clone 下来即可跑通全链路。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

try:  # python-dotenv 为可选依赖，缺失时退化为纯环境变量
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover - 依赖缺失时才触发
    pass

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"
PROVIDER_AUTO = "auto"
PROVIDER_OPENAI = "openai"
PROVIDER_OFFLINE = "offline"


@dataclass
class Endpoint:
    """一个 OpenAI 兼容端点（OpenAI / DeepSeek / 火山方舟 / 智谱 均可）。"""

    api_key: str = ""
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    name: str = "primary"

    def ready(self) -> bool:
        return bool(self.api_key and self.base_url and self.model)

    def masked(self) -> dict:
        key = self.api_key or ""
        masked_key = f"{key[:4]}...{key[-4:]}" if len(key) > 8 else ("<empty>" if not key else "***")
        return {"name": self.name, "base_url": self.base_url, "model": self.model, "api_key": masked_key}


def _env(*names: str, default: str = "") -> str:
    for name in names:
        value = os.environ.get(name)
        if value:
            return value.strip()
    return default


@dataclass
class Settings:
    """一次运行的全部可调参数。"""

    provider: str = PROVIDER_AUTO
    primary: Endpoint = field(default_factory=Endpoint)
    fallback: Optional[Endpoint] = None
    temperature: float = 0.1
    max_tokens: int = 8192
    report_max_tokens: int = 16384
    max_rounds: int = 12
    max_code_retries: int = 3
    prompt_budget_chars: int = 24000
    request_timeout: float = 180.0
    output_dir: str = "outputs"
    generate_docx: bool = True

    # ------------------------------------------------------------------ 构造
    @classmethod
    def from_env(cls, provider: Optional[str] = None, **overrides) -> "Settings":
        primary = Endpoint(
            api_key=_env("DATAPILOT_API_KEY", "OPENAI_API_KEY"),
            base_url=_env("DATAPILOT_BASE_URL", "OPENAI_BASE_URL", default=DEFAULT_BASE_URL),
            model=_env("DATAPILOT_MODEL", "OPENAI_MODEL", default=DEFAULT_MODEL),
            name="primary",
        )
        fallback_key = _env("DATAPILOT_FALLBACK_API_KEY")
        fallback = None
        if fallback_key:
            fallback = Endpoint(
                api_key=fallback_key,
                base_url=_env("DATAPILOT_FALLBACK_BASE_URL", default=DEFAULT_BASE_URL),
                model=_env("DATAPILOT_FALLBACK_MODEL", default=DEFAULT_MODEL),
                name="fallback",
            )

        settings = cls(
            provider=(provider or _env("DATAPILOT_PROVIDER", default=PROVIDER_AUTO)).lower(),
            primary=primary,
            fallback=fallback,
            temperature=float(_env("DATAPILOT_TEMPERATURE", default="0.1")),
            max_rounds=int(_env("DATAPILOT_MAX_ROUNDS", default="12")),
            output_dir=_env("DATAPILOT_OUTPUT_DIR", default="outputs"),
        )
        for key, value in overrides.items():
            if value is not None and hasattr(settings, key):
                setattr(settings, key, value)
        return settings

    # ------------------------------------------------------------- 决策/校验
    def resolved_provider(self) -> str:
        """把 ``auto`` 解析成实际可用的 provider。"""
        if self.provider in (PROVIDER_OPENAI, PROVIDER_OFFLINE):
            return self.provider
        return PROVIDER_OPENAI if self.primary.ready() else PROVIDER_OFFLINE

    def validate(self) -> None:
        provider = self.resolved_provider()
        if provider == PROVIDER_OPENAI and not self.primary.ready():
            raise ValueError("provider=openai 但缺少模型配置，请设置 DATAPILOT_API_KEY / OPENAI_API_KEY")
        if self.max_rounds < 1:
            raise ValueError("max_rounds 必须 >= 1")

    def session_root(self) -> Path:
        return Path(self.output_dir).expanduser().resolve()

    def describe(self) -> dict:
        payload = {
            "provider": self.resolved_provider(),
            "primary": self.primary.masked(),
            "fallback": self.fallback.masked() if self.fallback else None,
            "temperature": self.temperature,
            "max_rounds": self.max_rounds,
            "output_dir": str(self.session_root()),
        }
        return payload
