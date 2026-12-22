"""musespiral 测试全局配置（R9 测试体系升级，正典 §四-R9）。

- pytest_configure 注册 e2e / perf marker（未注册的 marker 在 --strict-markers
  语义下告警，且 `-m e2e` / `-m "not perf"` 等筛选依赖注册名）；
- e2e 收集期检测 playwright 可导入性：不可导入时整个 tests/e2e/ 目录
  collect_ignore——本仓 venv 默认不带 playwright（optional-dependencies
  的 browser 组），没有它 e2e 用例既无法跑也无法诚实收集，收集期静默排除
  保证全量回归「collection 干净」；用例文件内另有 pytest.importorskip
  兜底（显式指定 e2e 文件路径时以 skip 呈现而非 error）。

F45 方言守门（第十七期）不在本文件：conftest 内的测试函数不进 pytest
默认目录扫描，守门与自证单测落在 tests/test_architecture.py（被收集）
与 tests/test_dialect_gate.py。
"""
from __future__ import annotations

import pytest


# ── 代理护栏（会话级，先校环境再跑测试）────────────────────────────────


@pytest.fixture(scope="session", autouse=True)
def _guard_local_proxy() -> None:
    """判例（2026-12-05/06 两次实测）：**环境代理会污染本地连接测试**。

    本仓有若干用例故意连接 `127.0.0.1` 上不存在的端口，以验证降级与错误面
    （如 `test_book_fetch.py` 的 `ai_on` 桩指向 `http://127.0.0.1:1/v1`）。
    若调用环境设了 `http_proxy`/`https_proxy` 却没把本地排除在 `no_proxy` 之外，
    这些连接会被代理接管——由「立即 ECONNREFUSED」变成「挂起」，相关 job 超时假红。
    实测：带 `http_proxy` 无 `no_proxy` → 2 failed；加 `no_proxy=127.0.0.1,localhost`
    → 全绿。

    因此：代理设了、且本地未排除 → 直接给出可读指引并终止本次会话，
    避免有人对着 2 条假红排查半天。**未设代理时本护栏完全无感**（不影响任何
    正常的代理式开发环境）。

    逃生门：`MUSESPIRAL_ALLOW_LOCAL_PROXY=1`（知情场景，须在留痕写明理由）。
    """
    import os

    if os.environ.get("MUSESPIRAL_ALLOW_LOCAL_PROXY") == "1":
        return

    proxies = [
        name
        for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY")
        if os.environ.get(name)
    ]
    if not proxies:
        return  # 无代理：绝大多数环境走这里，零开销

    no_proxy = (os.environ.get("no_proxy") or "") + "," + (os.environ.get("NO_PROXY") or "")
    entries = [e.strip() for e in no_proxy.split(",") if e.strip()]
    local_excluded = any(e in ("127.0.0.1", "localhost", "*") for e in entries)
    if local_excluded:
        return

    msg = (
        "\n" + "=" * 72 + "\n"
        "[代理护栏] 检测到环境代理但未排除本地回环地址：\n"
        "  已设：" + ", ".join(proxies) + "\n"
        "  缺少 no_proxy 中的 127.0.0.1 / localhost\n"
        "\n"
        "本仓有测试故意连接 127.0.0.1 上不存在的端口来验证错误面；代理会接管这些\n"
        "连接（立即拒绝→挂起），导致 job 超时假红。\n"
        "\n"
        "修法（任选）：\n"
        "  export no_proxy=127.0.0.1,localhost   # 推荐；代理仍对他处生效\n"
        "  unset http_proxy https_proxy           # 直接不设代理\n"
        "  MUSESPIRAL_ALLOW_LOCAL_PROXY=1 pytest  # 知情逃生门（须留痕写明理由）\n"
        + "=" * 72
    )
    # 消息必须随 pytest.exit 携带：fixture 内的 print 会被 pytest 捕获吞掉。
    pytest.exit("[代理护栏] 已终止本次会话\n" + msg, returncode=3)


# ── R1 前端构建（会话级，先构建再断言）──


@pytest.fixture(scope="session", autouse=True)
def _build_studio_ui() -> None:
    """R1（设置与创作台设计 §三）：ui.html 改由三源文件合成——

    musespiral/studio/{ui.tmpl.html, ui.css, ui.js} --scripts/build_ui.py--> ui.html。
    每轮 pytest 会话先跑一次构建，保证被测对象（test_studio_ui.py 的结构断言、
    test_studio.py 的 GET / 服务）读到的是三源最新合成产物；构建确定性与
    体积门由 tests/test_build_ui.py 专测。
    """
    import importlib.util
    from pathlib import Path

    script = Path(__file__).resolve().parent.parent / "scripts" / "build_ui.py"
    spec = importlib.util.spec_from_file_location("musespiral_build_ui", script)
    assert spec is not None and spec.loader is not None, f"加载失败: {script}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.build(rebuild_frontend=False)


def pytest_configure(config: pytest.Config) -> None:
    _default_off_index_hook()  # ARCH-5：默认关增量索引钩子（见下方注释块）
    config.addinivalue_line(
        "markers",
        "e2e: 需 playwright 真实浏览器的端到端用例（默认跳过——装 playwright 才启用；"
        "运行：pytest tests/e2e/ -m e2e）",
    )
    config.addinivalue_line(
        "markers",
        "perf: 性能基线用例（默认随全量跑；阈值宽松防 CI 抖动，超限才红）",
    )
    config.addinivalue_line(
        "markers",
        "browser: 需真实浏览器（playwright）的用例（缺浏览器 skip 非 fail——"
        "Phase C 视觉线 §5.4 套件规则，如 F70-T6 B vs C 对拍）",
    )


# 12 个 pre-ENG-03 历史 E2E 文件（选择器随 Studio 2.0 现代工作台重构已退役）；
# 默认不随全量 pytest 收集，保留 tests/e2e/test_visual_gate.py 始终生效。
# 如需显式复核历史 E2E，设 MUSESPIRAL_RUN_LEGACY_E2E=1。
_LEGACY_E2E_FILES: tuple[str, ...] = (
    "e2e/test_loop_closure_e2e.py",
    "e2e/test_studio_arch1_views_e2e.py",
    "e2e/test_studio_article_apply_e2e.py",
    "e2e/test_studio_compose_e2e.py",
    "e2e/test_studio_e2e.py",
    "e2e/test_studio_editor_e2e.py",
    "e2e/test_studio_imagegen_callsites_e2e.py",
    "e2e/test_studio_imagegen_e2e.py",
    "e2e/test_studio_spark_e2e.py",
    "e2e/test_studio_view_snapshots_e2e.py",
    "e2e/test_wave_b_fix_walkthrough_e2e.py",
    "e2e/test_wave_d1_tracks_walkthrough_e2e.py",
)

collect_ignore: list[str] = []
try:  # e2e 前置：playwright 可导入才收集 tests/e2e/
    import playwright  # noqa: F401
except ImportError:
    collect_ignore.append("e2e")
else:
    import os as _os

    if _os.environ.get("MUSESPIRAL_RUN_LEGACY_E2E") != "1":
        collect_ignore.extend(_LEGACY_E2E_FILES)


def _playwright_importable() -> bool:
    try:
        import playwright  # noqa: F401
    except ImportError:
        return False
    return True


def pytest_collection_modifyitems(config, items):
    """把 `browser` 标记写明的规则落实：缺 playwright 时自动 skip，而不是 fail。

    此前这条规则只存在于标记说明里；用例各自在函数体开头写 `pytest.importorskip`
    兜底——但 pytest 9 起函数内的 importorskip 直接报错，且 2026-11-24 进来的
    test_browser_engine 两条端到端用例根本没写兜底，于是 Release/CI 工作流自
    0.6.0 起一直红。统一在这里判定一次，用例本身不必再各自设防。
    """
    if _playwright_importable():
        return
    skip = pytest.mark.skip(reason="需真实浏览器（playwright）：pip install '.[browser]'")
    for item in items:
        if "browser" in item.keywords:
            item.add_marker(skip)


# ── ARCH-5 增量索引钩子默认关闭（2026-11-22）─────────────────────────
# services/materials 写面（add/add_many/delete）挂了向量索引钩子，默认异步
# 守护线程会探测 127.0.0.1:11434——开发机 Ollama 在线时，无关测试的每次
# add_material 都会真调 bge-m3 推理（测试封闭性破坏 + daemon 线程可能越过
# tmp 目录生命周期）。故测试进程默认 off；需要钩子的用例（test_search_service）
# 以 monkeypatch.setenv("MUSESPIRAL_INDEX_HOOK", "sync") 逐用例开启（同步
# 模式断言无竞态）。setdefault：显式环境变量仍可强制真异步做本地验证。


def _default_off_index_hook() -> None:
    import os

    os.environ.setdefault("MUSESPIRAL_INDEX_HOOK", "off")


# ── 架构分层检查（正典 §二 规则 1-4，自动化防回归）──


def test_architecture_domain_no_external_io():
    """规则 3：Domain 层（core/ + platforms/）不得 import requests/sqlite3/subprocess。

    urllib.parse 白名单：仅做 URL 字符串解析（urlparse），无网络 I/O。
    """
    import pathlib
    root = pathlib.Path(__file__).parent.parent / "musespiral"
    violations = []
    for f in root.rglob("*.py"):
        if "__pycache__" in str(f):
            continue
        rel = f.relative_to(root)
        parts = rel.parts
        # 只检查 Domain 层（core/ + platforms/，排除已迁到 infra 的子目录）
        is_domain = parts[0] in ("core", "platforms")
        if not is_domain:
            continue
        text = f.read_text(encoding="utf-8")
        for bad in ("import requests", "import sqlite3", "import subprocess",
                     "from requests", "from sqlite3", "from subprocess"):
            if bad in text:
                violations.append(f"{rel}: {bad}")
    assert not violations, f"Domain 层 I/O 违规:\n" + "\n".join(violations)


def test_architecture_infra_no_upper_import():
    """规则 4：Infrastructure 层不得 import 上层模块（commands/studio/services）。"""
    import pathlib
    root = pathlib.Path(__file__).parent.parent / "musespiral"
    violations = []
    for f in root.rglob("*.py"):
        if "__pycache__" in str(f):
            continue
        rel = f.relative_to(root)
        parts = rel.parts
        is_infra = parts[0] in ("infra", "jobs", "browser")
        if not is_infra:
            continue
        text = f.read_text(encoding="utf-8")
        for bad in ("from ..commands", "from ..studio", "from ..services",
                     "from ...commands", "from ...studio", "from ...services"):
            if bad in text:
                violations.append(f"{rel}: {bad}")
    assert not violations, f"Infra 层反向依赖违规:\n" + "\n".join(violations)


def test_architecture_services_no_studio():
    """规则：services/ 不得 import studio/。"""
    import pathlib
    root = pathlib.Path(__file__).parent.parent / "musespiral" / "services"
    for f in root.rglob("*.py"):
        if "__pycache__" in str(f):
            continue
        text = f.read_text(encoding="utf-8")
        assert "from ..studio" not in text and "from .studio" not in text, \
            f"services/{f.name} imports studio (违规)"
