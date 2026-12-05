"""书稿导入测试（Tier C C0，正典=TierC-01 §2.7）。

三来源（articles / txt / compose）+ 原子性（失败不留半本书）+ job 路径。
工作区与 MUSESPIRAL_HOME 全部 tmp_path 隔离；零出网零计费。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from musespiral.jobs.runner import JobRunner
from musespiral.services.book import import_ as book_import
from musespiral.services.book import store


@pytest.fixture()
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    return tmp_path


def _write_articles(root: Path, count: int = 2) -> list[str]:
    rels = []
    for i in range(1, count + 1):
        rel = f"第{i}篇.md"
        (root / rel).write_text(
            f"---\ntitle: 第{i}篇 标题\n---\n\n第{i}篇的正文内容。\n",
            encoding="utf-8",
        )
        rels.append(rel)
    return rels


# ── 来源归一 ─────────────────────────────────────────────────────


def test_normalize_source_rejects_bad_shapes() -> None:
    with pytest.raises(book_import.BookError):
        book_import.normalize_source({"type": "bogus"})
    with pytest.raises(book_import.BookError):
        book_import.normalize_source({"type": "articles", "paths": []})
    with pytest.raises(book_import.BookError):
        book_import.normalize_source({"type": "txt"})
    with pytest.raises(book_import.BookError):
        book_import.normalize_source({"type": "compose", "session": ""})
    with pytest.raises(book_import.BookError):
        book_import.normalize_source("not-a-dict")


# ── articles 来源 ────────────────────────────────────────────────


def test_import_articles_copies_chapters(root: Path) -> None:
    rels = _write_articles(root)
    src = book_import.normalize_source({"type": "articles", "paths": rels})
    out = book_import.import_now(root, "fromarts", "合集", src)
    assert out["chapters"] == 2 and out["structure"] == "articles"
    book_dir = root / "fromarts.book"
    assert (book_dir / "book.yaml").is_file()
    # 原文不动：源文章仍在且内容一致
    assert (root / rels[0]).read_text(encoding="utf-8").endswith("第1篇的正文内容。\n")
    # 章正文 = 复制的文章正文（身份头剥后）
    body = store.split_node_text(
        (book_dir / "nodes" / "n000001.md").read_text(encoding="utf-8")
    )[1]
    assert body.strip().startswith("第1篇的正文内容")
    view = store.load_book(root, "fromarts")
    assert view.book["title"] == "合集"
    assert [c.title for c in view.doc.nodes] == ["第1篇 标题", "第2篇 标题"]


def test_import_single_article_default_title_from_article(root: Path) -> None:
    (rels,) = _write_articles(root, 1)
    src = book_import.normalize_source({"type": "articles", "paths": [rels]})
    out = book_import.import_now(root, "one", "", src)  # title 空 → 取首篇标题
    assert out["chapters"] == 1
    assert store.load_book(root, "one").book["title"] == "第1篇 标题"


# ── txt 来源 ─────────────────────────────────────────────────────


def test_import_txt_recognized_chapters(root: Path) -> None:
    (root / "novel.txt").write_bytes(
        "第一章 开端\n内容A。\n第二章 转折\n内容B。\n第三章 结局\n内容C。\n第四章 尾声\n内容D。\n".encode(
            "utf-8"
        )
    )
    src = book_import.normalize_source({"type": "txt", "path": "novel.txt"})
    out = book_import.import_now(root, "txtbook", "TXT书", src)
    assert out["structure"] == "chapters" and out["chapters"] == 4
    view = store.load_book(root, "txtbook")
    assert view.doc.nodes[0].title.startswith("第一章")
    body = store.split_node_text(
        (root / "txtbook.book" / "nodes" / "n000001.md").read_text(encoding="utf-8")
    )[1]
    assert body.startswith("内容A")  # 标题行不进正文（parse_chapters D2 语义）


def test_import_txt_unrecognized_falls_back_to_fixed_blocks(root: Path) -> None:
    (root / "plain.txt").write_text("一" * 1200, encoding="utf-8")
    src = book_import.normalize_source({"type": "txt", "path": "plain.txt", "chunk_chars": 500})
    out = book_import.import_now(root, "fixedbook", "无结构", src)
    assert out["structure"] == "fixed"
    assert out["chapters"] == 3  # 1200 字 / 500 → 3 块（残文成块）
    assert store.load_book(root, "fixedbook").book["imported"]["structure"] == "fixed"


# ── compose 来源 ─────────────────────────────────────────────────


def test_import_from_compose_session(root: Path) -> None:
    from musespiral.services.compose import store as compose_store

    compose_store.new_session("novel1", "工坊小说", root, kind="novel")
    draft = root / "novel1.compose" / "draft.md"
    draft.write_text(
        "# 第一章 雨夜\n工坊写的第一段。\n\n# 第二章 天明\n工坊写的第二段。\n",
        encoding="utf-8",
    )
    src = book_import.normalize_source({"type": "compose", "session": "novel1"})
    out = book_import.import_now(root, "upgraded", "升级书", src)
    assert out["structure"] == "compose" and out["chapters"] == 2
    view = store.load_book(root, "upgraded")
    assert [c.title for c in view.doc.nodes] == ["第一章 雨夜", "第二章 天明"]
    # 原会话保留不动
    assert (root / "novel1.compose" / "session.json").is_file()


# ── 原子性与冲突 ─────────────────────────────────────────────────


def test_failed_import_leaves_no_book_and_no_tmp(root: Path) -> None:
    _write_articles(root, 1)
    src = book_import.normalize_source({"type": "articles", "paths": ["missing.md"]})
    with pytest.raises(book_import.BookError):
        book_import.import_now(root, "half", "半本", src)
    assert not (root / "half.book").exists()
    assert not [p for p in root.iterdir() if p.name.startswith(".book-import")]


def test_import_slug_conflict_rejected(root: Path) -> None:
    rels = _write_articles(root, 1)
    src = book_import.normalize_source({"type": "articles", "paths": rels})
    book_import.import_now(root, "dupe", "第一本", src)
    with pytest.raises(book_import.BookError):
        book_import.import_now(root, "dupe", "第二本", src)


# ── 取消检查点（丢弃式：不留半本书）───────────────────────────────


def test_cancel_checkpoint_discards_assembly(root: Path) -> None:
    rels = _write_articles(root, 3)
    src = book_import.normalize_source({"type": "articles", "paths": rels})
    with pytest.raises(book_import.ImportCanceled):
        book_import.import_now(
            root, "cancelled", "取消书", src, is_cancelled=lambda: True
        )
    assert not (root / "cancelled.book").exists()
    assert not [p for p in root.iterdir() if p.name.startswith(".book-import")]


# ── job 路径（kind=book_import，KINDS 锁的具名消费方）──────────────


class _StubRunner:
    """submit 只记录不执行（构造期校验路径用）。"""

    def __init__(self) -> None:
        self.submitted: list[tuple[str, dict, object]] = []

    def submit(self, kind: str, params: dict, fn):  # type: ignore[no-untyped-def]
        self.submitted.append((kind, params, fn))
        return "job-x"


def test_submit_import_validates_before_job(root: Path) -> None:
    runner = _StubRunner()
    payload = {"slug": "j", "title": "T", "source": {"type": "articles", "paths": []}}
    with pytest.raises(book_import.BookError):
        book_import.submit_import(runner, root, payload)  # 校验失败零 job
    assert runner.submitted == []
    rels = _write_articles(root, 2)
    payload = {
        "slug": "j",
        "title": "T",
        "source": {"type": "articles", "paths": rels},
    }
    out = book_import.submit_import(runner, root, payload)
    assert out["job_id"] == "job-x"
    kind, params, _fn = runner.submitted[0]
    assert kind == "book_import"
    assert params["slug"] == "j" and params["source"]["paths"] == list(rels)
    from musespiral.jobs.store import KINDS

    assert "book_import" in KINDS


def test_submit_import_runs_via_job_runner(root: Path) -> None:
    rels = _write_articles(root, 3)
    runner = JobRunner()
    try:
        payload = {
            "slug": "jobbook",
            "title": "任务书",
            "source": {"type": "articles", "paths": rels},
        }
        job_id = book_import.submit_import(runner, root, payload)["job_id"]
        deadline = time.monotonic() + 10
        job = None
        while time.monotonic() < deadline:
            job = runner.get(job_id)
            if job and job.get("status") in ("done", "failed"):
                break
            time.sleep(0.05)
        assert job is not None and job["status"] == "done", job
        assert job["result"]["chapters"] == 3
        assert (root / "jobbook.book" / "book.yaml").is_file()
        log = Path(__import__("os").environ["MUSESPIRAL_HOME"]) / "jobs.jsonl"
        rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        assert any(r["kind"] == "book_import" and r["status"] == "done" for r in rows)
    finally:
        runner.shutdown(wait=True)
