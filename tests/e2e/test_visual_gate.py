"""Playwright 只读视觉与视频亮度机器门 pytest 入口（v1.1.x 模块 A）。

运行方式：
  .venv/bin/python -m pytest -q -m visual tests/e2e/test_visual_gate.py

特点：
  - 隔离临时端口启动真实 StudioServer，挂接最小演示工作区，绝不触碰 ~/.musespiral；
  - 全程零真实 LLM 调用、零外域网络请求（V-01 拦截并记账）；
  - 产物落盘至 tmp/visual_gate_report/（已纳入 .gitignore）。
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from musespiral.services import feedback_loop_service, style_dna_service
from musespiral.studio.server import make_server
from tests.e2e.visual_audit import (
    LEGACY_HASH_ROUTES,
    PRIMARY_ROUTES,
    THEMES,
    VIEWPORTS,
    audit_page,
    load_allowlist,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = REPO_ROOT / "tmp" / "visual_gate_report"


def _seed_demo_workspace(root: Path, radar_dir: Path | None = None) -> None:
    """构造最小离线演示工作区（2 篇文章 + 1 套 Style DNA + 1 份非敏感雷达日报 + 2 条约束），零外网零真模型。"""
    (root / "demo-article-1.md").write_text(
        "---\ntitle: 视觉门禁演示文章一\nstatus: draft\n---\n\n# 视觉门禁演示文章一\n\n正文段落用于离线视觉巡检。\n",
        encoding="utf-8",
    )
    (root / "demo-article-2.md").write_text(
        "---\ntitle: 视觉门禁演示文章二\nstatus: ready\n---\n\n# 视觉门禁演示文章二\n\n第二篇演示文章内容。\n",
        encoding="utf-8",
    )
    style_dna_service.save_style_dna(
        {
            "id": "dna_visual_demo",
            "name": "暖纸视觉基准",
            "video_defaults": {"renderer": "pillow", "transition": "fade"},
        }
    )
    promoted = feedback_loop_service.promote_constraints(
        [
            {"rule_text": "文章开头直接给出核心结论", "category": "structure"},
            {"rule_text": "避免空泛形容词堆砌", "category": "avoid"},
        ]
    )
    added = promoted.get("added_ids") or []
    if len(added) >= 2:
        feedback_loop_service.update_constraint(added[1], enabled=False)

    if radar_dir is not None:
        radar_dir.mkdir(parents=True, exist_ok=True)
        (radar_dir / "资讯雷达-2026-12-20.md").write_text(
            "---\ngenerated_at: 2026-12-20T08:00:00+09:00\ncount: 2\ns_count: 2\nradar: daily\n---\n\n"
            "# 资讯雷达 · 2026-12-20\n\n## 今日综述（模型推断）\n\n"
            "1. **本地优先 AI 工作台进入工程护栏时代**\n"
            "   - **为什么重要**：从单次生成走向可持续复利闭环。\n\n"
            "2. **确定性离线渲染与质量门禁**\n"
            "   - **为什么重要**：保障多模态输出稳定可控。\n",
            encoding="utf-8",
        )


def test_visual_allowlist_has_no_expired_entries() -> None:
    """白名单过期治理：任何超过 expires_on 的豁免条目直接触发 Hard FAIL。"""
    al = load_allowlist()
    assert not al.expired, f"visual_allowlist.json 存在过期或非法条目: {al.expired}"


@pytest.mark.visual
def test_visual_gate_matrix_and_legacy_hashes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """全矩阵巡检：1440×900 & 1280×800 × light/dark × 核心视图 + 14 旧 Hash 烟雾。"""
    pw_sync = pytest.importorskip("playwright.sync_api", reason="未安装 playwright（请使用 .venv 运行）")

    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    radar_dir = tmp_path / "radar"
    monkeypatch.setenv("MUSESPIRAL_RADAR_DIR", str(radar_dir))
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    _seed_demo_workspace(ws, radar_dir=radar_dir)

    allowlist = load_allowlist()
    assert not allowlist.expired, f"visual_allowlist.json 存在过期条目: {allowlist.expired}"

    server = make_server(ws, port=0)
    host, port = server.server_address[:2]
    base_url = f"http://{host}:{port}"
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []

    try:
        with pw_sync.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context()
            page = context.new_page()

            # 1. 核心视图矩阵（双视口 × 双主题）
            for vp_name in VIEWPORTS:
                for theme in THEMES:
                    for route in PRIMARY_ROUTES:
                        results.append(
                            audit_page(
                                page,
                                base_url=base_url,
                                route=route,
                                viewport_name=vp_name,
                                theme=theme,
                                allowlist=allowlist,
                                report_dir=REPORT_DIR,
                            )
                        )

            # 2. 14 旧 Hash 路由烟雾（1440x900 light）
            for legacy_route in LEGACY_HASH_ROUTES:
                results.append(
                    audit_page(
                        page,
                        base_url=base_url,
                        route=legacy_route,
                        viewport_name="1440x900",
                        theme="light",
                        allowlist=allowlist,
                        report_dir=REPORT_DIR,
                    )
                )

            browser.close()
    finally:
        server.shutdown()
        server.server_close()

    total_fails = sum(r["fail_count"] for r in results)
    total_warns = sum(r["warn_count"] for r in results)
    summary = {
        "total_checks": len(results),
        "total_fails": total_fails,
        "total_warns": total_warns,
        "results": results,
    }
    (REPORT_DIR / "report.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    fail_details = [
        f"{r['route']} [{r['viewport']}/{r['theme']}]: {f['rule']} {f['message']}"
        for r in results
        for f in r["findings"]
        if f["severity"] == "FAIL"
    ]
    assert total_fails == 0, (
        f"Playwright 视觉硬门发现 {total_fails} 处违规（详情见 {REPORT_DIR / 'report.json'}）：\n"
        + "\n".join(fail_details[:20])
    )
