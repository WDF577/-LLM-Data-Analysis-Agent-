# -*- coding: utf-8 -*-
"""智能体主循环：需求 → 规划/写代码 → 执行 → 观察结果 → 修正 → 报告。

与原版（单文件 424 行、把"报告生成"再单独调一次模型）相比的关键改动：
- 单轮协议统一为 ``generate_code / collect_figures / analysis_complete``，循环只有一个出口；
- 加入失败自愈策略：同一错误重复出现时切换策略提示，避免模型原地打转；
- 上下文按字符预算裁剪（保留首轮需求 + 最近若干轮），长任务不会撑爆 token；
- 图表即使模型"忘记登记"也会被执行器自动登记，报告不会丢图；
- 全过程写入 ``trace.jsonl``（每轮动作、代码、耗时、结果），可复现、可观测。
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import Settings
from .executor import CodeExecutor
from .llm.base import (
    ACTION_CODE,
    ACTION_COLLECT,
    ACTION_DONE,
    Figure,
    LLMClient,
    parse_step,
    resolve_figures,
)
from .prompts import render_code_prompt
from .report.docx_writer import markdown_to_docx
from .report.markdown import write_markdown_report
from .session import create_session_dir


@dataclass
class RunResult:
    """一次分析的可序列化结果（CLI / 测试 / 简历里的演示都用它）。"""

    query: str
    files: List[str]
    session_dir: Path
    provider: str
    rounds: int
    figures: List[Figure] = field(default_factory=list)
    report_markdown: str = ""
    report_path: Optional[Path] = None
    docx_path: Optional[Path] = None
    trace_path: Optional[Path] = None
    duration: float = 0.0
    success: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "query": self.query,
            "files": self.files,
            "session_dir": str(self.session_dir),
            "provider": self.provider,
            "rounds": self.rounds,
            "success": self.success,
            "duration": round(self.duration, 2),
            "figures": [f.as_dict() for f in self.figures],
            "report_path": str(self.report_path) if self.report_path else None,
            "docx_path": str(self.docx_path) if self.docx_path else None,
            "trace_path": str(self.trace_path) if self.trace_path else None,
        }


class DataAnalysisAgent:
    """数据分析智能体。"""

    def __init__(
        self,
        client: LLMClient,
        settings: Optional[Settings] = None,
        *,
        output_dir: Optional[str] = None,
        max_rounds: Optional[int] = None,
        generate_docx: Optional[bool] = None,
        verbose: bool = True,
    ) -> None:
        self.client = client
        self.settings = settings or Settings.from_env()
        if output_dir:
            self.settings.output_dir = output_dir
        if max_rounds:
            self.settings.max_rounds = max_rounds
        if generate_docx is not None:
            self.settings.generate_docx = generate_docx
        self.verbose = verbose
        self._rounds: List[Dict[str, Any]] = []

    # ---------------------------------------------------------------- 日志
    def _log(self, message: str = "") -> None:
        if self.verbose:
            print(message)

    # ------------------------------------------------------------ 主入口
    def analyze(self, query: str, files: Optional[List[str]] = None, session_name: Optional[str] = None) -> RunResult:
        query = (query or "").strip()
        file_list = [str(Path(f).expanduser().resolve()) for f in (files or [])]
        for path in file_list:
            if not Path(path).is_file():
                raise FileNotFoundError(f"数据文件不存在: {path}")

        started = time.time()
        session_dir = create_session_dir(self.settings.session_root(), query, session_name)
        executor = CodeExecutor(session_dir, timeout=self.settings.request_timeout)
        bind = getattr(self.client, "bind", None)
        if callable(bind):
            try:
                bind(query, file_list, session_dir, max_rounds=self.settings.max_rounds)
            except TypeError:  # 兼容不认识 max_rounds 的客户端
                bind(query, file_list, session_dir)

        self._log("=" * 68)
        self._log(f"DataPilot 启动 | provider={self.settings.resolved_provider()} | 最大轮数={self.settings.max_rounds}")
        self._log(f"需求: {query}")
        self._log(f"数据: {', '.join(file_list) or '（无）'}")
        self._log(f"会话目录: {session_dir}")
        self._log("=" * 68)

        history: List[Dict[str, str]] = [{"role": "user", "content": self._initial_prompt(query, file_list)}]
        figures: Dict[str, Figure] = {}
        report_text = ""
        rounds_used = 0
        last_errors: List[str] = []
        self._rounds = []

        for round_index in range(1, self.settings.max_rounds + 1):
            rounds_used = round_index
            rounds_left = self.settings.max_rounds - round_index + 1
            system_prompt = render_code_prompt(executor.environment_summary(), rounds_left)
            if rounds_left <= 1:
                # 预算保护：最后一轮只收尾，避免"跑满了但没出报告"
                system_prompt += (
                    "\n\n⚠️ 这是最后一轮：不要再做新的探索或绘图，"
                    "直接输出 action: analysis_complete 与完整的 final_report。"
                )
            prompt = self._render_history(history)

            round_started = time.time()
            try:
                response = self.client.complete(
                    system_prompt,
                    prompt,
                    max_tokens=self.settings.max_tokens,
                    temperature=self.settings.temperature,
                )
            except Exception as exc:  # LLMError / 网络异常
                self._log(f"[{round_index}] 模型调用失败: {exc}")
                record = {"round": round_index, "action": "llm_error", "error": str(exc), "duration": round(time.time() - round_started, 2)}
                self._rounds.append(record)
                break

            step = parse_step(response, session_dir)
            self._log(f"\n--- 第 {round_index} 轮 | action={step.action} ---")
            if step.reasoning:
                self._log(f"思考: {step.reasoning[:300]}")

            if step.action == ACTION_DONE:
                report_text = step.final_report or step.raw
                self._rounds.append(
                    {
                        "round": round_index,
                        "action": step.action,
                        "reasoning": step.reasoning,
                        "duration": round(time.time() - round_started, 2),
                        "report_chars": len(report_text),
                    }
                )
                self._log("发现 analysis_complete，结束循环")
                break

            if step.action == ACTION_COLLECT:
                resolved = resolve_figures(step.figures, session_dir)
                for figure in resolved:
                    figures[figure.filename or Path(figure.path).name] = figure
                self._rounds.append(
                    {
                        "round": round_index,
                        "action": step.action,
                        "reasoning": step.reasoning,
                        "figures": [f.as_dict() for f in resolved],
                        "duration": round(time.time() - round_started, 2),
                    }
                )
                self._log(f"登记图表 {len(resolved)} 张，累计 {len(figures)} 张")
                history.append({"role": "assistant", "content": response})
                history.append(
                    {
                        "role": "user",
                        "content": (
                            f"图片收集反馈: 成功登记 {len(resolved)} 张图表（累计 {len(figures)} 张）。"
                            "请继续下一步，若分析已充分则直接输出 analysis_complete 报告。"
                        ),
                    }
                )
                continue

            # ---------------- generate_code 分支
            if not step.code.strip():
                self._log("未解析到可执行代码，要求模型按协议重发")
                self._rounds.append(
                    {"round": round_index, "action": "invalid_response", "duration": round(time.time() - round_started, 2)}
                )
                history.append({"role": "assistant", "content": response[:4000]})
                history.append(
                    {
                        "role": "user",
                        "content": "响应里没有可执行代码。请严格按协议返回 ```yaml ... action: generate_code ... code: | ``` 的格式。",
                    }
                )
                continue

            result = executor.execute(step.code)
            for path in result.new_figures:
                name = Path(path).name
                figures.setdefault(name, Figure(filename=name, path=path, description="执行器自动登记的图表"))
            self._log(f"代码执行: {'成功' if result.success else '失败'} | 耗时 {result.duration:.2f}s | 新增图 {len(result.new_figures)}")
            if not result.success:
                self._log(result.error.splitlines()[0] if result.error else "未知错误")

            self._rounds.append(
                {
                    "round": round_index,
                    "action": step.action,
                    "reasoning": step.reasoning,
                    "code": step.code,
                    "execution": result.as_dict(),
                    "duration": round(time.time() - round_started, 2),
                }
            )

            history.append({"role": "assistant", "content": response})
            feedback = result.as_feedback()
            if not result.success:
                signature = (result.error or "").strip().splitlines()[0][:160] if result.error else "unknown"
                last_errors.append(signature)
                if len(last_errors) >= self.settings.max_code_retries and len(set(last_errors[-self.settings.max_code_retries:])) == 1:
                    feedback += (
                        "\n\n⚠️ 同一错误已连续出现多次。请改变策略："
                        "先打印 df.columns / df.dtypes 确认列名与类型，把处理拆成更小的步骤，"
                        "不要重复提交相同代码。"
                    )
            else:
                last_errors.clear()
            history.append({"role": "user", "content": f"代码执行反馈:\n{feedback}"})
            history = self._trim_history(history)

        # ------------------------------------------------------- 收尾：报告
        if not report_text.strip():
            report_text = self._fallback_report(query, figures, rounds_used, executor)
        report_path = write_markdown_report(session_dir, report_text, [f.path for f in figures.values() if f.path])

        docx_path: Optional[Path] = None
        if self.settings.generate_docx:
            try:
                docx_path = markdown_to_docx(report_path.read_text(encoding="utf-8"), session_dir)
                self._log(f"Word 报告: {docx_path}")
            except Exception as exc:  # pragma: no cover - 文档导出失败不应让整次分析失败
                self._log(f"Word 导出失败（已忽略）: {exc}")

        trace_path = session_dir / "trace.jsonl"
        with trace_path.open("w", encoding="utf-8") as handle:
            for record in self._rounds:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")

        result = RunResult(
            query=query,
            files=file_list,
            session_dir=session_dir,
            provider=self.settings.resolved_provider(),
            rounds=rounds_used,
            figures=list(figures.values()),
            report_markdown=report_path.read_text(encoding="utf-8"),
            report_path=report_path,
            docx_path=docx_path,
            trace_path=trace_path,
            duration=time.time() - started,
        )
        (session_dir / "result.json").write_text(
            json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self._log(f"\n完成：{rounds_used} 轮 / {len(figures)} 张图 / 耗时 {result.duration:.1f}s")
        self._log(f"报告: {report_path}")
        return result

    # -------------------------------------------------------------- 辅助
    @staticmethod
    def _initial_prompt(query: str, files: List[str]) -> str:
        lines = [f"用户需求: {query}"]
        if files:
            lines.append("数据文件:")
            lines.extend(f"- {path}" for path in files)
        else:
            lines.append("数据文件: 无（如需联网/造数请自行构造演示数据）")
        return "\n".join(lines)

    def _render_history(self, history: List[Dict[str, str]]) -> str:
        budget = self.settings.prompt_budget_chars
        rendered: List[str] = []
        total = 0
        # 从后往前保留最近的对话，保证首轮需求始终保留
        head, body = history[0], history[1:]
        head_text = f"用户: {head['content']}"
        total += len(head_text)
        for message in reversed(body):
            block = f"{'用户' if message['role'] == 'user' else '助手'}: {message['content']}"
            if total + len(block) > budget:
                break
            rendered.append(block)
            total += len(block)
        rendered.reverse()
        parts = [head_text] + (["（更早的轮次已按上下文预算省略）"] if len(rendered) < len(body) else []) + rendered
        return "\n\n".join(parts)

    @staticmethod
    def _trim_history(history: List[Dict[str, str]], keep: int = 24) -> List[Dict[str, str]]:
        if len(history) <= keep:
            return history
        return [history[0]] + history[-(keep - 1):]

    def _fallback_report(self, query: str, figures: Dict[str, Figure], rounds: int, executor: CodeExecutor) -> str:
        """模型没给出报告时，用执行痕迹拼一份，避免"报告生成失败"。"""
        lines = [
            "# 数据分析报告",
            "",
            f"**分析需求**：{query}",
            f"**执行轮数**：{rounds}",
            f"**产出图表**：{len(figures)} 张",
            "",
            "## 执行概况",
            "",
        ]
        for record in self._rounds:
            action = record.get("action")
            if action == ACTION_CODE:
                status = "成功" if record.get("execution", {}).get("success") else "失败"
                lines.append(f"- 第 {record['round']} 轮：代码执行 {status}")
            elif action == ACTION_COLLECT:
                lines.append(f"- 第 {record['round']} 轮：登记图表 {len(record.get('figures', []))} 张")
        lines.append("")
        if figures:
            lines.append("## 图表")
            lines.append("")
            for figure in figures.values():
                name = Path(figure.path or figure.filename).name
                lines.append(f"### {Path(name).stem}")
                lines.append("")
                lines.append(f"![{Path(name).stem}](./{name})")
                lines.append("")
                if figure.description:
                    lines.append(figure.description)
                    lines.append("")
        lines.append("## 说明")
        lines.append("")
        lines.append("本次运行的模型未返回最终报告正文，以上内容由执行痕迹自动汇总，图表与代码日志均保存在会话目录中。")
        return "\n".join(lines)
