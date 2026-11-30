# 演示 GIF：已经做好了，以及怎么换成你自己的录屏

README 顶部那张动图（`docs/images/demo.gif`）不是录屏，是脚本把**一次真实运行的终端日志**
逐行「打字」渲染出来的，末尾再拼上真实生成的图表与产物目录树。

- 体积 **1.7 MB**、62 帧、1080×640、约 14 秒；
- 内容全部来自 `datapilot demo` 的真实输出（`logs/demo-real.txt`，provider=openai，5 轮 / 5 张图 / 34.7 秒）；
- 改代码后可一键重生成，不用重新录屏。

---

## 一、重新生成（30 秒）

```powershell
cd 'D:\deepseek-harness\work place\datapilot'

# 1) 抓一份新的真实日志（真实模型；想省钱用 --provider offline）
..\.venvs\datapilot\Scripts\datapilot.exe demo > logs\demo-real.txt 2>&1

# 2) 渲染成 GIF（末尾卡片用 docs/images 下真实图表）
..\.venvs\datapilot\Scripts\python.exe scripts\make_demo_gif.py `
  --log logs\demo-real.txt `
  --out docs\images\demo.gif `
  --charts docs\images\01-营业收入趋势.png docs\images\03-收入成本利润对比.png docs\images\05-成本费用结构.png `
  --session "20261130-125443-…-efad71"
```

可选参数：`--title`、`--command`、`--footer`、`--session`。

---

## 二、分镜（如果想自己录真屏，照这个来）

| 时间 | 画面 | 要点 |
|---|---|---|
| 0–2s | PowerShell 窗口，输入 `datapilot demo` 回车 | 窗口 1200×700，字号 ≥16，深色主题 |
| 2–8s | 日志滚动：`--- 第 N 轮 \| action=generate_code ---` 与 `代码执行: 成功` | 这是最有说服力的 6 秒：模型在**逐个写代码并执行** |
| 8–10s | `--- 第 5 轮 \| action=analysis_complete ---` + `完成：5 轮 / 5 张图` | 收束点，让观众知道收敛了 |
| 10–13s | 资源管理器打开 `outputs\<会话>\`，双击 `分析报告.docx` | 「能交付」的证明，比任何文字都强 |
| 13–15s | Word 里滚动过图表页 | 收尾定格 |

**录制参数**：ScreenToGif（免费）→ 新建录制 → 区域 1200×700 → 帧率 **10–12 fps**（够顺滑且体积小）→
录完用它的编辑器删掉等待帧 → 导出 GIF（勾选「减少颜色数」到 128 色）→ 目标 **< 3 MB**。

> 录屏版和脚本版的区别：录屏能看到鼠标和真实窗口，更有临场感；脚本版字更清晰、可复现、可自动更新。
> 两者都放也行——README 放 GIF，`docs/` 里放录屏 MP4 链接。

---

## 三、README 里怎么放

当前写法（已生效）：放在开头简介之后、效果预览之前，读者第一眼就看到"它跑起来是什么样"。

```markdown
![DataPilot 演示：一条命令从 CSV 到图表与 Word 报告](docs/images/demo.gif)
```

注意事项：

- GIF 超过 10 MB 会被 GitHub 压得很糊，保持 2–3 MB 以内；
- 别用 `src="demo.gif"` 的 `<img>` 带 `width` 属性——GitHub 会按容器宽度缩放，写死反而模糊；
- 移动端不自动播放 GIF，所以在 GIF 下面紧跟着放一张静态图（README 里已有 5 张图表预览）作为兜底。

---

## 四、这张 GIF 想传达的三件事

1. **它是真的在跑**——日志里有轮次、有耗时、有每轮新增的图片数，不是 P 出来的截图；
2. **它自己收敛**——5 轮结束，不是人工一步步喂；
3. **产物是可交付的**——末尾卡片直接给出 5 张图 + Word + trace，观众知道点开仓库能得到什么。
