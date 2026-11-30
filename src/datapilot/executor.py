# -*- coding: utf-8 -*-
"""轻量 Notebook 式代码执行器。

相比原版（IPython 单例 + 仅捕获 stdout）的改动：
- 自研 AST 内核：变量跨轮次保持、自动取末行表达式值、同时捕获 stdout / stderr；
- 安全策略前移到 AST 层：导入白名单 + 危险调用黑名单（exec/eval/open/__import__/os.system 等）；
- 图表产物自动登记：执行后扫描会话目录，新增 PNG 自动计入本轮结果，避免模型"忘记收集"导致报告缺图；
- 单轮超时保护（线程级）+ 执行耗时统计，便于在 trace 中定位慢步骤。
"""
from __future__ import annotations

import ast
import contextlib
import io
import os
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .plotting import configure_chinese_matplotlib, plt

DEFAULT_ALLOWED_IMPORTS = {
    "pandas", "numpy", "matplotlib", "matplotlib.pyplot", "matplotlib.ticker",
    "matplotlib.dates", "matplotlib.gridspec", "matplotlib.colors", "matplotlib.cm",
    "matplotlib.font_manager", "duckdb", "scipy", "sklearn", "plotly",
    "os", "sys", "json", "csv", "datetime", "time", "math", "statistics",
    "re", "pathlib", "io", "collections", "itertools", "functools", "operator",
    "warnings", "logging", "copy", "pickle", "gzip", "zipfile", "typing",
    "dataclasses", "enum", "sqlite3", "decimal", "textwrap", "string", "random",
    "hashlib", "uuid", "calendar", "traceback", "pprint", "bisect", "heapq",
    "unicodedata", "glob", "base64", "struct",
}

# 允许 from x import y 的模块（与导入白名单一致即可）
BLOCKED_CALLS = {
    "exec", "eval", "compile", "open", "__import__", "input", "breakpoint",
    "globals", "locals", "vars",
}
BLOCKED_ATTR_CALLS = {
    "system", "popen", "spawn", "spawnl", "spawnv", "execv", "execvp", "fork",
    "remove", "unlink", "rmtree", "rmdir", "removedirs", "mkfifo", "kill",
    "killpg", "chmod", "chown", "setuid", "setgid", "startfile",
}
BLOCKED_MODULE_PREFIXES = ("subprocess", "socket", "ctypes", "multiprocessing", "shutil.rmtree")


@dataclass
class ExecutionResult:
    code: str
    success: bool
    stdout: str = ""
    stderr: str = ""
    error: str = ""
    value_repr: str = ""
    new_figures: List[str] = field(default_factory=list)
    duration: float = 0.0
    timed_out: bool = False

    def as_feedback(self, max_chars: int = 4000) -> str:
        """转成给 LLM 的紧凑反馈。"""
        parts = [f"执行状态: {'成功' if self.success else '失败'}"]
        if self.value_repr:
            parts.append(f"返回值:\n{_clip(self.value_repr, 1500)}")
        if self.stdout:
            parts.append(f"标准输出:\n{_clip(self.stdout, max_chars)}")
        if self.stderr:
            parts.append(f"标准错误:\n{_clip(self.stderr, 1200)}")
        if self.error:
            parts.append(f"错误信息:\n{_clip(self.error, 1200)}")
        if self.new_figures:
            parts.append("本轮新增图片:\n" + "\n".join(self.new_figures))
        if self.timed_out:
            parts.append("注意: 本轮执行超时，请减少数据量或拆分步骤。")
        return "\n\n".join(parts)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "stdout": _clip(self.stdout, 8000),
            "stderr": _clip(self.stderr, 4000),
            "error": _clip(self.error, 2000),
            "value_repr": _clip(self.value_repr, 2000),
            "new_figures": list(self.new_figures),
            "duration": round(self.duration, 3),
            "timed_out": self.timed_out,
        }


def _clip(text: str, limit: int) -> str:
    if text is None:
        return ""
    if len(text) <= limit:
        return text
    head = text[: int(limit * 0.7)]
    tail = text[-int(limit * 0.25):]
    return f"{head}\n...（已截断 {len(text) - len(head) - len(tail)} 字符）...\n{tail}"


class CodeExecutor:
    """在受限命名空间中执行模型生成的 Python 代码。"""

    def __init__(
        self,
        output_dir: str | Path,
        allowed_imports: Optional[set] = None,
        timeout: float = 180.0,
    ) -> None:
        self.output_dir = Path(output_dir).expanduser().resolve()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.allowed_imports = set(allowed_imports or DEFAULT_ALLOWED_IMPORTS)
        self.timeout = timeout
        self.font_info = configure_chinese_matplotlib()
        self.namespace: Dict[str, Any] = {}
        self._known_figures: set[str] = set()
        self._bootstrap()

    # --------------------------------------------------------------- 初始化
    def _bootstrap(self) -> None:
        prelude = (
            "import pandas as pd\n"
            "import numpy as np\n"
            "import matplotlib.pyplot as plt\n"
            "import os, json\n"
            "plt.rcParams['axes.unicode_minus'] = False\n"
        )
        try:
            exec(compile(prelude, "<datapilot-bootstrap>", "exec"), self.namespace)
        except Exception:  # pragma: no cover - 依赖缺失时由上层报错
            pass
        self.namespace["session_output_dir"] = str(self.output_dir)
        self._known_figures = {p.name for p in self.output_dir.glob("*.png")}

    def reset(self) -> None:
        self.namespace = {}
        plt.close("all")
        self._bootstrap()

    def set_variable(self, name: str, value: Any) -> None:
        self.namespace[name] = value

    # ------------------------------------------------------------- 静态检查
    def check_safety(self, code: str) -> Tuple[bool, str]:
        try:
            tree = ast.parse(code)
        except SyntaxError as exc:
            return False, f"语法错误: {exc}"
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name not in self.allowed_imports:
                        return False, f"不在导入白名单: {alias.name}"
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if module not in self.allowed_imports:
                    return False, f"不在导入白名单: {module}"
                if module.startswith(BLOCKED_MODULE_PREFIXES):
                    return False, f"禁止的模块: {module}"
            elif isinstance(node, ast.Attribute) and node.attr in BLOCKED_ATTR_CALLS:
                return False, f"禁止的属性调用: {node.attr}"
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in BLOCKED_CALLS:
                    return False, f"禁止的函数调用: {node.func.id}"
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                return False, "禁止使用 global / nonlocal"
        return True, ""

    # --------------------------------------------------------------- 执行主流程
    def execute(self, code: str) -> ExecutionResult:
        started = time.time()
        ok, reason = self.check_safety(code)
        if not ok:
            return ExecutionResult(code=code, success=False, error=f"安全检查未通过: {reason}", duration=time.time() - started)

        prepared, err = self._rewrite_last_expression(code)
        if err is not None:
            return ExecutionResult(code=code, success=False, error=err, duration=time.time() - started)

        stdout_buf, stderr_buf = io.StringIO(), io.StringIO()
        outcome: Dict[str, Any] = {}

        def _run() -> None:
            try:
                with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
                    exec(compile(prepared, "<datapilot-cell>", "exec"), self.namespace)
                outcome["ok"] = True
            except Exception as exc:  # noqa: BLE001 - 需要把任何模型代码异常回传给模型
                outcome["ok"] = False
                outcome["error"] = f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=6)}"

        timed_out = False
        pool = ThreadPoolExecutor(max_workers=1)
        try:
            future = pool.submit(_run)
            future.result(timeout=self.timeout)
        except FutureTimeout:
            timed_out = True
            outcome = {"ok": False, "error": f"执行超过 {self.timeout:.0f}s 被中断（后台线程仍在运行，请缩小数据规模）"}
        finally:
            pool.shutdown(wait=False)

        value = self.namespace.pop("__datapilot_last__", None)
        value_repr = self._format_value(value)
        new_figures = self._sync_figures()

        return ExecutionResult(
            code=code,
            success=bool(outcome.get("ok")) and not timed_out,
            stdout=stdout_buf.getvalue(),
            stderr=stderr_buf.getvalue(),
            error=outcome.get("error", ""),
            value_repr=value_repr,
            new_figures=new_figures,
            duration=time.time() - started,
            timed_out=timed_out,
        )

    # ------------------------------------------------------------- 辅助方法
    @staticmethod
    def _rewrite_last_expression(code: str) -> Tuple[str, Optional[str]]:
        """把最后一个表达式语句改写成赋值，从而拿到它的 repr（Notebook 的 Out[] 行为）。"""
        try:
            tree = ast.parse(code)
        except SyntaxError as exc:
            return code, f"语法错误: {exc}"
        if not tree.body or not isinstance(tree.body[-1], ast.Expr):
            return code, None
        last = tree.body[-1]
        if isinstance(last.value, ast.Call) and isinstance(last.value.func, ast.Attribute):
            # plt.savefig(...) 之类的调用保留原状，避免隐式取值造成困惑
            if last.value.func.attr in {"savefig", "show"}:
                return code, None
        assignment = ast.Assign(targets=[ast.Name(id="__datapilot_last__", ctx=ast.Store())], value=last.value)
        ast.copy_location(assignment, last)
        tree.body[-1] = assignment
        ast.fix_missing_locations(tree)
        return ast.unparse(tree), None

    def _format_value(self, value: Any) -> str:
        if value is None:
            return ""
        try:
            if hasattr(value, "shape") and hasattr(value, "head"):
                rows = value.shape[0]
                if rows > 15:
                    head, tail = value.head(5), value.tail(5)
                    return f"{head}\n...（共 {rows} 行，省略 {rows - 10} 行）...\n{tail}"
                return str(value)
            text = repr(value)
            return text if len(text) <= 4000 else text[:4000] + "..."
        except Exception:  # pragma: no cover - repr 异常
            return "<无法序列化的对象>"

    def _sync_figures(self) -> List[str]:
        """扫描会话目录，登记本轮新增图片（绝对路径）。"""
        current = {p.name for p in self.output_dir.glob("*.png")}
        new_names = sorted(current - self._known_figures)
        self._known_figures |= current
        return [str((self.output_dir / name).resolve()) for name in new_names]

    def environment_summary(self, max_items: int = 25) -> str:
        """给系统提示词用的环境快照。"""
        lines: List[str] = []
        skipped = {"pd", "np", "plt", "os", "json", "__builtins__", "__name__", "__doc__"}
        for name, value in self.namespace.items():
            if name.startswith("_") or name in skipped:
                continue
            try:
                if hasattr(value, "shape"):
                    lines.append(f"- {name}: {type(value).__name__}(shape={value.shape})")
                elif isinstance(value, (int, float, str, bool)) and len(str(value)) < 120:
                    lines.append(f"- {name}: {type(value).__name__} = {value}")
                elif name == "session_output_dir":
                    lines.append(f"- {name}: {value}")
            except Exception:
                continue
            if len(lines) >= max_items:
                lines.append("- ...（更多变量已省略）")
                break
        head = f"- session_output_dir: {self.output_dir}"
        if not lines:
            return head + "\n- 已预导入 pandas / numpy / matplotlib.pyplot / os / json，尚无业务变量"
        return head + "\n" + "\n".join(lines)
