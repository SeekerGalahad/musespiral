"""出口 A 增量覆盖闭环 + 出口 D 直通 `#book` 写作台专项测试。

覆盖设计文档《musespiral-出口A增量更新与直通写作台详细设计-2026-12-15》§5.2 全部 6 条硬断言：
  1. `mode="skeleton"` 防串戏断言：经 `context_service.assemble_context` 装配后，原著剧情/台词/弧光
     仅在 `EntityCard.notes` 中，零字节泄漏进入任何 AI 可见层；
  2. 非同源 ID 碰撞保护：作者自建卡 `c_main` 永不被覆盖，导入自动改名为 `c_main_sb2`；
  3. 同源 `on_conflict="replace"`：覆盖更新自动递增 revision 并在 `state/snapshots/codex/<id>/` 留存快照；
  4. 伏笔导入态与零误报：`hooks_service.hooks_view(..., current_chapter=50)` 派生为 `planned` 且 `alerts == []`，
     同时 `linked_entities` 跟随碰撞改名同步重映射；
  5. 出口 A 三态 `adopt_status` + `section=adopt_diff` 语义字段 diff + `per_item_policy` 混合逐卡覆盖/跳过；
  6. 出口 D `POST /api/deconstruct/bible/import-book` confirm 闸门、`create_book`、`book_preview` 零落盘预检与 404/409 错误映射。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from musespiral.core.entities.model import CardField, EntityCard
from musespiral.core.fiction.bible_book_bridge import codex_type_for_bible_card, sanitize_codex_id
from musespiral.services import search_service
from musespiral.services.book import store as book_store
from musespiral.services.fiction import (
    bible_extract,
    bible_library,
    bible_service,
    codex_service,
    context_service,
    hooks_service,
)
from musespiral.studio import bible_actions
from musespiral.studio.security import _HttpError, _StudioContext

BOOK_HASH = "a1b2c3d4e5f60718"
SECRET_QUOTE = "原著独有秘密台词_绝不可串戏_9981"
SECRET_ARC = "原著独有成长弧光_血战青云峰_7742"


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(search_service, "on_material_added", lambda _mid: None)
    return tmp_path


def _ctx(root: Path) -> _StudioContext:
    return _StudioContext(root=root)


def _q(**kw: str) -> dict[str, list[str]]:
    return {k: [v] for k, v in kw.items()}


def _write_yaml(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


@pytest.fixture()
def sample_bible(tmp_path: Path) -> Path:
    """落盘一套含人物/主线/世界观/伏笔/技法的设定集（零 LLM、纯本地构造）。"""
    bdir = bible_extract.bible_dir(tmp_path, BOOK_HASH)
    bible_service._write_json(
        bible_service._manifest_path(tmp_path, BOOK_HASH),
        {
            "schema_version": 1,
            "mode": "story_bible",
            "book_hash": BOOK_HASH,
            "status": "ready",
            "label": "逆向测试长篇",
            "chapters_total": 10,
        },
    )
    bible_service._write_json(
        bdir / bible_service.SCORECARD_FILE,
        {"chapter_coverage_ratio": 1.0, "quote_grounding_ratio": 0.9, "pass_coverage": True, "pass_grounding": True},
    )
    _write_yaml(
        bdir / "resolution_map.yaml",
        {
            "characters": [{"id": "c_main", "canonical": "林凡", "aliases": ["凡哥", "黑衣剑客"], "importance": "protagonist"}],
            "phases": [{"id": "p1", "name": "崛起", "chapter_start": 1, "chapter_end": 10}],
            "main": {"id": "main", "name": "主线", "chapter_start": 1, "chapter_end": 10},
            "subplots": [],
        },
    )
    _write_yaml(
        bdir / "characters" / "c_main.yaml",
        {
            "id": "c_main",
            "canonical": "林凡",
            "aliases": ["凡哥", "黑衣剑客"],
            "role": "隐忍剑修主角",
            "appearance": "黑衣短发，左眉有疤",
            "personality": "冷静克制、重情重义",
            "speech_style": "言简意赅",
            "summary": "从外门杂役一步步修成剑尊",
            "quotes": [{"text": SECRET_QUOTE, "chapter": 3}],
            "progressions": [{"chapter_start": 1, "chapter_end": 10, "stage": "崛起", "change": SECRET_ARC}],
            "relations": [{"target_name": "苏婉", "trajectory": "生死盟友"}],
            "evidence_chapters": [1, 3, 10],
        },
    )
    _write_yaml(
        bdir / "world" / "power_system.yaml",
        {
            "id": "power_system",
            "category": "power_system",
            "canonical": "剑意九境",
            "summary": "以心御剑的九层境界体系",
            "evidence_chapters": [1, 2],
        },
    )
    _write_yaml(
        bdir / "hooks_ledger.yaml",
        {
            "id": "hooks_ledger",
            "items": [
                {
                    "id": "hk_jade",
                    "title": "残缺玉玺之谜",
                    "summary": "主角自幼佩戴的残玉实为上古剑宗信物",
                    "tier": "major",
                    "characters": ["c_main"],
                    "chain": [{"chapter": 1, "action": "plant", "note": "第1章首次发光"}],
                },
                {
                    "id": "hk_minor",
                    "title": "客栈掌柜的旧伤",
                    "summary": "路人支线小伏笔",
                    "tier": "minor",
                    "characters": [],
                },
            ],
            "evidence_chapters": [1],
        },
    )
    _write_yaml(
        bdir / "craft_elements.yaml",
        {
            "id": "craft_elements",
            "kind": "爽点",
            "formula": "先抑后扬",
            "evidence_chapters": [1],
        },
    )
    return tmp_path


# ── 1. mode="skeleton" 防串戏断言 ───────────────────────────────────────────


def test_skeleton_mode_blocks_original_plot_from_ai_context(sample_bible: Path) -> None:
    from musespiral.core.tree.model import NodeMeta

    slug = "new-novel"
    book_store.create_book(sample_bible, slug, "全新书稿", kind="novel")
    ch = book_store.create_node(sample_bible, slug, None, NodeMeta(id="", kind="chapter", title="第一章"))
    node_id = ch["node_id"]
    base_sha = book_store.load_node(sample_bible, slug, node_id).sha256
    # 写入一个含场景围栏的正文，使林凡在场且为视角，触发 pov_card/cast 装配
    book_store.save_node(
        sample_bible,
        slug,
        node_id,
        '<!-- ms:scene s1 pov=c_main present=c_main -->\n林凡缓步走进石室，拔出长剑。\n<!-- /ms:scene -->\n',
        base_sha,
    )

    out = bible_service.import_to_book(
        sample_bible,
        BOOK_HASH,
        {"confirm": True, "slug": slug, "mode": "skeleton", "items": [{"sub_type": "character", "item_id": "c_main"}]},
    )
    assert out["codex"]["created"] == 1

    # 校验落盘卡片：原著剧情/台词/弧光仅在 notes 中，progressions 恒空
    cards = {c.id: c for c in codex_service.load_cards(sample_bible, slug)}
    card = cards["c_main"]
    assert card.progressions == ()
    assert SECRET_QUOTE in card.notes and SECRET_ARC in card.notes
    assert SECRET_QUOTE not in card.body and SECRET_ARC not in card.body

    # 经真实上下文装配器 assemble_context 验证：任何 AI 可见层均零泄漏原著剧情/台词
    assembled = context_service.assemble_context(
        sample_bible,
        context_service.SceneRequest(slug=slug, node_id=node_id, scene_id="s1"),
        available=False,
    )
    all_ai_text = "\n".join(assembled["layers"].values())
    assert "林凡" in all_ai_text
    assert SECRET_QUOTE not in all_ai_text
    assert SECRET_ARC not in all_ai_text


def test_full_mode_populates_fields_and_excludes_craft_element(sample_bible: Path) -> None:
    slug = "fanfic-book"
    book_store.create_book(sample_bible, slug, "同人续写", kind="novel")
    assert codex_type_for_bible_card("craft_element", {}) is None

    out = bible_service.import_to_book(
        sample_bible,
        BOOK_HASH,
        {"confirm": True, "slug": slug, "mode": "full"},
    )
    # character + world_lore 导入，craft_element 与 hook_ledger（不入 Codex）排除
    assert out["codex"]["created"] == 2
    cards = {c.id: c for c in codex_service.load_cards(sample_bible, slug)}
    assert "c_main" in cards and "power_system" in cards
    assert cards["c_main"].fields["appearance"].value == "黑衣短发，左眉有疤"
    assert cards["c_main"].aliases == ("凡哥", "黑衣剑客")
    assert cards["c_main"].progressions == ()


# ── 2. 非同源 ID 碰撞保护 + 4. 伏笔 planned 零误报与 linked_entities 重映射 ─


def test_id_collision_renames_to_sb2_and_hooks_derive_planned_without_alerts(sample_bible: Path) -> None:
    slug = "author-book"
    book_store.create_book(sample_bible, slug, "作者自建书稿", kind="novel")
    author_card = EntityCard(
        id="c_main",
        type="character",
        name="作者自建主角",
        fields={"identity": CardField(type="line", ai="always", value="原创角色，绝不可被覆盖")},
        body="作者亲手写的设定",
    )
    codex_service.save_card(sample_bible, slug, author_card)

    # 先做零落盘预检
    prev = bible_service.preview_book_import(
        sample_bible, BOOK_HASH, slug=slug, mode="skeleton", on_conflict="replace",
    )
    char_row = next(r for r in prev["codex"] if r["item_id"] == "c_main")
    assert char_row["action"] == "rename_create"
    assert char_row["codex_id"] == "c_main_sb2"
    assert char_row["renamed_from"] == "c_main"
    assert prev["codex_counts"]["rename_create"] == 1
    # 默认仅选中 major 伏笔
    major_row = next(h for h in prev["hooks"] if h["id"] == "hk_jade")
    minor_row = next(h for h in prev["hooks"] if h["id"] == "hk_minor")
    assert major_row["selected"] is True and minor_row["selected"] is False

    # 正式导入（包含人物 + 主干伏笔）
    res = bible_service.import_to_book(
        sample_bible,
        BOOK_HASH,
        {"confirm": True, "slug": slug, "mode": "skeleton", "on_conflict": "replace", "hook_ids": ["hk_jade"]},
    )
    assert res["codex"]["renamed"] == 1
    assert res["hooks"]["created"] == 1

    # 作者自建卡丝毫未损，新卡落在 c_main_sb2
    cards = {c.id: c for c in codex_service.load_cards(sample_bible, slug)}
    assert cards["c_main"].name == "作者自建主角"
    assert cards["c_main"].body == "作者亲手写的设定"
    assert cards["c_main_sb2"].name == "林凡"
    assert cards["c_main_sb2"].extra["origin"] == "story_bible"

    # 伏笔经 hooks_service.hooks_view 校验（即使推进到第 50 章，仍为 planned 且零误报）
    view = hooks_service.hooks_view(sample_bible, slug, cursor=(50, 0))
    assert len(view["hooks"]) == 1
    hk = view["hooks"][0]
    assert hk["derived"] == "planned"
    assert view["alerts"] == []
    assert hk.get("planted") is None
    assert hk["origin"] == "story_bible"
    assert hk["source_uri"] == f"bible://{BOOK_HASH}/hook_ledger/hk_jade"
    # linked_entities 已跟随碰撞改名重映射到 c_main_sb2
    assert "c_main_sb2" in hk["linked_entities"]


# ── 3. 同源 on_conflict="replace" 留快照 + 递增 revision ────────────────────


def test_same_source_replace_increments_revision_and_writes_snapshot(sample_bible: Path) -> None:
    slug = "sync-book"
    book_store.create_book(sample_bible, slug, "同源更新书稿", kind="novel")
    first = bible_service.import_to_book(
        sample_bible, BOOK_HASH, {"confirm": True, "slug": slug, "mode": "full",
                                  "items": [{"sub_type": "character", "item_id": "c_main"}]},
    )
    assert first["codex"]["created"] == 1

    # 修改 Story Bible 设定卡内容使 source_sha256 变化
    c_path = bible_extract.bible_dir(sample_bible, BOOK_HASH) / "characters" / "c_main.yaml"
    data = yaml.safe_load(c_path.read_text(encoding="utf-8"))
    data["appearance"] = "白衣长发，目光如电"
    _write_yaml(c_path, data)

    # on_conflict="skip" 时跳过
    skipped = bible_service.import_to_book(
        sample_bible, BOOK_HASH, {"confirm": True, "slug": slug, "mode": "full", "on_conflict": "skip",
                                  "items": [{"sub_type": "character", "item_id": "c_main"}]},
    )
    assert skipped["codex"]["skipped"] == 1 and skipped["codex"]["updated"] == 0

    # on_conflict="replace" 时覆盖更新并自动落快照
    replaced = bible_service.import_to_book(
        sample_bible, BOOK_HASH, {"confirm": True, "slug": slug, "mode": "full", "on_conflict": "replace",
                                  "items": [{"sub_type": "character", "item_id": "c_main"}]},
    )
    assert replaced["codex"]["updated"] == 1
    card = codex_service.load_cards(sample_bible, slug)[0]
    assert card.revision == 2
    assert card.fields["appearance"].value == "白衣长发，目光如电"
    snap_dir = sample_bible / f"{slug}.book" / "state" / "snapshots" / "codex" / "c_main"
    assert snap_dir.is_dir() and list(snap_dir.glob("*.md"))


# ── 5. 出口 A 三态 adopt_status + adopt_diff + per_item_policy ──────────────


def test_export_a_three_state_diff_and_per_item_policy(sample_bible: Path) -> None:
    # 初始：全部 none
    ov0 = bible_library.library(sample_bible, BOOK_HASH)
    assert ov0["totals"]["adopted_synced"] == 0 and ov0["totals"]["adopted_changed"] == 0
    char0 = ov0["columns"][0]["items"][0]
    assert char0["adopt_status"] == "none"

    # 采纳 2 张卡 → synced
    picked = [{"sub_type": "character", "item_id": "c_main"}, {"sub_type": "world_lore", "item_id": "power_system"}]
    bible_service.adopt(sample_bible, BOOK_HASH, {"confirm": True, "items": picked})
    ov1 = bible_library.library(sample_bible, BOOK_HASH)
    assert ov1["totals"]["adopted_synced"] == 2 and ov1["totals"]["adopted_changed"] == 0

    # 同时修改两张卡 → 两张均变为 changed
    bdir = bible_extract.bible_dir(sample_bible, BOOK_HASH)
    c_data = yaml.safe_load((bdir / "characters" / "c_main.yaml").read_text(encoding="utf-8"))
    c_data["role"] = "黑化剑尊"
    c_data["appearance"] = "玄甲银发"
    _write_yaml(bdir / "characters" / "c_main.yaml", c_data)

    w_data = yaml.safe_load((bdir / "world" / "power_system.yaml").read_text(encoding="utf-8"))
    w_data["summary"] = "剑意十境（新增第十境无剑）"
    _write_yaml(bdir / "world" / "power_system.yaml", w_data)

    ov2 = bible_library.library(sample_bible, BOOK_HASH)
    assert ov2["totals"]["adopted_synced"] == 0 and ov2["totals"]["adopted_changed"] == 2

    # GET ?section=adopt_diff 返回语义字段 diff
    diff = bible_actions.bible_payload(
        _ctx(sample_bible),
        _q(book_hash=BOOK_HASH, section="adopt_diff", items="character/c_main,world_lore/power_system"),
    )
    assert diff["summary"]["changed"] == 2
    char_diff = next(i for i in diff["items"] if i["item_id"] == "c_main")
    diff_fields = {d["field"] for d in char_diff["diffs"]}
    assert "role" in diff_fields and "appearance" in diff_fields

    # POST adopt 带 per_item_policy：一张 replace，一张 skip
    out = bible_actions._action_bible_adopt(
        _ctx(sample_bible),
        {
            "confirm": True,
            "book_hash": BOOK_HASH,
            "items": picked,
            "on_conflict": "skip",
            "per_item_policy": {"character/c_main": "replace", "world_lore/power_system": "skip"},
        },
    )
    assert out["updated"] == 1 and len(out["conflicts"]) == 1
    assert out["conflicts"][0]["item_id"] == "power_system"

    ov3 = bible_library.library(sample_bible, BOOK_HASH)
    assert ov3["totals"]["adopted_synced"] == 1 and ov3["totals"]["adopted_changed"] == 1


# ── 6. 出口 D Action 闸门、create_book、book_preview 与错误码 ────────────────


def test_import_book_action_gates_create_book_and_error_codes(sample_bible: Path) -> None:
    # 未传 confirm → 400 且零落盘
    with pytest.raises(_HttpError) as exc:
        bible_actions._action_bible_import_book(
            _ctx(sample_bible), {"book_hash": BOOK_HASH, "slug": "ghost", "create_book": {"title": "幽灵书"}},
        )
    assert exc.value.code == 400
    assert not (sample_bible / "ghost.book").exists()

    # GET ?section=book_preview 对不存在的书稿零落盘，且 hook_ids="" 显式表示不导伏笔
    prev = bible_actions.bible_payload(
        _ctx(sample_bible),
        _q(book_hash=BOOK_HASH, section="book_preview", slug="brand-new", mode="skeleton"),
    )
    assert prev["book_exists"] is False and prev["codex_counts"]["create"] == 2
    assert prev["hook_counts"]["create"] == 1
    assert not (sample_bible / "brand-new.book").exists()

    prev_no_hooks = bible_actions.bible_payload(
        _ctx(sample_bible),
        {**_q(book_hash=BOOK_HASH, section="book_preview", slug="brand-new", mode="skeleton"), "hook_ids": [""]},
    )
    assert prev_no_hooks["hook_counts"]["create"] == 0

    # 目标书稿不存在且未传 create_book → 404
    with pytest.raises(_HttpError) as exc404:
        bible_actions._action_bible_import_book(
            _ctx(sample_bible), {"confirm": True, "book_hash": BOOK_HASH, "slug": "not-exist"},
        )
    assert exc404.value.code == 404

    # create_book 成功建书 + 导入 + 返回 jump_hash
    created = bible_actions._action_bible_import_book(
        _ctx(sample_bible),
        {
            "confirm": True,
            "book_hash": BOOK_HASH,
            "slug": "brand-new",
            "create_book": {"title": "新建书稿", "kind": "novel"},
            "mode": "skeleton",
            "hook_ids": ["hk_jade"],
        },
    )
    assert created["ok"] and created["book_created"] is True
    assert created["jump_hash"] == "#book?slug=brand-new&tab=codex"
    assert (sample_bible / "brand-new.book" / "book.yaml").is_file()

    # 同 slug 再次 create_book → 409
    with pytest.raises(_HttpError) as exc409:
        bible_actions._action_bible_import_book(
            _ctx(sample_bible),
            {
                "confirm": True,
                "book_hash": BOOK_HASH,
                "slug": "brand-new",
                "create_book": {"title": "重复建书"},
            },
        )
    assert exc409.value.code == 409

    # 纯中文 / 非法字符 item_id 经 sanitize_codex_id 必合法
    sid = sanitize_codex_id("character", "林凡·剑尊!")
    assert sid.startswith("sb_") and len(sid) <= 48
