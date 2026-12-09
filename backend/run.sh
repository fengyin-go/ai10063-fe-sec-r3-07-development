#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

# 基础依赖已在镜像/工作区虚拟环境中时直接启动；仅在缺依赖时才尝试安装。
# （部分构建出的 .venv 使用 --without-pip 创建，不能假设 pip 一定可用。）
if ! .venv/bin/python -c "import fastapi, uvicorn, pydantic" >/dev/null 2>&1; then
  if [ ! -d .venv ]; then
    python3 -m venv .venv
  fi
  if .venv/bin/python -m pip --version >/dev/null 2>&1; then
    .venv/bin/python -m pip install -q -r requirements.txt
  else
    python3 -m venv --upgrade-deps .venv 2>/dev/null || true
    .venv/bin/python -m pip install -q -r requirements.txt
  fi
fi

exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
