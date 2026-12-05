"""IP 衍生四类 job 的同书互斥门（Tier C C5，五问 Q5）。

裁决 Q5（TierC-03 §0.2）：**同书同时只允许一个衍生 job**（拆镜 / 关键帧 /
台词归属 / 有声书四类共享同书位），沿既有 `_ACTIVE_LOCK` 范式：占用即拒绝，
表现层 409。同一章的重抽也串行（重抽是 keyframe job，天然被本门挡住）。
"""
from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Iterator

__all__ = ["DeriveBusyError", "acquire", "active_kind", "derive_slot", "release", "reset"]

_LOCK = threading.Lock()
_ACTIVE: dict[str, str] = {}  # slug → 正在运行的衍生 job kind


class DeriveBusyError(RuntimeError):
    """同书已有衍生 job 在跑（表现层 409）。"""


def active_kind(slug: str) -> str | None:
    """当前该书占位的衍生 job kind（无则 None；测试与诊断用）。"""
    with _LOCK:
        return _ACTIVE.get(slug)


def acquire(slug: str, kind: str) -> None:
    """提交期占用该书的衍生 job 位；已被占用 → DeriveBusyError（零 job 零落盘）。

    与 beats/expand 的 `_ACTIVE` 范式一致：**提交期**检查并占用，表现层据此
    落 409（不是等 job 跑起来才失败）。job 闭包内 `finally: release`。
    """
    with _LOCK:
        if slug in _ACTIVE:
            raise DeriveBusyError(
                f"该书已有衍生任务在跑（{_ACTIVE[slug]}），请等它结束再提交 {kind}"
            )
        _ACTIVE[slug] = kind


def release(slug: str) -> None:
    with _LOCK:
        _ACTIVE.pop(slug, None)


@contextmanager
def derive_slot(slug: str, kind: str) -> Iterator[None]:
    """占用该书的衍生 job 位（提交期 acquire 的上下文管理器形态；测试/直调用）。"""
    acquire(slug, kind)
    try:
        yield
    finally:
        release(slug)


def reset() -> None:
    """清空占用表（测试隔离用；生产不调用）。"""
    with _LOCK:
        _ACTIVE.clear()
