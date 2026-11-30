# -*- coding: utf-8 -*-
"""离线规划器：不需要任何 API Key 也能跑通「自然语言 → 代码 → 图表 → 报告」。

定位不是"假装是 LLM"，而是一个**确定性基线**：
- 它会读取数据、识别时间列与财务指标列，然后按同一套 YAML 协议逐轮产出代码；
- 全链路（执行、错误反馈、图片登记、报告落盘、Word 导出）与真实模型完全一致；
- 好处是：仓库 clone 下来立刻可复现、CI 里可以端到端测试、演示不依赖外部服务；
- 同时它也是回归基线：换成真实模型后，可以用同一份数据对比产出差异。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from string import Template
from typing import Any, Dict, List, Optional

import pandas as pd
import yaml

from .base import LLMError

ROLE_KEYWORDS: Dict[str, tuple] = {
    "rev": ("营业总收入", "营业收入", "总营收", "revenue", "sales", "总收入", "销售额", "成交额"),
    "cost": ("营业成本", "营业成本合计", "cost_of_goods", "cost", "成本"),
    "cost_total": ("营业总成本", "总成本", "total_cost"),
    "op": ("营业利润", "operating_profit", "经营利润"),
    "net": ("归属于母公司所有者的净利润", "净利润", "net_profit", "net_income", "利润"),
    "eps": ("基本每股收益", "每股收益", "eps"),
    "sell": ("销售费用", "selling_expense"),
    "admin": ("管理费用", "admin_expense"),
    "rd": ("研发费用", "rd_expense"),
}

TIME_KEYWORDS = ("报告日", "报告期", "日期", "时间", "date", "period", "年份", "年度", "月份", "month")
ENCODINGS = ("utf-8", "utf-8-sig", "gbk", "gb18030", "latin-1")


def _load_frame(path: str | Path) -> pd.DataFrame:
    last_error: Optional[Exception] = None
    for encoding in ENCODINGS:
        try:
            return pd.read_csv(path, encoding=encoding)
        except UnicodeDecodeError as exc:
            last_error = exc
            continue
        except Exception as exc:  # 文件损坏 / 非 CSV
            raise LLMError(f"无法读取数据文件 {path}: {exc}") from exc
    raise LLMError(f"无法用任何已知编码读取 {path}: {last_error}")


def _detect_time_column(df: pd.DataFrame) -> Optional[str]:
    for column in df.columns:
        name = str(column)
        if any(keyword in name.lower() for keyword in TIME_KEYWORDS):
            return name
    for column in df.columns:
        sample = df[column].dropna().astype(str).head(30)
        if len(sample) >= 5 and sample.str.fullmatch(r"\d{8}").mean() > 0.8:
            return column
    return None


def _detect_roles(df: pd.DataFrame) -> Dict[str, Optional[str]]:
    numeric = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
    roles: Dict[str, Optional[str]] = {}
    for role, keywords in ROLE_KEYWORDS.items():
        hit = None
        for keyword in keywords:
            for column in df.columns:
                if str(column).strip() == keyword:
                    hit = column
                    break
                if keyword in str(column) and hit is None:
                    hit = column
            if hit is not None and str(hit).strip() == keyword:
                break
        if hit is None and role in {"rev", "net"} and numeric:
            # 兜底：取量级最大的数值列
            totals = {c: abs(float(df[c].fillna(0).sum())) for c in numeric}
            ranked = sorted(totals, key=totals.get, reverse=True)
            hit = ranked[0] if role == "rev" else ranked[min(1, len(ranked) - 1)]
        roles[role] = hit
    return roles


@dataclass
class Profile:
    """数据集画像 + 预先算好的关键指标（报告文案用真实数字，不编造）。"""

    path: Path
    rows: int
    columns: int
    time_col: Optional[str]
    roles: Dict[str, Optional[str]]
    stats: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def build(cls, path: str | Path) -> "Profile":
        df = _load_frame(path)
        time_col = _detect_time_column(df)
        roles = _detect_roles(df)
        profile = cls(path=Path(path), rows=int(df.shape[0]), columns=int(df.shape[1]), time_col=time_col, roles=roles)
        profile.stats = _annual_stats(df, time_col, roles)
        return profile

    def column(self, role: str) -> str:
        return self.roles.get(role) or ""

    def as_prompt_hint(self) -> str:
        lines = [
            f"- 数据文件: {self.path}",
            f"- 规模: {self.rows} 行 × {self.columns} 列",
            f"- 时间列: {self.time_col or '未识别'}",
        ]
        for role, column in self.roles.items():
            if column:
                lines.append(f"- {role}: {column}")
        return "\n".join(lines)


def _annualize(df: pd.DataFrame, time_col: Optional[str]) -> pd.DataFrame:
    """统一成年度口径：优先只取 12-31 的年报记录，否则每年取最后一期。"""
    if time_col and time_col in df.columns:
        frame = df.copy()
        frame["__raw"] = frame[time_col].astype(str).str.replace(r"\.0$", "", regex=True)
        frame["__year"] = frame["__raw"].str.extract(r"(\d{4})")[0]
        frame = frame[frame["__year"].notna()].copy()
        frame["__year"] = frame["__year"].astype(int)
        annual_report = frame[frame["__raw"].str.endswith("1231")]
        if annual_report["__year"].nunique() >= 2:
            frame = annual_report
        frame = frame.sort_values(["__year", "__raw"])
        return frame.groupby("__year").tail(1).drop_duplicates("__year").sort_values("__year")
    frame = df.copy()
    frame["__year"] = range(1, len(frame) + 1)
    return frame


def _safe_series(frame: pd.DataFrame, column: str) -> pd.Series:
    if not column or column not in frame.columns:
        return pd.Series(dtype="float64")
    values = pd.to_numeric(frame[column], errors="coerce")
    return pd.Series(values.values, index=frame["__year"].values).dropna()


def _annual_stats(df: pd.DataFrame, time_col: Optional[str], roles: Dict[str, Optional[str]]) -> Dict[str, Any]:
    annual = _annualize(df, time_col)
    rev = _safe_series(annual, roles.get("rev") or "")
    net = _safe_series(annual, roles.get("net") or "")
    cost = _safe_series(annual, roles.get("cost") or "")
    op = _safe_series(annual, roles.get("op") or "")
    eps = _safe_series(annual, roles.get("eps") or "")

    # 量纲自适应：财务数据常见"元"，销售/埋点数据常见"件/次/元"混合，不能一律按亿元缩放
    unit_div, unit_label = 1.0, "单位"
    if len(rev):
        median_abs = float(rev.abs().median())
        if median_abs >= 1e8:
            unit_div, unit_label = 1e8, "亿元"
        elif median_abs >= 1e4:
            unit_div, unit_label = 1e4, "万元"

    stats: Dict[str, Any] = {
        "years": [int(y) for y in rev.index.tolist()] or [int(y) for y in annual["__year"].tolist()],
        "rev_yi": [round(float(v) / unit_div, 2) for v in rev.values],
        "net_yi": [round(float(v) / unit_div, 2) for v in net.values],
        "eps": [round(float(v), 2) for v in eps.values],
        "has_time": bool(time_col),
        "unit_div": unit_div,
        "unit_label": unit_label,
    }
    if len(rev) >= 2:
        growth = rev.pct_change().dropna()
        stats["growth"] = {int(y): round(float(v) * 100, 2) for y, v in growth.items()}
        stats["latest_year"] = int(rev.index[-1])
        stats["latest_rev_yi"] = round(float(rev.iloc[-1]) / unit_div, 2)
        stats["prev_rev_yi"] = round(float(rev.iloc[-2]) / unit_div, 2)
        stats["latest_growth"] = round(float((rev.iloc[-1] / rev.iloc[-2] - 1) * 100), 2)
        years = len(rev) - 1
        if rev.iloc[0] > 0 and years > 0:
            stats["cagr"] = round(float((rev.iloc[-1] / rev.iloc[0]) ** (1 / years) - 1) * 100, 2)
        stats["peak_growth_year"] = int(growth.idxmax())
        stats["peak_growth"] = round(float(growth.max()) * 100, 2)
        stats["trough_growth_year"] = int(growth.idxmin())
        stats["trough_growth"] = round(float(growth.min()) * 100, 2)
    if len(net) and len(rev):
        margins = (net / rev * 100).dropna()
        stats["net_margin_latest"] = round(float(margins.iloc[-1]), 2)
        stats["net_margin_avg"] = round(float(margins.mean()), 2)
        stats["net_margin_series"] = {int(y): round(float(v), 2) for y, v in margins.items()}
        stats["latest_net_yi"] = round(float(net.iloc[-1]) / unit_div, 2)
    if len(cost) and len(rev):
        gross = ((rev - cost) / rev * 100).dropna()
        stats["gross_margin_latest"] = round(float(gross.iloc[-1]), 2)
        stats["gross_margin_avg"] = round(float(gross.mean()), 2)
        stats["gross_margin_series"] = {int(y): round(float(v), 2) for y, v in gross.items()}
    if len(op) and len(rev):
        stats["op_margin_latest"] = round(float((op / rev * 100).iloc[-1]), 2)
        stats["op_margin_series"] = {int(y): round(float(v), 2) for y, v in (op / rev * 100).items()}
    if len(eps):
        stats["eps_latest"] = round(float(eps.iloc[-1]), 2)
        if len(eps) >= 2 and eps.iloc[-2]:
            stats["eps_growth"] = round(float((eps.iloc[-1] / eps.iloc[-2] - 1) * 100), 2)
    return stats


# ----------------------------------------------------------------- 代码模板
PREP_CODE = Template(
    '''
TIME_COL = "$time_col"
COLS = {"rev": "$rev", "cost": "$cost", "cost_total": "$cost_total",
        "op": "$op", "net": "$net", "eps": "$eps", "sell": "$sell",
        "admin": "$admin", "rd": "$rd"}

if TIME_COL and TIME_COL in df.columns:
    df["__raw"] = df[TIME_COL].astype(str).str.replace(r"\\.0\\Z", "", regex=True)
    df["__year"] = df["__raw"].str.extract(r"(\\d{4})")[0]
    df = df[df["__year"].notna()].copy()
    df["__year"] = df["__year"].astype(int)
    annual_report = df[df["__raw"].str.endswith("1231")]
    if annual_report["__year"].nunique() >= 2:
        df = annual_report.copy()
        print("按年报口径（12-31）筛选:", len(df), "行")
    latest = df.sort_values(["__year", "__raw"]).groupby("__year").tail(1)
else:
    df["__year"] = range(1, len(df) + 1)
    latest = df.copy()

annual = latest.drop_duplicates("__year").sort_values("__year").reset_index(drop=True)
rev_col = COLS["rev"] if COLS["rev"] in df.columns else None
net_col = COLS["net"] if COLS["net"] in df.columns else None
cost_col = COLS["cost"] if COLS["cost"] in df.columns else None
op_col = COLS["op"] if COLS["op"] in df.columns else None
print("年度样本:", len(annual), "期 | 年份范围:", int(annual["__year"].min()), "-", int(annual["__year"].max()))
print("指标列 -> 收入:", rev_col, "| 净利:", net_col, "| 成本:", cost_col, "| 营业利润:", op_col)
if rev_col:
    print(annual[["__year", rev_col, net_col if net_col else rev_col]].tail(5).to_string(index=False))
'''
)

TREND_CODE = Template(
    '''
if rev_col:
    s = pd.to_numeric(annual[rev_col], errors="coerce").dropna()
    years = annual["__year"].values[: len(s)]
    s.index = years
    s = s / $unit_div
    fig, ax = plt.subplots(figsize=(10, 5.2))
    ax.plot(s.index, s.values, marker="o", linewidth=2.2, color="#1f77b4")
    ax.fill_between(s.index, s.values, alpha=0.12, color="#1f77b4")
    for x, y in zip(s.index, s.values):
        ax.annotate(f"{y:,.0f}", (x, y), textcoords="offset points", xytext=(0, 9), ha="center", fontsize=9)
    ax.set_title("营业收入年度趋势（$unit_label）", fontsize=14, fontweight="bold")
    ax.set_xlabel("年度"); ax.set_ylabel("营业收入（$unit_label）")
    ax.grid(alpha=0.25, linestyle="--")
    fig.tight_layout()
    out = os.path.join(session_output_dir, "01-营业收入趋势.png")
    plt.savefig(out, dpi=150); plt.close(fig)
    print("图片已保存:", os.path.abspath(out), "|", os.path.basename(out))
else:
    print("数据中没有可用的收入列，跳过趋势图")
'''
)

GROWTH_CODE = Template(
    '''
if rev_col and len(annual) >= 2:
    s = pd.to_numeric(annual[rev_col], errors="coerce").dropna() / $unit_div
    s.index = annual["__year"].values[: len(s)]
    growth = (s.pct_change().dropna() * 100)
    colors = ["#d62728" if v < 0 else "#2ca02c" for v in growth.values]
    fig, ax = plt.subplots(figsize=(10, 4.8))
    bars = ax.bar(growth.index.astype(str), growth.values, color=colors, alpha=0.85)
    for bar, value in zip(bars, growth.values):
        ax.annotate(f"{value:+.1f}%", (bar.get_x() + bar.get_width() / 2, value),
                    textcoords="offset points", xytext=(0, 4 if value >= 0 else -14),
                    ha="center", fontsize=9)
    ax.axhline(0, color="#555", linewidth=0.8)
    ax.set_title("营业收入同比增速（%）", fontsize=14, fontweight="bold")
    ax.set_xlabel("年度"); ax.set_ylabel("同比增速（%）")
    if len(growth) > 10:
        ax.tick_params(axis="x", labelrotation=45)
        for label in ax.get_xticklabels():
            label.set_horizontalalignment("right")
    ax.grid(axis="y", alpha=0.25, linestyle="--")
    fig.tight_layout()
    out = os.path.join(session_output_dir, "02-营业收入同比增速.png")
    plt.savefig(out, dpi=150); plt.close(fig)
    print("图片已保存:", os.path.abspath(out), "|", os.path.basename(out))
else:
    print("样本不足两年或缺少收入列，跳过增速图")
'''
)

COMPARE_CODE = Template(
    '''
cols = [c for c in [rev_col, cost_col, net_col] if c]
labels = [name for name, c in [("营业收入", rev_col), ("营业成本", cost_col), ("净利润", net_col)] if c]
if len(cols) >= 2:
    matrix = annual[cols].apply(pd.to_numeric, errors="coerce").fillna(0) / $unit_div
    x = np.arange(len(annual))
    width = 0.8 / len(cols)
    fig, ax = plt.subplots(figsize=(11, 5.2))
    palette = ["#1f77b4", "#ff7f0e", "#2ca02c"]
    for i, (column, label) in enumerate(zip(cols, labels)):
        ax.bar(x + i * width - 0.4 + width / 2, matrix[column].values, width=width,
               label=label, color=palette[i % len(palette)], alpha=0.9)
    ax.set_xticks(x); ax.set_xticklabels(annual["__year"].astype(int), rotation=45 if len(x) > 10 else 0,
                                         ha="right" if len(x) > 10 else "center")
    ax.set_title("营业收入 / 营业成本 / 净利润 对比（$unit_label）", fontsize=14, fontweight="bold")
    ax.set_ylabel("金额（$unit_label）"); ax.legend(frameon=False)
    ax.grid(axis="y", alpha=0.25, linestyle="--")
    fig.tight_layout()
    out = os.path.join(session_output_dir, "03-收入成本利润对比.png")
    plt.savefig(out, dpi=150); plt.close(fig)
    print("图片已保存:", os.path.abspath(out), "|", os.path.basename(out))
else:
    print("可用指标不足，跳过对比图")
'''
)

MARGIN_CODE = Template(
    '''
fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.8))
rev = pd.to_numeric(annual[rev_col], errors="coerce") if rev_col else None
plotted = False
if rev is not None:
    years = annual["__year"].values
    if cost_col:
        gross = ((rev - pd.to_numeric(annual[cost_col], errors="coerce")) / rev * 100)
        axes[0].plot(years, gross.values, marker="o", label="毛利率", color="#2ca02c")
        plotted = True
    if net_col:
        netm = (pd.to_numeric(annual[net_col], errors="coerce") / rev * 100)
        axes[0].plot(years, netm.values, marker="s", label="净利率", color="#d62728")
        plotted = True
    if op_col:
        opm = (pd.to_numeric(annual[op_col], errors="coerce") / rev * 100)
        axes[0].plot(years, opm.values, marker="^", label="营业利润率", color="#1f77b4")
        plotted = True
if plotted:
    axes[0].set_title("利润率趋势（%）", fontsize=13, fontweight="bold")
    axes[0].set_xlabel("年度"); axes[0].set_ylabel("百分比（%）")
    axes[0].grid(alpha=0.25, linestyle="--"); axes[0].legend(frameon=False)
    if len(annual) > 10:
        axes[0].tick_params(axis="x", labelrotation=45)
else:
    axes[0].text(0.5, 0.5, "缺少利润率所需列", ha="center", va="center")
    axes[0].axis("off")

if COLS["eps"]:
    eps = pd.to_numeric(annual[COLS["eps"]], errors="coerce")
    mask = eps.notna()
    axes[1].bar(annual.loc[mask, "__year"].astype(int).astype(str), eps[mask].values,
                color="#9467bd", alpha=0.85)
    axes[1].tick_params(axis="x", labelrotation=45 if mask.sum() > 12 else 0)
    axes[1].set_title("每股收益（元）", fontsize=13, fontweight="bold")
    axes[1].set_xlabel("年度"); axes[1].set_ylabel("EPS（元）")
    axes[1].grid(axis="y", alpha=0.25, linestyle="--")
else:
    axes[1].text(0.5, 0.5, "数据中无每股收益列", ha="center", va="center")
    axes[1].axis("off")

fig.tight_layout()
out = os.path.join(session_output_dir, "04-利润率与每股收益.png")
plt.savefig(out, dpi=150); plt.close(fig)
print("图片已保存:", os.path.abspath(out), "|", os.path.basename(out))
'''
)

STRUCTURE_CODE = Template(
    '''
row = annual.iloc[-1]
parts = {}
for role, label in [("cost", "营业成本"), ("sell", "销售费用"), ("admin", "管理费用"), ("rd", "研发费用")]:
    column = COLS.get(role)
    if column and column in annual.columns:
        value = pd.to_numeric(pd.Series([row[column]]), errors="coerce").iloc[0]
        if pd.notna(value) and float(value) > 0:
            parts[label] = float(value) / $unit_div
if parts:
    fig, ax = plt.subplots(figsize=(7.2, 6))
    colors = ["#4c72b0", "#dd8452", "#55a868", "#c44e52"][: len(parts)]
    wedges, texts, autotexts = ax.pie(parts.values(), labels=parts.keys(), autopct="%1.1f%%",
                                      colors=colors, startangle=90,
                                      wedgeprops={"width": 0.45, "edgecolor": "white"})
    for text in autotexts:
        text.set_fontsize(9)
    ax.set_title(f"最近一期成本与费用结构（{int(row['__year'])}，合计 {sum(parts.values()):,.1f} $unit_label）",
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    out = os.path.join(session_output_dir, "05-成本费用结构.png")
    plt.savefig(out, dpi=150); plt.close(fig)
    print("图片已保存:", os.path.abspath(out), "|", os.path.basename(out))
else:
    print("成本/费用列缺失，跳过结构图")
'''
)

FIGS = {
    "rev": ("01-营业收入趋势.png", "营业收入年度趋势（{unit}）", "收入曲线刻画了报告期内主营业务规模的扩张节奏。"),
    "growth": ("02-营业收入同比增速.png", "营业收入同比增速（%）", "增速柱状图用于识别增长拐点与失速年份。"),
    "compare": ("03-收入成本利润对比.png", "收入 / 成本 / 利润对比（{unit}）", "三组柱状对比体现收入转化为利润的效率。"),
    "margin": ("04-利润率与每股收益.png", "利润率趋势与每股收益（%）", "利润率反映盈利质量，EPS 反映股东回报。"),
    "structure": ("05-成本费用结构.png", "最近一期成本与费用结构", "环形图拆解成本构成，定位主要费用投向。"),
}


class OfflinePlanner:
    """按固定流水线产出的离线"分析师"，接口与 LLM 客户端一致。"""

    name = "offline"

    def __init__(self) -> None:
        self.profile: Optional[Profile] = None
        self._queue: List[str] = []

    # --------------------------------------------------------------- 生命周期
    def bind(
        self,
        query: str,
        files: Optional[List[str]],
        session_dir: str | Path,
        max_rounds: Optional[int] = None,
    ) -> None:
        path = Path(files[0]) if files else None
        if path is None or not path.is_file():
            raise LLMError("offline 规划器需要至少一个可读的 CSV 数据文件")
        self.profile = Profile.build(path)
        steps = self._build_steps(query)
        # 预算感知：轮数上限低于流水线长度时，按"可选性"依次裁掉图表步骤，
        # 保住「加载 → 年度化 → 趋势 → 登记 → 报告」这条主干，避免跑到一半被截断。
        if max_rounds and len(steps) > max_rounds:
            for marker in ("第 7 步", "第 5 步", "第 6 步", "第 4 步"):
                if len(steps) <= max_rounds:
                    break
                trimmed = [step for step in steps if marker not in step]
                if len(trimmed) >= 3 and len(trimmed) < len(steps):
                    steps = trimmed
        self._queue = steps
        self.trimmed_to = len(steps)

    def complete(self, system_prompt: str, prompt: str, *, max_tokens: Optional[int] = None, temperature: Optional[float] = None) -> str:
        if not self._queue:
            raise LLMError("offline 规划器队列已空")
        return self._queue.pop(0)

    # ------------------------------------------------------------------ 组装
    def _yaml(self, payload: Dict[str, Any]) -> str:
        body = yaml.safe_dump(payload, allow_unicode=True, sort_keys=False, default_flow_style=False)
        return f"```yaml\n{body}```"

    def _build_steps(self, query: str) -> List[str]:
        assert self.profile is not None
        profile = self.profile
        roles = {key: profile.column(key) for key in ("rev", "cost", "cost_total", "op", "net", "eps", "sell", "admin", "rd")}
        unit_div = profile.stats.get("unit_div", 1.0)
        unit_label = profile.stats.get("unit_label", "单位")
        steps: List[str] = []

        load_code = Template(
            '''
DATA_PATH = r"$path"
df = None
for enc in ["utf-8", "utf-8-sig", "gbk", "gb18030"]:
    try:
        df = pd.read_csv(DATA_PATH, encoding=enc)
        print("加载成功，编码:", enc)
        break
    except UnicodeDecodeError:
        continue
if df is None:
    raise RuntimeError("所有编码均无法解析该文件")
print("形状:", df.shape, "| 列数:", df.shape[1])
print("列名（前 20）:", df.columns.tolist()[:20])
print(df.head(3).iloc[:, :6].to_string())
missing = (df.isna().mean() * 100).sort_values(ascending=False).head(5)
print("缺失率 Top5(%):")
print(missing.round(2).to_string())
'''
        ).substitute(path=str(profile.path))
        steps.append(
            self._yaml(
                {
                    "action": "generate_code",
                    "reasoning": "第 1 步：加载数据并确认真实列名、数据类型与缺失情况，避免对列名做任何假设。",
                    "code": load_code,
                    "next_steps": ["解析时间轴", "计算核心指标", "绘图"],
                }
            )
        )

        prep = PREP_CODE.substitute(
            time_col=profile.time_col or "",
            **{key: (value or "") for key, value in roles.items()},
        )
        steps.append(
            self._yaml(
                {
                    "action": "generate_code",
                    "reasoning": "第 2 步：把多期报告口径统一成年度口径，构建后续图表共用的 annual 表与指标列引用。",
                    "code": prep,
                    "next_steps": ["绘制收入趋势", "绘制同比增速"],
                }
            )
        )

        steps.append(
            self._yaml(
                {
                    "action": "generate_code",
                    "reasoning": "第 3 步：绘制营业收入年度趋势图并标注数值，输出图片绝对路径。",
                    "code": TREND_CODE.substitute(unit_div=unit_div, unit_label=unit_label),
                    "next_steps": ["绘制同比增速"],
                }
            )
        )
        steps.append(
            self._yaml(
                {
                    "action": "generate_code",
                    "reasoning": "第 4 步：计算同比增长率并用正负配色柱状图呈现，识别增长拐点。",
                    "code": GROWTH_CODE.substitute(unit_div=unit_div, unit_label=unit_label),
                    "next_steps": ["收入成本利润对比"],
                }
            )
        )
        steps.append(
            self._yaml(
                {
                    "action": "generate_code",
                    "reasoning": "第 5 步：对比收入、成本与净利润，观察规模扩张与利润转化效率。",
                    "code": COMPARE_CODE.substitute(unit_div=unit_div, unit_label=unit_label),
                    "next_steps": ["利润率与每股收益"],
                }
            )
        )
        steps.append(
            self._yaml(
                {
                    "action": "generate_code",
                    "reasoning": "第 6 步：绘制毛利率/净利率/营业利润率与每股收益，评估盈利质量。",
                    "code": MARGIN_CODE.substitute(),
                    "next_steps": ["成本费用结构"],
                }
            )
        )
        steps.append(
            self._yaml(
                {
                    "action": "generate_code",
                    "reasoning": "第 7 步：拆解最近一期的成本与费用构成，定位主要支出方向。",
                    "code": STRUCTURE_CODE.substitute(unit_div=unit_div, unit_label=unit_label),
                    "next_steps": ["登记图片", "撰写报告"],
                }
            )
        )

        figures = [
            {
                "figure_number": index + 1,
                "filename": filename,
                "file_path": f"./{filename}",
                "description": description.format(unit=unit_label),
                "analysis": analysis,
            }
            for index, (filename, description, analysis) in enumerate(FIGS.values())
        ]
        steps.append(
            self._yaml(
                {
                    "action": "collect_figures",
                    "reasoning": "第 8 步：5 张图表均已保存到会话目录，统一登记文件名、路径与解读，供最终报告引用。",
                    "figures_to_collect": figures,
                }
            )
        )

        report = self._build_report(query)
        steps.append(self._yaml({"action": "analysis_complete", "final_report": report}))
        return steps

    # ------------------------------------------------------------------ 报告
    def _build_report(self, query: str) -> str:
        assert self.profile is not None
        stats = self.profile.stats
        roles = self.profile.roles
        lines: List[str] = ["# 财务数据分析报告", ""]
        lines.append(f"**分析需求**：{query.strip() or '对数据集进行多维度分析并输出结论'}  ")
        lines.append(f"**数据源**：`{self.profile.path.name}`（{self.profile.rows} 行 × {self.profile.columns} 列）  ")
        if stats.get("has_time"):
            lines.append(f"**时间范围**：{min(stats['years'])}–{max(stats['years'])}（年度口径：优先取 12-31 年报，无年报时取每年最后一期）")
        lines.append("")

        lines.append("## 一、核心结论")
        label = stats.get("unit_label", "单位")
        period = stats.get("latest_year")
        period_tag = f"（{period}）" if period else "（最近一期）"
        if "latest_rev_yi" in stats:
            direction = "增长" if stats.get("latest_growth", 0) >= 0 else "回落"
            lines.append(
                f"最近{period_tag}营业收入为 **{stats['latest_rev_yi']:,.2f} {label}**，"
                f"较上年{direction} **{abs(stats.get('latest_growth', 0)):.2f}%**。"
            )
        if "cagr" in stats:
            lines.append(f"报告期内营业收入年复合增速（CAGR）为 **{stats['cagr']:.2f}%**。")
        if "net_margin_latest" in stats:
            lines.append(
                f"最近一期净利率 **{stats['net_margin_latest']:.2f}%**，报告期均值 {stats.get('net_margin_avg', 0):.2f}%，"
                f"盈利水平{'保持稳定' if abs(stats['net_margin_latest'] - stats.get('net_margin_avg', 0)) < 2 else '出现波动'}。"
            )
        lines.append("")

        lines.append("## 二、关键指标")
        lines.append("")
        lines.append("| 指标 | 数值 | 说明 |")
        lines.append("| --- | --- | --- |")
        if "latest_rev_yi" in stats:
            lines.append(f"| 营业收入{period_tag} | {stats['latest_rev_yi']:,.2f} {label} | 最近一期收入规模 |")
            lines.append(f"| 营业收入同比 | {stats.get('latest_growth', 0):+.2f}% | 与上一年度对比 |")
        if "cagr" in stats:
            lines.append(f"| 收入 CAGR | {stats['cagr']:.2f}% | {min(stats['years'])}–{max(stats['years'])} 年复合增速 |")
        if "latest_net_yi" in stats:
            lines.append(f"| 净利润{period_tag} | {stats['latest_net_yi']:,.2f} {label} | 归母净利润口径 |")
        if "net_margin_latest" in stats:
            lines.append(f"| 净利率 | {stats['net_margin_latest']:.2f}% | 净利润 / 营业收入 |")
        if "gross_margin_latest" in stats:
            lines.append(f"| 毛利率 | {stats['gross_margin_latest']:.2f}% | （收入 − 营业成本）/ 收入 |")
        if "eps_latest" in stats:
            lines.append(f"| 每股收益 | {stats['eps_latest']:.2f} 元 | 最近一期基本每股收益 |")
        steps_note = []
        if "peak_growth" in stats:
            steps_note.append(f"增速高点出现在 {stats['peak_growth_year']} 年（{stats['peak_growth']:+.2f}%）")
            steps_note.append(f"低点出现在 {stats['trough_growth_year']} 年（{stats['trough_growth']:+.2f}%）")
        if steps_note:
            lines.append("")
            lines.append("；".join(steps_note) + "。")
        lines.append("")

        lines.append("## 三、图表解读")
        lines.append("")
        analyses = [
            ("rev", "营业收入趋势", "收入曲线刻画了主营业务的规模扩张节奏，斜率变化对应的正是产品结构或渠道策略调整的年份。"),
            ("growth", "同比增速", "增速柱状图把绝对规模转换成增长动能：连续的高增速意味着需求端仍在扩张，而转负的年份需要结合费用投放与行业周期一起看。"),
            ("compare", "收入与成本利润对比", "三组柱状并排展示收入转化为利润的效率，收入增长但利润不同步的年份通常对应成本或费用端的压力。"),
            ("margin", "利润率与每股收益", "毛利率体现产品定价权，净利率体现整体费用控制能力，两者与 EPS 同步观察可以判断盈利质量是否真实提升。"),
            ("structure", "成本费用结构", "环形图拆解最近一期的成本构成，占比最高的部分即是最需要被管理的成本项。"),
        ]
        for key, title, text in analyses:
            filename = FIGS[key][0]
            lines.append(f"### {title}")
            lines.append("")
            lines.append(f"![{title}](./{filename})")
            lines.append("")
            lines.append(text)
            lines.append("")

        lines.append("## 四、风险提示与建议")
        lines.append("")
        lines.append(
            "本报告由 DataPilot 基于公开财务数据自动生成，指标口径以原始报表为准。"
            "同比增速受报表期数影响较大，跨年比较时应确认是否为同一会计口径；"
            "结构图仅覆盖最近一期，长期趋势仍需结合多期数据观察。"
        )
        lines.append("")
        lines.append("建议下一步：补充同行业可比公司数据做横向对标，并把季度数据引入做季节性拆解，以验证增长的质量而非仅看规模。")
        return "\n".join(lines)


def build_planner_for(files: Optional[List[str]], query: str, session_dir: str | Path) -> OfflinePlanner:
    planner = OfflinePlanner()
    planner.bind(query, files, session_dir)
    return planner


__all__ = ["OfflinePlanner", "Profile", "build_planner_for"]
