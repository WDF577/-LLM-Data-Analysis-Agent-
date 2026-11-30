# -*- coding: utf-8 -*-
"""协议解析：宽容处理各种模型输出形态。"""
from __future__ import annotations

from pathlib import Path

from datapilot.llm.base import ACTION_CODE, ACTION_COLLECT, ACTION_DONE, Figure, parse_step, resolve_figures


def test_parse_yaml_fence():
    raw = """思考一下……
```yaml
action: "generate_code"
reasoning: "先看数据"
code: |
  print("hi")
next_steps: ["画图"]
```
"""
    step = parse_step(raw)
    assert step.action == ACTION_CODE
    assert 'print("hi")' in step.code
    assert step.reasoning == "先看数据"
    assert step.next_steps == ["画图"]


def test_parse_bare_yaml_without_fence():
    step = parse_step("action: generate_code\ncode: |\n  x = 1\n")
    assert step.action == ACTION_CODE
    assert "x = 1" in step.code


def test_parse_python_fence_fallback_when_no_yaml():
    raw = "这是代码\n```python\nprint(123)\n```"
    step = parse_step(raw)
    assert step.action == ACTION_CODE
    assert "print(123)" in step.code


def test_parse_collect_figures():
    raw = """```yaml
action: collect_figures
figures_to_collect:
  - figure_number: 1
    filename: "a.png"
    file_path: "/tmp/x/a.png"
    description: "趋势图"
    analysis: "上升"
```"""
    step = parse_step(raw)
    assert step.action == ACTION_COLLECT
    assert step.figures[0].filename == "a.png"
    assert step.figures[0].description == "趋势图"


def test_parse_analysis_complete():
    step = parse_step('```yaml\naction: analysis_complete\nfinal_report: |\n  # 报告\n  内容\n```')
    assert step.action == ACTION_DONE
    assert "报告" in step.final_report


def test_parse_infers_action_from_content():
    step = parse_step("```yaml\nfinal_report: |\n  # 直接给报告\n```")
    assert step.action == ACTION_DONE


def test_resolve_figures_by_filename_only(tmp_path: Path):
    target = tmp_path / "chart.png"
    target.write_bytes(b"\x89PNG\r\n")
    figures = [Figure(filename="chart.png"), Figure(path=str(target)), Figure(filename="missing.png")]
    resolved = resolve_figures(figures, tmp_path)
    assert len(resolved) == 2
    assert all(Path(figure.path).is_file() for figure in resolved)
