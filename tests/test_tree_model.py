"""core/tree 树原语测试（Tier C C0，验收=TierC-01 §5.2 #1 + 场景/锚/字数面）。

行为断言、零源码字符串锚；纯函数零 I/O，tmp_path 仅用于隔离意识外的兜底。
"""
from __future__ import annotations

import pytest

from musespiral.core.fiction import (
    beat_spans,
    chapter_pov_default,
    scene_place,
    scene_pov,
    scene_present,
    scene_time,
)
from musespiral.core.tree import (
    NodeMeta,
    SceneSpan,
    TreeDoc,
    ops,
    rows_to_tree,
    validate,
    validate_rows,
)
from musespiral.core.tree import count as tree_count
from musespiral.core.tree import numbering, scene_parse
from musespiral.core.tree.model import Issue


def _vol(nid: str, title: str = "第一卷", **kw: object) -> NodeMeta:
    return NodeMeta(id=nid, kind="volume", title=title, **kw)  # type: ignore[arg-type]


def _ch(nid: str, title: str = "第一章", **kw: object) -> NodeMeta:
    return NodeMeta(id=nid, title=title, **kw)  # type: ignore[arg-type]


# ── 验收 #1：move 跨父重挂 + 环检测 ────────────────────────────────


def test_move_cross_parent_flatten_order_and_clean_validate() -> None:
    doc = TreeDoc(
        nodes=(
            _vol("n000001", children=(_ch("n000002", "序章", numbering="unnumbered"), _ch("n000003"))),
            _ch("n000004"),
        )
    )
    new_doc = ops.move(doc, "n000004", "n000001", 0)
    assert [n.id for n in ops.flatten(new_doc)] == [
        "n000001",
        "n000004",
        "n000002",
        "n000003",
    ]
    issues = validate(new_doc)
    assert [i.code for i in issues if i.severity == "error"] == []


def test_move_into_own_descendant_rejected() -> None:
    leaf = _ch("n000003")
    middle = NodeMeta(id="n000002", title="中章", children=(leaf,))
    doc = TreeDoc(nodes=(_vol("n000001", children=(middle,)),))
    with pytest.raises(ops.TreeOpError):
        ops.move(doc, "n000001", "n000003", 0)


def test_cycle_rows_reported_by_validate_rows_and_rows_to_tree() -> None:
    rows = [
        {"id": "n000001", "title": "甲", "parent": "n000002"},
        {"id": "n000002", "title": "乙", "parent": "n000001"},
        {"id": "n000003", "title": "丙", "parent": ""},
    ]
    codes = {i.code for i in validate_rows(rows)}
    assert "CYCLE" in codes
    doc, issues = rows_to_tree(rows)
    assert doc is not None
    assert [n.id for n in ops.flatten(doc)] == ["n000003"]  # 环成员被摘除
    assert "CYCLE" in {i.code for i in issues}


def test_dangling_parent_reported() -> None:
    rows = [{"id": "n000001", "title": "章", "parent": "n000999"}]
    codes = {i.code for i in validate_rows(rows)}
    assert "DANGLING_PARENT" in codes


def test_validate_invariants() -> None:
    doc = TreeDoc(
        nodes=(
            NodeMeta(id="n000001", kind="chapter", title="章", children=(_ch("n000002"),)),
            _ch("n000003", status="bogus"),
        )
    )
    codes = {i.code for i in validate(doc)}
    assert {"KIND_NESTING", "BAD_STATUS"} <= codes


def test_dup_id_reported() -> None:
    doc = TreeDoc(nodes=(_ch("n000001"), _ch("n000001")))
    assert "DUP_ID" in {i.code for i in validate(doc)}


def test_alias_cycle_does_not_recurse_forever() -> None:
    """别名构造的嵌套环：validate 报 CYCLE 且有限步终止（01 §1.2）。"""
    a = NodeMeta(id="n000001", kind="volume", title="卷")
    b = NodeMeta(id="n000002", title="章")
    object.__setattr__(a, "children", (b,))
    object.__setattr__(b, "children", (a,))
    codes = {i.code for i in validate(TreeDoc(nodes=(a, b)))}
    assert "CYCLE" in codes


# ── 验收 #2：编号（unnumbered 不影响正文章号；卷章独立计数）─────────


def test_compute_numbers_unnumbered_and_independent_counters() -> None:
    doc = TreeDoc(
        nodes=(
            _ch("n000001", "序章", numbering="unnumbered"),
            _vol(
                "n000002",
                "第二卷",
                children=(
                    _ch("n000003", "开端"),
                    _ch("n000004", "间章", numbering="unnumbered"),
                    _ch("n000005", "转折"),
                ),
            ),
            _ch("n000006", "终章"),
        )
    )
    numbers = numbering.compute_numbers(doc)
    assert numbers["n000001"] == ""
    assert numbers["n000002"] == "第一卷"
    assert numbers["n000003"] == "第一章"
    assert numbers["n000004"] == ""
    assert numbers["n000005"] == "第二章"
    assert numbers["n000006"] == "第三章"


def test_cjk_numeral() -> None:
    cases = {1: "一", 7: "七", 10: "十", 11: "十一", 20: "二十", 105: "一百零五", 110: "一百一十", 999: "九百九十九"}
    for value, text in cases.items():
        assert numbering.cjk_numeral(value) == text


# ── 结构操作的其他边界 ────────────────────────────────────────────


def test_ancestors_excludes_self() -> None:
    leaf = _ch("n000003")
    middle = NodeMeta(id="n000002", title="中章", children=(leaf,))
    doc = TreeDoc(nodes=(_vol("n000001", children=(middle,)),))
    assert [n.id for n in ops.ancestors(doc, "n000003")] == ["n000001", "n000002"]
    assert [n.id for n in ops.ancestors(doc, "n000002")] == ["n000001"]
    assert [n.id for n in ops.ancestors(doc, "n000001")] == []


def test_ops_boundaries() -> None:
    doc = TreeDoc(nodes=(_vol("n000001", children=(_ch("n000002"),)), _ch("n000003")))
    with pytest.raises(ops.TreeOpError):  # 非叶删除
        ops.delete(doc, "n000001")
    with pytest.raises(ops.TreeOpError):  # 缺节点
        ops.move(doc, "n000999", None, 0)
    with pytest.raises(ops.TreeOpError):  # id 不可变
        ops.replace_meta(doc, "n000003", id="n000004")
    assert ops.find(doc, "n000999") is None
    new_doc = ops.replace_meta(doc, "n000003", title="新题", extra={"pov_default": "lin"})
    assert ops.find(new_doc, "n000003").title == "新题"
    assert ops.find(new_doc, "n000003").extra["pov_default"] == "lin"
    reordered = ops.reorder(doc, None, ["n000003", "n000001"])
    assert [n.id for n in reordered.nodes] == ["n000003", "n000001"]
    with pytest.raises(ops.TreeOpError):
        ops.reorder(doc, None, ["n000003"])


def test_next_node_id_monotonic() -> None:
    doc = TreeDoc(nodes=(_ch("n000041"),))
    nid, nxt = ops.next_node_id(doc)
    assert nid == "n000042" and nxt == 43
    nid2, _ = ops.next_node_id(doc, next_seq=7)
    assert nid2 == "n000007"


def test_unknown_refs() -> None:
    from musespiral.core.tree import unknown_refs

    issues = unknown_refs([("n000001", "lin"), ("n000001", "ghost"), ("n000002", "ghost")], lambda r: r == "lin")
    assert all(isinstance(i, Issue) and i.code == "UNKNOWN_ENTITY_REF" for i in issues)
    assert {i.node_id for i in issues} == {"n000001"}  # 同引用跨节点去重到首次出现


# ── 场景围栏与块锚（01 §1.4 / §5.2 #14 #15 的 C0 面）───────────────

_SCENE_TEXT = (
    "开头段。\n"
    '<!-- ms:scene s03 pov=lin_wan present="lin_wan gu_yan" place=jiangning_inn time=d3_night -->\n'
    "雨夜的江宁城门。\n"
    "<!-- ms:anchor-x a1 -->\n"
    "节拍绑定的正文。\n"
    "<!-- /ms:scene -->\n"
    "结尾段。\n"
)


def test_parse_scenes_attrs_verbatim_and_unclosed() -> None:
    parsed = scene_parse.parse_scenes(_SCENE_TEXT)
    spans = [s for s in parsed if isinstance(s, SceneSpan)]
    assert len(spans) == 1
    span = spans[0]
    assert span.sid == "s03"
    assert span.attrs["pov"] == "lin_wan"
    assert span.attrs["present"] == "lin_wan gu_yan"  # 引号内空格保留
    assert span.attrs["place"] == "jiangning_inn"
    unclosed = scene_parse.parse_scenes("无围栏\n<!-- ms:scene s09 -->\n正文没有闭合\n")
    issues = [i for i in unclosed if isinstance(i, Issue)]
    assert [i.code for i in issues] == ["SCENE_UNCLOSED"]
    assert issues[0].severity == "error"


def test_scene_pov_fallback_chain() -> None:
    parsed = scene_parse.parse_scenes(_SCENE_TEXT)
    span = next(s for s in parsed if isinstance(s, SceneSpan))
    assert scene_pov(span) == "lin_wan"
    assert scene_pov(span, chapter_default="other") == "lin_wan"  # 围栏优先
    bare = SceneSpan(sid="s01", start_line=1, end_line=2, attrs={})
    assert scene_pov(bare) is None
    assert scene_pov(bare, chapter_default="fallback") == "fallback"
    assert scene_present(span) == ("lin_wan", "gu_yan")
    assert scene_place(span) == "jiangning_inn"
    assert scene_time(span) == "d3_night"


def test_chapter_pov_default_from_extra() -> None:
    meta = NodeMeta(id="n000001", title="章", extra={"pov_default": "lin"})
    assert chapter_pov_default(meta) == "lin"
    assert chapter_pov_default(NodeMeta(id="n000002", title="章")) is None


def test_parse_anchors_line_numbers_and_spans() -> None:
    anchors = scene_parse.parse_anchors(_SCENE_TEXT, "anchor-x")
    assert [(a.aid, a.line_no) for a in anchors] == [("a1", 4)]
    parsed = scene_parse.parse_scenes(_SCENE_TEXT)
    scene_map = {s.sid: s for s in parsed if isinstance(s, SceneSpan)}
    spans = scene_parse.anchor_spans(_SCENE_TEXT, scene_map, "anchor-x")
    assert spans["a1"].start_line == 5 and spans["a1"].end_line == 5  # 止于闭围栏前


def test_anchor_spans_two_anchors_split_content() -> None:
    text = (
        "<!-- ms:marker b01 -->\n"
        "甲正文。\n"
        "<!-- ms:marker b02 -->\n"
        "乙正文。\n"
    )
    anchors = scene_parse.parse_anchors(text, "marker")
    assert [a.aid for a in anchors] == ["b01", "b02"]
    spans = scene_parse.anchor_spans(text, {}, "marker")
    assert (spans["b01"].start_line, spans["b01"].end_line) == (2, 2)
    assert (spans["b02"].start_line, spans["b02"].end_line) == (4, 4)


def test_beat_spans_empty_when_no_content_after_anchor() -> None:
    text = "<!-- ms:scene s01 -->\n<!-- ms:beat b01 -->\n<!-- /ms:scene -->\n"
    parsed = scene_parse.parse_scenes(text)
    scene_map = {s.sid: s for s in parsed if isinstance(s, SceneSpan)}
    spans = beat_spans(text, scene_map)
    assert spans["b01"].start_line > spans["b01"].end_line  # 有锚无正文


def test_strip_for_compile() -> None:
    stripped = scene_parse.strip_for_compile(_SCENE_TEXT)
    assert stripped == "开头段。\n雨夜的江宁城门。\n节拍绑定的正文。\n结尾段。\n"
    kept = scene_parse.strip_for_compile(_SCENE_TEXT, keep_synopsis=True)
    assert "节拍绑定的正文" in kept


# ── 字数口径（01 §0.4）────────────────────────────────────────────


def test_count_chars_modes() -> None:
    text = "第一段，有标点。\n<!-- ms:scene s01 -->注释不算<!-- /ms:scene -->\n"
    assert tree_count.count_chars(text) == 12  # 非空白含标点：8 + 4
    assert tree_count.count_chars(text, "cjk_no_punct") == 10  # 剥去 ， 。 + 注释 4 字
    assert tree_count.count_chars("一二三\n") == 3
    assert tree_count.count_chars("一二三，。", "cjk_no_punct") == 3
    assert tree_count.count_chars("一二三，。") == 5
    assert tree_count.count_chars("one two three", "words") == 3
    assert tree_count.count_chars("a\n<!-- x -->\nb") == 2
    with pytest.raises(ValueError):
        tree_count.count_chars("x", "bogus")
