# -*- coding: utf-8 -*-
"""DataPilot —— 基于 LLM 的自愈式数据分析智能体。

对外只暴露四样东西：配置、智能体、执行器、客户端工厂。
"""
from __future__ import annotations

from .agent import DataAnalysisAgent, RunResult
from .config import Endpoint, Settings
from .executor import CodeExecutor, ExecutionResult
from .llm import create_client
from .session import create_session_dir

__version__ = "1.0.0"
__all__ = [
    "DataAnalysisAgent",
    "RunResult",
    "Settings",
    "Endpoint",
    "CodeExecutor",
    "ExecutionResult",
    "create_client",
    "create_session_dir",
    "quick_analysis",
    "__version__",
]


def quick_analysis(
    query: str,
    files=None,
    output_dir: str = "outputs",
    max_rounds: int = 12,
    settings: Settings | None = None,
) -> RunResult:
    """一行代码跑完整分析：``quick_analysis("看收入趋势", ["data.csv"])``。"""
    settings = settings or Settings.from_env()
    settings.output_dir = output_dir
    settings.max_rounds = max_rounds
    agent = DataAnalysisAgent(create_client(settings), settings)
    return agent.analyze(query, files)
