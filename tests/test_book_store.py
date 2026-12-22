"""书稿存储服务测试（Tier C C0，验收=TierC-01 §5.2 #4 #5 + 存储行为面）。

工作区全部用 pytest tmp_path 隔离，绝不写真实工作目录。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from musespiral.core.tree import NodeMeta, ops
from musespiral.services.article_apply import ConflictError, body_sha256
from musespiral.services.book import snapshots as book_snapshots
from musespiral.services.book import store


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    return tmp_path


@pytest.fixture()
def book(root: Path) -> str:
    """卷 + 两章的最小书（返回 slug）。"""
    store.create_book(root, "demo", "演示书")
    vol = store.create_node(root, "demo", None, NodeMeta(id="", kind="volume", title="第一卷"))
    store.create_node(root, "demo", vol["node_id"], NodeMeta(id="", title="第一章"))
    store.create_node(root, "demo", vol["node_id"], NodeMeta(id="", title="第二章"))
    return "demo"


def _pool(root: Path, slug: str, node_id: str) -> list[str]:
    return [e["name"] for e in book_snapshots.list_snapshots(root, slug, node_id)]


# ── 验收 #4：save_node 乐观锁 ────────────────────────────────────


def test_save_node_conflict_leaves_disk_untouched(root: Path, book: str) -> None:
    node_id = "n000002"
    sha0 = store.load_node(root, book, node_id).sha256  # 空正文
    path = root / "demo.book" / "nodes" / f"{node_id}.md"
    store.save_node(root, book, node_id, "版本A\n", sha0)
    sha_a = store.load_node(root, book, node_id).sha256
    store.save_node(root, book, node_id, "版本B\n", sha_a)
    before = path.read_bytes()  # 磁盘现为版本B
    with pytest.raises(ConflictError):
        store.save_node(root, book, node_id, "过期保存", sha_a)  # base 是版本A 的
    assert path.read_bytes() == before  # 磁盘未变
    nv = store.load_node(root, book, node_id)
    out = store.save_node(root, book, node_id, "新正文\n", nv.sha256)
    assert out["sha256"] == body_sha256("新正文\n")
    assert store.split_node_text(path.read_text(encoding="utf-8"))[1] == "新正文\n"


# ── 验收 #5：tree.yaml 丢失 → 身份头重建 ─────────────────────────


def test_load_book_rebuilds_from_headers(root: Path, book: str) -> None:
    (root / "demo.book" / "tree.yaml").unlink()
    view = store.load_book(root, book)
    assert view.recovered == "headers"
    assert [n.id for n in view.doc.nodes] == ["n000001"]
    chapters = list(view.doc.nodes[0].children)
    assert [c.id for c in chapters] == ["n000002", "n000003"]
    assert [c.title for c in chapters] == ["第一章", "第二章"]


def test_load_book_recovers_from_tree_bak(root: Path, book: str) -> None:
    tree_file = root / "demo.book" / "tree.yaml"
    assert tree_file.with_name("tree.yaml.bak").is_file()  # save_tree 留下的 bak
    tree_file.write_text("nodes: [unclosed", encoding="utf-8")  # 真·非法 YAML
    view = store.load_book(root, book)
    assert view.recovered == "tree"
    assert [c.title for c in view.doc.nodes[0].children]  # bak 版本可用（可能滞后一写）


# ── 正文读写往返与身份头 ─────────────────────────────────────────


def test_node_text_roundtrip_byte_exact(root: Path, book: str) -> None:
    node_id = "n000002"
    nv = store.load_node(root, book, node_id)
    body = "第一段。\n\n第二段有场景。\n<!-- ms:scene s01 -->\n场景正文。\n<!-- /ms:scene -->\n"
    store.save_node(root, book, node_id, body, nv.sha256)
    path = root / "demo.book" / "nodes" / f"{node_id}.md"
    assert path.read_text(encoding="utf-8").endswith(body)  # 头块 + body 原样
    nv2 = store.load_node(root, book, node_id)
    assert nv2.text == body and nv2.sha256 == body_sha256(body)


def test_identity_stale_reported_then_refreshed_on_save(root: Path, book: str) -> None:
    node_path = root / "demo.book" / "nodes" / "n000002.md"
    node_path.write_text(
        "---\nid: n000002\ntitle: 旧标题手改\nparent: n000001\n---\n正文\n",
        encoding="utf-8",
    )
    nv = store.load_node(root, book, "n000002")
    assert nv.identity_stale is True
    assert nv.meta.title == "第一章"  # 以 tree.yaml 为准
    store.save_node(root, book, "n000002", nv.text + "续\n", nv.sha256)
    assert store.load_node(root, book, "n000002").identity_stale is False
    assert "title: 第一章" in node_path.read_text(encoding="utf-8")


# ── Wave B 缺口 #34：保存正文不得静默擦除身份头里的非身份键扩展 ──────


def test_save_node_preserves_identity_head_extras(root: Path, book: str) -> None:
    """非身份键（如引文溯源的 sources）读→存→读逐字保留；身份键仍由 tree.yaml 权威。"""
    node_path = root / "demo.book" / "nodes" / "n000002.md"
    node_path.write_text(
        "---\nid: n000002\ntitle: 第一章\nparent: n000001\n"
        "sources:\n  - id: \"a1b2c3d4e5f6\"\n    title: 参考素材\n---\n正文\n",
        encoding="utf-8",
    )
    nv = store.load_node(root, book, "n000002")
    store.save_node(root, book, "n000002", nv.text + "续\n", nv.sha256)
    raw = node_path.read_text(encoding="utf-8")
    # 身份键刷新为权威值；sources 扩展原样留存（结构化 list 不 str 化）
    assert "title: 第一章" in raw
    assert "sources:" in raw
    parsed = store.split_node_text(raw)[0]
    assert "sources" in parsed  # 头块仍带该键（split 面 str 化仅用于展示）
    kept = store._node_head_extras(raw)
    assert kept["sources"][0]["id"] == "a1b2c3d4e5f6"
    assert store.load_node(root, book, "n000002").identity_stale is False


def test_save_node_without_extras_header_is_byte_identical(root: Path, book: str) -> None:
    """旧节点（头块仅 id/title/parent）读→存→读：头块逐字节不变（零回归）。"""
    node_path = root / "demo.book" / "nodes" / "n000002.md"
    nv = store.load_node(root, book, "n000002")
    header_before = node_path.read_text(encoding="utf-8").split("---\n")[1]
    store.save_node(root, book, "n000002", nv.text + "续\n", nv.sha256)
    header_after = node_path.read_text(encoding="utf-8").split("---\n")[1]
    assert header_before == header_after  # 无扩展键 → 头块逐字节不变


def test_apply_node_preserves_identity_head_extras(root: Path, book: str) -> None:
    """按 hunk 采纳（apply_node）同样保留非身份键扩展（与 save_node 同口径）。"""
    node_path = root / "demo.book" / "nodes" / "n000002.md"
    node_path.write_text(
        "---\nid: n000002\ntitle: 第一章\nparent: n000001\nsources:\n  - id: \"a1b2c3d4e5f6\"\n---\n旧句。\n",
        encoding="utf-8",
    )
    nv = store.load_node(root, book, "n000002")
    out = store.apply_node(
        root, book, "n000002",
        [{"old_start": 0, "old_end": 1, "new_lines": ["新句。"]}],
        nv.sha256,
    )
    assert out["applied"] == 1
    assert "sources:" in node_path.read_text(encoding="utf-8")
    assert store._node_head_extras(node_path.read_text(encoding="utf-8"))["sources"][0]["id"] == "a1b2c3d4e5f6"


# ── 结构操作链路（next_seq 永不复用 / ops.jsonl / ToC）────────────


def test_node_lifecycle_and_never_reused_ids(root: Path, book: str) -> None:
    ops_log = root / "demo.book" / "state" / "ops.jsonl"
    before_rows = ops_log.read_text(encoding="utf-8").splitlines()
    out = store.create_node(root, "demo", None, NodeMeta(id="", title="第三章"))
    assert out["node_id"] == "n000004" and out["next_seq"] == 5
    # 删除章（叶节点）→ 先落快照再删文件与索引
    nv = store.load_node(root, book, "n000004")
    store.save_node(root, book, "n000004", "草稿", nv.sha256)
    pool_before = len(_pool(root, book, "n000004"))
    store.delete_node(root, book, "n000004")
    assert not (root / "demo.book" / "nodes" / "n000004.md").exists()
    assert len(_pool(root, book, "n000004")) == pool_before + 1
    view = store.load_book(root, book)
    assert ops.find(view.doc, "n000004") is None
    # 删掉的 id 永不复用：再次建章拿到 n000005
    again = store.create_node(root, "demo", None, NodeMeta(id="", title="再来"))
    assert again["node_id"] == "n000005"
    # 有子节点的卷拒绝删除
    with pytest.raises(ValueError):
        store.delete_node(root, book, "n000001")
    # ops.jsonl 追加了结构操作记录
    after_rows = ops_log.read_text(encoding="utf-8").splitlines()
    assert len(after_rows) > len(before_rows)
    assert any(json.loads(r)["op"] == "node_delete" for r in after_rows)
    # ToC.md 生成物存在且含章名
    toc = (root / "demo.book" / "ToC.md").read_text(encoding="utf-8")
    assert "n000005" in toc


def test_move_node_updates_tree_only(root: Path, book: str) -> None:
    node_file = root / "demo.book" / "nodes" / "n000003.md"
    before = node_file.read_bytes()
    store.move_node(root, book, "n000003", None, 0)  # 从卷下移到根层首位
    view = store.load_book(root, book)
    assert [n.id for n in view.doc.nodes] == ["n000003", "n000001"]
    assert node_file.read_bytes() == before  # 正文文件一字节未动


def test_create_node_index_zero_inserts_first(root: Path, book: str) -> None:
    out = store.create_node(
        root, book, "n000001", NodeMeta(id="", title="插到卷首"), index=0
    )
    assert ops.find(store.load_book(root, book).doc, "n000001").children[0].id == out["node_id"]


def test_update_node_extra_merge(root: Path, book: str) -> None:
    store.update_node(root, book, "n000002", {"title": "改名章", "pov_default": "lin"})
    meta = ops.find(store.load_book(root, book).doc, "n000002")
    assert meta is not None and meta.title == "改名章"
    assert meta.extra["pov_default"] == "lin"
    store.update_node(root, book, "n000002", {"pov_default": None})  # None 删除 extra 键
    meta2 = ops.find(store.load_book(root, book).doc, "n000002")
    assert meta2 is not None and "pov_default" not in meta2.extra


# ── 快照池与回滚 ─────────────────────────────────────────────────


def test_snapshot_create_list_restore(root: Path, book: str) -> None:
    node_id = "n000002"
    nv = store.load_node(root, book, node_id)
    pool_size = len(_pool(root, book, node_id))
    store.save_node(root, book, node_id, "版本一\n", nv.sha256)  # 保存自带备份 → +1
    entry = book_snapshots.create_snapshot(root, book, node_id)  # 手动 → 再 +1
    names = _pool(root, book, node_id)
    assert len(names) == pool_size + 2 and entry["name"] in names  # 同秒 tie 不争位次
    nv2 = store.load_node(root, book, node_id)
    store.save_node(root, book, node_id, "版本二\n", nv2.sha256)
    out = book_snapshots.restore_snapshot(root, book, node_id, entry["name"])
    assert out["sha256"] == body_sha256("版本一\n")
    nv3 = store.load_node(root, book, node_id)
    assert nv3.text == "版本一\n"
    # 回滚前当前内容（版本二）自动快照 → +1；且步骤 3 的备份与手动快照同内容，
    # 同秒同名追加 -1 序号（filesystem.backup_article 同判例）→ 合计 +4
    assert len(_pool(root, book, node_id)) == pool_size + 4
    with pytest.raises((FileNotFoundError, ValueError)):
        book_snapshots.restore_snapshot(root, book, node_id, "不存在的名字.md")


# ── 缺失节点与书架清单 ───────────────────────────────────────────


def test_missing_node_file_reported_not_autopruned(root: Path, book: str) -> None:
    (root / "demo.book" / "nodes" / "n000002.md").unlink()
    view = store.load_book(root, book)
    assert any(i.code == "MISSING_NODE" and i.node_id == "n000002" for i in view.issues)
    assert ops.find(view.doc, "n000002") is not None  # 不自动删索引


def test_list_books_shape(root: Path, book: str) -> None:
    nv = store.load_node(root, book, "n000002")
    store.save_node(root, book, "n000002", "若干字", nv.sha256)
    books = store.list_books(root)
    assert len(books) == 1
    row = books[0]
    assert row["slug"] == "demo"
    assert row["title"] == "演示书"
    assert row["chapters"] == 2
    assert row["chars"] > 0
    assert row["last_node_id"] == "n000002"
    assert row["progress"] == 0.0  # 未设 targets.total_chars


def test_book_not_found_semantics(root: Path) -> None:
    with pytest.raises(store.BookNotFoundError):
        store.load_book(root, "ghost")
    store.create_book(root, "real", "真书")
    with pytest.raises(store.BookNotFoundError):
        store.load_node(root, "real", "n000001")
    with pytest.raises(store.BookNotFoundError):
        store.load_node(root, "real", "bad-id")
    with pytest.raises(store.BookError):
        store.create_book(root, "real", "重名")
