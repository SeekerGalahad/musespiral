"""P2-1 文内 Highlight 子实体测试（Lane 1 全栈验收）。

正典=docs/项目方案/musespiral/musespiral-素材架构P2-Highlight与证据矩阵-
详细设计-2026-12-10.md §1.1-1.5。覆盖 P2-M1 验收断言全集：不可变强断言
（add/update/delete 10 条 materials.jsonl sha256 不变）、锚定全边界（Emoji/
CJK 扩展 B 码点、CRLF/LF 归一、头部 200 字漂移重锚、同句 3 次上下文消歧、
跨段空白折叠、删后诚实 unanchored）、10 线程零丢条、字段门/路径穿越/200 上限、
宽容读+损坏备份、语义路 +0.05 加权返 matched_snippet（假 embedding 零出网）、
[@mid#hl:<hl_id>] 解析与删后回退、promote_spark type=text+sub_type=spark+
op=adopt 且二次 dedup=True。HTTP 面直调 payload 函数——路由注册归 M3B
收口单元，本文件在路由挂入前先锁死行为契约。
"""
from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from musespiral.core.materials import highlights as hl_core
from musespiral.core.materials import model
from musespiral.infra import embedding
from musespiral.services import citation_service, materials_service, search_service
from musespiral.services.materials import highlights_service as svc
from musespiral.studio import highlights_actions as act
from musespiral.studio.security import _HttpError, _StudioContext

BODY = "本地优先不是怀旧，而是当云端工具停服时创作者仍握有全部纯文本资产的底线。"


@pytest.fixture(autouse=True)
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """全隔离 home + embedding 缺位态（高亮向量钩子静默跳过，零网络）。"""
    home = tmp_path / "home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    monkeypatch.setenv("MUSESPIRAL_INDEX_HOOK", "off")
    monkeypatch.delenv("MUSESPIRAL_EMBED_MODEL", raising=False)
    monkeypatch.setattr(embedding, "embed_available", lambda timeout=5: False)
    monkeypatch.setattr(
        embedding, "embed", lambda texts: (_ for _ in ()).throw(embedding.EmbeddingError("stub: off")))
    search_service.reset_ready_cache()
    yield home
    search_service.reset_ready_cache()

def _mat(*, text: str | None = BODY, uri: str = "t/a.md", mtype: str = "text",
         payload: dict | None = None) -> dict:
    return materials_service.add_material(model.make_material(
        mtype=mtype, source_id="kb", uri=uri, title="甲",
        payload=payload if payload is not None else ({"text": text} if text is not None else {}),
        fetched_at="2026-12-11T10:00:00"))

def _sha(home: Path) -> str | None:
    path = home / "materials" / "materials.jsonl"
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None

def _ctx(home: Path) -> _StudioContext:
    return _StudioContext(root=home)

# ── §1.2 锚定算法（L2 纯函数，零 I/O）──

def test_anchor_exact_offset_and_crlf_normalization() -> None:
    text = "ab\r\ncd\r\nef"  # 归一后 "ab\ncd\nef"
    hl = {"quote": "b\nc", "start": 1, "end": 4}
    assert hl_core.anchor_highlight(text, hl) == {
        "anchored": True, "start": 1, "end": 4, "drifted": False, "match_kind": "exact_offset"}
    hl2 = {"quote": "b\r\nc", "start": 1, "end": 4}  # 摘录自带 CRLF → 归一后同判
    assert hl_core.anchor_highlight(text, hl2)["match_kind"] == "exact_offset"

def test_anchor_emoji_and_cjk_ext_b_code_points() -> None:
    text = "🚀启动火箭𠀀升空"  # 🚀 与 𠀀(U+20000) 各占 1 个 Python 码点
    s = text.index("火箭")
    out = hl_core.anchor_highlight(text, {"quote": "火箭", "start": s, "end": s + 2})
    assert out["match_kind"] == "exact_offset" and (out["start"], out["end"]) == (s, s + 2)
    out2 = hl_core.anchor_highlight("🛸" + text, {"quote": "火箭", "start": s, "end": s + 2})
    assert out2["anchored"] is True and out2["start"] == s + 1  # UTF-16 占 2 单元，码点只漂 1
    assert out2["drifted"] is True

def test_anchor_head_insert_200_reanchor() -> None:
    text = "前" * 10 + "锚定句" + "后" * 10
    s = text.index("锚定句")
    drifted_text = "漂" * 200 + text
    out = hl_core.anchor_highlight(drifted_text, {"quote": "锚定句", "start": s, "end": s + 3})
    assert out["anchored"] is True and out["start"] == s + 200 and out["drifted"] is True
    assert out["match_kind"] == "first_occurrence"
    out2 = hl_core.anchor_highlight(drifted_text, {"quote": "锚定句", "start": s, "end": s + 3,
                                                   "context_prefix": "前" * 8, "context_suffix": "后" * 8})
    assert out2["match_kind"] == "context_disambiguated" and out2["start"] == s + 200

def test_anchor_three_occurrences_context_disambiguation() -> None:
    text = "甲说：关键论断在这里。乙复述：关键论断在那里。丙总结：关键论断总在此处。"
    out = hl_core.anchor_highlight(
        text, {"quote": "关键论断", "context_prefix": "丙总结：", "context_suffix": "总在此处"})
    assert out["match_kind"] == "context_disambiguated"
    assert out["start"] == text.rindex("关键论断")  # 三次出现精准命中第三次

def test_anchor_whitespace_folded() -> None:
    text = "引子。\n\n跨段\n\n\n引用收尾。"
    out = hl_core.anchor_highlight(text, {"quote": "跨段  引用"})  # 选区多空格 vs 原文换行
    assert out["match_kind"] == "whitespace_folded" and out["anchored"] is True
    assert text[out["start"]:out["end"]] == "跨段\n\n\n引用"
    text2 = "一处。跨段\n引用甲。二处。跨段\n引用乙。"  # 折叠多候选 → 上下文消歧
    out2 = hl_core.anchor_highlight(text2, {"quote": "跨段 引用", "context_suffix": "乙。"})
    assert out2["match_kind"] == "whitespace_folded"
    assert text2[out2["start"]:out2["end"]] == "跨段\n引用" and out2["start"] == text2.rindex("跨段")

def test_anchor_unanchored_and_first_occurrence() -> None:
    text = "完全不同的正文，没有任何旧摘录。"
    assert hl_core.anchor_highlight(text, {"quote": "旧摘录句", "start": 1, "end": 5}) == {
        "anchored": False, "start": None, "end": None, "drifted": True, "match_kind": "unanchored"}
    assert hl_core.anchor_highlight(text, {"quote": "   "})["match_kind"] == "unanchored"
    text2 = "重复句。间隔。重复句。结尾。"
    out = hl_core.anchor_highlight(text2, {"quote": "重复句"})
    assert out["match_kind"] == "first_occurrence" and out["start"] == 0
    out2 = hl_core.anchor_highlight(text2, {"quote": "重复句", "start": 2, "end": 5})  # 原偏移失效
    assert out2["anchored"] is True and out2["start"] == 0 and out2["drifted"] is True

# ── §1.1 L2 字段门 ──

def test_validate_fields_and_palette() -> None:
    from musespiral.services import collections_service

    assert hl_core.HIGHLIGHT_COLORS == collections_service.COLLECTION_COLORS
    assert hl_core.MAX_HIGHLIGHTS_PER_MATERIAL == 200
    ok = hl_core.validate_highlight_fields(quote="  摘录  ", note="注", color="jade", start=1, end=3)
    assert ok == {"quote": "摘录", "note": "注", "color": "jade", "start": 1, "end": 3}
    assert hl_core.validate_highlight_fields(quote="q")["color"] == "amber"  # 缺省色
    for kwargs, pat in (({"quote": ""}, "quote"), ({"quote": "长" * 2001}, "2000"),
                        ({"quote": "q", "note": "注" * 1001}, "note"),
                        ({"quote": "q", "color": "pink"}, "color")):
        with pytest.raises(ValueError, match=pat):
            hl_core.validate_highlight_fields(**kwargs)  # type: ignore[arg-type]
    for bad in ({"quote": "q", "start": 1}, {"quote": "q", "start": 5, "end": 5}):
        with pytest.raises(ValueError, match="start/end"):  # 成对 + 0 <= start < end
            hl_core.validate_highlight_fields(**bad)  # type: ignore[arg-type]
    assert hl_core.HIGHLIGHT_ID_RE.match("hl_9f86d081884c")
    assert not hl_core.HIGHLIGHT_ID_RE.match("hl_short")

# ── §1.1/§1.3 sidecar 服务：不可变红线 + 并发 + 宽容读 ──

def test_materials_jsonl_immutable_through_10_highlight_ops(env: Path) -> None:
    mat = _mat()
    before = _sha(env)
    ids = []
    for i in range(10):
        ids.append(svc.add_highlight(mat["id"], quote=f"第{i}条高亮摘录内容", note=f"注{i}")["id"])
        assert _sha(env) == before  # 逐字节不变
    for i, hid in enumerate(ids):
        svc.update_highlight(mat["id"], hid, note=f"改注{i}", color="jade")
        assert _sha(env) == before
    for hid in ids:
        svc.delete_highlight(mat["id"], hid)
        assert _sha(env) == before
    assert svc.count_highlights(mat["id"]) == 0

def test_sidecar_schema_and_lazy_parent_delete(env: Path) -> None:
    mat = _mat()
    hl = svc.add_highlight(mat["id"], quote="本地优先不是怀旧", start=0, end=8,
                           context_suffix="，而是", note="开篇钩子")
    path = svc.highlights_sidecar_path(mat["id"])
    assert path == env / "materials" / "highlights" / f"{mat['id']}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    row = data["highlights"][0]
    assert (data["schema_version"] == 1 and data["material_id"] == mat["id"]
            and data["updated_at"] and len(data["highlights"]) == 1)
    assert hl_core.HIGHLIGHT_ID_RE.match(row["id"])
    assert row["quote_sha256"] == hl_core.quote_sha256("本地优先不是怀旧")
    assert row["created_at"] == row["updated_at"]
    materials_service.delete_material(mat["id"])  # 父删：惰性不级联
    assert path.exists()
    got = svc.anchored_highlights(mat["id"])
    assert got["material_deleted"] is True and got["total"] == 1
    assert got["highlights"][0]["anchored"] is False and got["highlights"][0]["match_kind"] == "unanchored"
    listing = svc.list_all_highlights()
    assert listing["total"] == 1 and listing["items"][0]["material_deleted"] is True

def test_ten_threads_zero_loss_and_200_limit(env: Path) -> None:
    mat = _mat()
    with ThreadPoolExecutor(max_workers=10) as pool:
        list(pool.map(lambda i: svc.add_highlight(mat["id"], quote=f"并发高亮{i}号"), range(10)))
    rows = svc.list_highlights(mat["id"])
    assert len(rows) == 10 and len({r["id"] for r in rows}) == 10  # 零丢条
    assert sorted(r["quote"] for r in rows) == sorted(f"并发高亮{i}号" for i in range(10))
    for i in range(190):  # 补满 200 上限
        svc.add_highlight(mat["id"], quote=f"限额{i}")
    with pytest.raises(ValueError, match="200"):
        svc.add_highlight(mat["id"], quote="第201条")
    assert svc.count_highlights(mat["id"]) == 200

def test_unsafe_material_id_and_parent_body_gate(env: Path) -> None:
    for bad in ("../evil", "a/b", "a\\b", "..", "a..b", ""):
        with pytest.raises(ValueError):
            svc.list_highlights(bad)
        with pytest.raises(ValueError):
            svc.add_highlight(bad, quote="x")
    with pytest.raises(ValueError, match="素材不存在"):
        svc.add_highlight("0123456789ab", quote="x")
    link = _mat(text=None, uri="https://e.org/x", mtype="link")
    with pytest.raises(ValueError, match="正文"):
        svc.add_highlight(link["id"], quote="x")

def test_corrupt_sidecar_tolerant_read_and_backup(env: Path) -> None:
    mat = _mat()
    path = svc.highlights_sidecar_path(mat["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{ 坏 JSON", encoding="utf-8")
    assert svc.list_highlights(mat["id"]) == []  # 宽容读不崩
    assert svc.get_highlight(mat["id"], "hl_000000000000") is None
    svc.add_highlight(mat["id"], quote="重建后的摘录")
    assert svc.count_highlights(mat["id"]) == 1
    backups = list(path.parent.glob(f"{path.name}.corrupt.*"))
    assert len(backups) == 1 and "坏 JSON" in backups[0].read_text(encoding="utf-8")

def test_update_touches_note_color_only(env: Path) -> None:
    mat = _mat()
    hl = svc.add_highlight(mat["id"], quote="本地优先不是怀旧", note="原注", color="amber")
    updated = svc.update_highlight(mat["id"], hl["id"], note="新注", color="indigo")
    assert updated["note"] == "新注" and updated["color"] == "indigo"
    assert (updated["quote"] == hl["quote"] and updated["id"] == hl["id"]
            and updated["start"] == hl["start"] and updated["quote_sha256"] == hl["quote_sha256"])
    with pytest.raises(ValueError, match="color"):
        svc.update_highlight(mat["id"], hl["id"], color="pink")
    with pytest.raises(ValueError, match="note"):
        svc.update_highlight(mat["id"], hl["id"], note="注" * 1001)
    with pytest.raises(LookupError):
        svc.update_highlight(mat["id"], "hl_000000000000", note="x")

def test_anchored_read_reanchor_and_unanchor_on_file_edit(env: Path) -> None:
    (env / "kb").mkdir()
    (env / "kb_sources.json").write_text(json.dumps({"root": str(env / "kb")}), encoding="utf-8")
    doc = env / "kb" / "d.md"
    text = "旧开篇。" + "正文内容。" * 5
    doc.write_text(text, encoding="utf-8")
    mat = _mat(uri="t/d.md", payload={"local_path": "d.md"})
    s = text.index("正文内容。")
    svc.add_highlight(mat["id"], quote="正文内容。", start=s, end=s + 5, context_prefix="旧开篇。")
    assert svc.anchored_highlights(mat["id"])["highlights"][0]["match_kind"] == "exact_offset"
    doc.write_text("漂" * 200 + text, encoding="utf-8")  # 头部 200 字漂移 → 重锚
    h = svc.anchored_highlights(mat["id"])["highlights"][0]
    assert h["anchored"] is True and h["start"] == s + 200 and h["drifted"] is True
    doc.write_text("全文已被替换成别的句子。", encoding="utf-8")  # 原句删除 → 诚实脱锚
    h2 = svc.anchored_highlights(mat["id"])["highlights"][0]
    assert h2["anchored"] is False and h2["match_kind"] == "unanchored"

# ── §1.4 HTTP 面（payload 直调；路由注册归 M3B 收口单元）──

def test_http_get_dual_mode_and_400s(env: Path) -> None:
    ctx = _ctx(env)
    assert set(act.ROUTES) == {"/api/materials/highlights"}
    assert act.ROUTES["/api/materials/highlights"] is act.materials_highlights_payload
    mat = _mat()
    svc.add_highlight(mat["id"], quote="本地优先不是怀旧", start=0, end=8)
    out = act.highlights_payload(ctx, {"id": [mat["id"]]})
    assert out["ok"] is True and out["material_id"] == mat["id"]
    assert out["material_deleted"] is False and out["total"] == 1
    assert out["highlights"][0]["match_kind"] == "exact_offset"
    with pytest.raises(_HttpError) as ei:
        act.highlights_payload(ctx, {"id": ["../evil"]})  # 路径穿越形态 → 400
    assert ei.value.code == 400
    with pytest.raises(_HttpError) as ei:  # id 与 all 都缺 → 400
        act.highlights_payload(ctx, {})
    assert ei.value.code == 400

def test_http_get_all_filters_and_limit(env: Path) -> None:
    ctx = _ctx(env)
    m1 = _mat(uri="t/a.md")
    m2 = _mat(uri="t/b.md", text="第二篇正文素材内容。")
    svc.add_highlight(m1["id"], quote="本地优先不是怀旧", color="jade", note="甲注")
    svc.add_highlight(m2["id"], quote="第二篇正文", note="乙注带关键词")
    out = act.highlights_payload(ctx, {"all": ["1"]})
    assert out["ok"] is True and out["total"] == 2
    by_mid = {i["material_id"]: i for i in out["items"]}
    assert set(by_mid) == {m1["id"], m2["id"]}
    assert by_mid[m1["id"]]["material_title"] == "甲" and by_mid[m1["id"]]["material_deleted"] is False
    q = act.highlights_payload(ctx, {"all": ["1"], "q": ["乙注带关键词"]})
    assert q["total"] == 1 and q["items"][0]["material_id"] == m2["id"]
    c = act.highlights_payload(ctx, {"all": ["1"], "color": ["jade"]})
    assert c["total"] == 1 and c["items"][0]["color"] == "jade"
    lim = act.highlights_payload(ctx, {"all": ["1"], "limit": ["1"]})
    assert lim["total"] == 2 and len(lim["items"]) == 1
    bad = act.highlights_payload(ctx, {"all": ["1"], "limit": ["abc"]})
    assert len(bad["items"]) == 2  # 非法 limit 回退 50

def test_http_post_gate_and_actions(env: Path) -> None:
    ctx = _ctx(env)
    mat = _mat()
    body = {"material_id": mat["id"]}
    with pytest.raises(_HttpError) as ei:  # confirm 闸门
        act.materials_highlights_payload(ctx, {"action": "add", "quote": "q", **body})
    assert ei.value.code == 400 and "confirm" in ei.value.message
    with pytest.raises(_HttpError) as ei:  # 非法 action
        act.materials_highlights_payload(ctx, {"confirm": True, "action": "nope", **body})
    assert ei.value.code == 400
    hl = act.materials_highlights_payload(ctx, {"confirm": True, "action": "add", "quote": "本地优先不是怀旧",
                                                "start": 0, "end": 8, "note": "开篇钩子", **body})["highlight"]
    assert hl_core.HIGHLIGHT_ID_RE.match(hl["id"])
    with pytest.raises(_HttpError) as ei:  # start 非整数 → 400
        act.materials_highlights_payload(ctx, {"confirm": True, "action": "add", "quote": "q",
                                               "start": "x", **body})
    assert ei.value.code == 400
    with pytest.raises(_HttpError) as ei:  # quote 不可变越键 → 400
        act.materials_highlights_payload(ctx, {"confirm": True, "action": "update",
                                               "highlight_id": hl["id"], "quote": "改", **body})
    assert ei.value.code == 400 and "quote" in ei.value.message
    with pytest.raises(_HttpError) as ei:  # update 不存在 → 404
        act.materials_highlights_payload(ctx, {"confirm": True, "action": "update",
                                               "highlight_id": "hl_000000000000", "note": "x", **body})
    assert ei.value.code == 404
    upd = act.materials_highlights_payload(ctx, {"confirm": True, "action": "update", "highlight_id": hl["id"],
                                                 "note": "新注", "color": "indigo", **body})["highlight"]
    assert upd["note"] == "新注" and upd["color"] == "indigo" and upd["quote"] == hl["quote"]
    out = act.materials_highlights_payload(ctx, {"confirm": True, "action": "delete",
                                                 "highlight_id": hl["id"], **body})
    assert out == {"ok": True, "deleted": hl["id"]}
    with pytest.raises(_HttpError) as ei:  # 再删 → 404
        act.materials_highlights_payload(ctx, {"confirm": True, "action": "delete",
                                               "highlight_id": hl["id"], **body})
    assert ei.value.code == 404
    link = _mat(text=None, uri="https://e.org/x", mtype="link")  # 无正文面 → 400
    with pytest.raises(_HttpError) as ei:
        act.materials_highlights_payload(ctx, {"confirm": True, "action": "add", "quote": "q",
                                               "material_id": link["id"]})
    assert ei.value.code == 400 and "正文" in ei.value.message

# ── §1.5.2 语义路联动（假 embedding，零真出网）──

def _sem_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(embedding, "embed_available", lambda timeout=5: True)

    def fake_embed(texts: list[str]) -> list[list[float]]:
        return [[float(t.count("金句")), 1.0] for t in texts]

    monkeypatch.setattr(embedding, "embed", fake_embed)
    search_service.reset_ready_cache()

def test_semantic_lane_highlight_boost_and_snippet(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _sem_on(monkeypatch)
    m1 = _mat(uri="t/s1.md", text="普通正文一，无标记词。")
    m2 = _mat(uri="t/s2.md", text="普通正文二，也无标记词。")
    m3 = _mat(uri="t/s3.md", text="普通正文三，同样无标记词。")
    for m in (m1, m2, m3):
        assert search_service.index_material(m["id"]) is True
    hl_cap = svc.add_highlight(m1["id"], quote="独特的金句观点一", note="注")  # 向量满分
    hl_plain = svc.add_highlight(m3["id"], quote="无标记词的普通摘录")  # 同文档向量
    items = search_service.semantic_search("金句", limit=5)
    top, mid3, mid2 = items[0], items[1], items[2]
    assert top["id"] == m1["id"] and top["matched_highlight_id"] == hl_cap["id"]
    assert top["matched_snippet"] == "独特的金句观点一" and top["similarity"] == 1.0  # 封顶
    assert mid3["id"] == m3["id"]  # 文档 0.707107 vs 高亮 0.707107+0.05
    assert mid3["matched_highlight_id"] == hl_plain["id"] and mid3["similarity"] == 0.757107  # +0.05
    assert mid2["id"] == m2["id"] and "matched_highlight_id" not in mid2
    hyb = search_service.hybrid_search("金句", limit=5)  # hybrid 语义路同携高亮元数据
    hit = next(i for i in hyb if i["id"] == m1["id"])
    assert hit["matched_highlight_id"] == hl_cap["id"] and "semantic" in hit["matched_lanes"]
    svc.delete_highlight(m1["id"], hl_cap["id"])  # 删高亮 → 向量行清掉
    after = search_service.semantic_search("金句", limit=5)
    top_after = next(i for i in after if i["id"] == m1["id"])
    assert "matched_highlight_id" not in top_after and top_after["similarity"] < 1.0

# ── §1.5.3 引文 + promote_spark（采纳唯一写面）──

def test_citation_highlight_span_quote_note_and_fallback(env: Path, tmp_path: Path) -> None:
    mat = _mat()
    hl = svc.add_highlight(mat["id"], quote="本地优先不是怀旧", note="适合开篇")
    art = tmp_path / "cite.md"
    art.write_text("---\ntitle: 引用高亮\n---\n\n"
                   f"正文引用 [@{mat['id']}#hl:{hl['id']}] 测试。\n", encoding="utf-8")
    res = citation_service.resolve_article_citations(art)
    assert res["ok"] is True and res["broken_count"] == 0
    c = res["citations"][0]
    assert c["resolved"] is True and c["material_id"] == mat["id"]
    assert c["excerpt"] == "本地优先不是怀旧"
    assert c["highlight_note"] == "适合开篇" and c["matched_highlight_id"] == hl["id"]
    svc.delete_highlight(mat["id"], hl["id"])  # 高亮已删 → 回退素材默认摘录
    res2 = citation_service.resolve_article_citations(art)
    c2 = res2["citations"][0]
    assert c2["resolved"] is True and c2["excerpt"].startswith("本地优先不是怀旧")
    assert "highlight_note" not in c2 and "matched_highlight_id" not in c2

def test_promote_spark_shape_and_idempotent(env: Path) -> None:
    mat = _mat()
    hl = svc.add_highlight(mat["id"], quote="本地优先不是怀旧", note="开篇钩子")
    uri = f"highlight://{mat['id']}/{hl['id']}"
    first = svc.promote_spark(mat["id"], hl["id"], title="灵感卡片")
    row = first["material"]
    assert first["dedup"] is False
    assert row["type"] == "text" and row["origin"]["source_id"] == "manual" and row["origin"]["uri"] == uri
    assert row["id"] == model.make_material_id("manual", "text", uri)
    meta = row["payload"]["meta"]
    assert (meta["sub_type"] == "spark" and meta["parent_material_id"] == mat["id"]
            and meta["highlight_id"] == hl["id"] and row["payload"]["text"] == "本地优先不是怀旧")
    assert row["provenance"] == {"chain": [{"from_id": mat["id"], "op": "adopt"}], "derived_from": []}
    second = svc.promote_spark(mat["id"], hl["id"], title="灵感卡片")  # 稳定 URI 幂等防重
    assert second["dedup"] is True and second["material"]["id"] == row["id"]
    lines = (env / "materials" / "materials.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2  # 二次调用零追加（add_material 采纳面只落一行）
    assert len(model.MATERIAL_TYPES) == 7 and len(model.PROVENANCE_OPS) == 9  # 枚举零膨胀


def test_opt08_excerpt_fallback_and_auto_anchor_on_add(env: Path, tmp_path: Path) -> None:
    """OPT-08：本地书 excerpt 素材可打 Highlight，且 add 不传 start/end 时即刻锚定，列表不误报 drifted。"""
    excerpt_body = "第一章开局斩杀魔物，主角在废墟中拾得一枚残破玉简。"
    mat = _mat(uri="localbook:book01#1", payload={"local_book_id": "book01", "chapter_n": 1, "excerpt": excerpt_body})
    hl = svc.add_highlight(mat["id"], quote="拾得一枚残破玉简")
    assert hl["start"] == excerpt_body.index("拾得一枚残破玉简")
    assert hl["end"] == hl["start"] + len("拾得一枚残破玉简")
    assert hl["context_prefix"].endswith("主角在废墟中")
    assert hl["context_suffix"].startswith("。")
    listed = svc.anchored_highlights(mat["id"])
    assert listed["total"] == 1
    assert listed["highlights"][0]["anchored"] is True
    assert listed["highlights"][0]["drifted"] is False
    assert listed["highlights"][0]["match_kind"] == "exact_offset"

    # file_path 回退链也能解析并锚定
    fp = tmp_path / "note.txt"
    fp.write_text("独立文件正文：本地优先是创作者底线。", encoding="utf-8")
    mat_fp = _mat(uri="file://note.txt", payload={"file_path": str(fp)})
    hl_fp = svc.add_highlight(mat_fp["id"], quote="本地优先是创作者底线")
    assert hl_fp["start"] is not None and hl_fp["end"] is not None
    assert svc.anchored_highlights(mat_fp["id"])["highlights"][0]["drifted"] is False
