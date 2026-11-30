# -*- coding: utf-8 -*-
"""在 PyCharm 里直接点「运行」就能用的模板脚本。

用法：
1. 把 DATA_FILE 改成你自己的 CSV 路径（绝对路径最稳，Windows 反斜杠用 / 或 r"" ）；
2. 把 QUERY 改成你想问的问题；
3. 右键 → Run 'my_run'（或 Ctrl+Shift+F10）。

约定：
- PROVIDER = "auto"：读到 .env 里的 Key 就用真实模型，读不到自动降级离线基线；
- 改成 "offline" 可以零成本试跑流程，改成 "openai" 则强制走模型（Key 缺失会直接报错）。
"""
from __future__ import annotations

from pathlib import Path

from datapilot import DataAnalysisAgent, Settings, create_client

# ============ 只改这三行 ============
DATA_FILE = "examples/data/贵州茅台利润表.csv"      # 你的数据：建议写绝对路径
QUERY = "输出五个关键财务指标并绘制图表，最后生成一份分析汇报"
PROVIDER = "auto"                                   # auto / openai / offline
# ===================================


def main() -> None:
    data_path = Path(DATA_FILE).expanduser()
    if not data_path.is_file():
        raise SystemExit(f"找不到数据文件: {data_path.resolve()}（当前工作目录: {Path.cwd()}）")

    settings = Settings.from_env(provider=PROVIDER)
    settings.output_dir = "outputs"
    settings.max_rounds = 10
    settings.generate_docx = True

    print(f"数据: {data_path.resolve()}")
    print(f"provider: {settings.resolved_provider()} | model: {settings.primary.model}")

    agent = DataAnalysisAgent(create_client(settings), settings, verbose=True)
    result = agent.analyze(QUERY, [str(data_path)])

    print("\n" + "=" * 60)
    print(f"会话目录 : {result.session_dir}")
    print(f"轮数     : {result.rounds}")
    print(f"图表     : {len(result.figures)} 张")
    print(f"Markdown : {result.report_path}")
    print(f"Word     : {result.docx_path}")
    print("=" * 60)


if __name__ == "__main__":
    main()
