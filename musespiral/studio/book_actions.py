"""Studio 书籍域端点。

两个域共用本文件（路由前缀 /api/book* 相邻但不相交）：

  A. 书源域（R3 接驳 + R3.5 提炼，2026-11-18）——契约 §3.10 五条
  （GET +4 / POST +2；路由面双锁见 tests/test_architecture.py 与
  tests/test_book_studio.py）：

  - POST /api/book/search          {confirm, key, scope?, page?} → job book_search
                                    （submit 前引擎探活：缺席 200 {ok:false} 灰灯语义）
  - POST /api/materials/from-chapters {confirm, sourceUrl, bookUrl, book, chapters,
                                    digest?} → job book_fetch（**提交零落盘**——
                                    正文/缓存/素材全部由 job 运行期写）
  - GET  /api/book/original        ?ref=&full?：章节缓存原文（三道门：book_cache
                                    内边界 + .txt 白名单 + 50k 折叠两段）
  - GET  /api/book/info            ?sourceUrl=&bookUrl=：引擎详情代理（同步）
  - GET  /api/book/toc             ?sourceUrl=&bookUrl=：引擎目录代理（同步）
  - GET  /api/book/chapter         ?sourceUrl=&bookUrl=&chapterUrl=：单章正文代理
                                    （2026-11-24 源中枢重设计批：阅读面板
                                    「未入库先读章」——**零落盘**，要入库走
                                    from-chapters；正文截断 CHAPTER_CAP）

  B. 书稿树域（Tier C C0，2026-12-04）——契约 §3.29（GET /api/books、
  /api/book、/api/book/node、/api/book/snapshots；POST create/update/import/
  node/{create,update,move,delete,save,apply}/snapshot/{create,restore} 共 11 条；
  finalize/compile/beats/expand/reopen 等路由随 C1/C3/C4 落位）。设计正典=
  《musespiral-TierC-01-书稿树与写作台-功能与后端设计-2026-12-04》§二；
  handler 全部薄壳：形状校验/confirm 闸/调 services/book/包响应。

confirm 闸门由 server.py 全局收口；形状校验 400 在本层，业务可读错误
200 {ok:false}（引擎缺席/提交校验失败——错误双层语义 §1.3）。
"""
from __future__ import annotations

import re
from typing import Any

from ..core.tree import NodeMeta
from ..infra.bookengine import BookEngineUnavailable
from ..infra.storage.tree_fs import SLUG_RE
from ..services import book_fetch_service
from ..services.article_apply import ConflictError
from ..services.book import snapshots as book_snapshots
from ..services.book import store as book_store
from ..services.book.import_ import (
    BookError as BookImportError,
    normalize_source as _book_import_normalize,
)
from .security import (
    _HttpError,
    _StudioContext,
    _error_payload,
    _query_str,
    _require_confirm,
    _sanitize_error,
)

# 节点 id 形态（n + 6 位十进制；与 infra.storage.tree_fs.NODE_ID_RE 同则）
_NODE_ID_RE = re.compile(r"^n\d{6}$")

# 原文折叠阈值（R3.5 正典 §4.1：>50k 字符折叠为「前 20k 字 + 展开全部」两段）
ORIG_FOLD_CHARS = 50_000
ORIG_HEAD_CHARS = 20_000
# 单文件读入上限（引擎侧有抓取上限，这里是防御面——异常大文件不整体进内存）
ORIG_READ_CAP = 2_000_000
# 读章正文上限（2026-11-24）：超长章节截断，防撑爆前端渲染
CHAPTER_CAP = 200_000


def _runner():
    """借用 Studio 共享 runner（actions._runner：首取即孤儿恢复）。"""
    from .actions import _runner as studio_runner

    return studio_runner()


# ── POST 面 ──────────────────────────────────────────────────────


def _action_book_search(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/search：聚合搜索 → job book_search（引擎代理）。"""
    key = data.get("key")
    if not isinstance(key, str) or not key.strip():
        raise _HttpError(400, "缺少必填字段 key（搜索关键词）")
    page = data.get("page", 1)
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise _HttpError(400, "page 必须是 ≥1 的整数")
    scope = data.get("scope", "all")
    if not isinstance(scope, (str, list)):
        raise _HttpError(400, "scope 必须是字符串或字符串数组（缺省 all）")
    mode = data.get("mode", "parallel")
    if mode not in ("parallel", "serial"):
        raise _HttpError(400, "mode 必须是 parallel 或 serial（缺省 parallel）")
    try:
        out = book_fetch_service.submit_search(_runner(), key, sources=scope, page=page, mode=mode)
    except book_fetch_service.BookFetchError as exc:
        raise _HttpError(400, str(exc)) from None
    except BookEngineUnavailable as exc:
        return _error_payload(exc, ctx.root)  # 灰灯语义：absent 是业务拒绝非 400
    return {"ok": True, "job_id": out["job_id"]}


def _action_book_export_txt(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/export_txt：网络书整本导出 UTF-8 TXT + 可选自动注册本地书架 → job book_export_txt。"""
    source_url = data.get("sourceUrl")
    if not isinstance(source_url, str) or not source_url.strip():
        raise _HttpError(400, "缺少必填字段 sourceUrl（书源地址）")
    book_url = data.get("bookUrl")
    if not isinstance(book_url, str) or not book_url.strip():
        raise _HttpError(400, "缺少必填字段 bookUrl（书籍详情页地址）")
    book = data.get("book")
    if not isinstance(book, dict):
        raise _HttpError(400, "缺少必填字段 book（含 name/author）")
    chapters = data.get("chapters")
    if chapters is not None and not isinstance(chapters, list):
        raise _HttpError(400, "chapters 必须是章节数组或省略")
    register_local = data.get("register_local", True)
    if not isinstance(register_local, bool):
        raise _HttpError(400, "register_local 必须是布尔值")
    try:
        out = book_fetch_service.submit_export_txt(
            _runner(),
            source_url,
            book_url,
            book,
            chapters,
            register_local=register_local,
        )
    except book_fetch_service.BookFetchError as exc:
        raise _HttpError(400, str(exc)) from None
    except BookEngineUnavailable as exc:
        return _error_payload(exc, ctx.root)
    return {"ok": True, "job_id": out["job_id"]}


def _action_from_chapters(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/materials/from-chapters：选章入素材库 → job book_fetch。

    「入素材库」这一人工动作=决策点（设计 §三裁定）；端点闸即 confirm——
    **提交期零落盘**（preview 零落盘纪律：materials/book_cache 全部由 job 写）。
    支持可选 ``mode="chapters"|"bundle"``（缺省 ``"chapters"``）。
    """
    source_url = data.get("sourceUrl")
    if not isinstance(source_url, str) or not source_url.strip():
        raise _HttpError(400, "缺少必填字段 sourceUrl（书源地址）")
    book_url = data.get("bookUrl")
    if not isinstance(book_url, str) or not book_url.strip():
        raise _HttpError(400, "缺少必填字段 bookUrl（书籍详情页地址）")
    book = data.get("book")
    if not isinstance(book, dict):
        raise _HttpError(400, "缺少必填字段 book（含 name/author）")
    chapters = data.get("chapters")
    if not isinstance(chapters, list) or not chapters:
        raise _HttpError(400, "缺少必填字段 chapters（非空章节数组）")
    mode = data.get("mode")
    if mode is None:
        mode = "chapters"
    if mode not in ("chapters", "bundle"):
        raise _HttpError(400, "mode 必须是 chapters 或 bundle（缺省 chapters）")
    digest = data.get("digest")
    if digest is None:
        digest = mode != "bundle"  # 分章默认开 AI 提炼；bundle 默认零 LLM
    if not isinstance(digest, bool):
        raise _HttpError(400, "digest 必须是布尔值（AI 提炼开关）")
    try:
        out = book_fetch_service.submit_to_runner(
            _runner(),
            source_url,
            book_url,
            book,
            chapters,
            digest=digest,
            mode=mode,
        )
    except book_fetch_service.BookFetchError as exc:
        raise _HttpError(400, str(exc)) from None
    except BookEngineUnavailable as exc:
        return _error_payload(exc, ctx.root)  # 引擎缺席灰灯同 search
    return {"ok": True, "job_id": out["job_id"]}


# ── GET 面 ──────────────────────────────────────────────────────


def _book_original_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/book/original?ref=&full=1：素材详情「查看原始章节」的数据面。

    三道门（materials file 同款纪律的纯文本版）：ref 必须解析落
    `~/.musespiral/book_cache/` 内（`resolve_original_ref`）+ 后缀 .txt 白名单 +
    50k 折叠（>50k → 前 20k + folded:true；`full=1` 全文——前端「展开全部」）。
    """
    ref = _query_str(query, "ref")
    if ref is None:
        raise _HttpError(400, "缺少必填参数 ref（meta.original_ref.path）")
    full = (_query_str(query, "full") or "").strip().lower() in ("1", "true")
    try:
        path = book_fetch_service.resolve_original_ref(ref)
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None
    if not path.is_file():
        raise _HttpError(404, f"章节缓存不存在: {ref}")
    try:
        text = path.read_text(encoding="utf-8", errors="replace")[:ORIG_READ_CAP]
    except OSError as exc:
        raise _HttpError(404, _sanitize_error(exc, ctx.root)) from None
    chars = len(text)
    folded = False
    if chars > ORIG_FOLD_CHARS and not full:
        text = text[:ORIG_HEAD_CHARS]
        folded = True
    return {"ok": True, "chars": chars, "folded": folded, "text": text}


def _engine_absent_payload(exc: BookEngineUnavailable) -> dict[str, Any]:
    """引擎缺席的统一读面形态（与 /api/booksource/engine 的 absent 语义对齐）。"""
    return {"ok": True, "status": "absent", "error": str(exc)}


def _book_info_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/book/info?sourceUrl=&bookUrl=：详情（同步引擎代理；#books 详情态数据面）。"""
    source_url = _query_str(query, "sourceUrl")
    book_url = _query_str(query, "bookUrl")
    if source_url is None or book_url is None:
        raise _HttpError(400, "缺少必填参数 sourceUrl 与 bookUrl")
    from ..infra.engine_select import get_engine_client

    try:
        payload = get_engine_client().book_info(source_url, book_url)
    except BookEngineUnavailable as exc:
        return _engine_absent_payload(exc)
    return {"ok": True, "status": "ok", "info": payload.get("info") or {}}


def _book_toc_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/book/toc?sourceUrl=&bookUrl=：目录（同步引擎代理）。"""
    source_url = _query_str(query, "sourceUrl")
    book_url = _query_str(query, "bookUrl")
    if source_url is None or book_url is None:
        raise _HttpError(400, "缺少必填参数 sourceUrl 与 bookUrl")
    from ..infra.engine_select import get_engine_client

    try:
        payload = get_engine_client().toc(source_url, book_url)
    except BookEngineUnavailable as exc:
        return _engine_absent_payload(exc)
    chapters = [c for c in (payload.get("chapters") or []) if isinstance(c, dict)]
    return {"ok": True, "status": "ok", "chapters": chapters, "total": payload.get("total", len(chapters))}


def _book_chapter_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/book/chapter?sourceUrl=&bookUrl=&chapterUrl=：单章正文（同步代理）。

    阅读面板「先读后决定」的数据面：**零落盘**——只把正文取回来展示，
    不入缓存、不入素材（要入库走 /api/materials/from-chapters 的 job）。
    引擎缺席与 info/toc 同语义：200 + status:"absent"。
    """
    source_url = _query_str(query, "sourceUrl")
    book_url = _query_str(query, "bookUrl")
    chapter_url = _query_str(query, "chapterUrl")
    if source_url is None or book_url is None or chapter_url is None:
        raise _HttpError(400, "缺少必填参数 sourceUrl / bookUrl / chapterUrl")
    from ..infra.engine_select import get_engine_client

    try:
        payload = get_engine_client().content(source_url, book_url, chapter_url)
    except BookEngineUnavailable as exc:
        return _engine_absent_payload(exc)
    text = payload.get("content") or ""
    if not isinstance(text, str):
        text = str(text)
    truncated = len(text) > CHAPTER_CAP
    if truncated:
        text = text[:CHAPTER_CAP]
    return {
        "ok": True,
        "status": "ok",
        "title": payload.get("title") or "",
        "content": text,
        "chars": len(text),
        "truncated": truncated,
    }

__all__ = [
    "_action_book_export_txt",
    "_action_book_search",
    "_action_bookengine_demo",
    "_action_from_chapters",
    "_book_info_payload",
    "_book_original_payload",
    "_book_toc_payload",
    "_book_chapter_payload",
    # Tier C C0 书稿树域（契约 §3.29）
    "ROUTES",
    "_books_payload",
    "_book_overview_payload",
    "_book_node_payload",
    "_book_snapshots_payload",
]

def _action_bookengine_demo(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/bookengine_demo：体验模式开关（2026-11-23 用户反馈批）。

    mode=on/off/status（缺省 on）。写用户配置文件后**需重启 Studio 生效**
    ——launchd 进程不继承 shell env，故走配置而非环境变量（响应里明说）。
    """
    from ..services import bookengine_admin

    mode = str(data.get("mode") or "on").strip().lower()
    if mode not in ("on", "off", "status"):
        raise _HttpError(400, "mode 必须是 on/off/status")
    message = bookengine_admin.set_demo(mode)
    return {"ok": True, "mode": mode, "message": message,
            "need_restart": mode != "status"}


# ══ 书稿树域（Tier C C0，2026-12-04，契约 §3.29）══════════════════════════
#
# GET 四读面：/api/books（书架）· /api/book（总览）· /api/book/node（节点读面）
# · /api/book/snapshots（快照清单）。POST 十一动：create/update/import/
# node/{create,update,move,delete,save,apply}/snapshot/{create,restore}
# （node/save 是无 confirm 的编辑器高频保存——乐观锁就是它的闸门；
# 其余一律过 _require_confirm，漏传 = 400 零费用）。
# 错误映射：BookError/TreeOpError → 400 · BookNotFoundError → 404 ·
# BookExistsError（slug 冲突）与 ConflictError（base_sha256 乐观锁）→ 409
# （00 §3.5 状态口径 / B1 设计 §3.4）。


def _slug_of(data: dict[str, Any]) -> str:
    slug = data.get("slug")
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug.strip()):
        raise _HttpError(400, f"缺少合法字段 slug（^[a-z0-9][a-z0-9_-]{{0,63}}$）: {slug!r}")
    return slug.strip()


def _node_id_of(data: dict[str, Any], key: str = "node_id") -> str:
    value = data.get(key)
    if not isinstance(value, str) or not _NODE_ID_RE.fullmatch(value.strip()):
        raise _HttpError(400, f"缺少合法字段 {key}（n + 6 位十进制）: {value!r}")
    return value.strip()


def _book_map_error(exc: Exception) -> "_HttpError":
    """服务层可读异常 → HTTP 语义（400/404/409 三档）。

    409 两类：① slug 冲突（`BookExistsError`，B1 设计 §3.4）；② base_sha256
    乐观锁过期（`ConflictError`）。两者都**不是**请求形状错，故不复用 400。
    """
    if isinstance(exc, (book_store.BookExistsError, ConflictError)):
        return _HttpError(409, str(exc))
    if isinstance(exc, book_store.BookNotFoundError):
        return _HttpError(404, str(exc))
    return _HttpError(400, str(exc))


# ── GET 读面 ──────────────────────────────────────────────────────


def _issue_dict(issue: Any) -> dict[str, str]:
    return {
        "code": issue.code,
        "node_id": issue.node_id,
        "message": issue.message,
        "severity": issue.severity,
    }


def _meta_dict(meta: NodeMeta) -> dict[str, Any]:
    return {
        "id": meta.id,
        "kind": meta.kind,
        "title": meta.title,
        "status": meta.status,
        "numbering": meta.numbering,
        "compile": meta.compile,
        "labels": list(meta.labels),
        "synopsis": meta.synopsis,
        "target_chars": meta.target_chars,
        "scene_break": meta.scene_break,
        "notes": meta.notes,
        "extra": dict(meta.extra),
    }


def _tree_dict(meta: NodeMeta) -> dict[str, Any]:
    node = _meta_dict(meta)
    node["children"] = [_tree_dict(c) for c in meta.children]
    return node


def _books_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/books：书架清单（slug/title/kind/字数/进度/最近章）。"""
    return {"ok": True, "books": book_store.list_books(ctx.root)}


def _book_overview_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/book?slug=：书稿总览（book.yaml + tree.yaml + stats 一次取齐）。"""
    slug = _query_str(query, "slug") or ""
    if not SLUG_RE.fullmatch(slug):
        raise _HttpError(400, f"缺少合法参数 slug: {slug!r}")
    try:
        view = book_store.load_book(ctx.root, slug)
    except (book_store.BookError, ConflictError) as exc:
        raise _book_map_error(exc) from None
    except book_store.BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    # Tier C C1：全书编译预检（纯读、零写入）——供编译确认框列出 warning（01 §0.5/§3.3）
    from .book_compile_actions import compile_preflight_payload

    return {
        "ok": True,
        "slug": view.slug,
        "book": view.book,
        "tree": [_tree_dict(n) for n in view.doc.nodes],
        "numbers": view.numbers,
        "stats": view.stats,
        "issues": [_issue_dict(i) for i in view.issues],
        "recovered": view.recovered,
        "tree_sha": view.tree_sha,
        "preflight": {"compile": compile_preflight_payload(ctx.root, slug)},
    }


def _book_node_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/book/node?slug=&node=：节点正文 + 元数据 + sha256 + 场景/锚解析。

    C3 起（契约 §3.29.2）：带 `candidates`——该节点未裁决的扩写候选稿
    （元数据 + 正文；刷新后界面据此复原候选卡；纯读）。
    """
    slug = _query_str(query, "slug") or ""
    node_id = _query_str(query, "node") or ""
    if not SLUG_RE.fullmatch(slug):
        raise _HttpError(400, f"缺少合法参数 slug: {slug!r}")
    if not _NODE_ID_RE.fullmatch(node_id):
        raise _HttpError(400, f"缺少合法参数 node: {node_id!r}")
    try:
        nv = book_store.load_node(ctx.root, slug, node_id)
    except (book_store.BookError, ConflictError) as exc:
        raise _book_map_error(exc) from None
    except book_store.BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    scenes: list[dict[str, Any]] = []
    for item in nv.scenes:
        if hasattr(item, "sid"):
            scenes.append(
                {
                    "sid": item.sid,
                    "start_line": item.start_line,
                    "end_line": item.end_line,
                    "attrs": dict(item.attrs),
                }
            )
        else:
            scenes.append(_issue_dict(item))
    # 未裁决候选稿（Tier C C3，01 §0.5）：读失败按空表兜底，绝不影响节点读面
    from ..services.fiction import expand_service

    try:
        candidates = expand_service.list_candidates(ctx.root, slug, node_id)
    except Exception:  # noqa: BLE001 — candidates 是增益读面，坏 sidecar 不塌节点面
        candidates = []
    return {
        "ok": True,
        "slug": slug,
        "node_id": nv.node_id,
        "meta": _meta_dict(nv.meta),
        "text": nv.text,
        "sha256": nv.sha256,
        "scenes": scenes,
        "beats": {
            aid: {"start_line": s.start_line, "end_line": s.end_line}
            for aid, s in nv.beats.items()
        },
        "candidates": candidates,
        "identity_stale": nv.identity_stale,
        "issues": [_issue_dict(i) for i in nv.issues],
    }


def _book_snapshots_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/book/snapshots?slug=&node=：节点快照池清单（新→旧）。"""
    slug = _query_str(query, "slug") or ""
    node_id = _query_str(query, "node") or ""
    if not SLUG_RE.fullmatch(slug):
        raise _HttpError(400, f"缺少合法参数 slug: {slug!r}")
    if not _NODE_ID_RE.fullmatch(node_id):
        raise _HttpError(400, f"缺少合法参数 node: {node_id!r}")
    try:
        items = book_snapshots.list_snapshots(ctx.root, slug, node_id)
    except book_store.BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except Exception as exc:
        raise _HttpError(400, _sanitize_error(exc, ctx.root)) from None
    return {"ok": True, "slug": slug, "node_id": node_id, "snapshots": items}


# ── POST 动作 ─────────────────────────────────────────────────────


def _action_book_create(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/create：新建书稿（template=blank 或拆书模板名）。

    `template` 为 None / "blank" 走现役逻辑（只建书目录）；非空模板名时先
    经 `deconstruct_service.load_template` 校验存在性（404 零副作用）并预校验
    节拍表（400），再建书 → 建首章（含空场景围栏）→ 灌入节拍表。失败回滚的
    保障是「校验先于建书」：模板读取/解析/校验全部在 create_book 之前完成。
    """
    _require_confirm(data)
    slug = _slug_of(data)
    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        raise _HttpError(400, "缺少必填字段 title（书名）")
    kind = data.get("kind", "novel")
    lang = data.get("lang", "zh")
    if not isinstance(kind, str) or not kind.strip():
        raise _HttpError(400, "kind 必须是非空字符串（缺省 novel）")
    if not isinstance(lang, str) or not lang.strip():
        raise _HttpError(400, "lang 必须是非空字符串（缺省 zh）")
    template = data.get("template")
    template_name: str | None = None
    if template is not None and template != "blank":
        if not isinstance(template, str) or not template.strip():
            raise _HttpError(400, "template 必须是 blank 或合法模板名")
        template_name = template.strip()
    sheet = None
    if template_name is not None:
        from ..core.fiction.beats import sheet_from_data, validate_beats
        from ..services.fiction import deconstruct_service

        try:
            loaded = deconstruct_service.load_template(ctx.root, template_name)
        except deconstruct_service.RunNotFoundError as exc:
            raise _HttpError(404, str(exc)) from None
        except deconstruct_service.DeconstructError as exc:
            raise _HttpError(400, str(exc)) from None
        try:
            sheet = sheet_from_data(loaded["sheet"])
        except ValueError as exc:
            raise _HttpError(400, f"模板节拍表不可用: {exc}") from None
        errors = [i for i in validate_beats(sheet, hook_exists=frozenset()) if i.severity == "error"]
        if errors:
            raise _HttpError(400, "模板节拍表校验未过: " + "; ".join(i.message for i in errors))
    try:
        view = book_store.create_book(ctx.root, slug, title.strip(), kind=kind.strip(), lang=lang.strip())
    except (book_store.BookError, ConflictError) as exc:
        raise _book_map_error(exc) from None
    out: dict[str, Any] = {"ok": True, "slug": view.slug, "title": view.book.get("title")}
    if sheet is not None and template_name is not None:
        from ..core.tree import NodeMeta as _NodeMeta
        from ..services.fiction import beats_service

        node = book_store.create_node(
            ctx.root, slug, None, _NodeMeta(id="", title="第一章", kind="chapter")
        )
        node_id = node["node_id"]
        fence = "<!-- ms:scene s01 -->\n<!-- /ms:scene -->\n"
        base = book_store.load_node(ctx.root, slug, node_id).sha256
        book_store.save_node(ctx.root, slug, node_id, fence, base)
        bands = beats_service.save_sheet(ctx.root, slug, node_id, sheet)
        out.update(
            {
                "template_applied": template_name,
                "initial_node_id": node_id,
                "beats": bands["beats"],
            }
        )
    return out


def _action_book_update(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/update：改 book.yaml（标题/目标/标签定义/状态流/编译配置）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    patch = data.get("patch")
    if not isinstance(patch, dict) or not patch:
        raise _HttpError(400, "缺少必填字段 patch（要合并的字段对象）")
    allowed = ("title", "lang", "targets", "labels_def", "status_flow", "compile_profiles", "fiction")
    unknown = [k for k in patch if k not in allowed]
    if unknown:
        raise _HttpError(400, f"patch 含未知字段: {unknown}（允许 {'/'.join(allowed)}）")
    if "status_flow" in patch:
        flow = patch["status_flow"]
        if not isinstance(flow, list) or not all(isinstance(s, str) for s in flow) or "locked" not in flow:
            raise _HttpError(400, "status_flow 必须是字符串数组且保留 locked 态（改名不改义）")
    try:
        out = book_store.update_book(ctx.root, slug, patch)
    except book_store.BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except book_store.BookError as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "slug": slug, **out}


def _action_book_import(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/import：文章/TXT/创作工坊会话 → 书稿。

    单篇文章来源同步装配（契约 §0.5 job 列「多文件时」）；其余走 job
    book_import（临时目录整体 rename，失败不留半本书）。
    """
    _require_confirm(data)
    slug = _slug_of(data)
    source_raw = data.get("source")
    try:
        source = _book_import_normalize(source_raw)
    except BookImportError as exc:
        raise _HttpError(400, str(exc)) from None
    title = data.get("title")
    if title is not None and (not isinstance(title, str) or not title.strip()):
        raise _HttpError(400, "title 必须是非空字符串（缺省由来源推断）")
    resolved_title = title.strip() if isinstance(title, str) else ""
    if source.type == "articles" and len(source.paths) == 1:
        from ..services.book.import_ import import_now

        try:
            out = import_now(ctx.root, slug, resolved_title, source)
        except book_store.BookExistsError as exc:
            raise _HttpError(409, str(exc)) from None
        except BookImportError as exc:
            raise _HttpError(400, str(exc)) from None
        return {"ok": True, **out}
    from ..services.book.import_ import submit_import

    payload = {"slug": slug, "title": resolved_title, "source": source_raw}
    try:
        out = submit_import(_runner(), ctx.root, payload)
    except book_store.BookExistsError as exc:
        raise _HttpError(409, str(exc)) from None
    except BookImportError as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "job_id": out["job_id"]}


def _node_meta_from(data: dict[str, Any]) -> NodeMeta:
    """POST 体 → NodeMeta（id 由服务层分配；此处只收元数据）。"""
    fields: dict[str, Any] = {"kind": data.get("kind", "chapter")}
    if fields["kind"] not in ("volume", "chapter"):
        raise _HttpError(400, "kind 必须是 volume 或 chapter")
    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        raise _HttpError(400, "缺少必填字段 title（节点标题）")
    fields["title"] = title.strip()
    for key in ("status", "numbering", "compile", "scene_break", "synopsis", "notes"):
        if key in data:
            fields[key] = str(data[key])
    if "target_chars" in data:
        value = data["target_chars"]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise _HttpError(400, "target_chars 必须是 ≥0 的整数")
        fields["target_chars"] = value
    if "labels" in data:
        labels = data["labels"]
        if not isinstance(labels, list) or not all(isinstance(x, str) for x in labels):
            raise _HttpError(400, "labels 必须是字符串数组")
        fields["labels"] = tuple(labels)
    pov_default = data.get("pov_default")
    if pov_default is not None:
        if not isinstance(pov_default, str) or not pov_default.strip():
            raise _HttpError(400, "pov_default 必须是非空字符串（实体 id）")
        # 小说域元数据不进具名字段——经通用 extra 承载（01 §0.3）
        fields["extra"] = {"pov_default": pov_default.strip()}
    return NodeMeta(id="", **fields)


def _action_book_node_create(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/node/create：建卷/章（id 服务端单调分配，永不复用）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    parent_id = data.get("parent_id")
    if isinstance(parent_id, str) and not parent_id.strip():
        parent_id = None
    if parent_id is not None:
        parent_id = _node_id_of({"node_id": parent_id}, "node_id")
    index = data.get("index")
    if index is not None and (isinstance(index, bool) or not isinstance(index, int) or index < 0):
        raise _HttpError(400, "index 必须是 ≥0 的整数（缺省追加到末尾）")
    meta = _node_meta_from(data)
    try:
        out = book_store.create_node(ctx.root, slug, parent_id, meta, index=index)
    except (book_store.BookError, ConflictError) as exc:
        raise _book_map_error(exc) from None
    except book_store.BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, **out}


def _action_book_node_update(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/node/update：改节点元数据（标题/状态/标签/编号/成书/目标/提要/默认视角）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    node_id = _node_id_of(data)
    patch = data.get("patch")
    if not isinstance(patch, dict) or not patch:
        raise _HttpError(400, "缺少必填字段 patch（要修改的字段对象）")
    if "labels" in patch and not (
        isinstance(patch["labels"], list) and all(isinstance(x, str) for x in patch["labels"])
    ):
        raise _HttpError(400, "labels 必须是字符串数组")
    if "target_chars" in patch:
        value = patch["target_chars"]
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
            raise _HttpError(400, "target_chars 必须是 ≥0 的整数")
    try:
        out = book_store.update_node(ctx.root, slug, node_id, patch)
    except (book_store.BookError, ConflictError) as exc:
        raise _book_map_error(exc) from None
    except book_store.BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, **out}


def _action_book_node_move(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/node/move：移动/重排/换父（id 不变、正文文件不动）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    node_id = _node_id_of(data)
    parent_id = data.get("parent_id")
    if isinstance(parent_id, str) and not parent_id.strip():
        parent_id = None
    if parent_id is not None:
        parent_id = _node_id_of({"node_id": parent_id}, "node_id")
    index = data.get("index")
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise _HttpError(400, "缺少合法字段 index（≥0 整数，目标层插入位）")
    try:
        out = book_store.move_node(ctx.root, slug, node_id, parent_id, index)
    except (book_store.BookError, ConflictError) as exc:
        raise _book_map_error(exc) from None
    except book_store.BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, **out}


def _action_book_node_delete(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/node/delete：删节点（必须无子节点；先落快照）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    node_id = _node_id_of(data)
    try:
        out = book_store.delete_node(ctx.root, slug, node_id)
    except (book_store.BookError, ConflictError) as exc:
        raise _book_map_error(exc) from None
    except book_store.BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, **out}


def _action_book_node_save(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/node/save：保存正文（**通用 POST 闸门**要求 `confirm: true`
    ——server.py::_require_confirm 对全部 `_ACTION_ROUTES` 强制；`base_sha256` 乐观锁
    是第二重闸门，不匹配 409 且磁盘未变）。"""
    slug = _slug_of(data)
    node_id = _node_id_of(data)
    text = data.get("text")
    if not isinstance(text, str):
        raise _HttpError(400, "缺少必填字段 text（正文全文）")
    base = data.get("base_sha256")
    if not isinstance(base, str) or not base.strip():
        raise _HttpError(400, "缺少必填字段 base_sha256（64 位十六进制乐观锁）")
    try:
        out = book_store.save_node(ctx.root, slug, node_id, text, base.strip())
    except ConflictError as exc:
        raise _HttpError(409, str(exc)) from None
    except book_store.BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except book_store.BookError as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, **out}


def _action_book_node_apply(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/node/apply：候选稿按 hunk 采纳（scope=hunks，采纳前自动快照）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    node_id = _node_id_of(data)
    hunks = data.get("hunks")
    if not isinstance(hunks, list) or not hunks:
        raise _HttpError(400, "缺少必填字段 hunks（非空改动块数组）")
    base = data.get("base_sha256")
    if not isinstance(base, str) or not base.strip():
        raise _HttpError(400, "缺少必填字段 base_sha256（64 位十六进制乐观锁）")
    try:
        out = book_store.apply_node(ctx.root, slug, node_id, hunks, base.strip())
    except ConflictError as exc:
        raise _HttpError(409, str(exc)) from None
    except book_store.BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except book_store.BookError as exc:
        raise _HttpError(400, str(exc)) from None
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, **out}


def _action_book_snapshot_create(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/snapshot/create：手动快照当前正文。"""
    _require_confirm(data)
    slug = _slug_of(data)
    node_id = _node_id_of(data)
    try:
        entry = book_snapshots.create_snapshot(ctx.root, slug, node_id)
    except book_store.BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    return {"ok": True, "snapshot": entry}


def _action_book_snapshot_restore(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/snapshot/restore：回滚快照（当前内容先自动快照）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    node_id = _node_id_of(data)
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise _HttpError(400, "缺少必填字段 name（快照文件名）")
    try:
        out = book_snapshots.restore_snapshot(ctx.root, slug, node_id, name.strip())
    except FileNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except book_store.BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, **out}


# POST 动作注册片段（actions.py::_ACTION_ROUTES 合并；11+1 条）
ROUTES: dict[str, Any] = {
    "/api/book/export_txt": _action_book_export_txt,
    "/api/book/create": _action_book_create,
    "/api/book/update": _action_book_update,
    "/api/book/import": _action_book_import,
    "/api/book/node/create": _action_book_node_create,
    "/api/book/node/update": _action_book_node_update,
    "/api/book/node/move": _action_book_node_move,
    "/api/book/node/delete": _action_book_node_delete,
    "/api/book/node/save": _action_book_node_save,
    "/api/book/node/apply": _action_book_node_apply,
    "/api/book/snapshot/create": _action_book_snapshot_create,
    "/api/book/snapshot/restore": _action_book_snapshot_restore,
}
