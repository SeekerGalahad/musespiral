"""Studio 受众反馈导入端点处理器（B6-3，L3 Presentation）。

路由映射（由 Wave 5 集成者登记至 studio/routing.py & studio/actions.py）：
  - POST /api/feedback/import → _action_feedback_import
"""
from __future__ import annotations

from typing import Any

from ..services import feedback_service
from .security import (
    _HttpError,
    _StudioContext,
    _error_payload,
    _resolve_file,
)


def _action_feedback_import(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/feedback/import {text?, file?, format?, platform?, use_ai?, persist?}。"""
    raw_text = data.get("text")
    file_rel = data.get("file")

    if raw_text is not None and not isinstance(raw_text, str):
        raise _HttpError(400, "text 必须是字符串")
    if file_rel is not None and not isinstance(file_rel, str):
        raise _HttpError(400, "file 必须是路径字符串")

    has_text = bool(raw_text and raw_text.strip())
    has_file = bool(file_rel and file_rel.strip())
    if not has_text and not has_file:
        raise _HttpError(400, "text 与 file 至少提供一项非空输入")

    fmt = str(data.get("format") or "auto").strip().lower()
    if fmt not in ("auto", "text", "json", "csv"):
        raise _HttpError(400, "format 必须是 auto|text|json|csv")
    platform = str(data.get("platform") or "generic").strip() or "generic"
    use_ai = bool(data.get("use_ai", False))
    persist = bool(data.get("persist", True))

    try:
        if has_file:
            file_path = _resolve_file(ctx.root, str(file_rel).strip())
            return feedback_service.import_feedback_file(
                file_path,
                fmt=fmt,
                platform=platform,
                use_ai=use_ai,
                persist=persist,
            )
        return feedback_service.import_feedback(
            str(raw_text),
            fmt=fmt,
            platform=platform,
            use_ai=use_ai,
            persist=persist,
        )
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None
    except (OSError, FileNotFoundError) as exc:
        return _error_payload(exc, ctx.root)


__all__ = ["_action_feedback_import"]
