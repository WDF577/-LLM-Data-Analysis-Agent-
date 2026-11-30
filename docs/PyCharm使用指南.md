# PyCharm 使用指南

> 目标：打开项目 → 点一下 Run → 在 `outputs/` 看到图表和 Word 报告。
> 全程不需要记命令行参数。

---

## 一、第一次打开（3 步）

1. **File → Open**，选目录 `D:\deepseek-harness\work place\datapilot`（**选 datapilot 这一层**，不要选它的父目录）。
2. **配置解释器**：`Ctrl+Alt+S` → Project → Python Interpreter → 齿轮 → Add Interpreter → Add Local Interpreter
   → **Existing** → 解释器路径填：
   ```
   D:\deepseek-harness\work place\.venvs\datapilot\Scripts\python.exe
   ```
   > 别让 PyCharm 新建 venv，否则依赖是空的（这个环境里 pandas/matplotlib/python-docx/openai 都装好了）。

3. **让编辑器认识 `src` 布局**：在项目树里右键 `src` → `Mark Directory as` → `Sources Root`。
   （包已经用 `pip install -e .` 装过，运行不会报错；这一步只是消除编辑器里的"红色波浪线"。）

---

## 二、直接运行（已经预置好 4 个运行配置）

打开 PyCharm 右上角运行下拉框，能看到：

| 运行配置 | 作用 | 用不用改参数 |
|---|---|---|
| `datapilot demo` | 用内置示例数据跑完整流程 | 不用 |
| `my_run (改自己的数据)` | 跑 `examples/my_run.py`，数据/需求在文件顶部三行改 | 改脚本 |
| `datapilot run (命令行参数)` | 走 CLI，参数里填自己的 `-d` / `-q` | 改 Parameters |
| `pytest 全部测试` | 跑 29 个单元测试 | 不用 |

点第一个 `datapilot demo` → Run，等几秒（真实模型约 20–40 秒，离线约 2 秒），
控制台末尾会打印：

```
会话目录 : ...\outputs\20261130-120334-...
Markdown : ...\分析报告.md
Word     : ...\分析报告.docx
```

双击这些路径即可在 PyCharm 里预览 Markdown / 打开 Word；图片在同一个会话目录下。

---

## 三、跑自己的数据（最常用）

打开 `examples/my_run.py`，只改顶部三行：

```python
DATA_FILE = r"C:\data\销售明细.csv"          # 你的 CSV（绝对路径最稳）
QUERY     = "分析最近 12 个月的销售额趋势、同比增速和毛利率，输出图表和汇报"
PROVIDER  = "auto"                           # auto=有 Key 走模型；offline=不花钱试流程
```

然后右键编辑器 → **Run 'my_run'**（`Ctrl+Shift+F10`）。

> ⚠️ 数据路径别用相对路径，除非你确认 Run Configuration 的 **Working directory** 是
> `D:\deepseek-harness\work place\datapilot`（预置配置已经是这个值）。

---

## 四、必须知道的 3 个 PyCharm 设置

### 1. Working directory 必须是项目根目录

`.env`（存你的 DeepSeek Key）和 `examples/data/` 都是按**当前工作目录**找的。
预置的运行配置已经把 Working directory 设为项目根；如果你自己新建配置，记得填：

```
Run → Edit Configurations → Working directory: D:\deepseek-harness\work place\datapilot
```

### 2. 中文输出乱码 → 加两个环境变量

`Edit Configurations` → Environment variables 里加：

```
PYTHONIOENCODING=utf-8;PYTHONUNBUFFERED=1
```

再勾上 `Emulate terminal in output console`（预置配置已勾）。

### 3. 编码统一 UTF-8

`Ctrl+Alt+S` → Editor → File Encodings → 三个都设 `UTF-8`。
（脚本里有大量中文，PyCharm 默认 GBK 保存会乱码。）

---

## 五、在 PyCharm 里调试（比命令行强的地方）

- **断点看模型输出**：在 `src/datapilot/agent.py` 的 `step = parse_step(response, session_dir)` 这一行打断点，
  Debug 运行 → 看 `response`（模型原始返回）和 `step`（解析后的结构化结果），协议在哪一步出问题一眼就看出来。
- **看执行器里的变量**：在 `executor.py` 的 `execute()` 返回处打断点，展开 `self.namespace`，
  能看到模型刚才生成的 DataFrame、`annual` 等中间结果。
- **单步改提示词**：改 `src/datapilot/prompts.py` 后不用重装（可编辑安装），直接重跑即可。
- **看每轮 trace**：`outputs/<会话>/trace.jsonl` 里是每轮的 action / 代码 / 执行结果 / 耗时，出问题先看这个。

---

## 六、想在 PyCharm 里交互式分析（Jupyter）

PyCharm **Professional** 支持 Notebook：右键项目 → New → Jupyter Notebook，选同一个解释器，然后：

```python
from datapilot import quick_analysis

result = quick_analysis("看看收入趋势和利润率", ["examples/data/贵州茅台利润表.csv"], max_rounds=8)
result.report_path      # 报告路径

from IPython.display import Image, display
for f in result.figures:
    display(Image(filename=f.path, width=900))
```

> Community 版没有 Notebook，但可以用 `View → Tool Windows → Python Console` 粘同样的代码，效果一样。

---

## 七、常见问题速查

| 现象 | 原因 / 解决 |
|---|---|
| `ModuleNotFoundError: datapilot` | 解释器选错了。切到 `.venvs\datapilot\Scripts\python.exe`，或在该解释器下执行 `pip install -e .` |
| 日志显示 `provider=offline`（没调用模型） | Working directory 不对，`.env` 没读到。改成项目根，或在 Run Configuration 的环境变量里直接填 `DATAPILOT_API_KEY` |
| 401 / AuthenticationError | Key 和 Base URL 不匹配。你的 Key 是 DeepSeek 的，必须配 `DATAPILOT_BASE_URL=https://api.deepseek.com/v1` |
| 图里中文变方块 | `datapilot doctor` 看字体识别结果；Windows 有微软雅黑，一般是解释器没装 matplotlib 的中文字体配置（本项目已自动探测） |
| 找不到数据文件 | 用绝对路径；或检查 Working directory |
| 跑得很慢 | `settings.max_rounds` 调小（8 够用）；或 `PROVIDER="offline"` 只验证流程 |
| 想看它到底写了什么代码 | 打开 `outputs/<会话>/trace.jsonl`，或用 `verbose=True` 看控制台 |

---

## 八、一次典型会话长什么样

```
数据: D:\data\销售明细.csv
provider: openai | model: deepseek-chat
--- 第 1 轮 | action=generate_code ---   加载数据、打印真实列名与缺失率
--- 第 2 轮 | action=generate_code ---   数据体检、时间轴解析
--- 第 3 轮 | action=generate_code ---   算指标 + 出 3 张图
--- 第 4 轮 | action=collect_figures --- 登记图表与解读
--- 第 5 轮 | action=analysis_complete - 输出报告
完成：5 轮 / 3 张图 / 耗时 25.8s
```

出现 `action=invalid_response` 说明模型没按协议返回（会自动重发），连续多轮才需要人工介入看 `trace.jsonl`。
