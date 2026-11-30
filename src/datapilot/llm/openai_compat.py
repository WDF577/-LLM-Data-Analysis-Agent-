# -*- coding: utf-8 -*-
"""OpenAI 兼容客户端：重试 + 主备端点容灾 + 参数兼容性降级。"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List, Optional

from ..config import Endpoint
from .base import LLMError

try:  # 允许在未安装 openai 的环境里 import 整个包（离线模式）
    from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError, AsyncOpenAI
except Exception:  # pragma: no cover
    AsyncOpenAI = None  # type: ignore
    APIConnectionError = APITimeoutError = APIError = APIStatusError = Exception  # type: ignore


RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504}


class OpenAICompatClient:
    """同步门面 + 异步实现，避免在 notebook / CLI 中到底散落 ``asyncio.run``。"""

    name = "openai"

    def __init__(
        self,
        primary: Endpoint,
        fallback: Optional[Endpoint] = None,
        *,
        timeout: float = 180.0,
        max_retries: int = 2,
        backoff: float = 1.5,
    ) -> None:
        if AsyncOpenAI is None:  # pragma: no cover
            raise LLMError("未安装 openai SDK，请执行 pip install openai 或使用 --provider offline")
        if not primary.ready():
            raise LLMError("主端点配置不完整（缺少 api_key / base_url / model）")
        self.primary = primary
        self.fallback = fallback if (fallback and fallback.ready()) else None
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff
        self.usage: List[Dict[str, Any]] = []

    # ------------------------------------------------------------------ 同步入口
    def complete(
        self,
        system_prompt: str,
        prompt: str,
        *,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
    ) -> str:
        try:
            return asyncio.run(self.acomplete(system_prompt, prompt, max_tokens=max_tokens, temperature=temperature))
        except RuntimeError as exc:  # 已有事件循环（如 Jupyter）时退化为新线程
            if "asyncio.run() cannot be called" not in str(exc):
                raise
            import concurrent.futures

            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(
                    lambda: asyncio.run(
                        self.acomplete(system_prompt, prompt, max_tokens=max_tokens, temperature=temperature)
                    )
                ).result()

    # ------------------------------------------------------------------ 异步实现
    async def acomplete(
        self,
        system_prompt: str,
        prompt: str,
        *,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
    ) -> str:
        messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": prompt}]
        errors: List[str] = []
        for endpoint in [self.primary] + ([self.fallback] if self.fallback else []):
            try:
                text = await self._call_endpoint(endpoint, messages, max_tokens=max_tokens, temperature=temperature)
                if text.strip():
                    return text
                errors.append(f"{endpoint.name}: 返回内容为空")
            except LLMError as exc:
                errors.append(f"{endpoint.name}: {exc}")
                continue
        raise LLMError("所有端点均调用失败 -> " + " | ".join(errors))

    async def _call_endpoint(
        self,
        endpoint: Endpoint,
        messages: List[Dict[str, str]],
        *,
        max_tokens: Optional[int],
        temperature: Optional[float],
    ) -> str:
        payload: Dict[str, Any] = {"model": endpoint.model, "messages": messages}
        if max_tokens:
            payload["max_tokens"] = max_tokens
        if temperature is not None:
            payload["temperature"] = temperature

        last_error = ""
        for attempt in range(self.max_retries + 1):
            client = AsyncOpenAI(api_key=endpoint.api_key, base_url=endpoint.base_url, timeout=self.timeout)
            try:
                response = await client.chat.completions.create(**payload)  # type: ignore[arg-type]
                self._record_usage(response, endpoint)
                content = response.choices[0].message.content or ""
                return content
            except APIStatusError as exc:  # type: ignore[misc]
                body = ""
                try:
                    body = exc.response.text[:400]
                except Exception:
                    pass
                # 新模型（o1/gpt-5 系）只接受 max_completion_tokens
                if exc.status_code == 400 and "max_tokens" in body and "max_tokens" in payload:
                    payload.pop("max_tokens", None)
                    payload["max_completion_tokens"] = max_tokens
                    continue
                last_error = f"HTTP {exc.status_code}: {body or exc}"
                if exc.status_code in RETRYABLE_STATUS and attempt < self.max_retries:
                    await asyncio.sleep(self.backoff ** attempt)
                    continue
                raise LLMError(last_error) from exc
            except (APIConnectionError, APITimeoutError) as exc:  # type: ignore[misc]
                last_error = f"网络错误: {exc}"
                if attempt < self.max_retries:
                    await asyncio.sleep(self.backoff ** attempt)
                    continue
                raise LLMError(last_error) from exc
            except APIError as exc:  # type: ignore[misc]
                raise LLMError(f"API 错误: {exc}") from exc
            finally:
                try:
                    await client.close()
                except Exception:
                    pass
        raise LLMError(last_error or "未知调用失败")

    def _record_usage(self, response: Any, endpoint: Endpoint) -> None:
        usage = getattr(response, "usage", None)
        if not usage:
            return
        self.usage.append(
            {
                "endpoint": endpoint.name,
                "model": endpoint.model,
                "prompt_tokens": getattr(usage, "prompt_tokens", None),
                "completion_tokens": getattr(usage, "completion_tokens", None),
            }
        )

    def close(self) -> None:
        """兼容接口：异步客户端按请求创建，无需显式关闭。"""
        return None
