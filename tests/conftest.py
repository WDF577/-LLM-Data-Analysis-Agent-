# -*- coding: utf-8 -*-
"""pytest 共享夹具。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:  # 支持未安装时直接跑 pytest
    sys.path.insert(0, str(ROOT / "src"))

EXAMPLE_CSV = ROOT / "examples" / "data" / "贵州茅台利润表.csv"


@pytest.fixture(scope="session")
def example_csv() -> Path:
    if not EXAMPLE_CSV.is_file():
        pytest.skip(f"示例数据缺失: {EXAMPLE_CSV}")
    return EXAMPLE_CSV


@pytest.fixture()
def tmp_out(tmp_path: Path) -> Path:
    return tmp_path / "outputs"
