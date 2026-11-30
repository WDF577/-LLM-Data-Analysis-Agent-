# -*- coding: utf-8 -*-
"""matplotlib 中文渲染配置。

容器 / 服务器上经常没有中文字体，导致图表出现方块。这里做三件事：
1. 强制 Agg 后端（无 GUI 环境、CI、Docker 都能跑）；
2. 从已安装字体中挑选第一个可用的 CJK 字体，而不是硬编码 SimHei；
3. 字体全部缺失时返回诊断信息，由调用方决定是否降级为英文标签。
"""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")  # noqa: E402  - 必须在 pyplot 之前设置

import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402

FONT_CANDIDATES = (
    "Microsoft YaHei",  # Windows
    "SimHei",  # Windows
    "Noto Sans CJK SC",  # Linux / Docker
    "Source Han Sans SC",
    "WenQuanYi Zen Hei",
    "PingFang SC",  # macOS
    "Heiti SC",
    "Arial Unicode MS",
)


def available_cjk_font() -> str | None:
    """返回当前环境可用的第一个中文字体名，找不到返回 None。"""
    installed = {font.name for font in font_manager.fontManager.ttflist}
    for candidate in FONT_CANDIDATES:
        if candidate in installed:
            return candidate
    return None


def configure_chinese_matplotlib(fallback: str = "DejaVu Sans") -> dict:
    """配置中文显示，返回配置结果（便于写日志 / 排障）。"""
    chosen = available_cjk_font()
    family = [chosen, fallback] if chosen else [fallback]
    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.sans-serif"] = family
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.dpi"] = 120
    plt.rcParams["savefig.bbox"] = "tight"
    return {"chinese_font": chosen, "font_stack": family, "cjk_ready": bool(chosen)}


def close_all() -> None:
    plt.close("all")
