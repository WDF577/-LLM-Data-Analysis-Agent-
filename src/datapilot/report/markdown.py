# -*- coding: utf-8 -*-
"""Markdown 报告规范化与落盘：修复图片链接、补齐未引用图表、写入报告文件。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, List

IMAGE_LINK = re.compile(r"!\[(?P<alt>[^\]]*)\]\((?P<target>[^)\s]+)(?:\s+\"[^\"]*\")?\)")


def _normalize_links(markdown: str, session_dir: Path) -> str:
    def repl(match: re.Match) -> str:
        alt = match.group("alt")
        target = match.group("target")
        if target.startswith("http://") or target.startswith("https://"):
            return match.group(0)
        raw = Path(target)
        candidates = [raw, session_dir / raw, session_dir / raw.name]
        for candidate in candidates:
            try:
                if candidate.is_file():
                    return f"![{alt}](./{candidate.name})"
            except OSError:
                continue
        return ""  # 图片不存在时删掉引用，避免报告里出现死链

    return IMAGE_LINK.sub(repl, markdown)


def referenced_images(markdown: str) -> List[str]:
    return [Path(m.group("target")).name for m in IMAGE_LINK.finditer(markdown)]


def append_missing_figures(markdown: str, images: Iterable[str]) -> str:
    missing = [name for name in images if Path(name).name not in referenced_images(markdown)]
    if not missing:
        return markdown
    blocks = ["\n\n## 附：全部图表\n"]
    for name in missing:
        blocks.append(f"\n![{Path(name).stem}](./{Path(name).name})\n")
    return markdown + "".join(blocks)


def normalize_report(markdown: str, session_dir: str | Path, images: Iterable[str] = ()) -> str:
    session = Path(session_dir)
    text = (markdown or "").strip()
    if not text:
        text = "# 数据分析报告\n\n本次分析未返回报告正文，请查看会话目录中的图表与分析日志。"
    if not text.startswith("#"):
        text = "# 数据分析报告\n\n" + text
    text = _normalize_links(text, session)
    text = append_missing_figures(text, images)
    return text.rstrip() + "\n"


def write_markdown_report(session_dir: str | Path, content: str, images: Iterable[str] = ()) -> Path:
    session = Path(session_dir)
    session.mkdir(parents=True, exist_ok=True)
    path = session / "分析报告.md"
    path.write_text(normalize_report(content, session, images), encoding="utf-8")
    return path
