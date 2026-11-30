# -*- coding: utf-8 -*-
"""Markdown → Word 转换器（python-docx）。

只覆盖数据报告真正用得到的子集：标题层级、段落、加粗/行内代码、列表、引用、
表格、图片（含图注）、分割线。刻意不引入 pandoc 之类的外部依赖，保证
``pip install`` 之后在 Windows / Linux / Docker 里都能直接出 .docx。
"""
from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path
from typing import List, Optional, Tuple

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
IMAGE_RE = re.compile(r"^!\[(?P<alt>[^\]]*)\]\((?P<target>[^)\s]+)(?:\s+\"[^\"]*\")?\)\s*$")
BULLET_RE = re.compile(r"^\s*[-*+]\s+(.*)$")
NUMBER_RE = re.compile(r"^\s*\d+[.)]\s+(.*)$")
TABLE_RE = re.compile(r"^\s*\|(.+)\|\s*$")
INLINE_RE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)")
FONT_NAME = "微软雅黑"

HEADING_SIZES = {1: 20, 2: 15, 3: 13, 4: 12}


def _set_east_asian(run, font_name: str = FONT_NAME) -> None:
    run.font.name = font_name
    rpr = run._element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(fonts)
    fonts.set(qn("w:eastAsia"), font_name)


def _add_inline(paragraph, text: str) -> None:
    for chunk in INLINE_RE.split(text):
        if not chunk:
            continue
        if chunk.startswith("**") and chunk.endswith("**") and len(chunk) > 4:
            run = paragraph.add_run(chunk[2:-2])
            run.bold = True
            _set_east_asian(run)
        elif chunk.startswith("`") and chunk.endswith("`") and len(chunk) > 2:
            run = paragraph.add_run(chunk[1:-1])
            run.font.name = "Consolas"
            run.font.size = Pt(9.5)
            run.font.color.rgb = RGBColor(0xB0, 0x30, 0x60)
        elif chunk.startswith("*") and chunk.endswith("*") and len(chunk) > 2:
            run = paragraph.add_run(chunk[1:-1])
            run.italic = True
            _set_east_asian(run)
        else:
            run = paragraph.add_run(chunk)
            _set_east_asian(run)


def _add_heading(document: Document, text: str, level: int):
    paragraph = document.add_paragraph()
    run = paragraph.add_run(text)
    run.bold = True
    run.font.size = Pt(HEADING_SIZES.get(level, 12))
    run.font.color.rgb = RGBColor(0x1F, 0x3A, 0x5F) if level <= 2 else RGBColor(0x33, 0x33, 0x33)
    _set_east_asian(run)
    paragraph.paragraph_format.space_before = Pt(14 if level <= 2 else 10)
    paragraph.paragraph_format.space_after = Pt(6)
    return paragraph


def _add_image(document: Document, target: Path, alt: str, max_width: float = 6.2) -> None:
    try:
        document.add_picture(str(target), width=Inches(max_width))
    except Exception:
        return
    document.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    if alt:
        caption = document.add_paragraph()
        caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = caption.add_run(f"图：{alt}")
        run.italic = True
        run.font.size = Pt(9)
        run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
        _set_east_asian(run)


def _consume_table(lines: List[str], start: int) -> Tuple[List[List[str]], int]:
    rows: List[List[str]] = []
    index = start
    while index < len(lines) and TABLE_RE.match(lines[index]):
        raw = TABLE_RE.match(lines[index]).group(1)
        cells = [cell.strip() for cell in raw.split("|")]
        if all(re.fullmatch(r":?-{2,}:?", cell or "") for cell in cells):
            index += 1
            continue  # 分隔行
        rows.append(cells)
        index += 1
    return rows, index


def _add_table(document: Document, rows: List[List[str]]) -> None:
    if not rows:
        return
    width = max(len(row) for row in rows)
    table = document.add_table(rows=0, cols=width)
    try:
        table.style = "Light Grid Accent 1"
    except KeyError:  # pragma: no cover - 模板缺失时用默认样式
        table.style = "Table Grid"
    for row_index, row in enumerate(rows):
        cells = table.add_row().cells
        for col_index in range(width):
            text = row[col_index] if col_index < len(row) else ""
            paragraph = cells[col_index].paragraphs[0]
            run = paragraph.add_run(text)
            run.bold = row_index == 0
            run.font.size = Pt(9.5)
            _set_east_asian(run)


def markdown_to_docx(
    markdown: str,
    session_dir: str | Path,
    output_path: Optional[str | Path] = None,
    title: Optional[str] = None,
) -> Path:
    """把 Markdown 文本渲染成 Word 文档，返回文件路径。"""
    session = Path(session_dir)
    target = Path(output_path) if output_path else session / "分析报告.docx"

    document = Document()
    for section in document.sections:
        section.left_margin = section.right_margin = Inches(0.9)
        section.top_margin = section.bottom_margin = Inches(0.8)

    normal = document.styles["Normal"]
    normal.font.size = Pt(10.5)
    normal.font.name = FONT_NAME
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), FONT_NAME)

    lines = markdown.replace("\r\n", "\n").split("\n")
    doc_title = title
    if doc_title is None:
        for line in lines:
            match = HEADING_RE.match(line.strip())
            if match and len(match.group(1)) == 1:
                doc_title = match.group(2).strip()
                break
    doc_title = doc_title or "数据分析报告"

    heading = document.add_paragraph()
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = heading.add_run(doc_title)
    run.bold = True
    run.font.size = Pt(24)
    run.font.color.rgb = RGBColor(0x14, 0x2B, 0x45)
    _set_east_asian(run)

    meta = document.add_paragraph()
    meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
    meta_run = meta.add_run(
        f"DataPilot 自动生成 · {_dt.datetime.now().strftime('%Y-%m-%d %H:%M')} · 会话 {session.name}"
    )
    meta_run.font.size = Pt(9)
    meta_run.font.color.rgb = RGBColor(0x80, 0x80, 0x80)
    _set_east_asian(meta_run)
    document.add_paragraph()

    index = 0
    skipped_first_h1 = False
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()

        if not stripped:
            index += 1
            continue

        heading_match = HEADING_RE.match(stripped)
        if heading_match:
            level = len(heading_match.group(1))
            text = heading_match.group(2).strip()
            if level == 1 and not skipped_first_h1 and text == doc_title:
                skipped_first_h1 = True  # 标题已单独渲染
            else:
                _add_heading(document, text, level)
            index += 1
            continue

        image_match = IMAGE_RE.match(stripped)
        if image_match:
            target_file = Path(image_match.group("target"))
            if not target_file.is_absolute():
                target_file = session / target_file.name
            if target_file.is_file():
                _add_image(document, target_file, image_match.group("alt"))
            index += 1
            continue

        if TABLE_RE.match(stripped):
            rows, index = _consume_table(lines, index)
            _add_table(document, rows)
            continue

        if BULLET_RE.match(line):
            paragraph = document.add_paragraph(style="List Bullet")
            _add_inline(paragraph, BULLET_RE.match(line).group(1).strip())
            index += 1
            continue

        if NUMBER_RE.match(line):
            paragraph = document.add_paragraph(style="List Number")
            _add_inline(paragraph, NUMBER_RE.match(line).group(1).strip())
            index += 1
            continue

        if stripped.startswith(">"):
            paragraph = document.add_paragraph(style="Intense Quote")
            _add_inline(paragraph, stripped.lstrip("> ").strip())
            index += 1
            continue

        if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", stripped):
            document.add_paragraph()
            index += 1
            continue

        paragraph = document.add_paragraph()
        paragraph.paragraph_format.space_after = Pt(6)
        paragraph.paragraph_format.line_spacing = 1.35
        _add_inline(paragraph, stripped)
        index += 1

    target.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(target))
    return target
