# -*- coding: utf-8 -*-
"""把一次真实运行的终端日志渲染成演示 GIF（README 用）。

为什么不用录屏：
- 录屏体积大、分辨率不一、GitHub 上模糊；
- 这个脚本把**真实日志逐行"打字"出来**，内容 100% 可复现（`datapilot demo` 的输出），
  文件小、文字清晰，改代码后可一键重生成。

用法::

    python scripts/make_demo_gif.py --log logs/demo.txt --out docs/images/demo.gif

日志来源（任一）::

    datapilot demo > logs/demo.txt 2>&1          # 真实模型（provider=openai）
    datapilot demo --provider offline > logs/demo.txt 2>&1   # 离线基线
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import List, Tuple

from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 1080, 640
HEADER_H = 46
FOOTER_H = 30
PAD = 22
LINE_H = 22
FONT_SIZE = 16

BG = (13, 17, 23)
HEADER_BG = (22, 27, 34)
BORDER = (48, 54, 61)
FG = (201, 209, 217)
DIM = (139, 148, 158)
GREEN = (126, 231, 135)
CYAN = (121, 192, 255)
YELLOW = (210, 168, 255)
RED = (248, 81, 73)
PROMPT = (86, 211, 100)

CJK = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")
PATH_RE = re.compile(r"[A-Za-z]:\\[^\s]+")


def _font(cjk: bool, size: int = FONT_SIZE) -> ImageFont.FreeTypeFont:
    candidates = (
        [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"]
        if cjk
        else [r"C:\Windows\Fonts\consola.ttf", r"C:\Windows\Fonts\msyh.ttc"]
    )
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _shorten(text: str, limit: int = 96) -> str:
    """把超长绝对路径折叠成简洁可读的形式：outputs\\…<尾号>\\文件名。"""
    text = re.sub(
        r"[A-Za-z]:\\.*?\\outputs[_a-z]*\\([^\\\s]+)\\([^\\\s]+)",
        lambda m: f"outputs\\…{m.group(1)[-6:]}\\{m.group(2)}",
        text,
    )
    text = re.sub(
        r"[A-Za-z]:\\.*?\\outputs[_a-z]*\\([^\\\s]+)(?=\s*$)",
        lambda m: f"outputs\\…{m.group(1)[-6:]}",
        text,
    )
    text = re.sub(
        r"[A-Za-z]:\\.*?\\examples\\data\\([^\\\s]+)",
        lambda m: f"examples\\data\\{m.group(1)}",
        text,
    )
    if text.strip().startswith("思考:") and len(text) > 60:
        return text[:59].rstrip() + "…"
    if CJK.search(text) and len(text) > 64:
        return text[:63].rstrip() + "…"
    if len(text) <= limit:
        return text
    head = text[: int(limit * 0.45)]
    tail = text[-int(limit * 0.4):]
    return f"{head}…{tail}"


def _style(line: str) -> Tuple[str, tuple]:
    stripped = line.strip()
    if not stripped:
        return line, FG
    if stripped.startswith("==="):
        return line, BORDER
    if "action=" in stripped and "第" in stripped:
        return line, CYAN
    if stripped.startswith("思考:"):
        return line, DIM
    if stripped.startswith("代码执行: 成功"):
        return line, GREEN
    if stripped.startswith("代码执行: 失败"):
        return line, RED
    if stripped.startswith("完成：") or stripped.startswith("发现 analysis_complete"):
        return line, YELLOW
    if stripped.startswith(("Markdown :", "Word", "报告:")):
        return line, YELLOW
    if stripped.startswith(("DataPilot 启动", "需求:")):
        return line, FG
    return line, FG


def _wrap(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> List[str]:
    """按像素宽度折行，中文按字符切、英文优先在空格处切。"""
    if not text:
        return [""]
    lines: List[str] = []
    current = ""
    for token in re.findall(r"\S+\s*|\s+", text):
        trial = current + token
        if font.getlength(trial) <= max_width or not current:
            current = trial
            continue
        lines.append(current.rstrip())
        current = token.lstrip()
    if current:
        lines.append(current.rstrip())
    return lines or [""]


class Canvas:
    def __init__(self, title: str) -> None:
        self.title = title
        self.lines: List[Tuple[str, tuple]] = []
        self.frames: List[Image.Image] = []
        self.durations: List[int] = []
        self.visible = (HEIGHT - HEADER_H - FOOTER_H - 2 * PAD) // LINE_H

    # ------------------------------------------------------------ 画面渲染
    def render(self, footer: str = "") -> Image.Image:
        image = Image.new("RGB", (WIDTH, HEIGHT), BG)
        draw = ImageDraw.Draw(image)

        draw.rectangle([0, 0, WIDTH, HEADER_H], fill=HEADER_BG)
        draw.line([0, HEADER_H, WIDTH, HEADER_H], fill=BORDER)
        for index, color in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
            cx = 20 + index * 20
            draw.ellipse([cx, HEADER_H // 2 - 6, cx + 12, HEADER_H // 2 + 6], fill=color)
        title_font = _font(True, 15)
        draw.text((WIDTH / 2, HEADER_H / 2), self.title, font=title_font, fill=DIM, anchor="mm")

        window = self.lines[-self.visible:]
        y = HEADER_H + PAD
        for text, color in window:
            font = _font(bool(CJK.search(text)))
            draw.text((PAD, y), text, font=font, fill=color)
            y += LINE_H

        if footer:
            draw.line([0, HEIGHT - FOOTER_H, WIDTH, HEIGHT - FOOTER_H], fill=BORDER)
            draw.text((PAD, HEIGHT - FOOTER_H + 7), footer, font=_font(True, 14), fill=DIM)
        return image

    # ------------------------------------------------------------ 动效
    def add_frame(self, footer: str, duration: int) -> None:
        self.frames.append(self.render(footer))
        self.durations.append(duration)

    def type_prompt(self, command: str) -> None:
        prompt = "PS D:\\datapilot> "
        for index in range(1, len(command) + 1):
            self.lines = [(prompt + command[:index], PROMPT)]
            self.add_frame("准备运行 · 真实模型（provider=openai）", 38)
        self.lines = [(prompt + command, PROMPT)]
        self.add_frame("", 140)

    def append_log(self, raw_lines: List[str], base_duration: int = 120) -> None:
        for raw in raw_lines:
            text = _shorten(raw.rstrip("\n"))
            color = _style(text)[1]
            chunks = _wrap(text, _font(bool(CJK.search(text))), WIDTH - 2 * PAD)
            for index, chunk in enumerate(chunks):
                if index:  # 折行缩进，避免和下一行混淆
                    chunk = "    " + chunk
                self.lines.append((chunk, color))
                self.add_frame("运行中 · 每轮：模型写代码 → 沙箱执行 → 结果回灌", base_duration)

    def hold(self, footer: str, duration: int) -> None:
        self.add_frame(footer, duration)

    # ------------------------------------------------------------ 产物卡片
    def add_preview_card(self, charts: List[Path], duration: int = 2200) -> None:
        """用真实生成的图表拼一张"产物预览"卡片，比只滚日志更有说服力。"""
        picks = [path for path in charts if path.is_file()][:3]
        if not picks:
            return
        image = Image.new("RGB", (WIDTH, HEIGHT), BG)
        draw = ImageDraw.Draw(image)
        draw.rectangle([0, 0, WIDTH, HEADER_H], fill=HEADER_BG)
        draw.line([0, HEADER_H, WIDTH, HEADER_H], fill=BORDER)
        draw.text((WIDTH / 2, HEADER_H / 2), "一次运行的真实产物", font=_font(True, 15), fill=DIM, anchor="mm")

        margin, gap = 28, 14
        card_w = (WIDTH - margin * 2 - gap * (len(picks) - 1)) // len(picks)
        card_h = 300
        for index, path in enumerate(picks):
            left = margin + index * (card_w + gap)
            top = 92
            thumb = Image.open(path).convert("RGB")
            thumb.thumbnail((card_w - 16, card_h - 44))
            image.paste(thumb, (left + (card_w - thumb.width) // 2, top + 8))
            draw.rectangle([left, top, left + card_w, top + card_h], outline=BORDER)
            caption = _font(True, 14)
            draw.text((left + card_w / 2, top + card_h + 16), path.stem, font=caption, fill=DIM, anchor="ma")

        footer_font = _font(True, 15)
        draw.text(
            (WIDTH / 2, HEIGHT - 92),
            "5 张 150dpi 中文图表 · 分析报告.md · 分析报告.docx（含图注与表格）",
            font=footer_font,
            fill=CYAN,
            anchor="mm",
        )
        draw.text(
            (WIDTH / 2, HEIGHT - 58),
            "全部由执行结果生成，数字可在 trace.jsonl 中逐轮回溯",
            font=_font(True, 14),
            fill=DIM,
            anchor="mm",
        )
        self.frames.append(image)
        self.durations.append(duration)

    def add_tree_card(self, session_name: str, duration: int = 2600) -> None:
        """产物目录树：让观众一眼看到"能交付什么"。"""
        image = Image.new("RGB", (WIDTH, HEIGHT), BG)
        draw = ImageDraw.Draw(image)
        draw.rectangle([0, 0, WIDTH, HEADER_H], fill=HEADER_BG)
        draw.line([0, HEADER_H, WIDTH, HEADER_H], fill=BORDER)
        draw.text((WIDTH / 2, HEADER_H / 2), "会话目录结构", font=_font(True, 15), fill=DIM, anchor="mm")

        mono = _font(False, 17)
        rows = [
            (f"outputs/{session_name}/", FG, 150),
            ("├── 01-营业收入趋势.png", DIM, 90),
            ("├── 02-营业收入同比增速.png", DIM, 90),
            ("├── 03-收入成本利润对比.png", DIM, 90),
            ("├── 04-利润率与每股收益.png", DIM, 90),
            ("├── 05-成本费用结构.png", DIM, 90),
            ("├── 分析报告.md          ← Markdown", FG, 110),
            ("├── 分析报告.docx        ← 可直接交付", GREEN, 150),
            ("├── trace.jsonl          ← 每轮代码 / 结果 / 耗时", CYAN, 150),
            ("└── result.json           ← 结构化汇总", FG, 110),
        ]
        y = 112
        for text, color, wait in rows:
            font = _font(bool(CJK.search(text)), 17)
            draw.text((70, y), text, font=font, fill=color)
            y += 44
            self.frames.append(image.copy())
            self.durations.append(wait)
        self.frames.append(image)
        self.durations.append(duration)

    # ------------------------------------------------------------ 导出
    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        frames = [frame.convert("P", palette=Image.ADAPTIVE, colors=64) for frame in self.frames]
        frames[0].save(
            path,
            save_all=True,
            append_images=frames[1:],
            duration=self.durations,
            loop=0,
            optimize=True,
            disposal=2,
        )


def build(
    log_path: Path,
    out_path: Path,
    title: str,
    command: str,
    footer: str,
    charts: List[Path] | None = None,
    session_name: str = "<会话>",
) -> Path:
    raw = log_path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    canvas = Canvas(title)
    canvas.type_prompt(command)
    canvas.append_log(raw)
    canvas.hold(footer, 1600)
    if charts:
        canvas.add_preview_card(charts)
        canvas.add_tree_card(session_name)
    canvas.save(out_path)
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="把真实运行日志渲染成演示 GIF")
    parser.add_argument("--log", required=True, type=Path)
    parser.add_argument("--out", default=Path("docs/images/demo.gif"), type=Path)
    parser.add_argument("--title", default="datapilot demo · PowerShell")
    parser.add_argument("--command", default="datapilot demo")
    parser.add_argument("--footer", default="完成 → 5 轮 / 5 张图 / 真实模型 37s · 离线基线 2s")
    parser.add_argument("--charts", nargs="*", type=Path, default=[], help="末尾卡片展示的图表（最多 3 张）")
    parser.add_argument("--session", default="20261130-125443-…-efad71", help="目录树里展示的会话名")
    args = parser.parse_args()
    path = build(args.log, args.out, args.title, args.command, args.footer, args.charts, args.session)
    size_kb = path.stat().st_size / 1024
    print(f"已生成 {path}（{size_kb:.0f} KB）")


if __name__ == "__main__":
    main()
