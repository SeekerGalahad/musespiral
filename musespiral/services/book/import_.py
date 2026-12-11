"""书稿导入（01 §2.7）：文章 / TXT / 创作工坊小说会话 → `<slug>.book/`。

批量写在**临时目录**装配（`<root>/.book-import-<ts>-<n>/`），成功后整体
rename 进位——失败/取消不留半本书（01 §2.7 原子性承诺）。三来源：

  - articles：一篇文章一篇章（原文不动，复制正文）；
  - txt：复用 core/localbook/chapters.py 的四族章节正则 + split_fixed 兜底
    （未识别结构按 5000 字切块并如实标注）；
  - compose：读 `<slug>.compose` 会话详情（draft 块 + novel_summary），
    按 core/composition/novel.split_chapters 的既有切分落为章节；原会话保留不动。

单篇文章来源同步装配；其余走 job `book_import`（可取消：逐章检查点）。
"""
from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ...core.localbook.chapters import parse_chapters, split_fixed
from ...core.tree.model import NodeMeta, TreeDoc
from .store import (
    BookError,
    BookExistsError,
    _slug_lock,
    serialize_node_text,
    write_book_skeleton,
)

__all__ = [
    "BOOK_IMPORT_KIND",
    "ImportCanceled",
    "ImportSource",
    "import_now",
    "normalize_source",
    "submit_import",
]

BOOK_IMPORT_KIND = "book_import"
_TMP_PREFIX = ".book-import-"


class ImportCanceled(Exception):
    """协作式取消检查点命中（job 标 cancelled 由 runner 闭包转译）。"""


@dataclass(frozen=True)
class ImportSource:
    """归一后的导入来源。"""

    type: str  # articles | txt | compose
    paths: tuple[str, ...] = ()  # articles/txt：root 内相对路径
    session: str = ""  # compose：会话 slug
    chunk_chars: int = 5000  # txt 未识别结构时的定长块


def normalize_source(data: Any) -> ImportSource:
    """POST 体 source 字段 → ImportSource（形状不合法 BookError）。"""
    if not isinstance(data, dict):
        raise BookError("缺少必填字段 source（导入来源对象）")
    kind = str(data.get("type") or "").strip()
    if kind == "articles":
        paths = data.get("paths")
        if not isinstance(paths, list) or not paths or not all(isinstance(p, str) and p.strip() for p in paths):
            raise BookError("source.type=articles 需要非空 paths（root 内相对路径数组）")
        return ImportSource(type=kind, paths=tuple(str(p).strip() for p in paths))
    if kind == "txt":
        path = data.get("path")
        if not isinstance(path, str) or not path.strip():
            raise BookError("source.type=txt 需要非空 path（root 内相对路径）")
        chunk = data.get("chunk_chars", 5000)
        if isinstance(chunk, bool) or not isinstance(chunk, int) or chunk < 500:
            raise BookError("source.chunk_chars 必须是 ≥500 的整数")
        return ImportSource(type=kind, paths=(path.strip(),), chunk_chars=chunk)
    if kind == "compose":
        session = data.get("session")
        if not isinstance(session, str) or not session.strip():
            raise BookError("source.type=compose 需要非空 session（创作台会话 slug）")
        return ImportSource(type=kind, session=session.strip())
    raise BookError(f"source.type 必须是 articles/txt/compose 之一: {kind!r}")


def _resolve_inside(root: Path, rel: str) -> Path:
    """root 内相对路径 → 绝对路径（越界/绝对/NUL BookError）。"""
    raw = (rel or "").strip()
    if not raw or "\x00" in raw:
        raise BookError(f"非法路径: {rel!r}")
    if Path(raw).is_absolute() or raw.startswith("~"):
        raise BookError(f"只接受 root 内相对路径: {raw!r}")
    if any(part in ("..", ".") for part in Path(raw).parts):
        raise BookError(f"路径不得含 .. / . 段: {raw!r}")
    resolved = (root / raw).resolve()
    try:
        resolved.relative_to(root)
    except ValueError:
        raise BookError(f"路径越界（必须仍在工作目录内）: {raw!r}") from None
    return resolved


def _chapters_from_source(
    root: Path, source: ImportSource
) -> tuple[list[tuple[str, str]], str]:
    """来源 → ([(标题, 正文)], structure)：structure=chapters|fixed|articles|compose。"""
    chapters: list[tuple[str, str]] = []
    if source.type == "articles":
        import frontmatter

        for rel in source.paths:
            path = _resolve_inside(root, rel)
            if not path.is_file():
                raise BookError(f"文章不存在: {rel}")
            post = frontmatter.load(path)
            title = str(post.metadata.get("title") or "").strip() or path.stem
            chapters.append((title, post.content))
        return chapters, "articles"
    if source.type == "txt":
        from ...core.localbook.charset import detect_bytes

        path = _resolve_inside(root, source.paths[0])
        if not path.is_file():
            raise BookError(f"TXT 文件不存在: {source.paths[0]}")
        raw = path.read_bytes()
        info = detect_bytes(raw)
        text = raw.decode(info["charset"], errors="replace")
        found = parse_chapters(text)
        if found:
            for ch in found:
                chapters.append((ch["title"], text[ch["start"] : ch["end"]]))
            return chapters, "chapters"
        for block in split_fixed(text, chars_per_block=source.chunk_chars):
            chapters.append((block["title"], text[block["start"] : block["end"]]))
        return chapters, "fixed"
    # compose
    from ...services.compose import store as compose_store
    from ...core.composition.blocks import Block
    from ...core.composition.novel import split_chapters

    try:
        detail = compose_store.session_detail(source.session, root)
    except Exception as exc:  # ComposeError 等——导入面向下兼容的可读失败
        raise BookError(f"创作台会话读取失败: {source.session}（{exc}）") from None
    blocks = tuple(Block.from_dict(b) for b in detail.get("draft") or [])
    for i, ch in enumerate(split_chapters(blocks), start=1):
        title = ch.title or f"第{i}章"
        body = "\n\n".join(b.text for b in ch.blocks)
        chapters.append((title, body))
    return chapters, "compose"


def import_now(
    root: str | Path,
    slug: str,
    title: str,
    source: ImportSource,
    *,
    is_cancelled: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """同步导入（单篇文章来源 / 测试路径）：临时装配 → 整体 rename。

    title 缺省时由来源推断（首篇标题 / TXT 文件名 / 会话 slug，01 §2.7）。
    """
    return _import_locked(root, slug, title, source, is_cancelled)


def submit_import(runner: Any, root: str | Path, payload: dict[str, Any]) -> dict[str, Any]:
    """提交导入 job（kind=book_import）→ {job_id}。

    构造期校验（slug/space 占用/来源形状）在 submit 之前——校验不通过零 job
    零落盘（book_fetch 同判例）。
    """
    slug = str(payload.get("slug") or "").strip()
    title = str(payload.get("title") or "").strip()
    source = normalize_source(payload.get("source"))
    if not title:
        title = _default_title(root, source)
    _check_slug_free(root, slug)
    params: dict[str, Any] = {"slug": slug, "title": title, "source": payload.get("source")}

    def _run(job_id: str) -> dict[str, Any]:
        try:
            return _import_locked(
                root,
                slug,
                title,
                source,
                (lambda: runner.is_cancelled(job_id)),
            )
        except ImportCanceled:
            # 丢弃式取消（01 §2.7：失败不留半本书）——临时目录已清，job done 带 cancelled
            return {"ok": False, "cancelled": True, "slug": slug, "chapters": 0}

    job_id = runner.submit(BOOK_IMPORT_KIND, params, _run)
    return {"job_id": job_id}


def _default_title(root: Path, source: ImportSource) -> str:
    """title 缺省：首篇标题 / TXT 文件名 / 会话标题。"""
    if source.type == "articles" and source.paths:
        import frontmatter

        try:
            post = frontmatter.load(_resolve_inside(root, source.paths[0]))
            t = str(post.metadata.get("title") or "").strip()
            if t:
                return t
        except BookError:
            raise
        except Exception:
            pass
        return Path(source.paths[0]).stem
    if source.type == "txt":
        return Path(source.paths[0]).stem
    return source.session


def _check_slug_free(root: Path, slug: str) -> None:
    from ...infra.storage.tree_fs import SLUG_RE, book_dir

    if not SLUG_RE.fullmatch(slug or ""):
        raise BookError(f"非法书稿 slug: {slug!r}")
    if book_dir(root, slug).exists():
        raise BookExistsError(f"同名书稿已存在: {slug}")


def _import_locked(
    root: str | Path,
    slug: str,
    title: str,
    source: ImportSource,
    is_cancelled: Callable[[], bool] | None,
) -> dict[str, Any]:
    """装配全程持书锁（与该 slug 的其他写路径互斥——rename 进位原子）。"""
    from ...core.tree.numbering import compute_numbers
    from ...infra.storage.tree_fs import SLUG_RE

    base = Path(root).expanduser().resolve()
    if not SLUG_RE.fullmatch(slug or ""):
        raise BookError(f"非法书稿 slug: {slug!r}")
    if not title.strip():
        title = _default_title(base, source)
    if not title.strip():
        raise BookError("缺少书名 title（且来源无法推断默认标题）")
    _check_slug_free(base, slug)
    with _slug_lock(slug):
        chapters, structure = _chapters_from_source(base, source)
        if is_cancelled is not None and is_cancelled():
            raise ImportCanceled("导入已取消（装配开始前）")
        if not chapters:
            raise BookError("来源没有可导入的章内容")
        tmp = Path(tempfile.mkdtemp(prefix=_TMP_PREFIX, dir=base))
        book_dir_final = base / f"{slug}.book"
        try:
            nodes_dir = tmp / "nodes"
            nodes_dir.mkdir()
            metas: list[NodeMeta] = []
            seq = 1
            for ch_title, ch_body in chapters:
                if is_cancelled is not None and is_cancelled():
                    raise ImportCanceled("导入已取消（章节装配中）")
                node_id = f"n{seq:06d}"
                meta = NodeMeta(id=node_id, kind="chapter", title=ch_title, status="drafting")
                (nodes_dir / f"{node_id}.md").write_text(
                    serialize_node_text(meta, None, ch_body), encoding="utf-8"
                )
                metas.append(meta)
                seq += 1
            doc = TreeDoc(nodes=tuple(metas))
            book = {
                "schema_version": 1,
                "slug": slug,
                "title": title.strip(),
                "kind": "novel",
                "lang": "zh",
                "next_seq": seq,
                "targets": {},
                "labels_def": [],
                "status_flow": ["outline", "drafting", "revising", "locked"],
                "compile_profiles": {},
                "fiction": {},
                "imported": {"structure": structure, "chapters": len(chapters)},
            }
            write_book_skeleton(tmp, book, doc, compute_numbers(doc))
            if is_cancelled is not None and is_cancelled():
                raise ImportCanceled("导入已取消（骨架落盘后）")
            # 整体 rename 进位（同目录 rename 原子；目标已在锁内复查不存在）
            if book_dir_final.exists():
                raise BookExistsError(f"同名书稿已存在: {slug}")
            tmp.rename(book_dir_final)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        import json

        stats = json.loads((book_dir_final / "state" / "stats.json").read_text(encoding="utf-8"))
        return {
            "slug": slug,
            "chapters": len(chapters),
            "structure": structure,
            "total_chars": int(stats.get("total_chars") or 0),
        }
