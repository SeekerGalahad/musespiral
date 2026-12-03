"""B2 进程内实时事件总线（Infrastructure 层，rank 0，纯 Python stdlib）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-02-TierB1前端现代化与MCP枢纽设计-2026-12-03.md §2

职责边界（architecture-first 五问）：
  - Q1 状态归属：进程内事件序号 `_seq`、256 条环形缓冲 `_ring` 与活跃订阅者集合
    `_subs` 归 `EventBus` 唯一持有；本模块严格作为易失实时通知层，不承担持久化职责。
  - Q4 落盘先行：所有发布方（jobs/runner、media_gen_service、editorial_service 等）
    必须先完成磁盘原子写（os.replace），再调用 `default_bus().publish()`。
  - Q5 并发边界：单把 `threading.RLock` 保护内部状态；向订阅者投递恒走 `put_nowait`，
    绝不在锁内等待 I/O 或阻塞发布者线程。队列满时丢弃队首并写入 `system.resync_required`。
  - 优雅关闭：`close_all()`（别名 `close()`）向全部订阅者投递 `None` 哨兵（满队先丢首
    再放哨兵，保证必达），立即唤醒阻塞中的 SSE 线程，防止 `ThreadingHTTPServer.shutdown()` 死锁。
"""
from __future__ import annotations

import queue
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Iterable


@dataclass(frozen=True, slots=True)
class Event:
    """不可变实时事件帧（进程内单调递增 id）。"""

    id: int
    type: str
    topic: str
    data: dict[str, Any]
    ts: float


class Subscription:
    """单个 SSE 订阅者句柄。

    `queue` 中元素为 `Event` 或 `None`（关闭哨兵）。
    消费循环（如 `studio/server.py::_handle_sse`）可直接 `sub.queue.get(timeout=15.0)`。
    """

    __slots__ = ("queue", "topics", "overflow", "closed")

    def __init__(
        self,
        topics: frozenset[str] | None = None,
        maxsize: int = 128,
    ) -> None:
        self.queue: queue.Queue[Event | None] = queue.Queue(maxsize=maxsize)
        self.topics: frozenset[str] | None = topics
        self.overflow: bool = False
        self.closed: bool = False

    def matches(self, topic: str) -> bool:
        """系统控制事件（topic == 'system'）恒放行，其余按 topics 白名单过滤。"""
        if self.topics is None or topic == "system":
            return True
        return topic in self.topics


def _topic_of(event_type: str) -> str:
    """点分事件名取一级主题前缀（如 'job.phase' -> 'job'）。"""
    head, _, _ = event_type.partition(".")
    return head or event_type


def _normalize_topics(topics: Iterable[str] | None) -> frozenset[str] | None:
    if topics is None:
        return None
    cleaned = frozenset(t.strip() for t in topics if isinstance(t, str) and t.strip())
    return cleaned or None


class EventBus:
    """线程安全进程内事件总线（256 条环形缓冲 + Last-Event-ID 重放 + 有界订阅队列）。"""

    RING_SIZE: int = 256
    SUBSCRIBER_QUEUE_MAX: int = 128

    def __init__(
        self,
        ring_size: int | None = None,
        subscriber_queue_max: int | None = None,
    ) -> None:
        self._ring_size = self.RING_SIZE if ring_size is None else max(1, int(ring_size))
        self._queue_max = (
            self.SUBSCRIBER_QUEUE_MAX
            if subscriber_queue_max is None
            else max(1, int(subscriber_queue_max))
        )
        self._lock = threading.RLock()
        self._seq: int = 0
        self._ring: deque[Event] = deque(maxlen=self._ring_size)
        self._subs: set[Subscription] = set()

    @property
    def last_id(self) -> int:
        """当前最新已分配事件序号（无事件时为 0）。"""
        with self._lock:
            return self._seq

    @property
    def subscriber_count(self) -> int:
        """当前活跃订阅者数量（观测与测试断言用）。"""
        with self._lock:
            return len(self._subs)

    def _oldest_id_locked(self) -> int:
        return self._ring[0].id if self._ring else 0

    def _enqueue_locked(self, sub: Subscription, ev: Event) -> None:
        """非阻塞投递到单个订阅者队列；队满时丢弃队首并写入 system.resync_required。"""
        try:
            sub.queue.put_nowait(ev)
            sub.overflow = False
            return
        except queue.Full:
            pass
        # 队满：丢弃最旧一帧并注入 system.resync_required，绝不阻塞发布者
        try:
            sub.queue.get_nowait()
        except queue.Empty:
            pass
        sub.overflow = True
        resync = Event(
            id=ev.id,
            type="system.resync_required",
            topic="system",
            data={
                "reason": "queue_overflow",
                "oldest_id": self._oldest_id_locked(),
            },
            ts=ev.ts,
        )
        try:
            sub.queue.put_nowait(resync)
        except queue.Full:
            pass

    def publish(self, event_type: str, data: dict[str, Any] | None = None) -> Event:
        """线程安全发布：分配递增 id → 写入环形缓冲 → 非阻塞 fan-out 给匹配订阅者。"""
        etype = str(event_type).strip()
        if not etype:
            raise ValueError("event_type 不能为空")
        payload = dict(data) if data is not None else {}
        now = time.time()
        with self._lock:
            self._seq += 1
            ev = Event(
                id=self._seq,
                type=etype,
                topic=_topic_of(etype),
                data=payload,
                ts=now,
            )
            self._ring.append(ev)
            for sub in list(self._subs):
                if sub.closed:
                    self._subs.discard(sub)
                    continue
                if sub.matches(ev.topic):
                    self._enqueue_locked(sub, ev)
        return ev

    def subscribe(
        self,
        topics: Iterable[str] | None = None,
        last_event_id: int | None = None,
    ) -> Subscription:
        """注册订阅者，可选按 `last_event_id` 补发环形缓冲事件或下发 `system.resync_required`。

        重放判定（在锁内原子完成，保证不漏不重）：
          - `last_event_id is None`：仅接收订阅后的新事件；
          - 缓冲非空且 `oldest_id - 1 <= last_event_id <= newest_id`：补发所有 `id > last_event_id`
            且匹配 `topics` 的事件；
          - `last_event_id < oldest_id - 1`（断线过久已被淘汰）或 `last_event_id > newest_id`
            （服务端重启后序号重置）：预填一条 `system.resync_required`（`reason="buffer_evicted"`）。
        """
        norm_topics = _normalize_topics(topics)
        sub = Subscription(topics=norm_topics, maxsize=self._queue_max)
        with self._lock:
            if last_event_id is not None and last_event_id >= 0:
                if not self._ring:
                    if last_event_id > 0:
                        self._enqueue_locked(
                            sub,
                            Event(
                                id=self._seq,
                                type="system.resync_required",
                                topic="system",
                                data={"reason": "buffer_evicted", "oldest_id": 0},
                                ts=time.time(),
                            ),
                        )
                else:
                    oldest_id = self._ring[0].id
                    newest_id = self._ring[-1].id
                    if last_event_id < oldest_id - 1 or last_event_id > newest_id:
                        self._enqueue_locked(
                            sub,
                            Event(
                                id=newest_id,
                                type="system.resync_required",
                                topic="system",
                                data={"reason": "buffer_evicted", "oldest_id": oldest_id},
                                ts=time.time(),
                            ),
                        )
                    else:
                        for ev in self._ring:
                            if ev.id > last_event_id and sub.matches(ev.topic):
                                self._enqueue_locked(sub, ev)
            self._subs.add(sub)
        return sub

    def unsubscribe(self, sub: Subscription) -> None:
        """幂等移除订阅者，释放队列引用。"""
        with self._lock:
            self._subs.discard(sub)
            sub.closed = True

    def close_all(self) -> None:
        """服务关闭钩子：向所有订阅队列投递 None 哨兵，立即唤醒并结束所有 SSE 线程。"""
        with self._lock:
            subs = list(self._subs)
            self._subs.clear()
            for sub in subs:
                sub.closed = True
                try:
                    sub.queue.put_nowait(None)
                except queue.Full:
                    try:
                        sub.queue.get_nowait()
                    except queue.Empty:
                        pass
                    try:
                        sub.queue.put_nowait(None)
                    except queue.Full:
                        pass

    # 别名兼容（调用方可按 close_all() 或 close() 唤醒全部订阅者）
    close = close_all


_DEFAULT_BUS: EventBus | None = None
_DEFAULT_BUS_LOCK = threading.Lock()


def default_bus() -> EventBus:
    """获取进程级默认 EventBus 单例（惰性创建）。"""
    global _DEFAULT_BUS
    if _DEFAULT_BUS is None:
        with _DEFAULT_BUS_LOCK:
            if _DEFAULT_BUS is None:
                _DEFAULT_BUS = EventBus()
    return _DEFAULT_BUS


def reset_default_bus() -> EventBus:
    """测试隔离用：关闭旧单例全部订阅者并替换为全新 EventBus。"""
    global _DEFAULT_BUS
    with _DEFAULT_BUS_LOCK:
        old = _DEFAULT_BUS
        _DEFAULT_BUS = EventBus()
        new_bus = _DEFAULT_BUS
    if old is not None:
        old.close_all()
    return new_bus
