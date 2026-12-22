"""v1.3 MCP 工具与 Studio 雷达/约束治理回归测试（Wave 1 + Wave 2）。"""
from __future__ import annotations

from pathlib import Path
import pytest

from musespiral.commands.mcp.protocol import JsonRpcError
from musespiral.commands.mcp.tools import TOOL_DEFINITIONS, call_tool
from musespiral.services import feedback_loop_service, style_dna_service
from musespiral.services.publish import podcast_service
from musespiral.studio.handlers import feedback_loop as fb_handler
from musespiral.studio.handlers import radar as radar_handler
from musespiral.studio.home_payload import _home_payload
from musespiral.studio.security import _HttpError, _StudioContext

SAMPLE_RADAR_MD = """---
generated_at: 2026-12-20T08:00:00+09:00
count: 3
s_count: 2
radar: daily
---

# 资讯雷达 · 2026-12-20

## 今日综述（模型推断）

1. **本地优先 AI 工作台进入工程护栏时代**
   - **为什么重要**：从单次生成走向可持续复利闭环。
   - **关联/张力**：轻量体积与多模态深度能力并存。

2. **SQLite 派生读索引实战**
   - **为什么重要**：用增量派生索引把万级素材检索压进 10ms。

3. **确定性视频分镜与转场质量门**
   - **为什么重要**：在离线环境下用亮度统计防黑屏退化。
"""


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    home = tmp_path / "home"
    home.mkdir()
    ws = tmp_path / "workspace"
    ws.mkdir()
    radar_dir = tmp_path / "radar"
    radar_dir.mkdir()
    (radar_dir / "资讯雷达-2026-12-20.md").write_text(SAMPLE_RADAR_MD, encoding="utf-8")
    (radar_dir / "99-敏感归档.md").write_text("# 敏感内容绝不可读\nsecret-token-xyz\n", encoding="utf-8")

    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    monkeypatch.setenv("MUSESPIRAL_RADAR_DIR", str(radar_dir))
    return {"home": home, "ws": ws, "radar_dir": radar_dir}


def test_mcp_v13_tools_registered_and_schema_strict() -> None:
    names = {t["name"] for t in TOOL_DEFINITIONS}
    assert "draft_from_radar" in names
    assert "manage_writing_constraint" in names
    assert len(TOOL_DEFINITIONS) == 35
    for t in TOOL_DEFINITIONS:
        if t["name"] in ("draft_from_radar", "manage_writing_constraint"):
            assert t["inputSchema"].get("additionalProperties") is False


def test_mcp_draft_from_radar_dry_run_confirm_and_guards(isolated_env: dict[str, Path]) -> None:
    ws = isolated_env["ws"]
    radar_dir = isolated_env["radar_dir"]

    dry = call_tool("draft_from_radar", {"date": "2026-12-20"}, root=ws)
    assert dry["dry_run"] is True
    assert dry["requires_confirm"] is True
    assert dry["status"] == "draft"
    assert not (ws / "drafts").exists()

    with pytest.raises(PermissionError):
        call_tool("draft_from_radar", {"date": "2026-12-20", "confirm": True}, root=ws, read_only=True)

    with pytest.raises(ValueError, match="敏感"):
        call_tool(
            "draft_from_radar",
            {"source": str(radar_dir / "99-敏感归档.md"), "confirm": True},
            root=ws,
        )

    out = call_tool("draft_from_radar", {"date": "2026-12-20", "confirm": True}, root=ws)
    assert out["dry_run"] is False
    assert out["status"] == "draft"
    draft_file = ws / out["article_path"]
    assert draft_file.is_file()
    content = draft_file.read_text(encoding="utf-8")
    assert "status: draft" in content
    assert "style_dna_id:" in content


def test_mcp_manage_writing_constraint_lifecycle(isolated_env: dict[str, Path]) -> None:
    ws = isolated_env["ws"]
    promoted = feedback_loop_service.promote_constraints(
        [{"rule_text": "文章必须给出实测耗时表", "category": "emphasize"}]
    )
    cid = promoted["added_ids"][0]

    dry = call_tool("manage_writing_constraint", {"id": cid, "action": "disable"}, root=ws)
    assert dry["dry_run"] is True
    assert dry["requires_confirm"] is True

    with pytest.raises(PermissionError):
        call_tool(
            "manage_writing_constraint",
            {"id": cid, "action": "disable", "confirm": True},
            root=ws,
            read_only=True,
        )

    dis = call_tool("manage_writing_constraint", {"id": cid, "action": "disable", "confirm": True}, root=ws)
    assert dis["ok"] is True
    assert dis["item"]["enabled"] is False
    sec, ids = feedback_loop_service.active_constraints_for_prompt()
    assert ids == []
    assert sec == ""

    ena = call_tool("manage_writing_constraint", {"id": cid, "action": "enable", "confirm": True}, root=ws)
    assert ena["item"]["enabled"] is True
    _, ids2 = feedback_loop_service.active_constraints_for_prompt()
    assert cid in ids2

    upd = call_tool(
        "manage_writing_constraint",
        {"id": cid, "action": "update", "rule_text": "技术文章必须给出实测耗时与成本对照表", "confirm": True},
        root=ws,
    )
    assert "成本对照表" in upd["item"]["rule_text"]

    deleted = call_tool("manage_writing_constraint", {"id": cid, "action": "delete", "confirm": True}, root=ws)
    assert deleted["ok"] is True
    assert deleted["deleted_id"] == cid
    assert deleted["remaining"] == 0

    with pytest.raises(JsonRpcError):
        call_tool("manage_writing_constraint", {"id": cid, "action": "delete", "extra": 1}, root=ws)


def test_studio_radar_handlers_and_home_payload_alignment(isolated_env: dict[str, Path]) -> None:
    ws = isolated_env["ws"]
    ctx = _StudioContext(root=ws)

    with pytest.raises(_HttpError) as ei:
        radar_handler._radar_preview_payload(ctx, {"source": ["99-敏感归档.md"]})
    assert ei.value.code == 400
    assert "敏感" in ei.value.message

    with pytest.raises(_HttpError) as ei2:
        radar_handler._action_radar_import(ctx, {"source": "/etc/passwd"})
    assert ei2.value.code == 400

    prev = radar_handler._radar_preview_payload(ctx, {"date": ["2026-12-20"]})
    assert prev["available"] is True
    assert len(prev["items"]) == 3
    first_uri = prev["items"][0]["uri"]

    imp1 = radar_handler._action_radar_import(ctx, {"date": "2026-12-20", "uris": [first_uri]})
    assert imp1["imported"] == 1
    assert imp1["skipped_dup"] == 0

    imp2 = radar_handler._action_radar_import(ctx, {"date": "2026-12-20", "uris": [first_uri]})
    assert imp2["imported"] == 0
    assert imp2["skipped_dup"] == 1

    draft = radar_handler._action_radar_draft(ctx, {"date": "2026-12-20", "uri": first_uri, "use_ai": False})
    assert draft["status"] == "draft"
    assert (ws / draft["article_path"]).is_file()

    home = _home_payload(ctx)
    assert home["counts"]["articles_total"] == home["counts"]["total_articles"] >= 1
    assert home["counts"]["materials_total"] >= 1
    assert "active_jobs" in home["counts"]
    assert home["radar_summary"]["available"] is True
    assert str(home["radar_summary"]["date"]).startswith("2026-12-20")


def test_studio_feedback_constraint_handlers_and_podcast_style_dna(isolated_env: dict[str, Path]) -> None:
    ws = isolated_env["ws"]
    ctx = _StudioContext(root=ws)

    res = fb_handler._action_feedback_promote_constraints(
        ctx, {"constraints": [{"rule_text": "开头直接给结论", "category": "structure"}]}
    )
    cid = res["added_ids"][0]
    upd = fb_handler._action_feedback_constraints_update(ctx, {"id": cid, "enabled": False})
    assert upd["item"]["enabled"] is False
    deleted = fb_handler._action_feedback_constraints_delete(ctx, {"id": cid})
    assert deleted["deleted_id"] == cid

    style_dna_service.save_style_dna(
        {
            "id": "dna_pod_custom",
            "name": "播客定制基因",
            "podcast_defaults": {
                "host_voice": "zh-CN-YunxiNeural",
                "guest_voice": "zh-CN-XiaoyiNeural",
                "rate": "+5%",
            },
        }
    )
    art = ws / "pod_demo.md"
    art.write_text(
        '---\ntitle: "播客风格测试"\nstyle_dna_id: "dna_pod_custom"\n---\n\n## 第一节\n\n这里是足够长的播客测试正文内容用于验证双人对谈脚本生成。\n',
        encoding="utf-8",
    )
    pod_res = podcast_service.render_podcast(art, mode="deterministic", stage="script")
    assert pod_res["ok"] is True
    assert pod_res["style_dna_id"] == "dna_pod_custom"
    assert pod_res["host_voice"] == "zh-CN-YunxiNeural"
    assert pod_res["guest_voice"] == "zh-CN-XiaoyiNeural"
    assert pod_res["rate"] == "+5%"


def test_radar_use_ai_calls_gateway_and_no_silent_fallback(
    isolated_env: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """回归 Mira R1 阻断：use_ai=True 必须走统一 LLM 网关，未配置时显式报错绝不静默落模板。"""
    from musespiral.core.radar_bridge import parse_radar_markdown
    from musespiral.services import radar_bridge_service

    ws = isolated_env["ws"]
    # 1. 未配置 AI 时，use_ai=True 必须显式失败（绝不 0.0s 静默落盘模板）
    monkeypatch.setattr(radar_bridge_service, "ai_configured", lambda _task=None: False)
    with pytest.raises(ValueError, match="尚未配置"):
        radar_bridge_service.draft_from_radar(ws, date="2026-12-20", use_ai=True)

    # 2. 配置 AI 后，use_ai=True（不传 chat_fn）必须经 chat_policed 调用并返回 mode='ai'
    captured: dict[str, object] = {}

    def _fake_chat_policed(messages, *, task=None, cache=False, **_kw):
        captured["task"] = task
        captured["cache"] = cache
        captured["prompt"] = messages[0]["content"]
        return {"text": "# 真实模型生成专栏\n\n这是经统一网关生成的正文内容。"}

    monkeypatch.setattr(radar_bridge_service, "ai_configured", lambda _task=None: True)
    monkeypatch.setattr(radar_bridge_service, "chat_policed", _fake_chat_policed)
    out = radar_bridge_service.draft_from_radar(ws, date="2026-12-20", use_ai=True)
    assert out["used_ai"] is True
    assert out["mode"] == "ai"
    assert captured["task"] == "compose"
    assert captured["cache"] is False
    text = (ws / out["article_path"]).read_text(encoding="utf-8")
    assert "真实模型生成专栏" in text
    assert "本稿由资讯雷达半自动飞轮生成" not in text

    # 3. HTML 实体还原 + 确定性骨架不重复主标题
    parsed = parse_radar_markdown(
        "---\ngenerated_at: 2026-12-20\n---\n\n## 今日综述\n\n1. **AI &amp; 本地工程**\n   - 为什么重要：A &amp; B 协同。\n",
        source_name="资讯雷达-2026-12-20.md",
    )
    assert parsed["items"][0]["title"] == "AI & 本地工程"
    assert "A & B" in parsed["items"][0]["summary"]

    det = radar_bridge_service.draft_from_radar(ws, date="2026-12-20", use_ai=False)
    assert det["used_ai"] is False
    assert det["mode"] == "deterministic"
    det_text = (ws / det["article_path"]).read_text(encoding="utf-8")
    assert det_text.count(f"# {det['title']}") == 1

