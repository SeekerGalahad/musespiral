"""素材库后端快速止血优化（进程级索引缓存 + query_scored 预切片/drafted 缓存/slim 轻载荷）单测。"""

from __future__ import annotations

from pathlib import Path

import pytest

from musespiral.core.materials import model
from musespiral.services import materials_service as svc
from musespiral.services.materials import compact as compact_mod
from musespiral.services.materials import crud, search
from musespiral.studio import payload as studio_payload
from musespiral.studio.security import _HttpError, _StudioContext


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    crud.invalidate_index_cache()
    with search._DRAFTED_CACHE_LOCK:
        search._DRAFTED_CACHE.clear()
    return home


def _make_text(
    idx: int,
    *,
    source_id: str = "manual",
    uri: str | None = None,
    text: str = "hello",
    fetched_at: str = "2026-12-15T10:00:00Z",
) -> dict:
    return model.make_material(
        mtype="text",
        source_id=source_id,
        uri=uri or f"doc-{idx}.md",
        title=f"Doc {idx}",
        payload={"text": text},
        fetched_at=fetched_at,
    )


def test_index_cache_hits_on_repeated_reads_and_invalidates_on_writes(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    m1 = _make_text(1, fetched_at="2026-12-15T10:00:01Z")
    m2 = _make_text(2, fetched_at="2026-12-15T10:00:02Z")
    svc.add_many([m1, m2])

    calls = 0
    real_jsonl = crud._jsonl_rows

    def counting_jsonl(path: Path):
        nonlocal calls
        calls += 1
        return real_jsonl(path)

    monkeypatch.setattr(crud, "_jsonl_rows", counting_jsonl)
    crud.invalidate_index_cache()

    # 连续多次读面：list / get / deleted / detail / _read_index 只触发 1 次读盘
    assert len(svc.list_materials()) == 2
    assert svc.get_material(m1["id"]) is not None
    assert svc.deleted_ids() == set()
    assert svc.get_detail(m2["id"]) is not None
    idx, dels = crud._read_index()
    assert len(idx) == 2 and not dels
    assert calls == 1

    # 外部修改返回容器不污染缓存
    idx.clear()
    assert len(svc.list_materials()) == 2
    assert calls == 1

    # 分诊写入立即失效缓存
    svc.update_triage(m1["id"], {"starred": True})
    got = svc.get_material(m1["id"])
    assert got is not None and got["triage"]["starred"] is True
    assert calls == 2

    # 删除写入立即失效缓存
    svc.delete_material(m2["id"])
    assert len(svc.list_materials()) == 1
    assert m2["id"] in svc.deleted_ids()
    assert calls == 3

    # 压缩原子替换立即失效缓存
    res = compact_mod.compact_materials(force=True)
    assert res["compacted"] is True
    assert len(svc.list_materials()) == 1
    assert calls == 4


def test_query_scored_recent_preslices_before_kb_scoring_and_keeps_ties(
    env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    articles = tmp_path / "articles"
    articles.mkdir()
    kb = tmp_path / "kb"
    kb.mkdir()

    # 10 条 KB 素材：前 2 条时间最新，第 3/4 条同刻并列（验证边界并列不丢高分项），其余 6 条更早
    rows = []
    for i in range(10):
        name = f"k{i}.md"
        (kb / name).write_text(f"# Title {i}\n\nbody {i}\n", encoding="utf-8")
        if i == 0:
            ts = "2026-12-15T10:00:10Z"
        elif i == 1:
            ts = "2026-12-15T10:00:09Z"
        elif i in (2, 3):
            ts = "2026-12-15T10:00:08Z"  # 边界并列
        else:
            ts = f"2026-12-15T10:00:0{9 - i}Z"
        rows.append(_make_text(i, source_id="kb", uri=name, fetched_at=ts))
    svc.add_many(rows)

    scored_uris: list[str] = []

    def fake_score(material, kb_root, families):
        uri = material["origin"]["uri"]
        scored_uris.append(uri)
        # 让 k3 分数高于 k2，验证边界并列时 k3 胜出
        val = 95 if uri == "k3.md" else 50
        return {"score": val, "score_breakdown": {"depth": 20, "uniqueness": 15, "readability": 10, "adaptability": 5}}

    monkeypatch.setattr(search, "_score_kb_material", fake_score)
    monkeypatch.setattr(
        "musespiral.services.sources_service.list_sources",
        lambda: [{"id": "kb", "type": "kb"}],
    )

    out = svc.query_scored(articles_root=articles, kb_root=kb, sort="recent", limit=3)
    assert out["total"] == 10
    assert len(out["items"]) == 3
    # 仅对窗口内 4 条（前 2 条 + 边界并列 2 条）算分，而非全库 10 条
    assert len(scored_uris) == 4
    assert [it["origin"]["uri"] for it in out["items"]] == ["k0.md", "k1.md", "k3.md"]


def test_drafted_uris_cache_reuses_and_invalidates_on_change(
    env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    articles = tmp_path / "articles"
    articles.mkdir()
    f1 = articles / "a.md"
    f1.write_text("---\ntitle: A\nsource: kb/one.md\n---\nbody\n", encoding="utf-8")

    calls = 0
    real_read_text = Path.read_text

    def counting_read_text(self: Path, *args, **kwargs) -> str:
        nonlocal calls
        calls += 1
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counting_read_text)

    d1 = search.drafted_uris(articles)
    d2 = search.drafted_uris(articles)
    assert d1 == {"kb/one.md"}
    assert d2 == {"kb/one.md"}
    assert calls == 1

    # 新增文章触发缓存更新
    f2 = articles / "b.md"
    f2.write_text("---\ntitle: B\nsource: kb/two.md\n---\nbody\n", encoding="utf-8")
    d3 = search.drafted_uris(articles)
    assert d3 == {"kb/one.md", "kb/two.md"}
    assert calls == 3  # 重读 2 个文件


def test_query_scored_slim_truncates_without_mutating_cache(
    env: Path, tmp_path: Path
) -> None:
    articles = tmp_path / "articles"
    articles.mkdir()
    long_text = "甲" * 1500
    short_text = "短正文"
    m_long = _make_text(1, text=long_text, fetched_at="2026-12-15T10:00:02Z")
    m_short = _make_text(2, text=short_text, fetched_at="2026-12-15T10:00:01Z")
    svc.add_many([m_long, m_short])

    ctx = _StudioContext(root=articles)
    slim_res = studio_payload._materials_payload(ctx, {"limit": ["10"], "slim": ["1"]})
    assert slim_res["total"] == 2
    by_id = {it["id"]: it for it in slim_res["items"]}

    # 长文本被截断并标注 chars / text_truncated
    lp = by_id[m_long["id"]]["payload"]
    assert len(lp["text"]) == search.SLIM_TEXT_MAX
    assert lp["text_truncated"] is True
    assert lp["chars"] == 1500

    # 短文本不被截断
    sp = by_id[m_short["id"]]["payload"]
    assert sp["text"] == short_text
    assert "text_truncated" not in sp

    # 缓存原对象未被污染：再取全量或 get_material 仍返回完整 1500 字
    full_res = studio_payload._materials_payload(ctx, {"limit": ["10"]})
    full_by_id = {it["id"]: it for it in full_res["items"]}
    assert len(full_by_id[m_long["id"]]["payload"]["text"]) == 1500
    assert "text_truncated" not in full_by_id[m_long["id"]]["payload"]
    cached_row = svc.get_material(m_long["id"])
    assert cached_row is not None and len(cached_row["payload"]["text"]) == 1500

    # 非法 slim 参数返回 400
    with pytest.raises(_HttpError) as exc_info:
        studio_payload._materials_payload(ctx, {"slim": ["maybe"]})
    assert exc_info.value.code == 400


# ── Phase 1：游标分页 + /api/materials/facets + materials/index.sqlite ──


def test_cursor_pagination_walks_all_pages_including_ties(
    env: Path, tmp_path: Path
) -> None:
    articles = tmp_path / "articles"
    articles.mkdir()
    rows = [
        _make_text(1, fetched_at="2026-12-15T10:00:05Z"),
        _make_text(2, fetched_at="2026-12-15T10:00:04Z"),
        # 同刻 3 条不同分数（验证游标跨越同刻边界时不重不漏）
        model.make_material(
            mtype="radar_signal",
            source_id="radar",
            uri="radar://1",
            title="R1",
            payload={"text": "r1", "meta": {"score": 90, "grade": "A"}},
            fetched_at="2026-12-15T10:00:03Z",
        ),
        model.make_material(
            mtype="radar_signal",
            source_id="radar",
            uri="radar://2",
            title="R2",
            payload={"text": "r2", "meta": {"score": 70, "grade": "B"}},
            fetched_at="2026-12-15T10:00:03Z",
        ),
        model.make_material(
            mtype="radar_signal",
            source_id="radar",
            uri="radar://3",
            title="R3",
            payload={"text": "r3", "meta": {"score": 50, "grade": "C"}},
            fetched_at="2026-12-15T10:00:03Z",
        ),
        _make_text(6, fetched_at="2026-12-15T10:00:02Z"),
        _make_text(7, fetched_at="2026-12-15T10:00:01Z"),
    ]
    svc.add_many(rows)

    full = svc.query_scored(articles_root=articles, kb_root=None, sort="recent")
    expected_ids = [it["id"] for it in full["items"]]
    assert len(expected_ids) == 7

    ctx = _StudioContext(root=articles)
    collected: list[str] = []
    cursor: str | None = None
    pages = 0
    while True:
        q = {"limit": ["2"], "slim": ["1"]}
        if cursor is not None:
            q["cursor"] = [cursor]
        page = studio_payload._materials_payload(ctx, q)
        assert page["total"] == 7
        collected.extend(it["id"] for it in page["items"])
        pages += 1
        if not page["has_more"]:
            assert page["next_cursor"] is None
            break
        assert isinstance(page["next_cursor"], str) and page["next_cursor"]
        cursor = page["next_cursor"]
        assert pages < 10  # 防死循环

    assert collected == expected_ids
    assert pages == 4

    # 非法 cursor → 400
    with pytest.raises(_HttpError) as bad_cur:
        studio_payload._materials_payload(ctx, {"cursor": ["!!!not-base64!!!"]})
    assert bad_cur.value.code == 400

    # sort=score 下传 cursor → 400
    valid_cur = search.encode_cursor("2026-12-15T10:00:03Z", expected_ids[0])
    with pytest.raises(_HttpError) as wrong_sort:
        studio_payload._materials_payload(ctx, {"sort": ["score"], "cursor": [valid_cur]})
    assert wrong_sort.value.code == 400


def test_material_facets_counts_sources_types_collections_and_tags(
    env: Path, tmp_path: Path
) -> None:
    from musespiral.services import collections_service

    articles = tmp_path / "articles"
    articles.mkdir()

    m_star = _make_text(1, source_id="kb", fetched_at="2026-12-15T10:00:01Z")
    m_star["triage"]["starred"] = True
    m_star["triage"]["read"] = True
    m_star["triage"]["tags"] = ["worldbuilding", "core"]

    m_hi = model.make_material(
        mtype="radar_signal",
        source_id="radar",
        uri="radar://hi",
        title="High Signal",
        payload={"text": "hi", "meta": {"score": 88, "grade": "A"}},
        fetched_at="2026-12-15T10:00:02Z",
    )
    m_hi["triage"]["tags"] = ["worldbuilding"]

    m_spark = model.make_material(
        mtype="text",
        source_id="spark",
        uri="spark://1",
        title="Spark",
        payload={"text": "idea", "meta": {"sub_type": "spark"}},
        fetched_at="2026-12-15T10:00:03Z",
    )

    m_low = model.make_material(
        mtype="derived",
        source_id="article",
        uri="derived://1",
        title="Derived Low Conf",
        payload={"text": "draft"},
        provenance={"chain": [{"from_id": m_star["id"], "op": "distill"}], "derived_from": [m_star["id"]]},
        fetched_at="2026-12-15T10:00:04Z",
    )
    m_low["triage"]["confidence"] = 0.3
    m_low["triage"]["verified"] = False

    m_del = _make_text(5, source_id="kb", fetched_at="2026-12-15T10:00:05Z")

    svc.add_many([m_star, m_hi, m_spark, m_low, m_del])
    col = collections_service.create_collection("核心设定", "indigo")
    collections_service.add_members(col["id"], [m_star["id"], m_del["id"]])
    svc.delete_material(m_del["id"])

    ctx = _StudioContext(root=articles)
    facets = studio_payload._material_facets_payload(ctx)
    assert facets["ok"] is True
    assert facets["total"] == 4
    assert facets["counts"] == {
        "starred": 1,
        "unread": 3,
        "hiunread": 1,
        "derived": 1,
        "low_conf": 1,
        "spark": 1,
    }
    assert facets["by_type"] == {"text": 2, "derived": 1, "radar_signal": 1}
    by_src = {s["id"]: s for s in facets["by_source"]}
    assert by_src["kb"]["count"] == 1 and by_src["kb"]["unread"] == 0
    assert by_src["kb"]["label"] == "知识库"
    assert by_src["spark"]["count"] == 1 and by_src["spark"]["label"] == "灵感速记"
    assert facets["tags"] == [
        {"name": "worldbuilding", "count": 2},
        {"name": "core", "count": 1},
    ]
    assert len(facets["collections"]) == 1
    c0 = facets["collections"][0]
    assert c0["name"] == "核心设定"
    assert c0["active_member_count"] == 1
    assert c0["deleted_member_count"] == 1
    assert facets["triage_unread"] == 3  # 排除 kb 后的待分诊未读数
    assert facets["by_domain"]["kb"] == 1
    assert facets["by_domain"]["radar"] == 1
    assert facets["by_domain"]["spark"] == 2

    # exclude_source / domain 正交过滤验证
    triage_only = studio_payload._materials_payload(ctx, {"read": ["false"], "exclude_source": ["kb"]})
    assert triage_only["total"] == 3
    assert all((it.get("origin") or {}).get("source_id") != "kb" for it in triage_only["items"])

    kb_only = studio_payload._materials_payload(ctx, {"domain": ["kb"]})
    assert kb_only["total"] == 1 and kb_only["items"][0]["id"] == m_star["id"]

    with pytest.raises(_HttpError) as bad_dom:
        studio_payload._materials_payload(ctx, {"domain": ["unknown_dom"]})
    assert bad_dom.value.code == 400


def test_sqlite_index_rebuild_incremental_sync_compact_and_seek_equivalence(
    env: Path,
) -> None:
    from musespiral.services.materials import sqlite_index

    m1 = _make_text(1, text="星海漫游指南第一章内容", fetched_at="2026-12-15T10:00:01Z")
    m1["origin"]["title"] = "星海漫游指南"
    m1["triage"]["tags"] = ["scifi"]
    m2 = _make_text(2, text="古代建筑榫卯结构笔记", fetched_at="2026-12-15T10:00:02Z")
    m2["origin"]["title"] = "榫卯笔记"
    svc.add_many([m1, m2])

    # 1) 全量重建 + 逐字段 seek 等价
    info = sqlite_index.rebuild_index()
    assert info["ok"] is True and info["indexed"] == 2 and info["deleted"] == 0
    assert sqlite_index.index_db_path().is_file()
    for mid in (m1["id"], m2["id"]):
        assert sqlite_index.read_raw_material(mid) == svc.get_material(mid)

    # 2) FTS5 词面检索 + 特殊字符安全不炸
    assert m1["id"] in sqlite_index.fts_search_ids("scifi")
    assert sqlite_index.fts_search_ids('foo:bar (baz)* "unclosed') == []

    # 3) 写穿增量追加 + 分诊更新
    m3 = _make_text(3, text="新增增量测试素材", fetched_at="2026-12-15T10:00:03Z")
    svc.add_material(m3)
    assert sqlite_index.read_raw_material(m3["id"]) == svc.get_material(m3["id"])

    svc.update_triage(m1["id"], {"starred": True, "tags": ["scifi", "pinned"]})
    seeked_m1 = sqlite_index.read_raw_material(m1["id"])
    assert seeked_m1 is not None and seeked_m1["triage"]["starred"] is True
    assert m1["id"] in sqlite_index.fts_search_ids("pinned")

    # 4) 删除墓碑清理
    svc.delete_material(m2["id"])
    assert sqlite_index.read_raw_material(m2["id"]) is None
    assert sqlite_index.query_facets_sql()["total"] == 2

    # 5) compact_materials 更换 inode 后自动重建并保持 seek 等价
    comp = compact_mod.compact_materials(force=True)
    assert comp["compacted"] is True
    assert sqlite_index.query_facets_sql()["total"] == 2
    assert sqlite_index.read_raw_material(m1["id"]) == svc.get_material(m1["id"])
    assert sqlite_index.read_raw_material(m3["id"]) == svc.get_material(m3["id"])


def test_phase1_perf_benchmark_1000_materials(env: Path, tmp_path: Path) -> None:
    import time
    from musespiral.services.materials import sqlite_index

    articles = tmp_path / "articles"
    articles.mkdir()
    body = "这是一段用于千级素材压测的示例文本。" * 25
    rows = []
    for i in range(1000):
        m = _make_text(
            i,
            source_id="kb" if i % 2 == 0 else "manual",
            text=body,
            fetched_at=f"2026-12-15T{10 + (i // 3600):02d}:{(i // 60) % 60:02d}:{i % 60:02d}Z",
        )
        if i % 5 == 0:
            m["triage"]["starred"] = True
        if i % 3 == 0:
            m["triage"]["tags"] = ["bench", f"g{i % 10}"]
        rows.append(m)
    svc.add_many(rows)
    sqlite_index.ensure_synced()
    svc.list_materials()  # 预热缓存

    # 门禁 1：千条素材下 /api/materials/facets < 20 ms
    best_facets = min(
        (lambda t0: (svc.material_facets(), (time.perf_counter() - t0) * 1000)[1])(time.perf_counter())
        for _ in range(3)
    )
    assert best_facets < 20.0, f"material_facets 耗时 {best_facets:.2f}ms >= 20ms"

    # 门禁 2：千条素材下 list(limit=40, slim=True) < 50 ms
    best_list = min(
        (
            lambda t0: (
                svc.query_scored(articles_root=articles, kb_root=None, limit=40, slim=True),
                (time.perf_counter() - t0) * 1000,
            )[1]
        )(time.perf_counter())
        for _ in range(3)
    )
    assert best_list < 50.0, f"query_scored(limit=40, slim=True) 耗时 {best_list:.2f}ms >= 50ms"
