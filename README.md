# DataPilot · 基于 LLM 的自愈式数据分析智能体

> 一句话：把「一句话需求 + 一份 CSV」变成「可执行的 Python 分析代码 + 中文图表 + Markdown/Word 汇报」，
> 中间那 20 轮写代码、跑报错、改代码、收集图表、写报告的活儿，全部由智能体自己完成。

<p align="left">
  <img alt="python" src="https://img.shields.io/badge/python-3.9%2B-blue.svg">
  <img alt="license" src="https://img.shields.io/badge/license-MIT-green.svg">
  <a href="https://github.com/WDF577/-LLM-Data-Analysis-Agent-/actions"><img alt="ci" src="https://img.shields.io/badge/CI-GitHub%20Actions-blue.svg"></a>
  <img alt="tests" src="https://img.shields.io/badge/tests-29%20passed-brightgreen.svg">
  <img alt="llm" src="https://img.shields.io/badge/LLM-OpenAI%20compatible-orange.svg">
  <img alt="offline" src="https://img.shields.io/badge/runs%20without%20API%20key-yes-success.svg">
</p>

<!-- CI 首次跑绿后，把上面那行 ci 徽章换成动态版本：
<a href="https://github.com/WDF577/-LLM-Data-Analysis-Agent-/actions"><img alt="ci" src="https://github.com/WDF577/-LLM-Data-Analysis-Agent-/actions/workflows/ci.yml/badge.svg"></a>
-->

---

## 🎬 先看它跑起来

![DataPilot 演示：一条命令从 CSV 到图表与 Word 报告](docs/images/demo.gif)

<sub>上面这段是 `datapilot demo` 的**真实运行日志**逐行回放（5 轮 / 5 张图 / 34.7 秒，DeepSeek 驱动），
末尾三张图就是这次运行真实生成的产物。GIF 由 `scripts/make_demo_gif.py` 从日志重新渲染，可随时更新：
`python scripts/make_demo_gif.py --log logs/demo-real.txt --out docs/images/demo.gif`。</sub>

---

## ✨ 它解决什么问题

让 AI 直接"说"结论不可靠，让 AI "写代码算"才可靠。但把 LLM 接到 Python 执行器上有四个工程难题：

| 难题 | 朴素做法 | DataPilot 的做法 |
| --- | --- | --- |
| 模型输出不稳定（漏围栏、混排文字、把代码塞进 JSON） | 正则死磕，解析失败就崩 | **宽容协议解析器**：5 级回退（YAML 围栏 → 裸 YAML → 任意围栏 → JSON → Python 围栏），并按内容推断 action |
| 生成的代码会报错 | 直接把错误抛给用户 | **失败自愈**：错误回灌给模型；同一错误连续出现时注入"改变策略"提示，避免原地打转 |
| 长任务上下文爆炸 | 全量拼接历史 | **字符预算裁剪**：保留首轮需求 + 最近若干轮，24k 字符封顶，轮数上限兜底 |
| 图表散落、报告缺图 | 依赖模型"记得"登记 | **执行器自动登记**：每轮执行后扫描会话目录，新增 PNG 自动计入产物，报告永不缺图 |

> 换供应商也很省事：任何 OpenAI 兼容端点（OpenAI / DeepSeek / 火山方舟 / 智谱 / 本地 vLLM）改三个环境变量即可，**主端点失败自动切备用端点**。

---

## 🖼 效果预览（`datapilot demo` 的真实产物）

| 营业收入趋势 | 同比增速 |
| --- | --- |
| ![营业收入趋势](docs/images/01-营业收入趋势.png) | ![同比增速](docs/images/02-营业收入同比增速.png) |

| 收入 / 成本 / 利润对比 | 利润率与每股收益 |
| --- | --- |
| ![收入成本利润](docs/images/03-收入成本利润对比.png) | ![利润率](docs/images/04-利润率与每股收益.png) |

| 成本费用结构（环形图） |
| --- |
| ![成本结构](docs/images/05-成本费用结构.png) |

一次运行产出：5 张 150dpi 中文图表 + `分析报告.md` + `分析报告.docx`（含图表、表格、分节）+ `trace.jsonl`（每轮动作/代码/耗时）+ `result.json`。
报告样例见 [`docs/sample-report.md`](docs/sample-report.md)。

---

## 🚀 快速开始

```bash
git clone https://github.com/WDF577/-LLM-Data-Analysis-Agent-.git
cd datapilot

python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"          # 只跑不测的话：pip install -e .

datapilot doctor                 # 环境自检：依赖 / 中文字体 / 端点 / 输出目录
datapilot demo                   # 用内置示例数据跑完整流程（无需 API Key）
```

接入真实模型：

```bash
cp .env.example .env             # 填 DATAPILOT_API_KEY / DATAPILOT_BASE_URL / DATAPILOT_MODEL
datapilot run -d 你的数据.csv -q "分析最近三年的收入趋势和利润率变化，输出五张图表和一份汇报"
```

Python API：

```python
from datapilot import DataAnalysisAgent, Settings, create_client

settings = Settings.from_env()                     # 读 .env / 环境变量
agent = DataAnalysisAgent(create_client(settings), settings)
result = agent.analyze("分析收入趋势与盈利质量", ["data/revenue.csv"])

print(result.report_path)   # 分析报告.md
print(result.docx_path)     # 分析报告.docx
print(result.trace_path)    # trace.jsonl
```

或者最省事的一行：

```python
from datapilot import quick_analysis
result = quick_analysis("输出五个关键指标并绘图", ["examples/data/贵州茅台利润表.csv"])
```

---

## 🧠 工作原理

```mermaid
sequenceDiagram
    participant U as 用户
    participant A as Agent 主循环
    participant M as LLM / 离线规划器
    participant E as 代码执行器(AST 内核)
    participant R as 报告渲染

    U->>A: 需求 + 数据文件
    A->>A: 建会话目录、初始化命名空间
    loop 最多 N 轮（预算裁剪上下文）
        A->>M: 系统提示 + 环境快照 + 历史
        M-->>A: YAML 协议（generate_code / collect_figures / analysis_complete）
        alt generate_code
            A->>E: 安全检查 → 执行 → 捕获 stdout/stderr/返回值/新增图片
            E-->>A: 结构化结果（成功/失败/耗时/图表）
            A->>M: 执行反馈（失败时附修改策略提示）
        else collect_figures
            A->>A: 路径解析（绝对/相对/仅文件名）→ 登记图表
        else analysis_complete
            A->>R: 生成报告
        end
    end
    A->>R: Markdown 规范化（修图链）+ Word 渲染
    R-->>U: 报告 + trace.jsonl + result.json
```

模块划分：

```
datapilot/
├── src/datapilot/
│   ├── agent.py            # 主循环：协议分发、自愈、上下文预算、trace、收尾
│   ├── executor.py         # AST 沙箱执行器：导入白名单、末行取值、图表登记、超时
│   ├── config.py           # 端点/参数配置、provider 自动降级、密钥脱敏
│   ├── prompts.py          # 提示词模板（string.Template，代码示例不用转义花括号）
│   ├── plotting.py         # 中文字体探测（SimHei/微软雅黑/Noto CJK 自动选择）
│   ├── session.py          # 会话目录命名（时间戳 + 中文 slug + 随机后缀）
│   ├── llm/
│   │   ├── base.py         # YAML 协议解析（宽容 5 级回退）+ Figure/Step 数据模型
│   │   ├── openai_compat.py# 重试 / 指数退避 / 主备容灾 / max_tokens 兼容降级
│   │   └── offline.py      # 离线基线规划器：确定性流水线，零 Key 跑通全链路
│   ├── report/
│   │   ├── markdown.py     # 图片链接规范化、未引用图表补录
│   │   └── docx_writer.py  # Markdown→Word（标题/段落/加粗/列表/表格/图片/图注）
│   └── cli.py              # run / demo / doctor / version
├── tests/                  # 29 个测试：安全策略、协议解析、端到端、报告渲染、CLI
├── examples/               # 示例数据 + 可读 demo 脚本
├── docs/                   # 简历文案、面试问答、报告样例、演示图
├── Dockerfile              # 预装 Noto CJK，容器内直接出中文图
└── .github/workflows/ci.yml# 双平台 × 四版本矩阵 + 端到端冒烟
```

---

## 🛠 工程亮点（面试可展开的点）

1. **自研轻量 Notebook 内核**（`executor.py`）
   不用 IPython 单例，直接用 `ast` 做三件事：安全策略前置（导入白名单 + `exec/eval/open/os.system` 黑名单）、
   末行表达式改写取值（Notebook 的 `Out[]` 行为）、变量跨轮次保持。附带线程级超时与执行耗时统计。

2. **协议比模型更宽容**
   真实模型经常漏写 ```` ```yaml ````、把代码包在 ```` ```python ```` 里、或输出"思考 + 代码"混排。
   解析器按 5 级回退 + 内容推断兜底，实测把"解析失败导致流程中断"从偶发变成零。

3. **失败自愈而不是失败重试**
   错误信息结构化回灌（状态/返回值/stdout/stderr/新增图）；同一错误连续 3 次触发策略切换提示
   （先打印 `df.columns`、拆小步骤），避免模型复制粘贴同一段错代码。

4. **产物不依赖模型的记性**
   执行器每轮扫描会话目录登记新 PNG，模型忘记 `collect_figures` 也不会丢图；
   报告渲染层再做一次"未引用图表补录"，双重兜底。

5. **可观测性**
   每轮写一条 `trace.jsonl`：action、reasoning、代码、执行结果、耗时。
   出问题能精确复现"第几轮、哪段代码、什么错误"，而不是翻终端滚动条。

6. **零 Key 可复现**
   `offline` 规划器把"数据画像 → 代码流水线"变成确定性流程：clone 下来就能跑、CI 能端到端断言、
   演示不依赖外部服务；同时它也是换真实模型后的回归基线（同一份数据对比产出差异）。

7. **Word 导出零外部依赖**
   自己写了 Markdown→docx 子集渲染（标题层级、加粗/行内代码、列表、引用、表格、图片+图注），
   不引入 pandoc / LibreOffice，`pip install` 完就能出稿。

8. **多供应商容灾**
   主端点 4xx/5xx/超时按指数退避重试，仍失败则切备用端点；新模型只认 `max_completion_tokens` 时自动降级参数。

---

## 📊 与原版项目的关系

本项目起点是开源项目 [data_analysis_agent](https://github.com/li-xiu-qi/data_analysis_agent)（MIT）。
原版验证了"LLM + Notebook + matplotlib"这条路线可行，但更像一份能跑通的 notebook 脚本：
`__init__.py` 指向不存在的 `core.notebook_agent`、没有打包、没有 CLI、没有测试、报告只出 Markdown、
解析失败即中断、上下文无上限。DataPilot 在其思路上做了工程化重构：

| 维度 | 原版 | DataPilot |
| --- | --- | --- |
| 分发 | 单目录脚本，`import` 靠工作目录 | `pyproject.toml` 可安装包 + `datapilot` 命令 |
| 执行内核 | IPython 单例，仅捕获 stdout | AST 内核，stdout+stderr+返回值+超时+图表登记 |
| 协议解析 | 一次 `yaml.safe_load`，失败即 `{}` | 5 级回退 + 内容推断 |
| 失败处理 | 把错误拼进对话，无策略 | 错误签名识别 + 连续失败策略切换 |
| 上下文 | 全量拼接，长任务必爆 | 字符预算裁剪 + 轮数上限 |
| 报告 | 仅 Markdown，失败给"报告生成失败" | Markdown 规范化 + Word + 执行痕迹兜底报告 |
| 可观测 | 终端 print | `trace.jsonl` + `result.json` |
| 无 Key 运行 | 不支持 | `offline` 确定性基线 |
| 测试/CI | 无 | 29 个测试 + 双平台四版本矩阵 |

---

## ⚙️ CLI 参考

```bash
datapilot run -d data.csv [-d data2.csv] -q "分析需求" [选项]
datapilot demo [-q "分析需求"] [选项]
datapilot doctor
datapilot version
```

| 选项 | 说明 |
| --- | --- |
| `--provider {auto,openai,offline}` | `auto`：有 Key 用模型，无 Key 自动降级离线基线 |
| `--model` / `--base-url` / `--api-key` | 覆盖环境变量（生产建议仍用环境变量） |
| `-o/--out` | 输出根目录，默认 `outputs/` |
| `--max-rounds` | 最大分析轮数，默认 12 |
| `--no-docx` | 跳过 Word 导出 |
| `--quiet` | 精简日志 |

环境变量（`.env` 或系统环境）：

```ini
DATAPILOT_API_KEY=sk-xxx
DATAPILOT_BASE_URL=https://api.deepseek.com/v1
DATAPILOT_MODEL=deepseek-chat
DATAPILOT_FALLBACK_API_KEY=      # 可选：备用端点
DATAPILOT_FALLBACK_BASE_URL=
DATAPILOT_FALLBACK_MODEL=
```

---

## 🧪 测试与 CI

```bash
pytest -q                                  # 29 passed
pytest --cov=datapilot --cov-report=term-missing
datapilot demo -o /tmp/out --quiet         # 端到端冒烟
```

覆盖点：危险代码拦截（`subprocess`/`open`/`eval`/`os.system`）、变量保持与返回值捕获、
图表自动登记、协议五种输出形态、图片路径解析、失败自愈与兜底报告、Markdown 链接修复、
docx 结构（标题/表格/内嵌图片/图注）、CLI 退出码与 provider 降级。
CI 在 Ubuntu + Windows 上跑 Python 3.9/3.10/3.11/3.12，并执行一次真实 demo 校验产物存在。

---

## 📏 评测集（不是"效果显著提升"，是可复现的分数）

`bench/` 下有一份 10 任务 × 7 数据集的评测：干净财务表、月度销售、带空格列名+三种日期格式的脏数据、
GBK 编码、40 列宽表、8 行极小样本、无时间列。合格标准 = 报告存在 + 图表数达标 + 报告命中必需指标词。

| 轮次 | provider | 完成率 | 中位耗时 | 平均轮数 | 异常 |
|---|---|---|---|---|---|
| 首轮 | 离线基线 | **70%**（7✅ / 1🟡 / 2💥） | 1.1s | 8.0 | 2 |
| 修复后复测 | 离线基线 | **90%**（9✅ / 1🟡 / 0💥） | 1.4s | 8.0 | 0 |
| 抽测 | DeepSeek 真实模型（5 条） | **100%** | 30.2s | 5.2 | 0 |

首轮暴露的两类真问题，都是评测逼出来的：

1. **轮数预算截断**：离线流水线 9 步，`max_rounds=8` 时收尾轮被砍掉 → 报告退化成"执行轨迹汇总"。
   修复：规划器按"可选性"裁图保住主链（预算感知），Agent 在最后一轮注入「必须输出报告」。
2. **单期间数据崩溃**：宽表 / 8 行样本没有跨期数据，报告渲染 `KeyError: latest_year`。
   修复：渲染层对"无跨期"补兜底措辞。

剩下 1 条 🟡 不修：8 行样本算不出同比与趋势，**保留为已知边界**而不是调 prompt 掩盖它。
完整方法论、逐任务明细与"还没解决的问题"见 [`bench/README.md`](bench/README.md)。

---

## 🐳 Docker

```bash
docker build -t datapilot .
docker run --rm -v "$PWD/outputs:/app/outputs" datapilot
# 分析自己的数据：
docker run --rm -v "$PWD:/data" -e DATAPILOT_API_KEY=sk-xxx datapilot \
  datapilot run -d /data/mydata.csv -q "分析趋势并出报告"
```

---

## 🗺 路线图

- [ ] 多文件 join：按列名自动推断关联键
- [ ] 报告模板化：行业口径（财务/运营/增长）可切换
- [ ] 前端：会话列表 + 图表/报告在线预览（FastAPI + 轻量页面）
- [ ] 执行隔离升级：子进程 + 资源限额（内存/CPU）替代线程超时
- [ ] 评测集：固定数据集 × 指标（图表数量、报告完整度、数字正确率）做回归对比

---

## 🙏 致谢与许可

- 思路与初版实现来自 [li-xiu-qi/data_analysis_agent](https://github.com/li-xiu-qi/data_analysis_agent)（MIT）。
- 本项目为 MIT 许可，见 [LICENSE](LICENSE)；如需在简历/文档中引用，请保留上游版权声明。
- 版本演进与问题修复记录见 [CHANGELOG.md](CHANGELOG.md)。

---

<details>
<summary>English summary</summary>

**DataPilot** is an LLM-driven data-analysis agent: it turns a natural-language request plus a CSV into
executed pandas code, Chinese-rendered charts, and a Markdown/Word report. Highlights: a tolerant YAML
protocol parser (5-level fallback), a self-healing loop with error-signature based strategy switching,
an AST-based sandbox executor with automatic figure tracking, a deterministic offline baseline that runs
without any API key, provider failover across OpenAI-compatible endpoints, and a dependency-free
Markdown→docx renderer. 29 tests, GitHub Actions matrix CI, Docker image with CJK fonts.

</details>
