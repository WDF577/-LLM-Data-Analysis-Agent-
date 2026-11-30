# -*- coding: utf-8 -*-
"""LLM 抽象层：统一的响应协议解析 + 客户端接口。

协议（与 prompts.py 中的 YAML 契约一致）：
```yaml
action: generate_code | collect_figures | analysis_complete
reasoning: ...
code: | ...
figures_to_collect: [{filename, file_path, description, analysis}]
final_report: | ...
```
解析层刻意写得宽容：真实模型经常漏写 ```yaml 围栏、把 code 包在 ```python 里、
或者直接返回纯文本，这些情况都必须能落到 ``generate_code``，否则整个循环会卡死。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, runtime_checkable

import yaml

ACTION_CODE = "generate_code"
ACTION_COLLECT = "collect_figures"
ACTION_DONE = "analysis_complete"
VALID_ACTIONS = (ACTION_CODE, ACTION_COLLECT, ACTION_DONE)

_FENCE_YAML = re.compile(r"```(?:yaml|yml)\s*(.*?)```", re.S | re.I)
_FENCE_ANY = re.compile(r"```(?:\w+)?\s*(.*?)```", re.S)
_FENCE_PY = re.compile(r"```(?:python|py|ipython)\s*(.*?)```", re.S | re.I)


class LLMError(RuntimeError):
    """模型调用失败（含配置缺失、网络错误、重试耗尽）。"""


@dataclass
class Figure:
    filename: str = ""
    path: str = ""
    description: str = ""
    analysis: str = ""

    def resolve(self, session_dir: str | Path) -> Optional[Path]:
        """把模型给的路径解析成真实文件：绝对路径 / 相对会话目录 / 仅文件名。"""
        session = Path(session_dir)
        candidates: List[Path] = []
        if self.path:
            raw = Path(self.path)
            candidates.append(raw)
            if not raw.is_absolute():
                candidates.append(session / raw)
                candidates.append(session / raw.name)
        if self.filename:
            candidates.append(session / self.filename)
        for candidate in candidates:
            try:
                if candidate.is_file():
                    return candidate.resolve()
            except OSError:
                continue
        return None

    def as_dict(self) -> Dict[str, str]:
        return {"filename": self.filename, "path": self.path, "description": self.description, "analysis": self.analysis}


@dataclass
class Step:
    action: str = ACTION_CODE
    reasoning: str = ""
    code: str = ""
    figures: List[Figure] = field(default_factory=list)
    final_report: str = ""
    next_steps: List[str] = field(default_factory=list)
    raw: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action,
            "reasoning": self.reasoning,
            "code": self.code,
            "figures": [f.as_dict() for f in self.figures],
            "has_final_report": bool(self.final_report),
            "next_steps": self.next_steps,
        }


@runtime_checkable
class LLMClient(Protocol):
    """所有客户端只需实现 ``complete``；``bind`` 为可选的运行期上下文注入。"""

    name: str

    def complete(
        self,
        system_prompt: str,
        prompt: str,
        *,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
    ) -> str:  # pragma: no cover - 协议定义
        ...


# --------------------------------------------------------------------- 解析
def _load_yaml(text: str) -> Optional[Dict[str, Any]]:
    try:
        data = yaml.safe_load(text)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def parse_step(raw: str, session_dir: str | Path | None = None) -> Step:
    """把模型原始输出解析成 :class:`Step`。"""
    raw = raw or ""
    step = Step(raw=raw)

    payload: Optional[Dict[str, Any]] = None
    match = _FENCE_YAML.search(raw)
    if match:
        payload = _load_yaml(match.group(1))
    if payload is None:
        payload = _load_yaml(raw.strip())
    if payload is None:
        for block in _FENCE_ANY.findall(raw):
            payload = _load_yaml(block)
            if payload:
                break
    if payload is None:
        # 尝试宽松 JSON（部分模型会输出 JSON）
        try:
            candidate = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
            payload = candidate if isinstance(candidate, dict) else None
        except Exception:
            payload = None

    if payload:
        action = str(payload.get("action") or "").strip()
        step.reasoning = str(payload.get("reasoning") or "").strip()
        code = payload.get("code")
        if isinstance(code, list):  # 少数模型会把代码拆成行列表
            code = "\n".join(str(line) for line in code)
        step.code = (code or "").strip()
        step.final_report = str(payload.get("final_report") or "").strip()
        next_steps = payload.get("next_steps")
        if isinstance(next_steps, list):
            step.next_steps = [str(item) for item in next_steps]
        figures = payload.get("figures_to_collect") or payload.get("figures") or []
        if isinstance(figures, dict):
            figures = [figures]
        if isinstance(figures, list):
            for item in figures:
                if not isinstance(item, dict):
                    continue
                step.figures.append(
                    Figure(
                        filename=str(item.get("filename") or item.get("file_name") or "").strip(),
                        path=str(item.get("file_path") or item.get("path") or "").strip(),
                        description=str(item.get("description") or "").strip(),
                        analysis=str(item.get("analysis") or "").strip(),
                    )
                )
        if action in VALID_ACTIONS:
            step.action = action
        elif step.final_report and not step.code:
            step.action = ACTION_DONE
        elif step.figures and not step.code:
            step.action = ACTION_COLLECT

    # ---- 兜底推断：模型没给出可用 action 时按内容猜
    if step.action == ACTION_CODE and not step.code:
        py_match = _FENCE_PY.search(raw) or _FENCE_ANY.search(raw)
        if py_match:
            step.code = py_match.group(1).strip()
    if step.action == ACTION_CODE and not step.code and step.final_report:
        step.action = ACTION_DONE
    return step


def resolve_figures(figures: List[Figure], session_dir: str | Path) -> List[Figure]:
    """把图片路径补全为真实路径（模型常写相对路径或只给文件名）。"""
    resolved: List[Figure] = []
    for figure in figures:
        real = figure.resolve(session_dir)
        if real is not None:
            figure.path = str(real)
            if not figure.filename:
                figure.filename = real.name
            resolved.append(figure)
    return resolved
