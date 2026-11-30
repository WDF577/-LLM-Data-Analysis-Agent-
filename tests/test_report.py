# -*- coding: utf-8 -*-
"""报告渲染：Markdown 链接规范化 + Word 结构。"""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from docx import Document

from datapilot.report.docx_writer import markdown_to_docx
from datapilot.report.markdown import normalize_report, write_markdown_report


def _make_chart(path):
    plt.figure(figsize=(4, 3))
    plt.plot([1, 2, 3], [3, 2, 5])
    plt.title("测试图")
    plt.savefig(path, dpi=100)
    plt.close()


def test_normalize_fixes_absolute_and_missing_links(tmp_path):
    _make_chart(tmp_path / "chart.png")
    raw = "# 报告\n\n![趋势](/some/absolute/chart.png)\n\n![坏图](./missing.png)\n"
    text = normalize_report(raw, tmp_path)
    assert "![趋势](./chart.png)" in text
    assert "missing.png" not in text


def test_normalize_appends_unreferenced_figures(tmp_path):
    _make_chart(tmp_path / "a.png")
    _make_chart(tmp_path / "b.png")
    text = normalize_report("# 报告\n\n正文\n", tmp_path, images=[tmp_path / "a.png", tmp_path / "b.png"])
    assert "./a.png" in text and "./b.png" in text
    assert "附：全部图表" in text


def test_write_markdown_report(tmp_path):
    path = write_markdown_report(tmp_path, "没有标题的正文")
    assert path.name == "分析报告.md"
    assert path.read_text(encoding="utf-8").startswith("# 数据分析报告")


def test_markdown_to_docx_structure(tmp_path):
    _make_chart(tmp_path / "chart.png")
    markdown = """# 财务分析报告

## 一、核心结论

营业收入 **1,741.44 亿元**，同比 `+15.66%`。

- 第一点
- 第二点

| 指标 | 数值 |
| --- | --- |
| 收入 | 1741 |

![收入趋势](./chart.png)

### 小节

> 引用段落
"""
    path = markdown_to_docx(markdown, tmp_path)
    assert path.is_file()
    document = Document(str(path))
    texts = [paragraph.text for paragraph in document.paragraphs]
    assert any("核心结论" in text for text in texts)
    assert any("1,741.44" in text for text in texts)
    assert len(document.tables) == 1
    assert document.tables[0].rows[1].cells[1].text.strip() == "1741"
    # 图片被嵌入（document.xml 中应出现图片关系）
    assert any("graphic" in paragraph._p.xml for paragraph in document.paragraphs)
    assert any("图：收入趋势" in text for text in texts)
