"""轨道 D2 薄集成测试：knowledge-hub 资讯雷达 → musespiral 素材池与草稿飞轮。

覆盖：
  1. L2 纯解析器 `core.radar_bridge`（frontmatter、今日综述、S 级要点、敏感路径硬拒绝）
  2. 真实 `docs/资讯雷达/资讯雷达-2026-12-20.md` 离线解析与幂等二次导入（零网络）
  3. `99-敏感归档.md` 及任意含 `敏感` / `sensitive` 路径在 L2/L3 两层均硬拒绝
  4. `draft_from_radar` 串联 Style DNA + 启用反馈约束生成 `status: draft` 初稿
  5. CLI `musespiral radar preview|import` 端到端冒烟
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from musespiral.cli import cli
from musespiral.core.radar_bridge import (
    is_sensitive_radar_path,
    parse_radar_markdown,
)
from musespiral.services import (
    feedback_loop_service,
    materials_service,
    radar_bridge_service,
    style_dna_service,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
REAL_RADAR_DIR = REPO_ROOT / "docs" / "资讯雷达"
REAL_RADAR_20261220 = REAL_RADAR_DIR / "资讯雷达-2026-12-20.md"

_TEST_URL = "https://example.com/mcp"

_SYNTHETIC_RADAR = f"""---
title: "资讯雷达 2026-12-21"
type: radar_report
radar: info_radar
generated_at: "2026-12-21"
window: daily
count: 42
s_count: 2
---

# 资讯雷达 · 2026-12-21

## 今日综述（模型推断）

1. **本地知识库与创作工作台正在合流**
   - 为什么重要：把每日信号直接转成结构化素材池，减少人工复制粘贴损耗。
   - 关联/张力：信息降噪与敏感内容隔离必须前置完成。
   - 依据：[Local-First AI]({_TEST_URL})、[MCP Ecosystem]({_TEST_URL})

## 今日要点（S 级 2 条）

- [Markdown Workflow Benchmarks]({_TEST_URL}) · DevWeekly · 工具链
  对比六款开源内容流水线的冷启动与渲染耗时。
- [Voice Consistency in Technical Writing]({_TEST_URL}) · CraftBlog · 写作方法
  如何通过风格基因与读者反馈约束稳定长文口吻。
"""


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    monkeypatch.setenv("MUSESPIRAL_INDEX_HOOK", "off")
    root = tmp_path / "articles"
    root.mkdir()
    return root, home


def test_sensitive_radar_path_hard_rejection(isolated_env: tuple[Path, Path], tmp_path: Path) -> None:
    for bad in (
        "99-敏感归档.md",
        "/tmp/docs/资讯雷达/99-敏感归档.md",
        "docs/资讯雷达/敏感信号-2026-12-20.md",
        "docs/sensitive/report.md",
        "C:\\radar\\SENSITIVE_notes.md",
    ):
        assert is_sensitive_radar_path(bad) is True

    assert is_sensitive_radar_path("docs/资讯雷达/资讯雷达-2026-12-20.md") is False

    # L2 parse_radar_markdown 硬拒绝
    with pytest.raises(ValueError, match="敏感"):
        parse_radar_markdown("# 敏感", source_name="99-敏感归档.md")

    # L3 resolve / preview / import 硬拒绝
    sens_file = tmp_path / "99-敏感归档.md"
    sens_file.write_text("# 绝密内容\n", encoding="utf-8")
    with pytest.raises(ValueError, match="敏感"):
        radar_bridge_service.preview_radar_digest(sens_file)
    with pytest.raises(ValueError, match="敏感"):
        radar_bridge_service.import_radar_digest(sens_file, dry_run=False)
    assert materials_service.list_materials() == []


def test_import_idempotent_and_draft_from_radar(
    isolated_env: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    root, _ = isolated_env
    radar_dir = tmp_path / "radar_dir"
    radar_dir.mkdir()
    (radar_dir / "资讯雷达-2026-12-21.md").write_text(_SYNTHETIC_RADAR, encoding="utf-8")
    (radar_dir / "99-敏感归档.md").write_text("# 敏感内容绝不可进入素材池\n", encoding="utf-8")

    # 预览零落盘
    prev = radar_bridge_service.preview_radar_digest(radar_dir)
    assert prev["source_file"] == "资讯雷达-2026-12-21.md"
    assert prev["selected"] == 3
    assert prev["would_import"] == 3
    assert materials_service.list_materials() == []

    # 首次导入 3 条，二次导入幂等 0 新增
    imp1 = radar_bridge_service.import_radar_digest(radar_dir, dry_run=False)
    assert imp1["imported"] == 3 and imp1["skipped_dup"] == 0
    imp2 = radar_bridge_service.import_radar_digest(radar_dir, dry_run=False)
    assert imp2["imported"] == 0 and imp2["skipped_dup"] == 3

    mats = materials_service.list_materials()
    assert len(mats) == 3
    assert all(m["type"] == "radar_signal" for m in mats)
    assert all(m["origin"]["source_id"] == "knowledge_hub_radar" for m in mats)

    # 预置默认 Style DNA + 启用反馈约束，验证 draft_from_radar 生成 status: draft 初稿
    style_dna_service.save_style_dna(
        {"id": "column-pro", "name": "深度专栏风", "voice_persona": "扎实实测"},
        set_default=True,
    )
    feedback_loop_service.promote_constraints(
        [{"rule_text": "每篇必须包含实测耗时与成本对照表", "scope": "global", "enabled": True}]
    )

    draft = radar_bridge_service.draft_from_radar(
        root,
        path_or_dir=radar_dir,
        topic_index=0,
        use_ai=False,
    )
    assert draft["ok"] is True
    assert draft["status"] == "draft"
    assert draft["style_dna_id"] == "column-pro"
    assert len(draft["applied_constraint_ids"]) == 1

    out_path = root / draft["article_path"]
    assert out_path.is_file()
    content = out_path.read_text(encoding="utf-8")
    assert "status: draft" in content
    assert 'style_dna_id: "column-pro"' in content
    assert "applied_constraint_ids:" in content
    assert "每篇必须包含实测耗时与成本对照表" in content


def test_real_radar_digest_2026_12_20_offline(isolated_env: tuple[Path, Path]) -> None:
    if not REAL_RADAR_20261220.is_file():
        pytest.skip("真实资讯雷达日报不在当前检出中（独立仓场景）")

    prev = radar_bridge_service.preview_radar_digest(REAL_RADAR_DIR, date="2026-12-20")
    assert prev["ok"] is True
    assert prev["date"] == "2026-12-20"
    assert prev["selected"] >= 5
    tiers_seen = {it["tier"] for it in prev["items"]}
    assert "synthesis" in tiers_seen and "S" in tiers_seen

    imp1 = radar_bridge_service.import_radar_digest(REAL_RADAR_DIR, date="2026-12-20", dry_run=False)
    assert imp1["imported"] == prev["selected"]
    imp2 = radar_bridge_service.import_radar_digest(REAL_RADAR_DIR, date="2026-12-20", dry_run=False)
    assert imp2["imported"] == 0 and imp2["skipped_dup"] == prev["selected"]

    # 同目录下的真实 99-敏感归档.md 必须硬拒绝
    real_sens = REAL_RADAR_DIR / "99-敏感归档.md"
    if real_sens.exists():
        with pytest.raises(ValueError, match="敏感"):
            radar_bridge_service.import_radar_digest(real_sens, dry_run=False)


def test_cli_radar_preview_and_import(isolated_env: tuple[Path, Path], tmp_path: Path) -> None:
    radar_file = tmp_path / "资讯雷达-2026-12-21.md"
    radar_file.write_text(_SYNTHETIC_RADAR, encoding="utf-8")

    runner = CliRunner()
    res_prev = runner.invoke(cli, ["radar", "preview", "--source", str(radar_file), "--json"])
    assert res_prev.exit_code == 0, res_prev.output
    payload = json.loads(res_prev.output)
    assert payload["selected"] == 3

    res_dry = runner.invoke(
        cli, ["radar", "import", "--source", str(radar_file), "--dry-run", "--json"]
    )
    assert res_dry.exit_code == 0, res_dry.output
    assert json.loads(res_dry.output)["dry_run"] is True
    assert materials_service.list_materials() == []

    res_imp = runner.invoke(cli, ["radar", "import", "--source", str(radar_file), "--json"])
    assert res_imp.exit_code == 0, res_imp.output
    assert json.loads(res_imp.output)["imported"] == 3

    root, _ = isolated_env
    res_draft = runner.invoke(
        cli,
        ["radar", "draft", "--root", str(root), "--source", str(radar_file), "--topic-index", "0", "--json"],
    )
    assert res_draft.exit_code == 0, res_draft.output
    draft_payload = json.loads(res_draft.output)
    assert draft_payload["ok"] is True
    assert draft_payload["status"] == "draft"
    assert (root / draft_payload["article_path"]).is_file()
