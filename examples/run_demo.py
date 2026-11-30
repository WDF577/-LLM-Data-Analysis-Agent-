# -*- coding: utf-8 -*-
"""最小可读示例：用三行 API 跑一次完整分析。

用法::

    python examples/run_demo.py                      # 离线基线（无需 Key）
    python examples/run_demo.py --provider openai    # 真实模型（需 .env 里配 Key）
"""
from __future__ import annotations

import argparse
from pathlib import Path

from datapilot import DataAnalysisAgent, Settings, create_client

EXAMPLE = Path(__file__).parent / "data" / "贵州茅台利润表.csv"


def main() -> None:
    parser = argparse.ArgumentParser(description="DataPilot 示例脚本")
    parser.add_argument("--provider", default="auto", choices=["auto", "openai", "offline"])
    parser.add_argument("--data", default=str(EXAMPLE))
    parser.add_argument("--query", default="基于茅台利润表，给出五个核心财务指标并绘图，最后生成分析汇报。")
    parser.add_argument("--out", default="outputs")
    parser.add_argument("--rounds", type=int, default=12)
    args = parser.parse_args()

    settings = Settings.from_env(provider=args.provider)
    settings.output_dir = args.out
    settings.max_rounds = args.rounds

    agent = DataAnalysisAgent(create_client(settings), settings)
    result = agent.analyze(args.query, [args.data])

    print(f"\n会话目录: {result.session_dir}")
    print(f"报告: {result.report_path}")
    print(f"Word: {result.docx_path}")


if __name__ == "__main__":
    main()
