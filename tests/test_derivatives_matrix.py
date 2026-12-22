"""Phase 5B · Slice B1 (HR-02) 多模态衍生品矩阵与内容指纹新鲜度测试。"""
from __future__ import annotations

import json
import os
from pathlib import Path

from musespiral.core.content.parser import article_body_sha256, parse_article
from musespiral.studio.derivatives_scan import scan_derivatives


def _write_article(tmp_path: Path, body: str) -> Path:
    art = tmp_path / "demo.md"
    art.write_text(f"---\ntitle: 测试文章\n---\n\n{body}\n", encoding="utf-8")
    return art


def test_article_body_sha256_deterministic_and_sensitive():
    h1 = article_body_sha256("第一段内容\n\n第二段内容")
    h2 = article_body_sha256("第一段内容\n\n第二段内容")
    h3 = article_body_sha256("第一段内容（已修改）\n\n第二段内容")
    assert len(h1) == 16
    assert h1 == h2
    assert h1 != h3


def test_scan_derivatives_all_none(tmp_path: Path):
    art = _write_article(tmp_path, "正文内容")
    res = scan_derivatives(tmp_path, art)
    assert set(res.keys()) == {"essay", "xhs", "podcast", "video", "pack"}
    for key in ("essay", "xhs", "podcast", "video", "pack"):
        assert res[key]["status"] == "none"


def test_scan_derivatives_synced_then_stale_on_body_edit(tmp_path: Path):
    body_v1 = "这是原始正文，包含完整论点。"
    art = _write_article(tmp_path, body_v1)
    sha_v1 = article_body_sha256(parse_article(art).raw_body)

    # 1. essay with matching meta sha256
    essay = tmp_path / "demo.essay.html"
    essay.write_text(
        f'<!doctype html><html><head><meta name="ms-source-sha256" content="{sha_v1}"></head><body>ok</body></html>',
        encoding="utf-8",
    )

    # 2. xhs deck with matching source_sha256
    xhs_dir = tmp_path / "demo.xhs_deck"
    (xhs_dir / "slides").mkdir(parents=True)
    (xhs_dir / "slides" / "01.png").write_bytes(b"png")
    (xhs_dir / "slides" / "02.png").write_bytes(b"png")
    (xhs_dir / "deck.json").write_text(
        json.dumps({"source_sha256": sha_v1, "slides": [{}, {}]}),
        encoding="utf-8",
    )

    # 3. podcast with matching source_sha256
    pod_dir = tmp_path / "demo.podcast"
    pod_dir.mkdir()
    (pod_dir / "podcast.mp3").write_bytes(b"mp3")
    (pod_dir / "script.json").write_text(
        json.dumps({"source_sha256": sha_v1, "duration_s": 95.2}),
        encoding="utf-8",
    )

    # 4. video with matching source_sha256
    vid_dir = tmp_path / "demo.video"
    vid_dir.mkdir()
    (vid_dir / "demo.mp4").write_bytes(b"mp4")
    (vid_dir / "storyboard.json").write_text(
        json.dumps({"source_sha256": sha_v1, "total_duration_s": 42.5}),
        encoding="utf-8",
    )

    # 5. pack (zhihu) newer than article
    pack_dir = tmp_path / "demo.zhihu.pack"
    pack_dir.mkdir()
    payload = pack_dir / "payload.md"
    payload.write_text("知乎包正文", encoding="utf-8")
    now = art.stat().st_mtime + 10.0
    os.utime(payload, (now, now))

    synced = scan_derivatives(tmp_path, art)
    assert synced["essay"]["status"] == "synced"
    assert synced["xhs"]["status"] == "synced"
    assert synced["xhs"]["slides_n"] == 2
    assert synced["podcast"]["status"] == "synced"
    assert synced["podcast"]["duration_s"] == 95.2
    assert synced["video"]["status"] == "synced"
    assert synced["video"]["duration_s"] == 42.5
    assert synced["pack"]["status"] == "synced"
    assert "zhihu" in synced["pack"]["platforms"]

    # Modify article body and bump mtime → all 5 become stale
    art = _write_article(tmp_path, "这是修改后的正文，内容发生了变化。")
    later = now + 20.0
    os.utime(art, (later, later))

    stale = scan_derivatives(tmp_path, art)
    for key in ("essay", "xhs", "podcast", "video", "pack"):
        assert stale[key]["status"] == "stale", f"{key} should be stale after body edit"
