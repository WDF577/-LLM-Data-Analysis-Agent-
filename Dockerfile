# 多阶段构建：依赖层与代码层分离，改代码不必重装依赖
FROM python:3.11-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MPLBACKEND=Agg \
    PIP_NO_CACHE_DIR=1

# 中文字体：容器里没有 CJK 字体时图表会显示方块
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .

COPY examples ./examples

# 默认跑内置示例，验证容器可用；真实使用请挂载数据卷并覆盖命令
CMD ["datapilot", "demo", "-o", "/app/outputs"]
