"""小说能力包 Studio 端点 · C2（Tier C 02 §0.4，契约 §3.30）。

按 R-WF3 直调 handler / payload 函数（路由契约面由 tests/test_architecture.py
的 CONTRACT 锁对拍）。工作区 tmp_path 隔离、MUSESPIRAL_HOME 指向 tmp——
零出网、零计费（语义召回在本文件一律 available=False / 注入桩）。零源码字符串锚。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from musespiral.core.entities import CardField, EntityCard
from musespiral.core.tree import NodeMeta
from musespiral.services.book import store
from musespiral.services.fiction import codex_service, context_service
from musespiral.studio import fiction_actions
from musespiral.studio.security import _HttpError, _StudioContext

# ── 夹具 ──────────────────────────────────────────────────────────────────


@pytest.fixture()
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _StudioContext:
    # 任何真实网络请求都会让测试失败——零出网是硬约束
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    import urllib.request

    def _no_network(*_a: object, **_k: object) -> None:
        raise AssertionError("测试不得出网")

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    return _StudioContext(root=tmp_path)


def _query(**kw: str) -> dict[str, list[str]]:
    return {k: [v] for k, v in kw.items()}


def _card_payload(cid: str = "lin_wan", **extra: object) -> dict[str, object]:
    return {
        "id": cid,
        "type": "character",
        "name": "林晚",
        "aliases": ["晚娘"],
        "include": "detect",
        "fields": {
            "identity": {"type": "line", "ai": "always", "value": "江宁织造之女"},
            "draft_ideas": {"type": "text", "ai": "never", "value": "只给人看"},
        },
        "notes": "作者笔记",
        "body": "外柔内韧。",
        **extra,
    }


def _book_with_scene(ctx: _StudioContext, slug: str = "demo", attrs: str = "pov=lin_wan present=lin_wan") -> str:
    store.create_book(ctx.root, slug, "演示书")
    node = store.create_node(ctx.root, slug, None, NodeMeta(id="", title="第一章"))
    text = f"<!-- ms:scene s01 {attrs} -->\n林晚推门进来。\n<!-- /ms:scene -->\n"
    store.save_node(ctx.root, slug, node["node_id"], text, store.load_node(ctx.root, slug, node["node_id"]).sha256)
    return node["node_id"]


# ── POST /api/book/codex/save ─────────────────────────────────────────────


def test_codex_save_creates_card_on_disk_and_index(ctx: _StudioContext) -> None:
    store.create_book(ctx.root, "demo", "演示书")
    out = fiction_actions._action_codex_save(ctx, {"confirm": True, "slug": "demo", "card": _card_payload()})
    assert out["ok"] is True and out["revision"] == 1
    card = out["card"]
    assert card["id"] == "lin_wan" and card["revision"] == 1 and card["body"] == "外柔内韧。"
    assert (ctx.root / "demo.book" / "codex" / "character" / "lin_wan.md").is_file()
    assert (ctx.root / "demo.book" / "codex" / "index.json").is_file()


def test_codex_save_requires_confirm(ctx: _StudioContext) -> None:
    store.create_book(ctx.root, "demo", "演示书")
    with pytest.raises(_HttpError) as e:
        fiction_actions._action_codex_save(ctx, {"slug": "demo", "card": _card_payload()})
    assert e.value.code == 400


def test_codex_save_optimistic_lock(ctx: _StudioContext) -> None:
    store.create_book(ctx.root, "demo", "演示书")
    fiction_actions._action_codex_save(ctx, {"confirm": True, "slug": "demo", "card": _card_payload()})
    # 过期的 base_revision → 409，磁盘未变
    with pytest.raises(_HttpError) as e:
        fiction_actions._action_codex_save(
            ctx, {"confirm": True, "slug": "demo", "card": _card_payload(revision=99), "base_revision": 7}
        )
    assert e.value.code == 409
    assert codex_service.load_cards(ctx.root, "demo")[0].revision == 1
    # 正确的 base_revision → 通过，修订号 +1，旧版本进快照池
    out = fiction_actions._action_codex_save(
        ctx, {"confirm": True, "slug": "demo", "card": _card_payload(name="林晚儿"), "base_revision": 1}
    )
    assert out["revision"] == 2
    assert (ctx.root / "demo.book" / "state" / "snapshots" / "codex" / "lin_wan").is_dir()


def test_codex_save_rejects_bad_input(ctx: _StudioContext) -> None:
    store.create_book(ctx.root, "demo", "演示书")
    cases: list[dict[str, object]] = [
        {"confirm": True, "slug": "demo"},                               # 缺 card
        {"confirm": True, "slug": "demo", "card": {"id": "Bad", "type": "character"}},  # 非法 id
        {"confirm": True, "slug": "demo", "card": {"id": "ok", "type": "dragon"}},      # 未知类型
        {"confirm": True, "slug": "demo", "card": _card_payload(), "base_revision": "x"},  # 形状错
        {"confirm": True, "slug": "nope", "card": _card_payload()},      # 书不存在 → 404
    ]
    for i, body in enumerate(cases):
        with pytest.raises(_HttpError) as e:
            fiction_actions._action_codex_save(ctx, body)  # type: ignore[arg-type]
        assert e.value.code == (404 if i == 4 else 400), (i, e.value.code, e.value.args)


# ── POST /api/book/codex/delete ───────────────────────────────────────────


def test_codex_delete_snapshots_then_removes(ctx: _StudioContext) -> None:
    store.create_book(ctx.root, "demo", "演示书")
    fiction_actions._action_codex_save(ctx, {"confirm": True, "slug": "demo", "card": _card_payload()})
    out = fiction_actions._action_codex_delete(ctx, {"confirm": True, "slug": "demo", "id": "lin_wan"})
    assert out["ok"] is True
    assert codex_service.load_cards(ctx.root, "demo") == []
    pool = ctx.root / "demo.book" / "state" / "snapshots" / "codex" / "lin_wan"
    assert pool.is_dir() and any(pool.iterdir())  # 删除前先留快照


def test_codex_delete_refuses_when_still_referenced(ctx: _StudioContext) -> None:
    _book_with_scene(ctx)  # 场景围栏 pov=lin_wan 引用了该实体
    fiction_actions._action_codex_save(ctx, {"confirm": True, "slug": "demo", "card": _card_payload()})
    with pytest.raises(_HttpError) as e:
        fiction_actions._action_codex_delete(ctx, {"confirm": True, "slug": "demo", "id": "lin_wan"})
    assert e.value.code == 400
    assert codex_service.load_cards(ctx.root, "demo")  # 卡片还在


def test_codex_delete_missing_is_404(ctx: _StudioContext) -> None:
    store.create_book(ctx.root, "demo", "演示书")
    with pytest.raises(_HttpError) as e:
        fiction_actions._action_codex_delete(ctx, {"confirm": True, "slug": "demo", "id": "ghost"})
    assert e.value.code == 404


# ── GET /api/book/codex ───────────────────────────────────────────────────


def test_codex_get_lists_and_filters(ctx: _StudioContext) -> None:
    node_id = _book_with_scene(ctx)
    fiction_actions._action_codex_save(ctx, {"confirm": True, "slug": "demo", "card": _card_payload()})
    fiction_actions._action_codex_save(
        ctx, {"confirm": True, "slug": "demo", "card": {**_card_payload("jiangning_inn", type="location"), "name": "江宁客栈"}}
    )
    out = fiction_actions.codex_payload(ctx, _query(slug="demo"))
    assert [c["id"] for c in out["cards"]] == ["lin_wan", "jiangning_inn"]  # 按 (type, id) 排序
    # type 过滤
    only_char = fiction_actions.codex_payload(ctx, _query(slug="demo", type="character"))
    assert [c["id"] for c in only_char["cards"]] == ["lin_wan"]
    # ids 过滤
    one = fiction_actions.codex_payload(ctx, _query(slug="demo", ids="jiangning_inn"))
    assert [c["id"] for c in one["cards"]] == ["jiangning_inn"]
    # node=指定章 → 带提及数（正文「林晚」出现 1 次）
    with_hits = fiction_actions.codex_payload(ctx, _query(slug="demo", node=node_id))
    assert {c["id"]: c["mentions"] for c in with_hits["cards"]} == {"lin_wan": 1, "jiangning_inn": 0}


def test_codex_get_errors(ctx: _StudioContext) -> None:
    store.create_book(ctx.root, "demo", "演示书")
    with pytest.raises(_HttpError) as e:
        fiction_actions.codex_payload(ctx, _query(slug="demo", type="dragon"))
    assert e.value.code == 400
    with pytest.raises(_HttpError) as e:
        fiction_actions.codex_payload(ctx, _query(slug="ghost"))
    assert e.value.code == 404


# ── GET /api/book/context ─────────────────────────────────────────────────


def test_context_get_returns_manifest_and_layer_text(ctx: _StudioContext, monkeypatch: pytest.MonkeyPatch) -> None:
    node_id = _book_with_scene(ctx)
    fiction_actions._action_codex_save(ctx, {"confirm": True, "slug": "demo", "card": _card_payload()})
    # 一张 lore 卡：语义召回的索引对象是 lore 卡正文（没有 lore 块时该层是 empty，
    # 在探测 Ollama 之前就返回——不无谓触网）。
    fiction_actions._action_codex_save(
        ctx, {"confirm": True, "slug": "demo",
              "card": {"id": "world_law", "type": "lore", "name": "世界法则", "body": "天地灵气自东而来。"}}
    )
    # 语义召回：Ollama 不可用 → 该层显式缺席（本机常态，也是设计的预期路径）。
    # 桩同时接受 embed_available() 与 embed_available(timeout) 两种调用形态。
    probed: list[int] = []

    def _ollama_down(*_args: object, **_kwargs: object) -> bool:
        probed.append(1)
        return False

    monkeypatch.setattr("musespiral.infra.embedding.embed_available", _ollama_down)
    out = fiction_actions.context_payload(ctx, _query(slug="demo", node=node_id))
    assert out["ok"] is True and out["node_id"] == node_id
    m = out["manifest"]
    assert m["overflow"] is False and m["recalled"] == "unavailable"
    assert m["layer_status"]["recalled"] == "absent"
    assert probed == [1]  # 探测确实发生过（并且没有出网——桩返回 False）
    assert [l["name"] for l in m["layers"]][0] == "style" and len(m["layers"]) == 9
    # POV 卡进入 pov_card 层；作者笔记与 ai:never 字段不进上下文
    joined = json.dumps(out["layers"], ensure_ascii=False)
    assert "江宁织造之女" in out["layers"]["pov_card"]
    assert "作者笔记" not in joined and "只给人看" not in joined
    # manifest 落盘（供上下文预览回放）
    assert context_service.load_last_context(ctx.root, "demo") == m


def test_context_get_accepts_budget_and_rejects_bad(ctx: _StudioContext, monkeypatch: pytest.MonkeyPatch) -> None:
    node_id = _book_with_scene(ctx)
    monkeypatch.setattr("musespiral.infra.embedding.embed_available", lambda *_a, **_k: False)
    out = fiction_actions.context_payload(ctx, _query(slug="demo", node=node_id, budget="250"))
    assert out["manifest"]["budget"] == 250
    for bad in ("0", "-5", "abc"):
        with pytest.raises(_HttpError) as e:
            fiction_actions.context_payload(ctx, _query(slug="demo", node=node_id, budget=bad))
        assert e.value.code == 400


def test_context_get_errors(ctx: _StudioContext) -> None:
    _book_with_scene(ctx)
    with pytest.raises(_HttpError) as e:
        fiction_actions.context_payload(ctx, _query(slug="demo", node="n000001", scene="s99"))
    assert e.value.code == 400  # 场景不存在
    with pytest.raises(_HttpError) as e:
        fiction_actions.context_payload(ctx, _query(slug="demo", node="n999999"))
    assert e.value.code == 404  # 节点不存在
    with pytest.raises(_HttpError) as e:
        fiction_actions.context_payload(ctx, _query(slug="ghost", node="n000001"))
    assert e.value.code == 404  # 书不存在


def test_context_get_empty_chapter_returns_200_empty_scene(ctx: _StudioContext) -> None:
    """D-07 根因修复：空章无场景围栏且未传 scene 参数时返回 200 empty_scene，消除控制台 400 噪声。"""
    store.create_book(ctx.root, "emptybook", "空章演示")
    node = store.create_node(ctx.root, "emptybook", None, NodeMeta(id="", title="空白章"))
    out = fiction_actions.context_payload(ctx, _query(slug="emptybook", node=node["node_id"]))
    assert out["ok"] is True
    assert out["empty_scene"] is True
    assert out["context"] is None
    assert out["manifest"] is None
    assert out["entities"] == []
    assert out["foreshadows"] == []


def test_context_scene_without_pov_does_no_knowledge_filtering(ctx: _StudioContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """验收 #22 的装配面：场景未设视角 → 不做知识过滤。"""
    monkeypatch.setattr("musespiral.infra.embedding.embed_available", lambda *_a, **_k: False)
    _book_with_scene(ctx, attrs="present=lin_wan")  # 没有 pov，章也没设 pov_default
    fiction_actions._action_codex_save(ctx, {"confirm": True, "slug": "demo", "card": _card_payload()})
    ledger = ctx.root / "demo.book" / "state" / "knowledge.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        {"kind": "fact", "fact": {"id": "f1", "subject": "林晚", "predicate": "身世", "value": "林家之女",
                                   "scope": "character", "holder": "gu_yan", "effective_from": "0/0"}},
        {"id": "e1", "kind": "learn", "fact_id": "f1", "holder": "gu_yan", "at": "0/0"},
    ]
    ledger.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    node_id = store.load_book(ctx.root, "demo").doc.nodes[0].id
    out = fiction_actions.context_payload(ctx, _query(slug="demo", node=node_id))
    # 未设防：他人的私有认知没有被过滤掉（界面须据此显示「未设防」）
    assert out["manifest"]["excluded_secrets"]["count"] == 0
    assert "林家之女" in out["layers"]["facts"]


def test_routes_table_only_has_registered_write_endpoints() -> None:
    # C2 两条（Codex 读写）+ C3 四条（节拍与按拍扩写，契约 §3.29.2）+ C4 六条
    # （账本·抽取·伏笔·POV·定稿重开，契约 §3.30）同片段增补。
    assert set(fiction_actions.ROUTES) == {
        "/api/book/codex/save",
        "/api/book/codex/delete",
        "/api/book/beats/save",
        "/api/book/beats/generate",
        "/api/book/expand",
        "/api/book/expand/discard",
        "/api/book/patch/adopt",
        "/api/book/patch/discard",
        "/api/book/hooks/save",
        "/api/book/pov/audit_llm",
        "/api/book/finalize",
        "/api/book/reopen",
    }
