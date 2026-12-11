"""Git 灾备状态与触发。冲突返回 409，不并列第二个任务。"""

from __future__ import annotations

from typing import Any

from ..services import git_backup_service
from .security import _HttpError, _StudioContext, _require_confirm

__all__ = ["ROUTES", "backup_status_payload"]


def backup_status_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/backup/status。只读。"""
    del query
    return git_backup_service.get_backup_status(ctx.root)


def _action_run(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/backup/run。push 默认 false。"""
    _require_confirm(data)
    push = data.get("push", False)
    if not isinstance(push, bool):
        raise _HttpError(400, "push 必须是布尔值")
    if git_backup_service.backup_conflict():
        raise _HttpError(409, "已有 Git 灾备在运行")
    from .actions import _submit

    def _body(_job_id: str) -> dict[str, Any]:
        return git_backup_service.run_git_backup(ctx.root, push=push)

    return _submit(ctx, "backup_run", {"push": push}, _body)


ROUTES: dict[str, Any] = {
    "/api/backup/run": _action_run,
}
