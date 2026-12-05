"""Studio 成书编译端点（Tier C C1，契约 §3.29；设计正典=TierC-01 §三）。

  POST /api/book/compile   {confirm, slug, profile?} → job book_compile

handler 全部薄壳：confirm 闸 / 形状校验 / 调 services/book_compile / 包响应。
错误映射：CompileError / ValueError → 400 · BookNotFoundError → 404 ·
CompileBusyError（同书已有编译在跑）→ 409（00 §3.5 状态口径）。

预检的读面并入既有 GET /api/book（`preflight.compile: Issue[]`，供编译确认框
列出 warning）——实现在 `compile_preflight_payload`，由 book_actions 的
总览 handler 调用（本文件不持有那条路由）。
"""

from __future__ import annotations

from typing import Any

from ..infra.storage.tree_fs import SLUG_RE
from ..services.book.store import BookNotFoundError
from ..services.book_compile.service import (
    CompileBusyError,
    CompileError,
    preflight_for_book,
    submit_compile,
)
from .security import _HttpError, _require_confirm, _StudioContext

__all__ = ["ROUTES", "compile_preflight_payload"]


def _runner():
    """借用 Studio 共享 runner（actions._runner：首取即孤儿恢复）。"""
    from .actions import _runner as studio_runner

    return studio_runner()


def compile_preflight_payload(root: Any, slug: str) -> list[dict[str, str]]:
    """全书编译预检 → Issue 字典列表（GET /api/book 的 `preflight.compile`）。

    每项 {code, node_id, message, severity}；error 在前、warning 在后。
    """
    issues, _summary = preflight_for_book(root, slug)
    return [
        {"code": i.code, "node_id": i.node_id, "message": i.message, "severity": i.severity}
        for i in sorted(issues, key=lambda i: i.severity == "warning")
    ]


def _action_book_compile(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/compile：按编译配置出书 → job book_compile。"""
    _require_confirm(data)
    slug = data.get("slug")
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug.strip()):
        raise _HttpError(400, f"缺少合法字段 slug（^[a-z0-9][a-z0-9_-]{{0,63}}$）: {slug!r}")
    profile = data.get("profile", "reader_txt")
    if not isinstance(profile, str) or not profile.strip():
        raise _HttpError(400, "profile 必须是非空字符串（编译配置名，缺省 reader_txt）")
    try:
        out = submit_compile(
            _runner(), ctx.root, {"slug": slug.strip(), "profile": profile.strip()}
        )
    except CompileBusyError as exc:
        raise _HttpError(409, str(exc)) from None
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (CompileError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "job_id": out["job_id"]}


ROUTES: dict[str, Any] = {
    "/api/book/compile": _action_book_compile,
}
