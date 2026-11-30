# -*- coding: utf-8 -*-
"""命令行入口：``datapilot run`` / ``datapilot demo`` / ``datapilot doctor``。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__
from .agent import DataAnalysisAgent
from .config import PROVIDER_AUTO, PROVIDER_OFFLINE, PROVIDER_OPENAI, Settings
from .llm import create_client

EXAMPLE_NAME = "贵州茅台利润表.csv"


def _example_data() -> Path:
    """定位仓库内置示例数据（源码运行 / 安装后都可用）。"""
    candidates = [
        Path(__file__).resolve().parents[2] / "examples" / "data" / EXAMPLE_NAME,
        Path.cwd() / "examples" / "data" / EXAMPLE_NAME,
        Path.cwd() / EXAMPLE_NAME,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise SystemExit("未找到示例数据，请用 -d/--data 指定 CSV 文件。")


def _build_settings(args: argparse.Namespace) -> Settings:
    settings = Settings.from_env(provider=args.provider)
    if getattr(args, "api_key", None):
        settings.primary.api_key = args.api_key
    if getattr(args, "base_url", None):
        settings.primary.base_url = args.base_url
    if getattr(args, "model", None):
        settings.primary.model = args.model
    if getattr(args, "out", None):
        settings.output_dir = args.out
    if getattr(args, "max_rounds", None):
        settings.max_rounds = args.max_rounds
    if getattr(args, "no_docx", False):
        settings.generate_docx = False
    settings.validate()
    return settings


def _run(settings: Settings, query: str, files: List[str], verbose: bool = True) -> int:
    agent = DataAnalysisAgent(create_client(settings), settings, verbose=verbose)
    result = agent.analyze(query, files)
    print("\n" + "=" * 68)
    print(f"会话目录 : {result.session_dir}")
    print(f"分析轮数 : {result.rounds}")
    print(f"图表数量 : {len(result.figures)}")
    print(f"Markdown : {result.report_path}")
    print(f"Word     : {result.docx_path}")
    print("=" * 68)
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    settings = _build_settings(args)
    return _run(settings, args.query, [str(Path(p).expanduser()) for p in args.data], verbose=not args.quiet)


def cmd_demo(args: argparse.Namespace) -> int:
    args.data = [str(_example_data())]
    args.query = args.query or "基于贵州茅台利润表，输出五个关键财务指标并绘制图表，最后生成一份分析汇报。"
    settings = _build_settings(args)
    print(f"使用示例数据: {args.data[0]}")
    return _run(settings, args.query, args.data, verbose=not args.quiet)


def cmd_doctor(_: argparse.Namespace) -> int:
    print(f"DataPilot {__version__}")
    print(f"Python   : {sys.version.split()[0]} ({sys.executable})")
    checks = []
    for module in ("pandas", "numpy", "matplotlib", "duckdb", "openai", "yaml", "docx"):
        try:
            __import__(module)
            checks.append((module, "OK", ""))
        except Exception as exc:  # noqa: BLE001
            checks.append((module, "MISSING", str(exc)))
    for name, status, detail in checks:
        print(f"依赖 {name:<12}: {status} {detail}")

    from .plotting import configure_chinese_matplotlib

    font_info = configure_chinese_matplotlib()
    print(f"中文字体 : {font_info['chinese_font'] or '未找到中文字体（报告中中文会显示为方块）'}")

    settings = Settings.from_env()
    print(f"provider : {settings.resolved_provider()}（请求值 {settings.provider}）")
    print(f"端点     : {settings.primary.masked()}")
    out = settings.session_root()
    try:
        out.mkdir(parents=True, exist_ok=True)
        probe = out / ".datapilot-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        print(f"输出目录 : {out}（可写）")
    except Exception as exc:  # noqa: BLE001
        print(f"输出目录 : {out}（不可写: {exc}）")
    return 0


def cmd_version(_: argparse.Namespace) -> int:
    print(f"datapilot {__version__}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="datapilot", description="DataPilot —— 基于 LLM 的自愈式数据分析智能体")
    parser.add_argument("-v", "--version", action="version", version=f"datapilot {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_common(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("-q", "--query", default="", help="自然语言分析需求")
        sub.add_argument("--provider", default=PROVIDER_AUTO, choices=[PROVIDER_AUTO, PROVIDER_OPENAI, PROVIDER_OFFLINE])
        sub.add_argument("--model", help="覆盖模型名")
        sub.add_argument("--base-url", dest="base_url", help="覆盖 API Base URL")
        sub.add_argument("--api-key", dest="api_key", help="覆盖 API Key（更推荐用环境变量）")
        sub.add_argument("-o", "--out", help="输出根目录，默认 outputs")
        sub.add_argument("--max-rounds", dest="max_rounds", type=int, help="最大分析轮数，默认 12")
        sub.add_argument("--no-docx", dest="no_docx", action="store_true", help="不导出 Word 报告")
        sub.add_argument("--quiet", action="store_true", help="精简日志")

    run_parser = subparsers.add_parser("run", help="分析指定数据文件")
    run_parser.add_argument("-d", "--data", nargs="+", required=True, help="一个或多个 CSV/数据文件")
    add_common(run_parser)
    run_parser.set_defaults(func=cmd_run)

    demo_parser = subparsers.add_parser("demo", help="用内置示例数据跑一遍完整流程")
    add_common(demo_parser)
    demo_parser.set_defaults(func=cmd_demo)

    doctor_parser = subparsers.add_parser("doctor", help="环境自检")
    doctor_parser.set_defaults(func=cmd_doctor)

    version_parser = subparsers.add_parser("version", help="打印版本")
    version_parser.set_defaults(func=cmd_version)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print("\n已中断")
        return 130
    except Exception as exc:  # noqa: BLE001 - CLI 顶层兜底，打印可读错误
        print(f"[错误] {exc}", file=sys.stderr)
        if "--debug" in (argv or sys.argv):
            raise
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
