"""Wave B-1 · B1-S1 后端浮现投影 + 提案对照增强 + 拆书模板接力。

验收面（全部行为断言；零源码字符串锚——test_anchor_budget 新文件零锚门）：

  - `GET /api/book/context` 新增 `surfacing`；`excluded_secrets` 正文串在整段
    JSON 响应中出现次数为 0（秘密零泄漏）；100 章压测 < 50ms（纯内存投影）。
  - `GET /api/book/patches` 每条提案带 `line_no` / `diff` / `stale_reason`，
    正文改动后 `stale_reason` 预判 `text_changed`。
  - `GET /api/deconstruct?template=` 纯读模板（meta + sheet + tension_curve）；
    与 `?run=` 同传 400；不存在 404；非法名 400。
  - `POST /api/book/create` 解锁 `template`：建书 + 首章（含空场景围栏）+ 灌入
    节拍表；模板不存在 404 且零副作用（不建半本书）。
  - 契约零增量：GET 81 / POST 149 / KINDS 37 / TASKS 43。

隔离：工作区 / MUSESPIRAL_HOME 全在 tmp_path；零出网（urlopen 炸弹）。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from musespiral.core.entities import CardField, EntityCard, Progression
from musespiral.core.fiction.extraction import (
    ENTITY_CHANGE,
    HOOK_EVENT,
    KNOWLEDGE_EVENT,
    NEW_ENTITY,
    TIMELINE,
    ProposalSource,
    StateProposal,
)
from musespiral.core.fiction.surfacing import build_proposal_diff, build_surfacing
from musespiral.core.tree import NodeMeta
from musespiral.infra.ai.profiles import TASKS
from musespiral.jobs.store import KINDS
from musespiral.services.book import store
from musespiral.services.fiction import beats_service, codex_service, deconstruct_service
from musespiral.studio import book_actions, deconstruct_actions, fiction_actions
from musespiral.studio.security import _HttpError, _StudioContext
from tests.test_architecture import CONTRACT_GET_EXACT, CONTRACT_POST_EXACT

__all__: list[str] = ["test_contract_zero_delta"]


@pytest.fixture()
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _StudioContext:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    import urllib.request

    def _no_network(*_a: object, **_k: object) -> None:
        raise AssertionError("测试不得出网")

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    return _StudioContext(root=tmp_path)


def _query(**kw: str) -> dict[str, list[str]]:
    return {k: [v] for k, v in kw.items()}


def _card(cid: str, name: str, **kw: object) -> EntityCard:
    return EntityCard(
        id=cid, type="character", name=name,
        fields={"identity": CardField(type="line", value=f"{name}的身份"),
                "status": CardField(type="text", value="初值")},
        **kw,  # type: ignore[arg-type]
    )


def _book_with_scene(root: Path, slug: str, attrs: str) -> str:
    store.create_book(root, slug, "演示书")
    node = store.create_node(root, slug, None, NodeMeta(id="", title="第一章"))
    text = (
        f"<!-- ms:scene s01 {attrs} -->\n"
        "林晚掩口咳了半天，帕子上洇出一点黑。\n"
        "<!-- /ms:scene -->\n"
    )
    nid = node["node_id"]
    store.save_node(root, slug, nid, text, store.load_node(root, slug, nid).sha256)
    return nid


def _write_hooks(root: Path, slug: str, hooks: list[dict[str, object]]) -> None:
    path = root / f"{slug}.book" / "state" / "hooks.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"hooks": hooks}, ensure_ascii=False), encoding="utf-8")


def _write_ledger(root: Path, slug: str, rows: list[dict[str, object]]) -> None:
    path = root / f"{slug}.book" / "state" / "knowledge.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


# ── 契约零增量 ────────────────────────────────────────────────────────────


def test_contract_zero_delta() -> None:
    # Phase1 收口（2026-12-10）：GET 86→88 是 Phase1 本轨的增量（+2 配方/预检），
    # 本门语义仍为「本批零增」的反向锚：KINDS/TASKS/POST 三项不动。
    assert len(CONTRACT_GET_EXACT) == 93  # 89；P2 +1（materials/highlights）；WaveE +3
    assert len(CONTRACT_POST_EXACT) == 163  # 157；P2 +1（materials/highlights）；WaveE +5
    assert len(KINDS) == 40  # D1-M1 +voice_distill；P1-2 +material_enrich
    assert len(TASKS) == 47  # D1-M0 43→45（voice_distill / attribution_brief）；P1-2 +material_enrich；P2 +evidence_extract


def test_codex_matrix_single_call_returns_all_chapters_pov_and_mentions(
    ctx: _StudioContext,
) -> None:
    """GET /api/book/codex?slug=...&matrix=1 一次扫盘返回全书各章 POV/present/mentions。"""
    slug = "mtx"
    nid1 = _book_with_scene(ctx.root, slug, 'pov=lin_wan present="lin_wan gu_yan"')
    n2 = store.create_node(ctx.root, slug, None, NodeMeta(id="", title="第二章"))
    nid2 = n2["node_id"]
    text2 = (
        '<!-- ms:scene s01 pov=gu_yan present="gu_yan" -->\n'
        "顾岩独坐灯下，回想林晚留下的话。\n"
        "<!-- /ms:scene -->\n"
    )
    store.save_node(ctx.root, slug, nid2, text2, store.load_node(ctx.root, slug, nid2).sha256)
    codex_service.save_card(ctx.root, slug, _card("lin_wan", "林晚"))
    codex_service.save_card(ctx.root, slug, _card("gu_yan", "顾岩"))

    # 不带 matrix=1 时保持原形状（向后兼容）
    plain = fiction_actions.codex_payload(ctx, {"slug": [slug]})
    assert "matrix" not in plain

    # 带 matrix=1 时一次返回全书两章的 POV、present 与 mentions
    res = fiction_actions.codex_payload(ctx, {"slug": [slug], "matrix": ["1"]})
    assert res["ok"] is True and "matrix" in res
    m = res["matrix"]
    apps = {(a["nodeId"], a["cardId"], a["role"]) for a in m["appearances"]}
    assert (nid1, "lin_wan", "pov") in apps
    assert (nid1, "gu_yan", "present") in apps
    assert (nid2, "gu_yan", "pov") in apps
    assert m["mentions"][nid1]["lin_wan"] >= 1
    assert m["mentions"][nid2]["gu_yan"] >= 1
    assert m["mentions"][nid2]["lin_wan"] >= 1


# ── context surfacing：秘密零泄漏 ──────────────────────────────────────────


def test_context_surfacing_excludes_secret_body(ctx: _StudioContext) -> None:
    slug = "sec"
    nid = _book_with_scene(ctx.root, slug, 'pov=lin_wan present="lin_wan gu_yan"')
    codex_service.save_card(ctx.root, slug, _card("lin_wan", "林晚"))
    codex_service.save_card(ctx.root, slug, _card("gu_yan", "顾岩"))
    secret_value = "玄铁令的下落藏在城南枯井里"
    # gu_yan 持有 secret 事实，林晚视角看不到 → 被隔离；正文串绝不外泄
    _write_ledger(
        ctx.root, slug,
        [
            {"kind": "fact", "fact": {"id": "f_secret", "subject": "gu_yan",
                                      "predicate": "知道", "value": secret_value,
                                      "scope": "character", "holder": "gu_yan"}},
            {"id": "e1", "kind": "learn", "fact_id": "f_secret", "holder": "gu_yan", "at": "0/0"},
        ],
    )
    out = fiction_actions.context_payload(ctx, _query(slug=slug, node=nid))
    surf = out["surfacing"]
    assert surf["pov_guard"]["protected"] is True
    assert surf["pov_guard"]["source"] == "scene"
    assert surf["pov_guard"]["excluded_count"] >= 1
    assert "gu_yan" in surf["pov_guard"]["excluded_holders"] or "顾岩" in surf["pov_guard"]["excluded_holders"]
    serialized = json.dumps(out, ensure_ascii=False)
    assert serialized.count(secret_value) == 0
    # 人物出场视角置顶
    assert surf["active_entities"][0]["reason"] == "pov"
    assert surf["total_included"] >= 1


def test_context_surfacing_lists_scene_hooks(ctx: _StudioContext) -> None:
    slug = "hk"
    nid = _book_with_scene(ctx.root, slug, "pov=lin_wan present=lin_wan")
    codex_service.save_card(ctx.root, slug, _card("lin_wan", "林晚"))
    _write_hooks(
        ctx.root, slug,
        [
            {"id": "h001", "title": "半块玉佩", "priority": 1, "status": "open",
             "linked_entities": ["lin_wan"]},
            {"id": "h002", "title": "无关线索", "priority": 2, "status": "open",
             "linked_entities": ["gu_yan"]},
        ],
    )
    out = fiction_actions.context_payload(ctx, _query(slug=slug, node=nid))
    ids = [h["id"] for h in out["surfacing"]["active_hooks"]]
    assert "h001" in ids
    assert "h002" not in ids  # 未关联本场实体、未逾期 → 不浮现


# ── 100 章压测 < 50ms · surfacing 零额外磁盘扫描 ─────────────────────────

CHAPTERS_100 = 100
CAST_100 = 20


def _build_100ch(root: Path) -> str:
    """确定性 100 章合成书稿（100 章 / 20 角色；返回末章 id）。"""
    store.create_book(root, "stress100", "百章书")
    for c in range(CHAPTERS_100):
        node = store.create_node(root, "stress100", None, NodeMeta(id="", title=f"第{c + 1}章"))
        body = (
            "<!-- ms:scene s01 pov=char_00 present=\"char_00 char_01 char_02\" -->\n"
            + ("夜雨敲窗烛影摇红更漏声声入梦来" * 9)
            + "\n<!-- /ms:scene -->\n"
        )
        store.save_node(root, "stress100", node["node_id"], body,
                        store.load_node(root, "stress100", node["node_id"]).sha256)
    for i in range(CAST_100):
        codex_service.save_card(
            root, "stress100",
            EntityCard(
                id=f"char_{i:02d}", type="character", name=f"人物{i}",
                include="always" if i < 2 else "detect",
                fields={"identity": CardField(type="line", value=f"第{i}号"),
                        "status": CardField(type="text", value="无伤")},
                progressions=(Progression(at="1/0", scene="n000001/s01",
                                          field="status", mode="replace", value="微伤"),),
            ),
        )
    chapters = [m.id for m in store.load_book(root, "stress100").doc.nodes if m.kind == "chapter"]
    return chapters[-1]


def _best_ms(fn: object, runs: int = 5) -> float:
    return min(
        (lambda s: (fn(), time.perf_counter() - s)[1])(time.perf_counter())  # type: ignore[operator]
        for _ in range(runs)
    )


def test_context_100ch_under_500ms(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """100 章 context 装配墙钟守门。

    ⚠ 阈值判例（2026-12-11，v0.12.0 CI 红）：原阈值 50ms 在共享 CI 跑器（ubuntu）
    实测 237ms（本地 macOS <50ms 稳定过）——本断言守的是 **O(n²) 级算法回归**
    （真回归=秒级；同族 `test_surfacing_adds_no_extra_io_or_cost` 用的是相对差值
    ≤8ms，50ms 绝对墙钟是本文件的离群阈值，判例=memory #29-③「先找同族既定值」）。
    500ms=CI 实测的 2× 余量，仍可捕获任何量级回归。
    """
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    import urllib.request

    def _no_network(*_a: object, **_k: object) -> None:
        raise AssertionError("测试不得出网")

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    from musespiral.services.fiction import context_service

    nid = _build_100ch(tmp_path)
    req = context_service.SceneRequest(slug="stress100", node_id=nid)
    context_service.assemble_context(tmp_path, req, available=False)  # 预热
    best = _best_ms(lambda: context_service.assemble_context(tmp_path, req, available=False))
    assert best < 0.5, f"100 章 context 装配 {best * 1000:.1f}ms ≥ 500ms（疑似 O(n²) 回归）"


def test_surfacing_adds_no_extra_io_or_cost(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """本切片的不变量：surfacing 纯内存投影，相对既有装配几乎零增量。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    import urllib.request

    def _no_network(*_a: object, **_k: object) -> None:
        raise AssertionError("测试不得出网")

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    import musespiral.services.fiction.context_service as cs

    nid = _build_100ch(tmp_path)
    req = cs.SceneRequest(slug="stress100", node_id=nid)
    cs.assemble_context(tmp_path, req, available=False)  # 预热

    full = _best_ms(lambda: cs.assemble_context(tmp_path, req, available=False))
    orig = cs.build_surfacing
    cs.build_surfacing = lambda **kw: {}  # 桩掉投影
    try:
        base = _best_ms(lambda: cs.assemble_context(tmp_path, req, available=False))
    finally:
        cs.build_surfacing = orig
    # 纯内存：增量远小于 < 50ms 预算的一个小分片（经验值 ~0ms；留 8ms 抗噪）
    assert full - base < 0.008, f"surfacing 增量 {((full - base) * 1000):.1f}ms 过大（非纯内存投影）"


# ── patches 增强：line_no / diff / stale_reason ────────────────────────────


def _make_proposal(ctx: _StudioContext, slug: str, nid: str) -> str:
    """建一条替身提案并写入 state/patches（复用 propose_patches 的落盘形状）。"""
    ps_dir = ctx.root / f"{slug}.book" / "state" / "patches"
    ps_dir.mkdir(parents=True, exist_ok=True)
    text = (ctx.root / f"{slug}.book" / "nodes" / f"{nid}.md")
    body = store.load_node(ctx.root, slug, nid).text
    idx = body.index("林晚")
    row = {
        "id": "p_TEST00000000000000000000",
        "kind": "entity_change",
        "node": nid,
        "cursor": "0/0",
        "source": {"scene": f"{nid}/s01", "start": idx, "end": idx + 2,
                   "quote": "林晚", "text_hash": ""},
        "payload": {"entity": "lin_wan", "field": "status", "mode": "replace", "value": "寒毒发作"},
        "confidence": None,
        "base_state_hash": "",
        "status": "pending",
        "created_by": "test",
        "applied_at": None,
        "conflict": False,
    }
    (ps_dir / f"{nid}-20260101-000000.json").write_text(
        json.dumps({"schema_version": 1, "node": nid, "proposals": [row]}, ensure_ascii=False),
        encoding="utf-8",
    )
    _ = text  # 读路径由服务层自解析
    return row["id"]


def test_patches_payload_carries_line_no_and_diff(ctx: _StudioContext) -> None:
    slug = "pp"
    nid = _book_with_scene(ctx.root, slug, "pov=lin_wan present=lin_wan")
    codex_service.save_card(ctx.root, slug, _card("lin_wan", "林晚"))
    pid = _make_proposal(ctx, slug, nid)
    out = fiction_actions.patches_payload(ctx, _query(slug=slug, node=nid))
    rows = out["proposals"]
    row = next(r for r in rows if r["id"] == pid)
    # line_no 指向这句所在行（s01 围栏后第 2 行 = 第 2 行 1 基）
    assert row["line_no"] == 2
    diff = row["diff"]
    assert diff["field_label"] == "status" and diff["op"] == "replace"
    assert diff["after"] == "寒毒发作"
    assert diff["before"] == "初值"  # fold_fields 现值（初值字段）
    assert row["stale_reason"] is None  # 正文未变、状态哈希空


def test_patches_stale_reason_text_changed(ctx: _StudioContext) -> None:
    slug = "pstale"
    nid = _book_with_scene(ctx.root, slug, "pov=lin_wan present=lin_wan")
    codex_service.save_card(ctx.root, slug, _card("lin_wan", "林晚"))
    _make_proposal(ctx, slug, nid)
    # 直接改正文（追加一句），再标旧 text_hash 用真实哈希对拍
    body = store.load_node(ctx.root, slug, nid).text
    ps_path = next((ctx.root / f"{slug}.book" / "state" / "patches").glob("*.json"))
    data = json.loads(ps_path.read_text(encoding="utf-8"))
    data["proposals"][0]["source"]["text_hash"] = "sha256:not-the-current-body"
    ps_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    out = fiction_actions.patches_payload(ctx, _query(slug=slug, node=nid))
    row = out["proposals"][0]
    assert row["status"] == "pending"
    assert row["stale_reason"] == "text_changed"


# ── deconstruct ?template= ────────────────────────────────────────────────


def _save_template(ctx: _StudioContext, name: str = "golden-3ch") -> Path:
    """直接落盘一个合法模板 + meta（走真实 sheet schema，不跑 LLM）。"""
    tdir = deconstruct_service.templates_dir(ctx.root)
    tdir.mkdir(parents=True, exist_ok=True)
    beats = (
        "schema_version: 1\nchapter: ''\nbrief: 三章金样\nbeats:\n"
        "  - id: b01\n    purpose: setup\n    summary: 雨夜抵达\n    target_chars: 300\n    status: todo\n"
        "  - id: b02\n    purpose: hook\n    summary: 门缝的血\n    target_chars: 260\n    status: todo\n"
    )
    (tdir / f"{name}.yaml").write_text(beats, encoding="utf-8")
    meta = {"schema_version": 1, "name": name, "run_id": "", "chapters": [1, 2, 3],
            "beats": 2, "brief": "三章金样"}
    (tdir / f"{name}.meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return tdir / f"{name}.yaml"


def test_deconstruct_template_read_back(ctx: _StudioContext) -> None:
    _save_template(ctx, "golden-3ch")
    out = deconstruct_actions.deconstruct_payload(ctx, _query(template="golden-3ch"))
    assert out["ok"] is True and out["name"] == "golden-3ch"
    assert [b["id"] for b in out["sheet"]["beats"]] == ["b01", "b02"]
    assert out["sheet"]["brief"] == "三章金样"
    assert out["tension_curve"] == []  # 无来源 run → 空曲线
    assert out["meta"]["chapters"] == [1, 2, 3]


def test_deconstruct_run_and_template_conflict_400(ctx: _StudioContext) -> None:
    _save_template(ctx, "golden-3ch")
    with pytest.raises(_HttpError) as e:
        deconstruct_actions.deconstruct_payload(
            ctx, {"run": ["abc"], "template": ["golden-3ch"]}
        )
    assert e.value.code == 400


def test_deconstruct_template_missing_404(ctx: _StudioContext) -> None:
    with pytest.raises(_HttpError) as e:
        deconstruct_actions.deconstruct_payload(ctx, _query(template="ghost"))
    assert e.value.code == 404


def test_deconstruct_template_bad_name_400(ctx: _StudioContext) -> None:
    with pytest.raises(_HttpError) as e:
        deconstruct_actions.deconstruct_payload(ctx, _query(template="Bad Name"))
    assert e.value.code == 400


# ── book/create 模板接力 ───────────────────────────────────────────────────


def test_book_create_with_template_applies_beat_sheet(ctx: _StudioContext) -> None:
    _save_template(ctx, "golden-3ch")
    out = book_actions._action_book_create(
        ctx, {"confirm": True, "slug": "tplbook", "title": "模板书", "template": "golden-3ch"}
    )
    assert out["ok"] is True and out["template_applied"] == "golden-3ch"
    nid = out["initial_node_id"]
    assert out["beats"] == 2
    # 首章正文含空场景围栏（且不含节拍锚——围栏是唯一注入内容）
    body = store.load_node(ctx.root, "tplbook", nid).text
    assert "ms:scene s01" in body and "/ms:scene" in body
    assert "ms:beat" not in body
    # 节拍表落在 beats/<nid>.yaml 且可被 sheet_from_yaml 读回
    from musespiral.core.fiction.beats import sheet_from_yaml

    rel = ctx.root / "tplbook.book" / "beats" / f"{nid}.yaml"
    sheet = sheet_from_yaml(rel.read_text(encoding="utf-8"))
    assert [b.id for b in sheet.beats] == ["b01", "b02"]


def test_book_create_template_missing_404_no_side_effect(ctx: _StudioContext) -> None:
    with pytest.raises(_HttpError) as e:
        book_actions._action_book_create(
            ctx, {"confirm": True, "slug": "halfbook", "title": "半本书", "template": "ghost"}
        )
    assert e.value.code == 404
    assert not (ctx.root / "halfbook.book").exists()  # 零副作用：不建半本书


def test_book_create_blank_template_still_works(ctx: _StudioContext) -> None:
    out = book_actions._action_book_create(
        ctx, {"confirm": True, "slug": "plain", "title": "素书", "template": "blank"}
    )
    assert out["ok"] is True and "template_applied" not in out


# ── 四约束投影回归（B2 判例 P0：`_beat_row` 漏投影 must_include 等）──────────


def _save_template_with_constraints(ctx: _StudioContext, name: str, *, with_hook_refs: bool) -> Path:
    """落一个带四约束的模板：must_include / must_not_include / cast_refs（+可选 hook_refs）。

    `with_hook_refs=False`：`POST /api/book/create` 灌模板时 `validate_beats(hook_exists=
    frozenset())` 会以「未知伏笔引用」拒绝非空 hook_refs（空书无伏笔注册表），故建书路径
    的用例需留空 hook_refs；hook_refs 的投影由 `GET /api/deconstruct?template=` 读路径覆盖。
    """
    tdir = deconstruct_service.templates_dir(ctx.root)
    tdir.mkdir(parents=True, exist_ok=True)
    lines = [
        "schema_version: 1",
        "chapter: ''",
        "brief: 约束金样",
        "beats:",
        "  - id: b01",
        "    purpose: setup",
        "    summary: 雨夜抵达",
        "    target_chars: 300",
        "    status: todo",
        "    must_include: ['雨', '信']",
        "    must_not_include: ['亲']",
        "    cast_refs: ['c1']",
    ]
    if with_hook_refs:
        lines.append("    hook_refs: ['h1']")
    lines += [
        "  - id: b02",
        "    purpose: hook",
        "    summary: 门缝的血",
        "    target_chars: 260",
        "    status: todo",
    ]
    (tdir / f"{name}.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    meta = {"schema_version": 1, "name": name, "run_id": "", "chapters": [1, 2],
            "beats": 2, "brief": "约束金样"}
    (tdir / f"{name}.meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return tdir / f"{name}.yaml"


def test_deconstruct_template_keeps_beat_constraints(ctx: _StudioContext) -> None:
    """`GET /api/deconstruct?template=` 的 sheet.beats 必须携带四约束——`load_template`
    复用 `_beat_row`，漏投影会让读面丢 must_include / must_not_include / hook_refs / cast_refs。"""
    _save_template_with_constraints(ctx, "constraint-3ch", with_hook_refs=True)
    out = deconstruct_actions.deconstruct_payload(ctx, _query(template="constraint-3ch"))
    b0 = out["sheet"]["beats"][0]
    assert b0["must_include"] == ["雨", "信"]
    assert b0["must_not_include"] == ["亲"]
    assert b0["hook_refs"] == ["h1"]
    assert b0["cast_refs"] == ["c1"]


def test_book_create_template_keeps_beat_constraints(ctx: _StudioContext) -> None:
    """`POST /api/book/create` 灌模板后，首章节拍表四约束经 `beats_service.load_sheet()`
    读回完整（B2 判例 P0：`_beat_row` 未投影 → 首章节拍表四约束全丢）。"""
    _save_template_with_constraints(ctx, "constraint-3ch", with_hook_refs=False)
    out = book_actions._action_book_create(
        ctx, {"confirm": True, "slug": "cbook", "title": "约束书", "template": "constraint-3ch"}
    )
    sheet = beats_service.load_sheet(ctx.root, "cbook", out["initial_node_id"])
    assert sheet is not None
    b0 = sheet.beats[0]
    assert b0.must_include == ("雨", "信")
    assert b0.must_not_include == ("亲",)
    assert b0.cast_refs == ("c1",)


# ── surfacing 投影单元：build_proposal_diff 五支 + 截断计数（缺口 #8）─────────
#
# 既有 `test_patches_payload_carries_line_no_and_diff` 只经 entity_change 走查
# `build_proposal_diff`；其余四支（new_entity / knowledge_event / hook_event /
# timeline 兜底）与 `build_surfacing` 的 max_entities / max_hooks 截断在
# 2026-12-08 前零断言。本段直接单元喂纯函数（零 I/O、零文件、零 LLM）。


def _mk_proposal(kind: str, payload: dict[str, object], cursor: tuple[int, int] = (0, 0)) -> StateProposal:
    """最小可用提案（source 空锚，不经真实抽取；只喂 build_proposal_diff）。"""
    return StateProposal(
        id="p_TEST", kind=kind, node="n000001", cursor=cursor,
        source=ProposalSource(scene="", start=0, end=0, quote="", text_hash=""),
        payload=payload, base_state_hash="",
    )


def test_build_proposal_diff_entity_change_with_and_without_card() -> None:
    card = _card("lin_wan", "林晚")
    diff = build_proposal_diff(
        _mk_proposal(ENTITY_CHANGE, {"entity": "lin_wan", "field": "status", "mode": "replace", "value": "寒毒发作"}),
        cards={"lin_wan": card}, cursor=(0, 0),
    )
    assert set(diff) == {"field_label", "before", "after", "op"}
    assert diff == {"field_label": "status", "before": "初值", "after": "寒毒发作", "op": "replace"}
    # 卡不存在（未知实体）：before 回落 "(无)"，after/op 原样透出
    missing = build_proposal_diff(
        _mk_proposal(ENTITY_CHANGE, {"entity": "ghost", "field": "status", "mode": "replace", "value": "X"}),
        cards={"lin_wan": card}, cursor=(0, 0),
    )
    assert (missing["before"], missing["after"], missing["op"]) == ("(无)", "X", "replace")


def test_build_proposal_diff_new_entity_shapes() -> None:
    with_identity = build_proposal_diff(
        _mk_proposal(NEW_ENTITY, {"name": "沈舟", "identity": "江湖客"}), cards={}, cursor=(0, 0)
    )
    assert with_identity == {
        "field_label": "新建实体", "before": "(新建实体)", "after": "沈舟（江湖客）", "op": "create"
    }
    # 无 identity → after 只有名字（不拼空括号）
    bare = build_proposal_diff(_mk_proposal(NEW_ENTITY, {"name": "沈舟"}), cards={}, cursor=(0, 0))
    assert bare["after"] == "沈舟" and bare["op"] == "create"


def test_build_proposal_diff_knowledge_event_shapes() -> None:
    with_holders = build_proposal_diff(
        _mk_proposal(KNOWLEDGE_EVENT, {"holders": ["顾岩", "沈舟"], "kind": "learn", "fact": "密道在城北"}),
        cards={}, cursor=(0, 0),
    )
    assert with_holders == {
        "field_label": "知识账本", "before": "(未入账)",
        "after": "顾岩、沈舟 learn: 密道在城北", "op": "learn",
    }
    # 无 holders → 去掉前导空段（strip），op 仍取 kind
    no_holders = build_proposal_diff(
        _mk_proposal(KNOWLEDGE_EVENT, {"kind": "reveal", "fact": "真相"}), cards={}, cursor=(0, 0)
    )
    assert no_holders["after"] == "reveal: 真相" and no_holders["op"] == "reveal"


def test_build_proposal_diff_hook_event_shapes() -> None:
    new_hook = build_proposal_diff(
        _mk_proposal(HOOK_EVENT, {"action": "plant", "title": "半块玉佩", "new": True}), cards={}, cursor=(0, 0)
    )
    assert new_hook == {"field_label": "伏笔", "before": "(新伏笔)", "after": "plant: 半块玉佩", "op": "plant"}
    # 既有伏笔（未置 new）→ before "(既有伏笔)"；title 缺省回落 payload.hook
    existing = build_proposal_diff(
        _mk_proposal(HOOK_EVENT, {"action": "resolve", "hook": "h001"}), cards={}, cursor=(0, 0)
    )
    assert (existing["before"], existing["after"], existing["op"]) == ("(既有伏笔)", "resolve: h001", "resolve")


def test_build_proposal_diff_timeline_fallback_for_timeline_and_unknown_kind() -> None:
    tl = build_proposal_diff(_mk_proposal(TIMELINE, {"story_time": "三更"}), cards={}, cursor=(0, 0))
    assert tl == {"field_label": "时间线", "before": "(无)", "after": "三更", "op": "append"}
    # 未知 kind 走同一兜底（防御：新 kind 未加分支时不得丢失 story_time）
    unknown = build_proposal_diff(_mk_proposal("weird_kind", {"story_time": "黄昏"}), cards={}, cursor=(0, 0))
    assert unknown == {"field_label": "时间线", "before": "(无)", "after": "黄昏", "op": "append"}


def test_patches_stale_reason_state_changed(ctx: _StudioContext) -> None:
    """`_stale` 的第二分支：正文哈希不变（留空跳过 text_changed），仅状态哈希
    与 base_state_hash 不符 → `state_changed`（缺口 #8，此前只测 text_changed）。"""
    slug = "sstate"
    nid = _book_with_scene(ctx.root, slug, "pov=lin_wan present=lin_wan")
    codex_service.save_card(ctx.root, slug, _card("lin_wan", "林晚"))
    _make_proposal(ctx, slug, nid)
    ps_path = next((ctx.root / f"{slug}.book" / "state" / "patches").glob("*.json"))
    data = json.loads(ps_path.read_text(encoding="utf-8"))
    data["proposals"][0]["source"]["text_hash"] = ""  # 跳过 text_changed 分支
    data["proposals"][0]["base_state_hash"] = "sha256:stale-state-hash"
    ps_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    out = fiction_actions.patches_payload(ctx, _query(slug=slug, node=nid))
    row = out["proposals"][0]
    assert row["status"] == "pending"
    assert row["stale_reason"] == "state_changed"


def test_build_surfacing_truncates_entities_and_counts_all_included() -> None:
    """max_entities 截断 active_entities，但 total_included 计全部 eligible
    （include=never 与未知卡不计）；排序 pov → present → detect（按 id）。"""
    cards = {f"e{i:02d}": _card(f"e{i:02d}", f"人物{i}") for i in range(1, 13)}  # e01..e12
    cards["e_never"] = _card("e_never", "永不入上下文", include="never")
    included = [{"id": "e01", "reason": "pov"}, {"id": "e02", "reason": "present"}]
    included += [{"id": f"e{i:02d}", "reason": "detect"} for i in range(3, 13)]
    included += [{"id": "e_never", "reason": "detect"}, {"id": "e_ghost", "reason": "detect"}]
    out = build_surfacing(
        cards=cards, included=included, cursor=(0, 0), pov="e01", pov_source="scene",
        excluded_secrets={}, hooks_rows=[], scene_entity_ids={"e01"},
    )
    assert len(out["active_entities"]) == 8  # 默认 max_entities=8
    assert [e["id"] for e in out["active_entities"]] == [
        "e01", "e02", "e03", "e04", "e05", "e06", "e07", "e08",
    ]
    assert out["total_included"] == 12  # e_never（never）+ e_ghost（未知卡）不计
    assert out["active_entities"][0]["reason"] == "pov"
    assert out["pov_guard"]["pov_name"] == "人物1"
    # 显式小上限生效；负数被 max(0,·) 夹到 0（不抛）
    small = build_surfacing(
        cards=cards, included=included, cursor=(0, 0), pov=None, pov_source="none",
        excluded_secrets={}, hooks_rows=[], scene_entity_ids=set(), max_entities=3,
    )
    assert [e["id"] for e in small["active_entities"]] == ["e01", "e02", "e03"]
    zero = build_surfacing(
        cards=cards, included=included, cursor=(0, 0), pov=None, pov_source="none",
        excluded_secrets={}, hooks_rows=[], scene_entity_ids=set(), max_entities=-1,
    )
    assert zero["active_entities"] == [] and zero["total_included"] == 12


def test_build_surfacing_hook_truncation_candidacy_and_overdue_total() -> None:
    """未关联本场且未超期 → 不候选；超期置顶；max_hooks 截断 active_hooks，
    但 overdue_total 计全部超期行（含已回收/非候选）。"""
    rows: list[dict[str, object]] = [
        {"id": "h000", "title": "无关线索", "derived": "planted", "priority": 1,
         "status": "open", "linked_entities": ["other"]},  # 优先级最低却未关联 → 必须不浮现
    ]
    for i in range(1, 4):  # h001..h003 超期且关联（候选，排序置顶）
        rows.append({"id": f"h{i:03d}", "title": f"超期{i}", "derived": "overdue", "priority": 2,
                     "status": "open", "linked_entities": ["s1"]})
    rows.append({"id": "h004", "title": "已回收超期", "derived": "overdue", "priority": 1,
                 "status": "resolved", "linked_entities": ["s1"]})  # 非候选但计 overdue_total
    for i in range(5, 10):  # h005..h009 未超期且关联（候选）
        rows.append({"id": f"h{i:03d}", "title": f"线索{i}", "derived": "planted", "priority": 3,
                     "status": "open", "linked_entities": ["s1"]})
    out = build_surfacing(
        cards={}, included=[], cursor=(0, 0), pov=None, pov_source="none",
        excluded_secrets={}, hooks_rows=rows, scene_entity_ids={"s1"},
    )
    assert out["overdue_total"] == 4  # h001-h003 + h004（resolved 也计入超期总数）
    assert len(out["active_hooks"]) == 6  # max_hooks=6；8 个候选被截
    ids = [h["id"] for h in out["active_hooks"]]
    assert ids[:3] == ["h001", "h002", "h003"]
    assert all(out["active_hooks"][i]["is_overdue"] for i in range(3))
    assert "h000" not in ids  # 未关联本场且未超期 → 即便优先级最高也不浮现
    assert "h004" not in ids  # status != open → 非候选
    # 显式小上限
    few = build_surfacing(
        cards={}, included=[], cursor=(0, 0), pov=None, pov_source="none",
        excluded_secrets={}, hooks_rows=rows, scene_entity_ids={"s1"}, max_hooks=2,
    )
    assert len(few["active_hooks"]) == 2 and few["overdue_total"] == 4
