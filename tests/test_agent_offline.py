# -*- coding: utf-8 -*-
"""端到端：离线规划器驱动整个智能体，产出图表 / Markdown / Word / trace。"""
from __future__ import annotations

import json
from pathlib import Path

from datapilot import DataAnalysisAgent, Settings
from datapilot.llm import OfflinePlanner


def _settings(tmp_out: Path) -> Settings:
    settings = Settings.from_env(provider="offline")
    settings.output_dir = str(tmp_out)
    settings.max_rounds = 12
    settings.generate_docx = True
    return settings


def test_offline_run_produces_full_deliverables(example_csv, tmp_out):
    agent = DataAnalysisAgent(OfflinePlanner(), _settings(tmp_out), verbose=False)
    result = agent.analyze("输出五个关键财务指标并绘制图表，最后生成汇报", [str(example_csv)])

    assert result.success
    assert result.rounds >= 5
    assert len(result.figures) >= 4

    assert result.report_path and result.report_path.is_file()
    report = result.report_path.read_text(encoding="utf-8")
    assert "营业收入" in report
    assert "./01-营业收入趋势.png" in report
    assert "| 指标 | 数值 | 说明 |" in report

    for figure in result.figures:
        assert figure.path and Path(figure.path).is_file()

    assert result.docx_path and result.docx_path.is_file()
    assert result.docx_path.stat().st_size > 10_000

    assert result.trace_path and result.trace_path.is_file()
    records = [json.loads(line) for line in result.trace_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(records) >= 5
    assert any(record["action"] == "generate_code" and record.get("execution", {}).get("success") for record in records)

    payload = json.loads((result.session_dir / "result.json").read_text(encoding="utf-8"))
    assert payload["provider"] == "offline"
    assert payload["figures"]


def test_report_numbers_are_data_driven(example_csv, tmp_out):
    """报告里的关键数字必须来自真实数据（茅台 2024 年营业收入 1741 亿元）。"""
    agent = DataAnalysisAgent(OfflinePlanner(), _settings(tmp_out), verbose=False)
    result = agent.analyze("看看收入趋势", [str(example_csv)])
    report = result.report_path.read_text(encoding="utf-8")
    assert "1,741" in report
    assert "862" in report


class _ScriptedClient:
    """按脚本返回固定响应的假客户端，用于验证失败自愈与兜底报告。"""

    name = "scripted"

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = 0

    def complete(self, system_prompt, prompt, *, max_tokens=None, temperature=None):
        self.calls += 1
        if not self._responses:
            return "```yaml\naction: analysis_complete\nfinal_report: |\n  # 报告\n  已完成\n```"
        return self._responses.pop(0)


def test_broken_code_triggers_feedback_and_recovers(tmp_out):
    broken = "```yaml\naction: generate_code\ncode: |\n  raise ValueError('列名不存在')\n```"
    fixed = "```yaml\naction: generate_code\ncode: |\n  total = 1 + 1\n  print('固定成功', total)\n```"
    client = _ScriptedClient([broken, fixed])
    settings = _settings(tmp_out)
    settings.generate_docx = False
    agent = DataAnalysisAgent(client, settings, verbose=False)
    result = agent.analyze("算个总和", [])

    assert result.rounds >= 3  # 失败 + 修复 + 报告
    records = [json.loads(line) for line in result.trace_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    outcomes = [record.get("execution", {}).get("success") for record in records if record["action"] == "generate_code"]
    assert outcomes[0] is False and outcomes[1] is True
    assert "已完成" in result.report_markdown


def test_garbage_output_still_yields_fallback_report(tmp_out):
    settings = _settings(tmp_out)
    settings.max_rounds = 2
    settings.generate_docx = False
    agent = DataAnalysisAgent(_ScriptedClient(["我不知道你在说什么"] * 4), settings, verbose=False)
    result = agent.analyze("随便看看", [])
    assert "执行痕迹自动汇总" in result.report_markdown
    assert result.report_path.is_file()
