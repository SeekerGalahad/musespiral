"""手机碎片捕获服务（Wave E E-S1，L3，2026-12-10）。

设计正典=《musespiral-WaveE-移动端传书与碎片捕获-详细设计-2026-12-10》§3.1
L3 与 §四 Q2/Q5。四个面，**零 LLM、零出网、零新数据库**：

  - `capture_item(raw)`：灵感 / 剪藏 / 链接 / 视频 → 一条素材（L2
    `core/capture/model` 归一 + URL 出口形状门（**零请求**）+ `_CAPTURE_WRITE_LOCK`
    先查重再落库）；
  - `capture_media(...)`：手机截图 / 图片 → 100% 复用
    `services/materials/upload.add_uploaded`（8MiB 门 / 魔数 / 缩略全在既有链）；
  - `list_recent_mobile(limit)`：最近本地书 + 捕获碎片（纯读，**不含正文与绝对路径**）；
  - `get_capture_status()`：令牌 / CORS 白名单状态（**永不回显明文 Token**，只给掩码）。

并发（Q5）：`_CAPTURE_WRITE_LOCK` 串行化「先查重再 add_material」临界区，防手机
双击产生重复行。捕获碎片与整书聚合包统一归 `materials.jsonl`（crud 单一持有）。
"""
from __future__ import annotations

import threading
from typing import Any

from ..core.capture import model as capture_model
from ..infra import fetcher
from ..jobs.store import now_iso as _now_iso
from . import materials_service

# 「先查重再 add_material」临界区串行化（Q5）——主 Studio 与窄门双线程共享。
_CAPTURE_WRITE_LOCK = threading.RLock()

# `list_recent_mobile` 的返回条数上限（读面防爆）
_RECENT_MAX = 50
# 捕获态标记（L2 写入 payload.meta.capture_status）——收件箱读面的筛选键
_CAPTURE_STATUS_KEY = "capture_status"
_INBOX = capture_model.CAPTURE_STATUS_INBOX


# ── 落库（灵感 / 剪藏 / 链接 / 视频）──────────────────────────────────


def _assert_public_url(url: str) -> None:
    """URL 出口形状门（零请求）：失败转 L2 `CaptureError`（表现层 400）。"""
    try:
        fetcher.assert_public_url(url)
    except fetcher.RefusedError as exc:
        raise capture_model.CaptureError(str(exc)) from None


def capture_item(raw: Any) -> dict[str, Any]:
    """一条捕获载荷 → 素材行（先查重再落库，幂等）。

    返回 `{ok, status: created|duplicate, dedup, material}`。同内容（同 uri 锚）
    重发命中既有行，零追加——手机双击 / IndexedDB 重放天然去重。
    """
    payload = capture_model.normalize_capture_payload(raw)
    url = str(payload.get("url") or "")
    if url and payload["kind"] in ("link", "clip", "video"):
        _assert_public_url(url)
    row = capture_model.build_capture_material(payload, fetched_at=_now_iso())
    with _CAPTURE_WRITE_LOCK:
        existing = materials_service.get_material(row["id"])
        if existing is not None:
            return {"ok": True, "status": "duplicate", "dedup": True, "material": existing}
        try:
            saved = materials_service.add_material(row)
        except ValueError as exc:
            if "immutable" not in str(exc):
                raise
            again = materials_service.get_material(row["id"])
            return {
                "ok": True,
                "status": "duplicate",
                "dedup": True,
                "material": again if again is not None else row,
            }
    return {"ok": True, "status": "created", "dedup": False, "material": saved}


def capture_media(
    data: bytes,
    *,
    name: str = "",
    license: str = "UNKNOWN",
    note: str = "",
) -> dict[str, Any]:
    """手机截图 / 图片 → 素材（100% 复用 `materials/upload.add_uploaded`）。

    后缀分流、8MiB 门、魔数嗅探、缩略图与幂等锚（`upload://sha256:`）全部在
    既有上传链，本函数只做类型校验与临界区串行化——不重实现任一环节。
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError("媒体载荷必须是字节")
    from .materials import upload as materials_upload  # 函数体内导入（解耦）

    with _CAPTURE_WRITE_LOCK:
        out = materials_upload.add_uploaded(
            bytes(data), name=name, license=license, note=note, fetched_at=_now_iso()
        )
    dedup = bool(out.get("dedup"))
    return {
        "ok": True,
        "status": "duplicate" if dedup else "created",
        "dedup": dedup,
        "thumb_ready": out.get("thumb_ready"),
        "material": out.get("material"),
    }


# ── 读面（最近本地书 + 捕获碎片；不含正文与绝对路径）────────────────────


def _is_capture(row: Any) -> bool:
    """捕获碎片判定：payload.meta.capture_status == inbox（L2 写入的标记）。"""
    payload = row.get("payload") if isinstance(row, dict) else None
    meta = payload.get("meta") if isinstance(payload, dict) else None
    return isinstance(meta, dict) and meta.get(_CAPTURE_STATUS_KEY) == _INBOX


def _capture_summary(row: dict[str, Any]) -> dict[str, Any]:
    """捕获行 → 清单项（省略正文本体：只留标题 / 类型 / 片段标识）。

    标题取 `origin.title`（冻结 schema 唯一落点，见 `core/materials/model.py`
    `make_material`）再兜底顶层 `title`——与现役各读面同款（payload/books）。
    """
    payload = row.get("payload") or {}
    meta = payload.get("meta") or {}
    triage = row.get("triage") or {}
    origin = row.get("origin") or {}
    return {
        "id": str(row.get("id") or ""),
        "title": str(origin.get("title") or row.get("title") or ""),
        "type": str(row.get("type") or ""),
        "sub_type": str(meta.get("sub_type") or ""),
        "fetched_at": str(row.get("fetched_at") or ""),
        "tags": list(triage.get("tags") or []),
        "read": bool(triage.get("read")),
    }


def _book_summary(row: dict[str, Any]) -> dict[str, Any]:
    """书目索引行 → 清单项（**剥掉 path**：移动端读面不暴露绝对路径）。"""
    return {
        "id": str(row.get("id") or ""),
        "title": str(row.get("title") or ""),
        "author": str(row.get("author") or ""),
        "format": str(row.get("format") or ""),
        "chapters": int(row.get("chapters") or 0),
        "charset": str(row.get("charset") or ""),
        "added_at": str(row.get("added_at") or ""),
    }


def list_recent_mobile(limit: int = 10) -> dict[str, Any]:
    """最近本地书 + 捕获碎片（纯读；`limit` ∈ 1..50，缺省 10）。

    返回 `{ok, books, captures, inbox_unread}`；`inbox_unread` = 未读（triage.read
    为假）的收件箱捕获数——收件箱徽标数据源。两清单均不含正文与绝对路径。
    """
    from . import localbook_service  # 函数体内导入（与书架服务解耦）

    n = limit if isinstance(limit, int) and not isinstance(limit, bool) else 10
    n = max(1, min(n, _RECENT_MAX))
    books = sorted(
        localbook_service.list_books()["books"],
        key=lambda r: str(r.get("added_at") or ""),
        reverse=True,
    )
    captures = [r for r in materials_service.list_materials() if _is_capture(r)]
    return {
        "ok": True,
        "books": [_book_summary(r) for r in books[:n]],
        "captures": [_capture_summary(r) for r in captures[:n]],
        "inbox_unread": sum(1 for r in captures if not bool((r.get("triage") or {}).get("read"))),
    }


def get_capture_status() -> dict[str, Any]:
    """捕获窄门状态（**永不回显明文 Token**）：令牌掩码 + CORS 白名单 + 配对表。

    `token` 只含 `{configured, hint(掩码), source}`——`hint` 形如
    `ms_cap_***尾4`，端点可直接回给本机回环；窄门端口不暴露本路由（见设计
    §3.2 作用域矩阵）。
    """
    from ..infra import capture_auth  # 函数体内导入（解耦）

    return {
        "ok": True,
        "token": capture_auth.token_status(),
        "allowed_origins": list(capture_auth.allowed_origins()),
        "pair": capture_auth.pair_state(),
    }


__all__ = [
    "capture_item",
    "capture_media",
    "get_capture_status",
    "list_recent_mobile",
]
