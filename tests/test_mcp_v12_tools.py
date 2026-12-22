"""MCP v1.2 工具测试（轨道 D1 + D2：7 个新增工具，24 → 31）。

覆盖：
  - `studio_home_summary`：只读聚合（最近文章/书稿、未读素材、今日用量、零密钥）
  - `list_style_dna` & `bind_style_dna`：dry-run、`--read-only` 拒绝、文章 frontmatter 与书稿 book.yaml 落盘、路径穿越拦截
  - `list_writing_constraints` & `distill_feedback_draft`：严格零落盘（不写 writing_constraints.json / VOICE.md）、`--read-only` 下 `use_ai=true` 拒绝
  - `preview_video_storyboard`：只读切卡预览与微调合并
  - `import_radar_digest`：dry-run、`--read-only` 拒绝、幂等导入、`99-敏感归档.md` 硬拒绝
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from musespiral.commands.mcp.protocol import INVALID_PARAMS
from musespiral.commands.mcp.server import McpStdioServer
from musespiral.services import feedback_loop_service, style_dna_service, video_storyboard_service

_TEST_URL = "https://example.com/mcp"

_SAMPLE_RADAR_MD = f"""---
title: "资讯雷达 2026-12-20"
type: radar_report
radar: info_radar
generated_at: "2026-12-20"
window: daily
count: 10
s_count: 2
---

# 资讯雷达 · 2026-12-20

## 今日综述（模型推断）

1. **端侧 Agent 工具协议统一加速**
   - 为什么重要：本地创作工具通过标准 JSON-RPC 暴露工作台能力，降低跨端集成成本。
   - 关联/张力：读写权限边界与人工确认闸门成为落地关键。
   - 依据：[MCP Spec Update]({_TEST_URL})

## 今日要点（S 级 2 条）

- [Open-Source Local Studio Benchmark]({_TEST_URL}) · TechDaily · AI工程
  本地内容工作台在离线环境下的吞吐与成本对比评测。
- [Deterministic Video Pipeline Notes]({_TEST_URL}) · MediaLab · 多媒体
  确定性分镜与转场滤镜工程实践总结。
"""


@pytest.fixture()
def v12_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    monkeypatch.setenv("MUSESPIRAL_INDEX_HOOK", "off")

    root = tmp_path / "workspace"
    root.mkdir()

    # 测试文章
    (root / "demo.md").write_text(
        "---\n"
        "title: v1.2 测试文章\n"
        "status: draft\n"
        "---\n\n"
        "# v1.2 测试文章\n\n"
        "第一段正文用于测试分镜预览与风格基因绑定。\n\n"
        "## 第二节\n\n"
        "第二段正文包含实测数据与对比结论。\n",
        encoding="utf-8",
    )

    # 测试书稿目录（book.yaml）
    book_dir = root / "my-novel"
    book_dir.mkdir()
    (book_dir / "book.yaml").write_text(
        "slug: my-novel\ntitle: 测试长篇\n",
        encoding="utf-8",
    )

    # 预置一个 Style DNA
    style_dna_service.save_style_dna(
        {
            "id": "tech-clean",
            "name": "技术极简风",
            "voice_persona": "冷静克制",
            "video_defaults": {"ratio": "16:9", "theme": "lapis"},
        }
    )

    # 预置雷达目录（含合法日报 + 99-敏感归档.md）
    radar_dir = tmp_path / "radar"
    radar_dir.mkdir()
    (radar_dir / "资讯雷达-2026-12-20.md").write_text(_SAMPLE_RADAR_MD, encoding="utf-8")
    (radar_dir / "99-敏感归档.md").write_text("# 绝密敏感内容\n", encoding="utf-8")

    return root, home, radar_dir


def _rpc(name: str, arguments: dict[str, Any], req_id: int = 1) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }


def _ok_json(resp: dict[str, Any] | None) -> dict[str, Any]:
    assert resp is not None and "result" in resp, f"unexpected response: {resp}"
    res = resp["result"]
    assert res["isError"] is False, f"tool error: {res}"
    return json.loads(res["content"][0]["text"])


def test_studio_home_summary_readonly(v12_env: tuple[Path, Path, Path]) -> None:
    root, _, _ = v12_env
    srv = McpStdioServer(root=root, read_only=True)
    data = _ok_json(srv.handle_message(_rpc("studio_home_summary", {})))
    assert data["ok"] is True
    assert data["counts"]["total_articles"] == 1
    assert data["counts"]["pending_review"] == 1
    assert data["recent_articles"][0]["path"] == "demo.md"
    assert "calls" in data["today_usage"]
    # 多余字段必须被 additionalProperties:false 拦下
    err = srv.handle_message(_rpc("studio_home_summary", {"extra": 1}, 2))
    assert err is not None and err["error"]["code"] == INVALID_PARAMS


def test_style_dna_list_and_bind_gates(v12_env: tuple[Path, Path, Path]) -> None:
    root, _, _ = v12_env
    srv = McpStdioServer(root=root, read_only=False)
    ro_srv = McpStdioServer(root=root, read_only=True)

    # list_style_dna 在 --read-only 下可用
    listed = _ok_json(ro_srv.handle_message(_rpc("list_style_dna", {})))
    assert any(item["id"] == "tech-clean" for item in listed["items"])

    # bind_style_dna 默认 confirm=false → Dry-Run，零落盘
    dry = _ok_json(
        srv.handle_message(
            _rpc(
                "bind_style_dna",
                {"dna_id": "tech-clean", "target_type": "article", "target_id": "demo.md"},
            )
        )
    )
    assert dry["dry_run"] is True and dry["requires_confirm"] is True
    assert "style_dna_id" not in (root / "demo.md").read_text(encoding="utf-8")

    # --read-only 下 confirm=true 被拒绝
    ro_err = ro_srv.handle_message(
        _rpc(
            "bind_style_dna",
            {
                "dna_id": "tech-clean",
                "target_type": "article",
                "target_id": "demo.md",
                "confirm": True,
            },
        )
    )
    assert ro_err is not None and ro_err["result"]["isError"] is True
    assert "read-only" in ro_err["result"]["content"][0]["text"]

    # confirm=true 绑定到文章与书稿 book.yaml
    bound_art = _ok_json(
        srv.handle_message(
            _rpc(
                "bind_style_dna",
                {
                    "dna_id": "tech-clean",
                    "target_type": "article",
                    "target_id": "demo.md",
                    "confirm": True,
                },
            )
        )
    )
    assert bound_art["dry_run"] is False
    assert "tech-clean" in (root / "demo.md").read_text(encoding="utf-8")

    bound_book = _ok_json(
        srv.handle_message(
            _rpc(
                "bind_style_dna",
                {
                    "dna_id": "tech-clean",
                    "target_type": "book",
                    "target_id": "my-novel",
                    "confirm": True,
                },
            )
        )
    )
    assert bound_book["dry_run"] is False
    assert "tech-clean" in (root / "my-novel" / "book.yaml").read_text(encoding="utf-8")

    # 路径穿越必须被拦截
    bad = srv.handle_message(
        _rpc(
            "bind_style_dna",
            {"dna_id": "tech-clean", "target_type": "book", "target_id": "../home", "confirm": True},
        )
    )
    assert bad is not None and bad["error"]["code"] == INVALID_PARAMS


def test_feedback_constraints_and_distill_zero_disk_write(
    v12_env: tuple[Path, Path, Path],
) -> None:
    root, home, _ = v12_env
    ro_srv = McpStdioServer(root=root, read_only=True)

    # list_writing_constraints 初始为空
    c0 = _ok_json(ro_srv.handle_message(_rpc("list_writing_constraints", {})))
    assert c0["items"] == []

    # distill_feedback_draft(use_ai=false) 在 --read-only 下可执行且严格零落盘
    draft = _ok_json(
        ro_srv.handle_message(
            _rpc(
                "distill_feedback_draft",
                {
                    "raw_text": "文章太长了建议加一个对比表格，少用空话，最好补充实测耗时数据。",
                    "use_ai": False,
                },
            )
        )
    )
    assert draft["persisted"] is False
    assert isinstance(draft.get("writing_constraints"), list)
    assert not (home / "writing_constraints.json").exists()
    assert not (home / "VOICE.md").exists()

    # --read-only 下 use_ai=true 被拒绝
    ro_ai = ro_srv.handle_message(
        _rpc("distill_feedback_draft", {"raw_text": "测试反馈", "use_ai": True})
    )
    assert ro_ai is not None and ro_ai["result"]["isError"] is True
    assert "read-only" in ro_ai["result"]["content"][0]["text"]

    # 人工晋升后 list_writing_constraints 可见
    feedback_loop_service.promote_constraints(
        [{"rule_text": "每个技术结论附带实测耗时表格", "scope": "article", "enabled": True}]
    )
    c1 = _ok_json(ro_srv.handle_message(_rpc("list_writing_constraints", {"enabled_only": True})))
    assert len(c1["items"]) == 1


def test_preview_video_storyboard_readonly_and_override_merge(
    v12_env: tuple[Path, Path, Path],
) -> None:
    root, _, _ = v12_env
    ro_srv = McpStdioServer(root=root, read_only=True)

    p1 = _ok_json(
        ro_srv.handle_message(
            _rpc("preview_video_storyboard", {"article": "demo.md", "ratio": "16:9"})
        )
    )
    assert p1["ok"] is True
    assert len(p1["slides"]) >= 1
    assert p1["has_override"] is False

    # 保存一条微调后再预览，应合并呈现且不改原文
    first_id = p1["slides"][0]["slide_id"]
    video_storyboard_service.save_storyboard_override(
        root / "demo.md",
        [{"slide_id": first_id, "speech_text": "定制开场口播", "min_duration_sec": 5.0}],
    )
    p2 = _ok_json(ro_srv.handle_message(_rpc("preview_video_storyboard", {"article": "demo.md"})))
    assert p2["has_override"] is True
    assert p2["slides"][0]["speech_text"] == "定制开场口播"
    assert p2["slides"][0]["min_duration_sec"] == 5.0


def test_import_radar_digest_gates_and_sensitive_rejection(
    v12_env: tuple[Path, Path, Path],
) -> None:
    root, _, radar_dir = v12_env
    srv = McpStdioServer(root=root, read_only=False)
    ro_srv = McpStdioServer(root=root, read_only=True)

    # 1. 默认 confirm=false → 预览不落盘（--read-only 可用）
    dry = _ok_json(
        ro_srv.handle_message(
            _rpc("import_radar_digest", {"source": str(radar_dir), "date": "2026-12-20"})
        )
    )
    assert dry["dry_run"] is True
    assert dry["requires_confirm"] is True
    assert dry["parsed"] == 3  # 1 synthesis + 2 S

    # 2. --read-only 下 confirm=true 拒绝
    ro_err = ro_srv.handle_message(
        _rpc(
            "import_radar_digest",
            {"source": str(radar_dir), "date": "2026-12-20", "confirm": True},
        )
    )
    assert ro_err is not None and ro_err["result"]["isError"] is True
    assert "read-only" in ro_err["result"]["content"][0]["text"]

    # 3. confirm=true 首次导入 3 条，二次导入幂等跳过 3 条
    imp1 = _ok_json(
        srv.handle_message(
            _rpc(
                "import_radar_digest",
                {"source": str(radar_dir), "date": "2026-12-20", "confirm": True},
            )
        )
    )
    assert imp1["dry_run"] is False and imp1["imported"] == 3 and imp1["skipped_dup"] == 0

    imp2 = _ok_json(
        srv.handle_message(
            _rpc(
                "import_radar_digest",
                {"source": str(radar_dir), "date": "2026-12-20", "confirm": True},
            )
        )
    )
    assert imp2["imported"] == 0 and imp2["skipped_dup"] == 3

    # 4. 99-敏感归档.md 硬拒绝
    sens_err = srv.handle_message(
        _rpc(
            "import_radar_digest",
            {"source": str(radar_dir / "99-敏感归档.md"), "confirm": True},
        )
    )
    assert sens_err is not None and sens_err["result"]["isError"] is True
    assert "敏感" in sens_err["result"]["content"][0]["text"]
