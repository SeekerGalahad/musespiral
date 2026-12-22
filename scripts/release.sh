#!/usr/bin/env bash
# musespiral 发布脚本（2026-11-23 建制，判例固化）：
#   判例1：__pycache__/*.pyc 会经 package-data glob 混进 wheel（0.5.0 真缺陷）→ 构建前强制清+产物断言
#   判例2：twine 装进项目 venv 会连带 docutils 触发许可证门误红 → twine 只装隔离 venv（~/.musespiral/release-venv）
#   判例3：README/classifier 烘焙进 sdist，发布后再改文案=重发版本 → 上传前跑文案一致性门
#   判例4（0.9.1）：**PyPI 上传前必须跑过 CI 矩阵同版本全量**——0.9.0 先传 PyPI 再推上游，上游 CI 在
#     Python 3.10/ubuntu 上红（中文字体缺失致 Pillow 溢出断言失真），包已下不去；且上游 musespiral 仓
#     的 tag/GitHub Release 由 release.yml 在 tag push 时生成，**本仓 origin 不该收模块 tag**。
# 用法：
#   bash scripts/release.sh              # 干跑：清缓存+文案门+3.13/3.10 全量+构建+安装冒烟（不上传不打 tag）
#   bash scripts/release.sh --upload     # 正式：干跑全过后 twine 上传 PyPI + 本地标记 tag
#   bash scripts/release.sh --upload --test   # TestPyPI 预演（独立 token）
#   bash scripts/release.sh --skip-py310 # 逃生门：3.10 环境缺失/未装时跳过其全量（须在留痕里写明理由）
# token 来源（优先级）：$MUSESPIRAL_PYPI_TOKEN > --token-file 指定文件（文件内 grep pypi- 前缀串）
# 前置：模块 .venv 存在（build 用）；.venv310 存在（CI 矩阵同版本全量）；gh 已登录
# 顺序纪律：上游推 main+tag 并等 CI 绿 —— 再跑本脚本 --upload —— 再生产 ctl.sh update
set -euo pipefail

# 判例5（2026-12-05）：**本地连接必须排除在代理之外**。本仓测试里有若干「故意连
#   127.0.0.1 上不存在的端口以验证降级/错误面」的用例（如 test_book_fetch 的 ai_on
#   桩指向 http://127.0.0.1:1/v1）。若调用环境为上传 PyPI 而 export 了 http_proxy
#   却没设 no_proxy，这些本地连接会被代理接管——由「立即 ECONNREFUSED」变为挂起，
#   相关 job 超时假红（实测：带 http_proxy 无 no_proxy → 2 failed；加 no_proxy → 全绿）。
#   此处显式排除本地；代理本身（若设）仍对 PyPI 生效。
export no_proxy="${no_proxy:+$no_proxy,}127.0.0.1,localhost"
export NO_PROXY="$no_proxy"

MS="$(cd "$(dirname "$0")/.." && pwd)"
cd "$MS"
PY=".venv/bin/python"
UPLOAD=0; TESTPYPI=0; TOKEN_FILE=""; SKIP_PY310=0; FROM_HEAD=0; FROM_HEAD_SET=0
for arg in "$@"; do
  case "$arg" in
    --upload) UPLOAD=1 ;;
    --test) TESTPYPI=1 ;;
    --skip-py310) SKIP_PY310=1 ;;
    --from-head) FROM_HEAD=1; FROM_HEAD_SET=1 ;;
    --from-worktree) FROM_HEAD=0; FROM_HEAD_SET=1 ;;
    --token-file) shift_next=1 ;;
    *) [ "${shift_next:-0}" = 1 ] && { TOKEN_FILE="$arg"; shift_next=0; } ;;
  esac
done
if [ "$UPLOAD" = "1" ] && [ "$FROM_HEAD_SET" = "0" ]; then
  FROM_HEAD=1
fi

echo "── [0/7] 元数据与构建环境预检（防止 stale dist-info 假红）"
VERSION=$($PY -c "import re; print(re.search(r'version\s*=\s*\"([^\"]+)\"', open('pyproject.toml').read()).group(1))")
INIT_VER=$($PY -c "import re; print(re.search(r'__version__\s*=\s*\"([^\"]+)\"', open('musespiral/__init__.py').read()).group(1))")
[ "$VERSION" = "$INIT_VER" ] || { echo "✗ 版本不一致：pyproject.toml=${VERSION} vs __init__.py=${INIT_VER}"; exit 1; }
META_313=$($PY -c "import importlib.metadata as m; print(m.version('musespiral'))" 2>/dev/null || echo "")
[ "$META_313" = "$VERSION" ] || { echo "✗ .venv 元数据陈旧（当前=${META_313:-缺失}，期望=${VERSION}），请先执行：VIRTUAL_ENV=.venv uv pip install --no-deps -e ."; exit 1; }
$PY -m build --version >/dev/null 2>&1 || { echo "✗ .venv 缺少 build 模块，请先执行：VIRTUAL_ENV=.venv uv pip install build"; exit 1; }
if [ -x ".venv310/bin/python" ] && [ "$SKIP_PY310" = "0" ]; then
  META_310=$(.venv310/bin/python -c "import importlib.metadata as m; print(m.version('musespiral'))" 2>/dev/null || echo "")
  [ "$META_310" = "$VERSION" ] || { echo "✗ .venv310 元数据陈旧（当前=${META_310:-缺失}，期望=${VERSION}），请先执行：VIRTUAL_ENV=.venv310 uv pip install --no-deps -e ."; exit 1; }
fi
echo "✓ 预检通过：version=${VERSION}（from_head=${FROM_HEAD}）"

echo "── [1/7] 清 __pycache__（0.5.0 缺陷防线）"
find musespiral -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

echo "── [2/7] 文案一致性门（发布前口径锁）"
$PY -m pytest tests/test_narrative_consistency.py -q || { echo "✗ 文案门红——先修再发"; exit 1; }

# 判例4：CI 矩阵同版本全量。0.9.0 的红点只在 Python 3.10/ubuntu 现形（中文字体缺失），
# 本地只跑 3.13 等于没跑 CI。.venv310 缺席时：干跑告警放行，--upload 下拒绝（除非 --skip-py310）。
echo "── [3/7] Python 3.13 全量（本机主环境）"
$PY -m pytest -q || { echo "✗ 3.13 全量红——先修再发"; exit 1; }

echo "── [4/7] Python 3.10 全量（CI 矩阵同版本）"
if [ -x ".venv310/bin/python" ]; then
  .venv310/bin/python -m pytest -q || { echo "✗ 3.10 全量红——先修再发（这正是 0.9.0 上游 CI 的红点类）"; exit 1; }
elif [ "$SKIP_PY310" = "1" ]; then
  echo "⚠ --skip-py310：跳过 3.10 全量（留痕须写明理由）"
elif [ "$UPLOAD" = "1" ]; then
  echo "✗ 缺 .venv310 且未加 --skip-py310：拒绝上传（上传前必须有 CI 矩阵同版本的全量证据）"; exit 1
else
  echo "⚠ 缺 .venv310：干跑跳过 3.10 全量；--upload 下会拒绝（除非 --skip-py310）"
fi

echo "── [5/7] 构建产物"
# 判例5（0.9.1 实测）：`[1/7]` 的清理会被 `[3-4/7]` 的两个全量**重新写回**——
# pytest 导入 `plugins_builtin/*/plugin.py` 会生成 `__pycache__/plugin.cpython-{310,313}.pyc`，
# 而 `plugins_builtin/**` 的 package-data 递归 glob 会把它们卷进 wheel/sdist（判例1 的同一路径）。
# 本轮首次带全量的上传即在此处被拦（wheel 22 条 / sdist 33 条）——**构建前必须再清一次**。
find musespiral -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
rm -rf dist/
if [ "$FROM_HEAD" = "1" ]; then
  ARCH_TMP=$(mktemp -d)
  PREFIX="$(git rev-parse --show-prefix)"
  GIT_TOP="$(git rev-parse --show-toplevel)"
  (
    cd "$GIT_TOP"
    if [ -n "$PREFIX" ]; then
      git archive HEAD "$PREFIX" | tar -x -C "$ARCH_TMP"
    else
      git archive HEAD | tar -x -C "$ARCH_TMP"
    fi
  )
  BUILD_SRC="$ARCH_TMP/${PREFIX%/}"
  "$MS/$PY" -m build --outdir "$MS/dist" "$BUILD_SRC" 2>&1 | tail -1
  rm -rf "$ARCH_TMP"
else
  $PY -m build 2>&1 | tail -1
fi
WHL=$(ls dist/*.whl); SDIST=$(ls dist/*.tar.gz)
PYC=$($PY -c "import zipfile; z=zipfile.ZipFile('$WHL'); print(sum(1 for n in z.namelist() if '__pycache__' in n))")
PYC_SD=$($PY -c "import tarfile; t=tarfile.open('$SDIST'); print(sum(1 for n in t.getnames() if '__pycache__' in n))")
[ "$PYC" = "0" ] || { echo "✗ wheel 含 $PYC 个 __pycache__ 条目——回查构建环境"; exit 1; }
[ "$PYC_SD" = "0" ] || { echo "✗ sdist 含 $PYC_SD 个 __pycache__ 条目——回查构建环境"; exit 1; }
if [ "$FROM_HEAD" = "1" ]; then
  $PY - "$WHL" "$SDIST" <<'PYEOF'
import subprocess, sys, tarfile, zipfile
whl_path, sdist_path = sys.argv[1], sys.argv[2]
tracked = set(
    subprocess.check_output(["git", "ls-files", "musespiral/"], text=True).splitlines()
)
with zipfile.ZipFile(whl_path) as zf:
    whl_py = {n for n in zf.namelist() if n.startswith("musespiral/") and n.endswith(".py")}
extra_whl = sorted(whl_py - tracked)
assert not extra_whl, f"wheel 含未跟踪 .py 文件: {extra_whl}"
with tarfile.open(sdist_path) as tf:
    sdist_py = set()
    for name in tf.getnames():
        parts = name.split("/", 1)
        if len(parts) == 2 and parts[1].startswith("musespiral/") and parts[1].endswith(".py"):
            sdist_py.add(parts[1])
extra_sd = sorted(sdist_py - tracked)
assert not extra_sd, f"sdist 含未跟踪 .py 文件: {extra_sd}"
print(f"✓ --from-head .py 子集校验通过（wheel={len(whl_py)}, sdist={len(sdist_py)}）")
PYEOF
fi
echo "✓ ${WHL} + ${SDIST}（pycache=0/0）"

echo "── [6/7] 干净 venv 安装冒烟"
SMOKE=$(mktemp -d)
uv venv -q "$SMOKE/venv"
VIRTUAL_ENV="$SMOKE/venv" uv pip install -q "$WHL"
"$SMOKE/venv/bin/python" -c "from musespiral.services import plugins_service as P; v,_=P.scan_plugins(); print(f'✓ 安装冒烟：{len(v)} 插件可见')"

if [ "$UPLOAD" = "0" ]; then
  echo "── 干跑完成（产物在 dist/，未上传）。正式发布：--upload"
  rm -rf "$SMOKE"; exit 0
fi

echo "── [7/7] twine 上传（隔离 venv）"
REL_VENV="$HOME/.musespiral/release-venv"
[ -x "$REL_VENV/bin/twine" ] || { uv venv -q "$REL_VENV"; VIRTUAL_ENV="$REL_VENV" uv pip install -q twine; }
TOKEN="${MUSESPIRAL_PYPI_TOKEN:-}"
if [ -z "$TOKEN" ] && [ -n "$TOKEN_FILE" ] && [ -f "$TOKEN_FILE" ]; then
  TOKEN=$(grep -o 'pypi-[A-Za-z0-9_-]\+' "$TOKEN_FILE" | head -1)
fi
[ -n "$TOKEN" ] || { echo "✗ 缺 token：设 MUSESPIRAL_PYPI_TOKEN 或 --token-file <文件>"; exit 1; }
REPO_URL="https://upload.pypi.org/legacy/"
[ "$TESTPYPI" = "1" ] && REPO_URL="https://test.pypi.org/legacy/"
TWINE_PASSWORD="$TOKEN" "$REL_VENV/bin/twine" upload "$WHL" "$SDIST" -u __token__ --repository-url "$REPO_URL" --non-interactive
rm -rf "$SMOKE"

# 本地只打标记 tag（不动本仓 origin——判例4：模块 tag/Release 属上游 musespiral 仓，
# 由 release.yml 在 tag push 时生成；推送留给「上游同步」步骤人工执行）。
VERSION=$($PY -c "import re; print(re.search(r'version\s*=\s*\"([^\"]+)\"', open('pyproject.toml').read()).group(1))")
git tag -f "v$VERSION" >/dev/null 2>&1 || true
echo "✓ 发布完成：v${VERSION} → ${REPO_URL}（本地标记 tag 已更新，未推本仓 origin；macOS bash 3.2 下 \${VAR} 紧跟全角字符会吞变量名——留改为花括号）"
echo "  下一步（顺序纪律）：上游 musespiral 仓推 main + tag v${VERSION} → 等 CI/Release 绿 → ctl.sh backup && ctl.sh update"
