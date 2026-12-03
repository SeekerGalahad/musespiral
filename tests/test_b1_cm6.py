"""Wave 4 / W4-B (B1-2) 行为、清单、零外链与 gzip 预算验收测试。

严格遵守 test_anchor_budget.py 零源码字符串锚纪律：所有断言均为结构/清单/HTTP/行为验证，
纯 Python CI 零 Node 依赖即可全绿，存在 Node 时追加语法与 Vitest 行为实测。
"""
from __future__ import annotations

import gzip
import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
STUDIO = ROOT / "musespiral" / "studio"
DIST = STUDIO / "assets" / "dist"
FRONTEND = ROOT / "frontend"
BUILD_UI_SCRIPT = ROOT / "scripts" / "build_ui.py"

FIRST_SCREEN_GZIP_MAX = 60 * 1024
APP_ENTRY_GZIP_MAX = 15 * 1024

_LOCAL_HOST_RE = re.compile(r"https?://(?:127\.0\.0\.1|localhost)(?=[:/\"'])", re.IGNORECASE)
_EXT_URL_RE = re.compile(r"https?://", re.IGNORECASE)
_PROTO_REL_RE = re.compile(r"""(?:src|href)\s*=\s*["']//""", re.IGNORECASE)


def _load_build_ui():
    spec = importlib.util.spec_from_file_location("build_ui_b1_2", BUILD_UI_SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _gzip_len(data: bytes) -> int:
    return len(gzip.compress(data, 6))


def test_manifest_declares_lazy_cm6_chunk_not_on_entry_static_imports() -> None:
    """B1-2：CM6 必须作为动态 chunk 懒加载，绝不进入入口 app.js 的静态 imports。"""
    manifest_path = DIST / "manifest.json"
    assert manifest_path.is_file(), "缺少预编译 dist/manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    entry = manifest.get("src/main.ts")
    assert isinstance(entry, dict), "manifest 缺少 src/main.ts 入口"
    assert entry.get("isEntry") is True
    assert entry.get("file") == "app.js"
    assert (DIST / "app.js").is_file()

    static_imports = entry.get("imports") or []
    assert not any("editor-cm6" in str(imp) for imp in static_imports), (
        f"editor-cm6 被静态打包进首屏入口: {static_imports}"
    )

    dynamic_imports = entry.get("dynamicImports") or []
    assert "src/editor/cm6_shell.ts" in dynamic_imports, (
        f"src/main.ts 未通过动态 import 懒加载 cm6_shell.ts: {dynamic_imports}"
    )

    cm6_entry = manifest.get("src/editor/cm6_shell.ts")
    assert isinstance(cm6_entry, dict) and cm6_entry.get("isDynamicEntry") is True
    assert (DIST / cm6_entry["file"]).is_file()

    cm6_vendor_chunks = [
        meta["file"]
        for meta in manifest.values()
        if isinstance(meta, dict) and meta.get("name") == "editor-cm6"
    ]
    assert cm6_vendor_chunks, "manifest 中缺少独立 editor-cm6 chunk"
    for rel in cm6_vendor_chunks:
        chunk_file = DIST / rel
        assert chunk_file.is_file(), f"缺失 CM6 chunk 文件: {rel}"
        assert rel.startswith("chunks/editor-cm6-"), f"CM6 chunk 命名不符合规范: {rel}"


def test_dist_zero_external_refs_and_zero_node_runtime_verify() -> None:
    """B1-2：零 Node 环境下 verify_dist 全量通过，且产物严格零外链。"""
    mod = _load_build_ui()
    manifest = mod.verify_dist(DIST)
    assert isinstance(manifest, dict) and len(manifest) >= 2

    js_files = sorted(p for p in DIST.rglob("*.js") if p.is_file())
    assert len(js_files) >= 2, "应至少包含 app.js 与懒加载 chunks"
    for asset in js_files:
        content = asset.read_text(encoding="utf-8")
        cleaned = _LOCAL_HOST_RE.sub("", content)
        assert _EXT_URL_RE.search(cleaned) is None, f"发现外链 URL: {asset.relative_to(DIST)}"
        assert _PROTO_REL_RE.search(content) is None, f"发现协议相对外链: {asset.relative_to(DIST)}"


def test_first_screen_gzip_budget_preserved_with_b1_2_shell() -> None:
    """B1-2：含新 TS 核心壳后的首屏 gzip 仍严格 ≤60KiB，入口 app.js gzip ≤15KiB。"""
    app_gz = _gzip_len((DIST / "app.js").read_bytes())
    assert app_gz <= APP_ENTRY_GZIP_MAX, (
        f"dist/app.js gzip {app_gz}B > {APP_ENTRY_GZIP_MAX}B（疑似 CM6 泄漏至首屏）"
    )

    total_first_screen_gz = (
        _gzip_len((STUDIO / "ui.html").read_bytes())
        + _gzip_len((STUDIO / "assets" / "core.js").read_bytes())
        + _gzip_len((STUDIO / "assets" / "core.css").read_bytes())
        + app_gz
    )
    assert total_first_screen_gz <= FIRST_SCREEN_GZIP_MAX, (
        f"首屏 gzip 总计 {total_first_screen_gz}B > {FIRST_SCREEN_GZIP_MAX}B"
    )


def test_dist_chunks_served_immutable_and_entry_no_cache() -> None:
    """B1-2：静态服务对 dist/chunks/* 返回 immutable 强缓存，dist/app.js 维持 no-cache。"""
    from musespiral.studio.assets import _studio_asset_response

    status, ctype, body, headers = _studio_asset_response("dist/app.js")
    hmap = dict(headers)
    assert status == 200
    assert ctype == "application/javascript"
    assert len(body) > 0
    assert hmap.get("Cache-Control") == "no-cache"
    assert hmap.get("ETag")

    manifest = json.loads((DIST / "manifest.json").read_text(encoding="utf-8"))
    cm6_rel = next(
        meta["file"]
        for meta in manifest.values()
        if isinstance(meta, dict) and meta.get("name") == "editor-cm6"
    )
    c_status, c_ctype, c_body, c_headers = _studio_asset_response(f"dist/{cm6_rel}")
    cmap = dict(c_headers)
    assert c_status == 200
    assert c_ctype == "application/javascript"
    assert len(c_body) > 0
    assert cmap.get("Cache-Control") == "public, max-age=31536000, immutable"


def test_b1_2_ts_modules_exist_and_dist_js_parses_with_node() -> None:
    """B1-2：TS 核心壳、CM6 编辑器扩展与工作台源文件齐备；有 Node 时全量语法过检。"""
    expected_sources = [
        FRONTEND / "src" / "main.ts",
        FRONTEND / "src" / "core" / "api.ts",
        FRONTEND / "src" / "core" / "sse.ts",
        FRONTEND / "src" / "core" / "store.ts",
        FRONTEND / "src" / "core" / "router.ts",
        FRONTEND / "src" / "core" / "draft_guard.ts",
        FRONTEND / "src" / "core" / "dom.ts",
        FRONTEND / "src" / "editor" / "cm6_shell.ts",
        FRONTEND / "src" / "editor" / "hunk_diff.ts",
        FRONTEND / "src" / "editor" / "annotations.ts",
        FRONTEND / "src" / "editor" / "slash_menu.ts",
        FRONTEND / "src" / "editor" / "outline.ts",
        FRONTEND / "src" / "views" / "article_workbench.ts",
        FRONTEND / "src" / "views" / "views_registry.ts",
        FRONTEND / "src" / "views" / "multimodal_panel.ts",
        FRONTEND / "src" / "views" / "feedback_panel.ts",
    ]
    missing = [str(p.relative_to(ROOT)) for p in expected_sources if not p.is_file()]
    assert not missing, f"缺失 B1-2 TS 源文件: {missing}"

    node = shutil.which("node")
    if not node:
        return
    for asset in sorted(DIST.rglob("*.js")):
        res = subprocess.run([node, "--check", str(asset)], capture_output=True, text=True)
        assert res.returncode == 0, f"dist JS 语法错误 {asset.name}: {res.stderr}"


def test_vitest_unit_suite_passes_when_node_available() -> None:
    """B1-2/B1-3：本机具备 Node + node_modules 时，Vitest 单元套件必须全绿（纯 Python CI 跳过）。"""
    npm = shutil.which("npm")
    if not npm or not (FRONTEND / "node_modules").is_dir():
        pytest.skip("无本机 Node 或 frontend/node_modules（纯 Python CI 跳过）")
    res = subprocess.run([npm, "test"], cwd=FRONTEND, capture_output=True, text=True)
    assert res.returncode == 0, f"Vitest 单测失败:\n{res.stdout}\n{res.stderr}"


def test_b1_3_manifest_declares_lazy_wave4_wave5_view_chunks() -> None:
    """B1-3：Wave 4/5 多模态与受众反馈面板作为动态 chunk 懒加载，不进首屏静态 imports。"""
    manifest = json.loads((DIST / "manifest.json").read_text(encoding="utf-8"))
    entry = manifest.get("src/main.ts")
    assert isinstance(entry, dict)
    dynamic_imports = set(entry.get("dynamicImports") or [])
    for key in ("src/views/multimodal_panel.ts", "src/views/feedback_panel.ts"):
        assert key in dynamic_imports, f"src/main.ts 缺少懒加载动态导入: {key}"
        meta = manifest.get(key)
        assert isinstance(meta, dict) and meta.get("isDynamicEntry") is True
        rel = str(meta.get("file") or "")
        assert rel.startswith("chunks/"), f"懒加载视图 chunk 路径不规范: {rel}"
        assert (DIST / rel).is_file(), f"缺失懒加载视图 chunk 文件: {rel}"
