# -*- coding: utf-8 -*-
"""报告子包：Markdown 规范化 + Word 渲染。"""
from .docx_writer import markdown_to_docx
from .markdown import normalize_report, write_markdown_report

__all__ = ["markdown_to_docx", "normalize_report", "write_markdown_report"]
