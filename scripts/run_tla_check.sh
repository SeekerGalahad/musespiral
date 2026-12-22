#!/usr/bin/env bash
# Track 2 可选深度验证入口：若本机具备 Node >= 26 且已安装 tla-ts 则运行检查；
# 否则打印明确 SKIP 并以 0 退出（不阻断主 CI；轨 1 Python BFS 已默认全覆盖）。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
SPEC_DIR="${ROOT_DIR}/tools/formal_specs"

if ! command -v node >/dev/null 2>&1; then
  echo "[SKIP] tla-ts: node 未安装（轨 1 Python BFS 门禁已覆盖核心不变量）"
  exit 0
fi

NODE_MAJOR="$(node -p 'parseInt(process.versions.node.split(".")[0], 10)')"
if [ "${NODE_MAJOR}" -lt 26 ]; then
  echo "[SKIP] tla-ts: 当前 Node v${NODE_MAJOR} < 26（轨 1 Python BFS 门禁已覆盖核心不变量）"
  exit 0
fi

if ! command -v npx >/dev/null 2>&1 || ! npx --no-install tla --version >/dev/null 2>&1; then
  echo "[SKIP] tla-ts: 未检测到本地 tla CLI（可按需安装后执行）"
  exit 0
fi

for spec in "${SPEC_DIR}"/*.tla.ts; do
  echo "[RUN] tla check ${spec}"
  npx --no-install tla "${spec}"
done
