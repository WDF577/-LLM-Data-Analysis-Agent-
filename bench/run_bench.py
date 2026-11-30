# -*- coding: utf-8 -*-
"""小型评测集跑分器：把「跑通了」变成「跑得怎么样」。

跑法::

    python bench/make_datasets.py                     # 先生成数据集
    python bench/run_bench.py --provider offline      # 零成本：全部任务
    python bench/run_bench.py --provider openai --only T01,T03,T05   # 真实模型抽测

产物::

    bench/results/<provider>/metrics.csv     每个任务一行
    bench/results/<provider>/report.md       可直接贴进 README 的表格
    bench/results/<provider>/summary.json    聚合指标
    bench/results/<provider>/sessions/...    每次运行的会话目录（图表 / trace / 报告）
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from datapilot import DataAnalysisAgent, Settings, create_client

HERE = Path(__file__).resolve().parent
PROMPT_MARKERS = ("思考:", "代码执行:", "第 ", "启动")


@dataclass
class TaskResult:
    task_id: str
    dataset: str
    query: str
    provider: str
    status: str = "failed"          # ok / partial / failed / error
    rounds: int = 0
    duration: float = 0.0
    charts: int = 0
    report_chars: int = 0
    failed_execs: int = 0           # 执行失败的轮次数（自愈压力）
    keywords_found: str = ""
    missing_keywords: str = ""
    tokens: int = 0
    session: str = ""
    error: str = ""

    def as_row(self) -> Dict[str, Any]:
        data = asdict(self)
        data["duration"] = round(self.duration, 1)
        return data


def _load_tasks(path: Path) -> List[Dict[str, Any]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data["tasks"]


def _count_failed_execs(trace_path: Path) -> int:
    if not trace_path or not trace_path.is_file():
        return 0
    count = 0
    for line in trace_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        execution = record.get("execution") or {}
        if execution and execution.get("success") is False:
            count += 1
    return count


def _sum_tokens(client: Any) -> int:
    usage = getattr(client, "usage", None) or []
    total = 0
    for item in usage:
        total += int(item.get("prompt_tokens") or 0) + int(item.get("completion_tokens") or 0)
    return total


def run_task(task: Dict[str, Any], datasets: Path, provider: str, out_root: Path, max_rounds: int) -> TaskResult:
    result = TaskResult(
        task_id=task["id"],
        dataset=task["dataset"],
        query=task["query"],
        provider=provider,
    )
    data_path = datasets / task["dataset"]
    if not data_path.is_file():
        result.status = "error"
        result.error = f"数据集缺失: {data_path}"
        return result

    settings = Settings.from_env(provider=provider)
    settings.output_dir = str(out_root / "sessions")
    settings.max_rounds = max_rounds
    settings.generate_docx = False          # 评测只关心正文与图表，跳过 Word 省时

    client = create_client(settings)
    agent = DataAnalysisAgent(client, settings, verbose=False)

    started = time.time()
    try:
        run = agent.analyze(task["query"], [str(data_path)], session_name=f"{task['id']}-{data_path.stem}")
    except Exception as exc:  # noqa: BLE001 - 评测要记录失败而不是崩掉
        result.status = "error"
        result.error = f"{type(exc).__name__}: {exc}"
        result.duration = time.time() - started
        return result

    result.duration = time.time() - started
    result.rounds = run.rounds
    result.charts = len(run.figures)
    result.session = str(run.session_dir)
    result.tokens = _sum_tokens(client)
    result.failed_execs = _count_failed_execs(run.trace_path) if run.trace_path else 0

    report = ""
    if run.report_path and Path(run.report_path).is_file():
        report = Path(run.report_path).read_text(encoding="utf-8")
    result.report_chars = len(report)

    must_have = task.get("must_have") or []
    found = [word for word in must_have if word in report]
    missing = [word for word in must_have if word not in report]
    result.keywords_found = "/".join(found)
    result.missing_keywords = "/".join(missing)

    min_charts = int(task.get("min_charts", 0))
    if not report:
        result.status = "failed"
        result.error = "没有生成报告"
    elif result.charts < min_charts or missing:
        result.status = "partial"
    else:
        result.status = "ok"
    return result


def summarize(results: List[TaskResult]) -> Dict[str, Any]:
    ok = [r for r in results if r.status == "ok"]
    durations = [r.duration for r in results if r.duration]
    rounds = [r.rounds for r in results if r.rounds]
    charts = [r.charts for r in results]
    return {
        "tasks": len(results),
        "ok": len(ok),
        "partial": sum(1 for r in results if r.status == "partial"),
        "failed": sum(1 for r in results if r.status == "failed"),
        "error": sum(1 for r in results if r.status == "error"),
        "completion_rate": round(len(ok) / len(results), 3) if results else 0.0,
        "median_duration_s": round(statistics.median(durations), 1) if durations else 0.0,
        "max_duration_s": round(max(durations), 1) if durations else 0.0,
        "avg_rounds": round(statistics.mean(rounds), 2) if rounds else 0.0,
        "avg_charts": round(statistics.mean(charts), 2) if charts else 0.0,
        "total_failed_execs": sum(r.failed_execs for r in results),
        "total_tokens": sum(r.tokens for r in results),
    }


def write_outputs(results: List[TaskResult], summary: Dict[str, Any], out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)

    fields = list(TaskResult(task_id="", dataset="", query="", provider="").as_row().keys())
    with (out / "metrics.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for result in results:
            writer.writerow(result.as_row())

    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    lines = [
        f"# 评测结果（provider={results[0].provider if results else '-'}）",
        "",
        f"- 任务数：**{summary['tasks']}**　合格 **{summary['ok']}**　部分合格 {summary['partial']}　"
        f"失败 {summary['failed']}　异常 {summary['error']}",
        f"- 完成率：**{summary['completion_rate'] * 100:.1f}%**",
        f"- 单任务耗时：中位 **{summary['median_duration_s']}s**，最长 {summary['max_duration_s']}s",
        f"- 平均轮数：**{summary['avg_rounds']}**　平均图表：**{summary['avg_charts']}** 张",
        f"- 执行失败轮次合计：{summary['total_failed_execs']}（自愈压力）",
    ]
    if summary["total_tokens"]:
        lines.append(f"- 总 token：{summary['total_tokens']:,}")
    lines += [
        "",
        "| 任务 | 数据集 | 需求 | 状态 | 轮数 | 耗时(s) | 图表 | 失败轮 | 缺失关键词 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for result in results:
        status_icon = {"ok": "✅", "partial": "🟡", "failed": "❌", "error": "💥"}.get(result.status, "?")
        query = result.query.replace("|", "\\|")
        lines.append(
            f"| {result.task_id} | {result.dataset} | {query} | {status_icon} {result.status} | "
            f"{result.rounds} | {result.duration:.1f} | {result.charts} | {result.failed_execs} | "
            f"{result.missing_keywords or '—'} |"
        )
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="DataPilot 小型评测集")
    parser.add_argument("--provider", default="offline", choices=["offline", "openai", "auto"])
    parser.add_argument("--tasks", default=HERE / "tasks.yaml", type=Path)
    parser.add_argument("--datasets", default=HERE / "datasets", type=Path)
    parser.add_argument("--out", default=HERE / "results", type=Path)
    parser.add_argument("--only", default="", help="只跑指定任务，逗号分隔，如 T01,T05")
    parser.add_argument("--max-rounds", type=int, default=8)
    args = parser.parse_args()

    tasks = _load_tasks(Path(args.tasks))
    if args.only:
        wanted = {item.strip().upper() for item in args.only.split(",") if item.strip()}
        tasks = [task for task in tasks if task["id"].upper() in wanted]
    if not tasks:
        raise SystemExit("没有匹配的任务")

    out = Path(args.out) / args.provider
    print(f"评测 {len(tasks)} 个任务 | provider={args.provider} | 输出 {out}")

    results: List[TaskResult] = []
    for index, task in enumerate(tasks, 1):
        print(f"[{index}/{len(tasks)}] {task['id']} {task['dataset']} …", end="", flush=True)
        result = run_task(task, Path(args.datasets), args.provider, out, args.max_rounds)
        results.append(result)
        print(f" {result.status} | {result.rounds} 轮 | {result.duration:.1f}s | {result.charts} 图")

    summary = summarize(results)
    write_outputs(results, summary, out)

    print("\n" + "=" * 60)
    for key, value in summary.items():
        print(f"{key:<20} {value}")
    print("=" * 60)
    print(f"明细：{out / 'metrics.csv'}")
    print(f"表格：{out / 'report.md'}")


if __name__ == "__main__":
    main()
