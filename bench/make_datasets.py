# -*- coding: utf-8 -*-
"""生成评测用的数据集：覆盖「干净 / 脏 / 编码异常 / 无时间列 / 宽表 / 极小样本」。

全部用固定随机种子生成，任何人 clone 后都能得到同一份数据。
真实业务数据集（示例里的利润表、月度销售）直接复制，不在这里造。

用法::

    python bench/make_datasets.py
"""
from __future__ import annotations

import csv
import math
import random
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "datasets"
ROOT = HERE.parent


def _write(path: Path, header: list[str], rows: list[list], encoding: str = "utf-8") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding=encoding) as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)
    print(f"  {path.name:<24} {len(rows):>4} 行 × {len(header)} 列  ({encoding})")


def copy_examples() -> None:
    for name, target in [
        ("贵州茅台利润表.csv", "01-financial-clean.csv"),
        ("月度销售示例.csv", "02-sales-clean.csv"),
    ]:
        source = ROOT / "examples" / "data" / name
        if source.is_file():
            shutil.copy(source, DATA / target)
            print(f"  {target:<24} 复制自 examples/")


def make_dirty() -> None:
    """脏数据：列名带空格、日期三种格式混排、缺失率 20%、末行是合计行。"""
    rng = random.Random(20261130)
    rows = []
    formats = ["2023-{m:02d}-05", "2023/{m}/05", "2023{m:02d}05"]
    for month in range(1, 25):
        year = 2022 + (month - 1) // 12
        m = (month - 1) % 12 + 1
        fmt = formats[month % 3]
        date = fmt.format(m=m).replace("2023", str(year))
        sales = 800 + month * 25 + rng.uniform(-60, 60)
        cost = sales * rng.uniform(0.55, 0.7)
        orders = "" if month % 5 == 0 else int(sales / 3)
        rows.append([date, round(sales, 2), round(cost, 2), orders])
    rows.append(["合计", round(sum(r[1] for r in rows), 2), round(sum(r[2] for r in rows), 2), ""])
    _write(
        DATA / "03-dirty-mixed.csv",
        [" 日期 ", "销售额(元)", "成本(元)", "订单数"],
        rows,
    )


def make_gbk() -> None:
    """GBK 编码 + 中文列名：验证编码回退链（utf-8 → gbk → gb18030）。"""
    rng = random.Random(7)
    rows = []
    for year in (2022, 2023, 2024):
        for month in range(1, 13):
            sales = 1200 + (year - 2022) * 260 + (month - 1) * 22 + rng.uniform(-40, 60)
            rows.append([f"{year}-{month:02d}", round(sales, 2), round(sales * 0.62, 2)])
    _write(DATA / "04-gbk-sales.csv", ["月份", "销售额", "成本"], rows, encoding="gbk")


def make_wide() -> None:
    """宽表：40 个指标列、200 行，考验「先打印列名再动手」而不是瞎猜列。"""
    rng = random.Random(99)
    header = ["统计月份"] + [f"指标_{index:02d}" for index in range(1, 41)]
    rows = []
    for row in range(200):
        values = [f"2020-{row % 12 + 1:02d}"]
        for col in range(40):
            base = 100 + col * 7
            values.append(round(base * (1 + 0.15 * math.sin(row / 9 + col)) + rng.uniform(-5, 5), 2))
        rows.append(values)
    _write(DATA / "05-wide-table.csv", header, rows)


def make_tiny() -> None:
    """极小样本：8 行。检验模型会不会硬画趋势图（应当说明样本不足）。"""
    rows = [
        ["2024-01", 1200, 760],
        ["2024-02", 980, 640],
        ["2024-03", 1310, 820],
        ["2024-04", 1420, 880],
        ["2024-05", 1180, 730],
        ["2024-06", 1500, 940],
        ["2024-07", 1620, 1010],
        ["2024-08", 1550, 970],
    ]
    _write(DATA / "06-tiny-sample.csv", ["月份", "销售额", "成本"], rows)


def make_no_date() -> None:
    """无时间列：检验「没有日期也能分析」的降级路径（用行序/品类维度）。"""
    rng = random.Random(5)
    categories = ["手机", "笔记本", "耳机", "平板", "配件"]
    rows = []
    for _ in range(60):
        name = rng.choice(categories)
        sales = round(rng.uniform(20000, 90000), 2)
        rows.append([name, sales, round(sales * rng.uniform(0.15, 0.35), 2), rng.randint(30, 400)])
    _write(DATA / "07-no-date.csv", ["品类", "销售额", "毛利", "订单数"], rows)


def main() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    print("生成评测数据集：")
    copy_examples()
    make_dirty()
    make_gbk()
    make_wide()
    make_tiny()
    make_no_date()
    print(f"\n共 {len(list(DATA.glob('*.csv')))} 份数据集，目录：{DATA}")


if __name__ == "__main__":
    main()
