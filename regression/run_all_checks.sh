#!/usr/bin/env bash
# S11 模板发布席 · 一键验收：启动前后端（若未运行）→ 单元测试 → API 流程 56 项
# → Playwright 真实 Chromium DOM 回归（42 项断言，产出 /workspace/evidence 证据）。
#
# 用法：
#   bash /workspace/regression/run_all_checks.sh
# 可选环境：SKIP_BROWSER=1 只跑单元+API；BACKEND_URL / FRONTEND_URL 覆盖地址。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
LOG_DIR="$SCRIPT_DIR/logs"
EVIDENCE_DIR="$REPO_ROOT/evidence"
mkdir -p "$LOG_DIR" "$EVIDENCE_DIR/screenshots" "$EVIDENCE_DIR/downloads"

BACKEND_URL="${BACKEND_URL:-http://127.0.0.1:8000}"
FRONTEND_URL="${FRONTEND_URL:-http://127.0.0.1:5173}"
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"

# 无 root 环境下为 Chromium 准备的本地依赖库与中文字体（见 sysroot/）。
SYSROOT_LIB_DIRS=(
  "$SCRIPT_DIR/sysroot/root/usr/lib/aarch64-linux-gnu"
  "$SCRIPT_DIR/sysroot/root/lib/aarch64-linux-gnu"
  "$SCRIPT_DIR/sysroot/root/usr/lib/x86_64-linux-gnu"
  "$SCRIPT_DIR/sysroot/root/lib/x86_64-linux-gnu"
)
for d in "${SYSROOT_LIB_DIRS[@]}"; do
  [ -d "$d" ] && export LD_LIBRARY_PATH="$d${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
done
mkdir -p "$HOME/.local/share/fonts"
if [ -d "$SCRIPT_DIR/sysroot/root/usr/share/fonts/truetype/wqy" ]; then
  cp -n "$SCRIPT_DIR/sysroot/root/usr/share/fonts/truetype/wqy/"*.ttc "$HOME/.local/share/fonts/" 2>/dev/null || true
  command -v fc-cache >/dev/null 2>&1 && fc-cache -f "$HOME/.local/share/fonts" >/dev/null 2>&1 || true
fi

STARTED_PIDS=()
cleanup() {
  for pid in "${STARTED_PIDS[@]:-}"; do
    [ -n "$pid" ] && kill "$pid" 2>/dev/null || true
  done
}
trap cleanup EXIT

wait_http() {
  local url="$1" tries="${2:-60}" i=1
  while [ "$i" -le "$tries" ]; do
    if curl -fsS -m 3 "$url" >/dev/null 2>&1; then return 0; fi
    sleep 1
    i=$((i + 1))
  done
  echo "等待服务超时：$url" >&2
  return 1
}

# ---- 后端 ----
if ! curl -fsS -m 3 "$BACKEND_URL/api/health" >/dev/null 2>&1; then
  echo "[run-all] 启动后端：$REPO_ROOT/backend"
  (
    cd "$REPO_ROOT/backend"
    export PUBLISH_EVIDENCE_DIR="$EVIDENCE_DIR"
    if [ -x ".venv/bin/uvicorn" ]; then
      exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "$BACKEND_PORT"
    else
      exec python3 -m uvicorn app.main:app --host 127.0.0.1 --port "$BACKEND_PORT"
    fi
  ) >"$LOG_DIR/backend.log" 2>&1 &
  STARTED_PIDS+=("$!")
  wait_http "$BACKEND_URL/api/health" 90
else
  echo "[run-all] 后端已在运行：$BACKEND_URL"
fi

# ---- 前端 ----
if ! curl -fsS -m 3 "$FRONTEND_URL/publish/index.html" >/dev/null 2>&1; then
  echo "[run-all] 启动前端 Vite：$REPO_ROOT/frontend"
  (
    cd "$REPO_ROOT/frontend"
    exec npm run dev -- --port "$FRONTEND_PORT" --host 127.0.0.1
  ) >"$LOG_DIR/frontend.log" 2>&1 &
  STARTED_PIDS+=("$!")
  wait_http "$FRONTEND_URL/publish/index.html" 90
else
  echo "[run-all] 前端已在运行：$FRONTEND_URL"
fi

echo "[run-all] 1/3 进程内单元测试"
python3 "$SCRIPT_DIR/test_policy_units.py"

echo "[run-all] 2/3 API 流程验收"
python3 "$SCRIPT_DIR/api-workflow-check.py" "$BACKEND_URL"

if [ "${SKIP_BROWSER:-0}" = "1" ]; then
  echo "[run-all] SKIP_BROWSER=1，跳过 Playwright 浏览器回归"
else
  echo "[run-all] 3/3 Playwright 真实浏览器 DOM 回归"
  if [ ! -d "$SCRIPT_DIR/node_modules/playwright" ]; then
    echo "[run-all] 安装回归依赖（首次）..."
    (cd "$SCRIPT_DIR" && PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm install --no-audit --no-fund)
  fi
  # 幂等：浏览器已存在时立即返回；缺失时下载 Chromium。
  (cd "$SCRIPT_DIR" && npx playwright install chromium)
  BASE_URL="$FRONTEND_URL" API_BASE="$BACKEND_URL" EVIDENCE_DIR="$EVIDENCE_DIR" \
    node "$SCRIPT_DIR/run-browser-regression.mjs"
fi

echo
echo "[run-all] 全部检查完成。证据目录：$EVIDENCE_DIR"
ls -1 "$EVIDENCE_DIR"/*.json "$EVIDENCE_DIR"/*.md 2>/dev/null | sed 's#^#  #'
