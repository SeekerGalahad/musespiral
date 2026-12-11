"""D1-M0：没有创作工坊会话时不编造人机占比。"""

from musespiral.core.quality.provenance_report import (
    compute_article_provenance,
    compute_book_provenance,
    render_disclosure_footnote,
)

_SLOP = {"score": 12, "grade": "CLEAN", "threshold": 35}
_CITE = {"total_tokens": 4, "resolved_count": 3, "broken_count": 1, "unique_sources": 2}


def test_version_only_article_hides_human_ratio():
    report = compute_article_provenance(
        body_text="手写正文",
        compose_blocks=None,
        compose_decisions=None,
        version_count=2,
        citations_payload=_CITE,
        slop_report=_SLOP,
    )
    assert report["evidence_level"] == "version_only"
    assert report["block_breakdown"] is None
    assert report["human_ratio"] is None
    note = render_disclosure_footnote(report)
    assert "无人机" not in note
    assert "人机占比" not in note
    assert "%" not in note.split("引用")[0]


def test_block_tracked_ratios_sum_to_100():
    report = compute_article_provenance(
        body_text="全文",
        compose_blocks=[
            {"id": "h", "origin": "human", "text": "手工" * 5},
            {"id": "a", "origin": "ai", "text": "模型" * 5},
            {"id": "s", "origin": "source_ref", "text": "资料"},
        ],
        compose_decisions=[
            {"block_id": "h", "action": "keep"},
            {"block_id": "a", "action": "adopt_edited"},
        ],
        version_count=1,
        citations_payload=_CITE,
        slop_report=_SLOP,
    )
    ratios = [
        report["block_breakdown"]["human_ratio"],
        report["block_breakdown"]["edited_ratio"],
        report["block_breakdown"]["ai_kept_ratio"],
        report["block_breakdown"]["source_ref_ratio"],
    ]
    assert report["evidence_level"] == "block_tracked"
    assert round(sum(ratios), 1) == 100.0
    book = compute_book_provenance(
        book_title="试",
        chapters=[
            {"final_chars": 10, "candidate_chars": 4, "adopted_chars": 3, "pov_guarded": True},
            {"final_chars": 8, "candidate_chars": 0, "adopted_chars": 0, "pov_guarded": False},
        ],
    )
    assert book["chapters_with_candidates"] == 1
    assert book["pov_guarded_chapters"] == 1


def test_adopt_edited_counts_toward_human_ratio_with_edited_length():
    report = compute_article_provenance(
        body_text="改写后的长内容" * 10,
        compose_blocks=[
            {"id": "a1", "origin": "ai", "text": "短"},
            {"id": "a2", "origin": "ai", "text": "保留" * 5},
        ],
        compose_decisions=[
            {"block_id": "a1", "action": "adopt_edited", "text": "人工重写后的文字" * 5},
            {"block_id": "a2", "action": "keep"},
        ],
        version_count=1,
        citations_payload=_CITE,
        slop_report=_SLOP,
    )
    bd = report["block_breakdown"]
    assert bd["edited"] == len("人工重写后的文字" * 5)
    assert bd["ai_kept"] == len("保留" * 5)
    assert report["human_ratio"] == round(bd["human_ratio"] + bd["edited_ratio"], 1)
    assert report["human_ratio"] == 80.0

    all_edited = compute_article_provenance(
        body_text="全改",
        compose_blocks=[{"id": "a1", "origin": "ai", "text": "原稿"}],
        compose_decisions=[{"block_id": "a1", "action": "adopt_edited", "text": "作者彻底改写"}],
        version_count=1,
        citations_payload=_CITE,
        slop_report=_SLOP,
    )
    assert all_edited["human_ratio"] == 100.0
