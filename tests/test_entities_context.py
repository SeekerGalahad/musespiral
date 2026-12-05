"""预算化装配器（Tier C 02 §7.2 验收 #7–#11、#23）。

零源码字符串锚；零出网（语义召回用注入桩，Ollama 不可用路径用 available=False）。
压测夹具按需在 tmp_path 现建（120 章 / 50 角色 / 184,800 字，确定性）。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from musespiral.core.entities import (
    ContextBundle,
    EntityCard,
    LayerContent,
    LayerSpec,
    assemble,
    executable_floor,
    rank,
    recall,
)
from musespiral.core.entities.knowledge import Fact
from musespiral.core.entities.salience import Recalled
from musespiral.core.fiction.context_layers import MAX_TIER, character_card_text, layer_specs
from musespiral.core.fiction.presence import MENTION, POV, PRESENT, presence_matrix
from musespiral.core.tree import NodeMeta, TreeDoc
from musespiral.core.tree.count import count_chars
from musespiral.core.tree.model import SceneSpan
from musespiral.services.fiction import codex_service, context_service
from tests.fixtures.book_stress.generator import build_stress_book

# ── 小工具 ─────────────────────────────────────────────────────────────────


def _card(cid: str, ctype: str = "character", **kw: object) -> EntityCard:
    from musespiral.core.entities import CardField

    fields = {
        "identity": CardField(type="line", value=f"{cid} 的身份"),
        "status": CardField(type="text", value=f"{cid} 的状态"),
        "speech": CardField(type="text", value="短句"),
    }
    return EntityCard(id=cid, type=ctype, name=cid, fields=fields, **kw)  # type: ignore[arg-type]


def _write_ledger(root: Path, slug: str, rows: list[dict[str, object]]) -> None:
    path = root / f"{slug}.book" / "state" / "knowledge.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def _write_hooks(root: Path, slug: str, hooks: list[dict[str, object]]) -> None:
    path = root / f"{slug}.book" / "state" / "hooks.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"hooks": hooks}, ensure_ascii=False), encoding="utf-8")


@pytest.fixture(scope="module")
def stress(tmp_path_factory: pytest.TempPathFactory) -> object:
    return build_stress_book(tmp_path_factory.mktemp("stress"))


# ── 通用管线：overflow 与收缩顺序（#8 的机制面）──────────────────────────


def _spec(key: str, text: str, cap: int, **kw: object) -> LayerSpec:
    def _provider(limit: int, _text: str = text) -> LayerContent:
        # 取尾；装不下的部分如实记入 trimmed（可查回）
        body = _text[:limit]
        return LayerContent(body, (f"{key}:rest",) if len(_text) > limit else ())

    return LayerSpec(key=key, provider=_provider, cap=cap, **kw)  # type: ignore[arg-type]


def test_pipeline_overflow_is_explicit_never_silent() -> None:
    specs = [
        _spec("style", "风" * 600, 600, min_chars=600),  # 固定层：不可放弃
        _spec("recent", "雨" * 800, 800, min_chars=150, shrinkable=True, shrink_order=1),
    ]
    tight = assemble(specs, budget=300)  # 低于固定层 600 + 弹性下限 150 = 750
    assert tight.overflow is True
    assert tight.floor == 750
    # 各层占用照常可见——没有「静默少了一层」的路径
    assert [lo.key for lo in tight.layers] == ["style", "recent"]
    assert all(lo.used > 0 for lo in tight.layers)


def test_pipeline_shrinks_in_fixed_order_recent_first() -> None:
    specs = [
        _spec("recent", "雨" * 800, 800, min_chars=150, shrinkable=True, shrink_order=1),
        _spec("places", "地" * 600, 600, min_chars=150, shrinkable=True, shrink_order=2),
        _spec("cast", "人" * 900, 900, min_chars=150, shrinkable=True, shrink_order=3),
    ]
    out = assemble(specs, budget=2000)
    assert out.overflow is False
    by_key = {lo.key: lo for lo in out.layers}
    # 最先收缩 recent：它一定被压过档；cast 最后收缩，这里应仍是满额
    assert by_key["recent"].shrunk_tier is not None
    assert by_key["cast"].cap == 900 and by_key["cast"].used == 900


def test_pipeline_rejects_provider_that_exceeds_its_limit() -> None:
    def _bad(limit: int) -> LayerContent:
        return LayerContent("字" * (limit + 1))

    with pytest.raises(ValueError):
        assemble([LayerSpec(key="x", provider=_bad, cap=10)], budget=999)


def test_executable_floor_is_the_sum_of_layer_minimums() -> None:
    specs = layer_specs()
    floor = executable_floor(
        [LayerSpec(key=d.key, provider=lambda _l: LayerContent(""), cap=d.cap, min_chars=d.min_chars) for d in specs]
    )
    # 测试锁（02 §2.2）：下限 ≤ 默认总预算，否则构建即红。且下限必须真有
    # 保护力——它要盖住各「永不丢弃」层的最小值，而不是退化成 0。
    assert 0 < floor <= 4000
    assert floor >= sum(d.min_chars for d in specs if d.never_drop)


# ── #7 压测夹具：≤ 预算；pov_card / facts / hooks 完整；used 与正文一致 ──


def _stress_context(stress: object, **kw: object) -> dict[str, object]:
    req = context_service.SceneRequest(slug=stress.slug, node_id=stress.last_node)  # type: ignore[attr-defined]
    return context_service.assemble_context(stress.root, req, available=False, style_text="文风：克制。", **kw)  # type: ignore[arg-type]


def test_stress_book_shape(stress: object) -> None:
    assert len(stress.node_ids) == 120  # type: ignore[attr-defined]
    assert len(stress.character_ids) == 50  # type: ignore[attr-defined]
    assert abs(stress.total_chars - 184_000) / 184_000 <= 0.02  # type: ignore[attr-defined]


def test_stress_assembly_fits_budget_and_core_layers_are_intact(stress: object) -> None:
    out = _stress_context(stress)
    manifest = out["manifest"]  # type: ignore[index]
    layers = out["layers"]  # type: ignore[index]
    assert manifest["overflow"] is False
    assert manifest["used"] <= manifest["budget"] == 4000
    by_key = {layer["name"]: layer for layer in manifest["layers"]}

    # pov_card / facts / hooks 完整：这三层不参与收缩（shrunk_tier 恒为 None），
    # 且**没有因预算而被裁掉的内容**。trimmed 里只允许出现「设计上永不进
    # 上下文」的条目（作者笔记 notes、ai:never 字段）——那不是预算裁剪。
    for key in ("pov_card", "facts", "hooks"):
        assert by_key[key]["shrunk_tier"] is None, key
        for item in by_key[key]["trimmed"]:
            # 设计上永不进散文上下文的字段：作者笔记、ai:never 字段、以及只供
            # 台词归属/图像域使用的 gender —— 它们不是「因预算被裁」
            assert item.split(":")[-1] in ("notes", "draft_ideas", "gender"), (key, item)
    assert layers["pov_card"].strip() != ""
    # 永不丢弃的 name / identity / status / speech 必须在 pov_card 里
    pov_text = layers["pov_card"]
    pov_id = next(i["id"] for i in manifest["included"] if i["reason"] == "pov")
    pov_card = next(c for c in codex_service.load_cards(stress.root, stress.slug) if c.id == pov_id)
    assert pov_text.splitlines()[0] == pov_card.name
    for must in (pov_card.fields["identity"].value, "speech:", "status:"):
        assert must in pov_text, must

    # used 与实际正文字数一致（逐层按同一口径复核）
    for layer in manifest["layers"]:
        assert layer["used"] == count_chars(layers[layer["name"]]), layer["name"]
    assert manifest["used"] == sum(count_chars(t) for t in layers.values())


def test_stress_assembly_never_lets_notes_or_private_fields_leak(stress: object) -> None:
    out = _stress_context(stress)
    joined = "\n".join(out["layers"].values())  # type: ignore[attr-defined]
    assert "作者笔记" not in joined        # notes 永不进上下文
    assert "只给人看" not in joined        # ai: never 的字段不可见
    assert "draft_ideas" not in joined


def test_stress_hooks_layer_lists_related_unresolved_hooks(stress: object) -> None:
    """hooks 层只收「未回收且与本场相关」的伏笔：关联在场/命中实体的，或已逾期的。"""
    root, slug, node = stress.root, stress.slug, stress.last_node  # type: ignore[attr-defined]
    base = _stress_context(stress)["manifest"]  # type: ignore[index]
    in_scene = {i["id"] for i in base["included"] if i["reason"] in ("pov", "present")}  # type: ignore[index]
    assert in_scene, "压测书末章应有在场实体"
    someone = sorted(in_scene)[0]
    outsider = next(c for c in stress.character_ids if c not in in_scene)  # type: ignore[attr-defined]

    _write_hooks(
        root, slug,
        [
            {"id": "h001", "title": "半块玉佩", "summary": "另一半下落不明", "status": "open",
             "priority": 1, "linked_entities": [someone]},
            {"id": "h002", "title": "无关伏笔", "summary": "与本场无关", "status": "open",
             "priority": 1, "linked_entities": [outsider]},
            {"id": "h003", "title": "已回收", "summary": "不该出现", "status": "resolved",
             "priority": 1, "linked_entities": [someone]},
            {"id": "h004", "title": "逾期伏笔", "summary": "早该回收", "status": "open",
             "priority": 3, "target_chapter_index": 5, "linked_entities": [outsider]},
        ],
    )
    try:
        out = _stress_context(stress)
        hooks = out["layers"]["hooks"]  # type: ignore[index]
        assert "半块玉佩" in hooks      # 关联在场实体
        assert "逾期伏笔" in hooks      # 已逾期（哪怕不关联本场）
        assert "已回收" not in hooks    # 已回收的不进
        assert "无关伏笔" not in hooks  # 未回收但与本场无关、且未逾期
        # 危害排序：逾期的排在关联伏笔之前
        assert hooks.index("逾期伏笔") < hooks.index("半块玉佩")
        reasons = {i["id"]: i["reason"] for i in out["manifest"]["included"]}  # type: ignore[index]
        assert reasons[someone] == "pov" or reasons.get(someone) in ("pov", "present", "hook_ref:h001")
    finally:
        (root / f"{slug}.book" / "state" / "hooks.json").unlink(missing_ok=True)


# ── #8 预算低于可执行下限 → overflow:true，各层占用可见 ────────────────────


def test_budget_below_floor_yields_overflow_with_all_layers_visible(stress: object) -> None:
    """预算低到弹性层全部压到最小档仍装不下 → overflow:true，九层仍全部可见。

    `floor` 是「每层都填到最小值」时的最坏情况下限；某些层内容少于最小值时，
    略低于 floor 的预算仍可能装得下（这是正确的，不是漏洞）。所以这里用一个
    保证不可达的预算（远小于各层实际内容之和）来触发 overflow。
    """
    root, slug, node = stress.root, stress.slug, stress.last_node  # type: ignore[attr-defined]

    def _run(budget: int) -> dict[str, object]:
        return context_service.assemble_context(
            root, context_service.SceneRequest(slug=slug, node_id=node, budget=budget),
            available=False, style_text="文风。",
        )["manifest"]  # type: ignore[return-value]

    comfortable = _run(4000)
    assert comfortable["overflow"] is False  # type: ignore[index]
    floor = int(comfortable["floor"])  # type: ignore[arg-type]
    assert floor > 0

    # 找到「刚好还能装下」与「必然溢出」的分界：从 floor 往下扫到 overflow 翻转
    low = next(b for b in range(floor, 0, -50) if _run(b)["overflow"] is True)  # type: ignore[index]
    manifest = _run(low)
    assert manifest["budget"] == low < floor  # type: ignore[index]
    assert manifest["overflow"] is True  # type: ignore[index]
    # 九层全部在 manifest 里——没有「静默少了一层」的路径
    assert [layer["name"] for layer in manifest["layers"]] == [d.key for d in layer_specs()]  # type: ignore[index]
    # 永不丢弃层在溢出时原样保留
    by_key = {layer["name"]: layer for layer in manifest["layers"]}  # type: ignore[index]
    assert by_key["pov_card"]["used"] == next(  # type: ignore[index]
        l["used"] for l in comfortable["layers"] if l["name"] == "pov_card"  # type: ignore[index]
    )


# ── #9 include 四态 ────────────────────────────────────────────────────────


def _mini_book(root: Path, cards: list[EntityCard], scene_attrs: str, body: str = "正文。") -> str:
    from musespiral.services.book import store

    store.create_book(root, "mini", "迷你书")
    node = store.create_node(root, "mini", None, NodeMeta(id="", title="第一章"))
    text = f"<!-- ms:scene s01 {scene_attrs} -->\n{body}\n<!-- /ms:scene -->\n"
    store.save_node(root, "mini", node["node_id"], text, store.load_node(root, "mini", node["node_id"]).sha256)
    for card in cards:
        codex_service.save_card(root, "mini", card)
    return node["node_id"]


def test_include_states(tmp_path: Path) -> None:
    cards = [
        _card("never_card", include="never"),
        _card("dont_card", include="dont"),
        _card("untracked", include="always", track=False),
        _card("hero", include="always"),
    ]
    node_id = _mini_book(tmp_path, cards, "pov=hero")
    req = context_service.SceneRequest(slug="mini", node_id=node_id)

    # never：任何路径都不出现（即便被钉选 / 在场）
    _mini_book(tmp_path / "a", cards, "pov=hero focus=never_card present=never_card")
    out = context_service.assemble_context(tmp_path / "a", context_service.SceneRequest(slug="mini", node_id=node_id), available=False)
    joined = "\n".join(out["layers"].values())
    assert "never_card" not in joined
    assert all(item["id"] != "never_card" for item in out["manifest"]["included"])

    # dont：默认不进；focus 指定后出现
    _mini_book(tmp_path / "b", cards, "pov=hero")
    out = context_service.assemble_context(tmp_path / "b", context_service.SceneRequest(slug="mini", node_id=node_id), available=False)
    assert "dont_card" not in "\n".join(out["layers"].values())
    _mini_book(tmp_path / "c", cards, "pov=hero focus=dont_card")
    out = context_service.assemble_context(tmp_path / "c", context_service.SceneRequest(slug="mini", node_id=node_id), available=False)
    assert "dont_card" in "\n".join(out["layers"].values())
    assert {item["id"] for item in out["manifest"]["included"]} >= {"dont_card"}

    # track:false + always：仍生效
    _mini_book(tmp_path / "d", cards, "pov=hero")
    out = context_service.assemble_context(tmp_path / "d", context_service.SceneRequest(slug="mini", node_id=node_id), available=False)
    assert "untracked" in "\n".join(out["layers"].values()) or "untracked" in json.dumps(out["manifest"], ensure_ascii=False)


# ── #10 递归命中 ≤2 跳；直接命中恒在递归之前；prevent_recursion ─────────────


def test_recursive_recall_is_capped_at_two_hops() -> None:
    a = _card("a"); a = EntityCard(**{**a.__dict__, "body": "b"})
    b = _card("b"); b = EntityCard(**{**b.__dict__, "body": "c"})
    c = _card("c"); c = EntityCard(**{**c.__dict__, "body": "d"})
    d = _card("d")
    ranked, reasons = recall([a, b, c, d], {"a": 3})
    hops = {r.entity_id: r.hops for r in ranked}
    assert hops == {"a": 0, "b": 1, "c": 2}  # d 在第 3 跳，不可达
    assert reasons["b"] == "recursive:1" and reasons["c"] == "recursive:2"


def test_direct_hits_always_rank_before_recursive() -> None:
    a = _card("a", importance=1); a = EntityCard(**{**a.__dict__, "body": "b"})
    b = _card("b", importance=5); b = EntityCard(**{**b.__dict__, "body": ""})
    ranked, _ = recall([a, b], {"a": 1})
    assert [r.entity_id for r in ranked] == ["a", "b"]
    assert [r.hops for r in ranked] == [0, 1]


def test_prevent_recursion_cards_do_not_trigger_recursion() -> None:
    a = _card("a", prevent_recursion=True); a = EntityCard(**{**a.__dict__, "body": "b"})
    b = _card("b")
    ranked, reasons = recall([a, b], {"a": 2})
    assert "b" not in reasons  # a 的正文不触发递归
    assert [r.entity_id for r in ranked] == ["a"]


def test_rank_uses_importance_and_chapter_decay() -> None:
    fresh = Recalled("fresh", "detect", 1.0, 0)
    stale = Recalled("stale", "detect", 1.0, 0)
    ranked = rank([fresh, stale], chapter_index=10, last_mention_chapter={"fresh": 9, "stale": 0}, importance={"fresh": 3, "stale": 3})
    assert [r.entity_id for r in ranked] == ["fresh", "stale"]
    star = Recalled("star", "detect", 1.0, 0)
    plain = Recalled("plain", "detect", 1.0, 0)
    ranked = rank([star, plain], chapter_index=0, last_mention_chapter={"star": 0, "plain": 0}, importance={"star": 5, "plain": 1})
    assert [r.entity_id for r in ranked] == ["star", "plain"]


# ── #11 Ollama 不可用 → recalled 层显式 unavailable，其余层不受影响 ──────────


def test_recall_unavailable_is_explicit_and_other_layers_unaffected(tmp_path: Path) -> None:
    node_id = _mini_book(tmp_path, [_card("hero", include="always")], "pov=hero")
    req = context_service.SceneRequest(slug="mini", node_id=node_id)
    out = context_service.assemble_context(tmp_path, req, available=False)
    manifest = out["manifest"]
    assert manifest["recalled"] == "unavailable"
    assert manifest["layer_status"]["recalled"] == "absent"
    assert out["layers"]["recalled"] == ""
    # 其余层照常在场
    present_keys = [k for k, v in manifest["layer_status"].items() if v == "present"]
    assert {"style", "pov_card", "recent"} <= set(present_keys)


def test_recall_service_itself_reports_unavailable_without_network() -> None:
    from musespiral.services.fiction.recall_service import recall as svc_recall

    lore = EntityCard(id="l1", type="lore", name="l1", body="天地灵气自东而来。")
    assert svc_recall("灵气", [lore], available=False).status == "unavailable"
    # available=False 是硬闸：即使同时注入了向量出口，也绝不调用它（零出网）
    def _must_not_run(_texts: list[str]) -> list[list[float]]:
        raise AssertionError("available=False 时不应调用任何向量出口")

    assert svc_recall("灵气", [lore], embed_fn=_must_not_run, available=False).status == "unavailable"


def test_recall_with_stubbed_embeddings_returns_only_similar_chunks() -> None:
    from musespiral.services.fiction.recall_service import SIMILARITY_FLOOR, recall as svc_recall

    lore = EntityCard(id="l1", type="lore", name="l1", body="天地灵气自东而来。\n市井米价三十年未变。")

    def _embed(texts: list[str]) -> list[list[float]]:
        # 确定性桩：与「灵气」共享关键词的文本方向一致
        return [[1.0, 0.0] if "灵气" in t else [0.0, 1.0] for t in texts]

    out = svc_recall("天地灵气如何运行", [lore], embed_fn=_embed)
    assert out.status == "ok"
    assert out.chunks == ("天地灵气自东而来。",)
    assert all(h["score"] >= SIMILARITY_FLOOR for h in out.hits)


# ── 五级降级 ──────────────────────────────────────────────────────────────


def test_character_card_degradation_keeps_core_fields_at_every_tier() -> None:
    card = _card("x")
    for tier in range(1, MAX_TIER + 1):
        text = character_card_text(card, tier, {n: f.value for n, f in card.fields.items()}).text
        assert "x 的身份" in text and "x 的状态" in text and "短句" in text, tier


# ── #23 出场矩阵 ──────────────────────────────────────────────────────────


def test_presence_matrix_three_states_are_exclusive() -> None:
    tree = TreeDoc(nodes=(NodeMeta(id="n000001", kind="chapter", title="一"),))
    span = SceneSpan(sid="s01", start_line=1, end_line=3, attrs={"pov": "lin_wan", "present": "lin_wan gu_yan"})
    mentions = {"n000001/s01": {"lin_wan": 4, "gu_yan": 2, "old_wang": 1}}
    matrix = presence_matrix(tree, {"n000001": [span]}, mentions)
    row = matrix["n000001"]
    assert row == {"lin_wan": POV, "gu_yan": PRESENT, "old_wang": MENTION}
    # 既在场又被命中 → 只记 present；pov 与 present 同时成立 → 只记 pov
    assert list(row.values()).count(PRESENT) == 1 and list(row.values()).count(POV) == 1


def test_presence_matrix_accepts_node_id_keyed_mentions() -> None:
    tree = TreeDoc(nodes=(NodeMeta(id="n000001", kind="chapter", title="一"),))
    matrix = presence_matrix(tree, {}, {"n000001": {"gu_yan": 1}})
    assert matrix["n000001"] == {"gu_yan": MENTION}
