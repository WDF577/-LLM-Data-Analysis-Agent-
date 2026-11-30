# -*- coding: utf-8 -*-
"""执行器：安全策略、输出捕获、变量保持、图表自动登记。"""
from __future__ import annotations

from pathlib import Path

from datapilot.executor import CodeExecutor


def test_blocks_dangerous_import_and_calls():
    executor = CodeExecutor(Path.cwd())
    for code in (
        "import subprocess",
        "import os\nos.system('echo hi')",
        "open('x.txt', 'w')",
        "exec('print(1)')",
        "eval('1+1')",
        "import shutil",
    ):
        ok, reason = executor.check_safety(code)
        assert not ok, f"应被拦截: {code}"
        assert reason


def test_allows_whitelisted_analysis_code():
    executor = CodeExecutor(Path.cwd())
    ok, reason = executor.check_safety("import pandas as pd\nimport numpy as np\ndf = pd.DataFrame({'a': [1]})")
    assert ok, reason


def test_executes_and_keeps_state():
    executor = CodeExecutor(Path.cwd())
    first = executor.execute("df = pd.DataFrame({'x': [1, 2, 3]})\ndf.shape")
    assert first.success, first.error
    assert "(3, 1)" in first.value_repr

    second = executor.execute("total = int(df['x'].sum())\nprint('合计', total)")
    assert second.success, second.error
    assert "合计 6" in second.stdout


def test_captures_error_and_stderr():
    executor = CodeExecutor(Path.cwd())
    result = executor.execute("import sys\nprint('warn', file=sys.stderr)\nraise ValueError('boom')")
    assert not result.success
    assert "boom" in result.error
    assert "warn" in result.stderr


def test_registers_new_figures(tmp_path):
    executor = CodeExecutor(tmp_path)
    result = executor.execute(
        "plt.figure(figsize=(3, 2))\nplt.plot([1, 2, 3])\n"
        "plt.savefig(os.path.join(session_output_dir, 'demo.png'))\nplt.close()"
    )
    assert result.success, result.error
    assert any(path.endswith("demo.png") for path in result.new_figures)
    assert (tmp_path / "demo.png").is_file()
    # 第二次执行不应重复登记同一张图
    again = executor.execute("print('noop')")
    assert not again.new_figures


def test_environment_summary_mentions_session_dir(tmp_path):
    executor = CodeExecutor(tmp_path)
    summary = executor.environment_summary()
    assert "session_output_dir" in summary
    assert str(tmp_path.resolve()) in summary
