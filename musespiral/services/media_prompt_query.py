"""提示词库服务层（W1，L3）——list / get / save / delete / star / restore
（W2：+ 从预览回填、统计计数、生成计划；W4：+ 导入 / 导出 / 起步模板）。

设计正典=《musespiral-提示词中心-功能与后端设计-2026-11-29》§五（services 职责：
「列表 / 搜索 / 保存 / 删除 / 星标 / 恢复」）、§6.1（六个接口的入参与出参）、
§4.1（一版=正文+负向+参数快照）、§4.2（目录与派生索引）。

分层纪律（与 materials_service / visual_service 同款）：
  - **业务规则全在 core/prompts**（校验、上限、渲染、版本链、方言）——本层只
    做目录 I/O 与编排，不自己重写判定；
  - 落盘归 `infra/media_prompt_store`（路径收敛与原子写在那里）；
  - 本层不 import studio（服务层不知道 HTTP）；错误分两层：
      * `MediaPromptError`（ValueError 子类）= 业务失败 → 表现层给 200
        `{ok:false, error}`（如「内容无变化」「版本不存在」）；
      * `MediaPromptInputError`（同样是 ValueError）= 形参不合法 → 400。
    两者的区分面与 §6.1 一致：形状错 400，业务语义错 200+ok:false。

写严读宽的两个落点：
  - **save**：拼出的记录先过 `model.validate_record`，有错就整条拒（不落半条）；
  - **list/get**：文件读进来先过 `normalize_record`，坏文件/坏结构跳过而不崩
    （人工可编辑的 JSON，读侧永不因脏数据 500）。

并发（W1 缺陷修复 D7）：四条写路径（保存/删除/星标/恢复）都是「读整条→改→整份
写回」，由模块级 `_LOCK` 串行（见其注释）；读面不加锁，依赖原子写的整文件替换。

导入 / 导出 / 起步模板（W4，设计 §3.1 F7/F8、§4.4、§6.1）：纯逻辑（信封、外部
记录 → 可落盘记录、冲突规划）在 `core/prompts/transfer.py`，本层做编排——
  - `export_prompts`：全库或指定 id → `{schema, exported_at, items}`；
  - `import_prompts`：「要么全进、要么一条不进」——先逐项校验、再规划冲突、最后
    才落盘；冲突（id 被盘上文件占用）按 `on_conflict` 跳过或改名；
  - `seed_prompts`：载入包内起步模板，按模板 id 幂等（已存在的不重复）。
    两条写路径同样走 `@_serialized`（查重 → 落盘是 check-then-act）。
"""
from __future__ import annotations

import functools
import hashlib
import re
import threading
from pathlib import Path
from typing import Any, Callable

from ..core.prompts import model, slots as slots_mod, transfer
from ..core.prompts import versions as versions_mod
# 读侧归一用的那条字符串清理（私有名，同 services/annotate_service.py:21 取
# core.article._fm_close_index 的先例）：写侧必须走**同一条**，否则落盘与读回两个口径
from ..core.prompts.model import _clean_str
from ..infra import media_prompt_store as store
from ..jobs.store import now_iso as _now_iso

# 列表排序口径（§6.1 sort=；缺省按更新时间倒序——「最近改过的在最上面」）
SORT_UPDATED = "updated"
SORT_CREATED = "created"
SORT_TITLE = "title"
SORTS: tuple[str, ...] = (SORT_UPDATED, SORT_CREATED, SORT_TITLE)

# 列表摘要长度（§6.1 items[].excerpt；一行正文给前端列表第二行）
EXCERPT_CHARS = 120


class MediaPromptError(ValueError):
    """业务失败（可读中文；表现层转 200 + {ok:false, error}）。"""


class MediaPromptInputError(ValueError):
    """形参不合法（可读中文；表现层转 400）。"""


class MediaPromptMissingSlotsError(MediaPromptInputError):
    """渲染缺值（§6.2「缺值即 400」）。

    是 `MediaPromptInputError` 的子类但不是纯形状错——表现层只要照 400 走，
    额外的 `missing` 名单给前端标出「哪几个框要填」（保序，与正文出现序同）。
    """

    def __init__(self, message: str, missing: list[str]) -> None:
        self.missing = list(missing)
        super().__init__(message)


# 四条写路径（保存/删除/星标/恢复）的读-改-写串行：模块级锁、全程持锁（含派生索引
# 刷新）。照 services/booksource_service.py:34（threading.RLock，不是文件锁）——
# Studio 是 ThreadingHTTPServer，单人连点即并发请求。
# 为什么是一把目录级的锁、而不是按记录加锁：三处临界区本来就跨记录——①新建要先读
# 全目录才能定 id（两次同标题新建必须一前一后，否则撞同一个文件名）；②每次写都整份
# 重写共用的 _index.json；③原子写的临时文件名是确定的 <id>.json.tmp，同记录并发写会
# 互相踩（后写者 truncate 了前者正在写的那个 inode：写者报 Errno 2，期间读面还会把这条
# 记录当成坏文件——详情报「不存在」、列表漏行）。一把锁把三者一起包住；临界区只有几
# 毫秒的本地文件 I/O，单用户没有按记录细分锁的收益。临时文件名因此不用改成唯一：
# 进程内已不可能两个写者同时写同一个文件；跨进程不在支持面（同 booksource 的口径：
# os.replace 是原子替换，最坏是一次干净的报错，不会留半写文件）。
_LOCK = threading.RLock()


def _serialized(fn):
    """写路径装饰器（同 services/compose/store.py 的 @_serialized）：读-改-写全程持锁。"""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _LOCK:
            return fn(*args, **kwargs)

    return wrapper


# ── 读面 ────────────────────────────────────────────────────────────


def _load(path: Path) -> dict[str, Any] | None:
    """读一个记录文件 → 归一后的记录；坏文件/坏结构/坏 id → None。

    id 以**文件名**为准（文件名是落地真相；文件内 id 与文件名不一致时以文件名
    覆盖并保留其余字段——否则 `record_path(id)` 与记录自报的 id 会对不上，删除
    与保存会各写一处）。
    """
    raw = store.read_json(path)
    if not isinstance(raw, dict):
        return None
    row = model.normalize_record({**raw, "id": path.stem})
    if row is None:
        return None
    # 保留手工编辑过的未知键：读宽是为了**不崩**，但写回时把它们整条抹掉等于
    # 让用户的备注/外部工具字段静默消失。归一结果覆盖已知键，未知键原样带过
    # （写侧不校验它们——它们是别人的命名空间，我们不认识也不该丢）。
    for key, value in raw.items():
        if key not in row:
            row[key] = value
    try:
        store.record_path(path.stem)
    except ValueError:
        return None  # 文件名本身非 kebab（人工改名留下的脏文件）：按不可寻址跳过
    return row


def _load_all() -> list[dict[str, Any]]:
    """全部可读记录（坏文件跳过，按文件名序）。"""
    out: list[dict[str, Any]] = []
    for path in store.record_paths():
        row = _load(path)
        if row is not None:
            out.append(row)
    return out


def _excerpt(record: dict[str, Any]) -> str:
    """列表摘要：当前版正文首段（压空白成单空格，超宽截断加省略号）。"""
    current = versions_mod.current_version(record)
    body = (current or {}).get("body") or ""
    text = " ".join(body.split())
    if len(text) <= EXCERPT_CHARS:
        return text
    return text[: EXCERPT_CHARS - 1] + "…"


def _item(record: dict[str, Any]) -> dict[str, Any]:
    """列表项投影（§6.1 items 的八键 + excerpt + slots 变量名）。

    `slots` 是**当前版正文里的变量名**（不是声明表）：列表要按设计 §4.2 用琥珀色
    把 `{{变量}}` 标出来，而 excerpt 只截前 120 字——从摘要里正则提会漏掉被截断的
    变量，所以由服务端给全量名单。
    """
    current = versions_mod.current_version(record) or {}
    return {
        "id": record["id"],
        "kind": record["kind"],
        "title": record["title"],
        "starred": record["starred"],
        "tags": list(record["tags"]),
        "version": record["active"],
        "stats": dict(record["stats"]),
        "updated_at": record["updated_at"],
        "excerpt": _excerpt(record),
        "slots": slots_mod.find_slots(current.get("body") or ""),
    }


def _match(record: dict[str, Any], needle: str) -> bool:
    """搜索命中：标题 / 当前版正文 / 标签（§3.1 F1「标题 / 正文 / 标签」）。

    大小写不敏感；正文只搜**当前版**（搜历史版会让「这条提示词写了什么」变成
    猜谜——用户看的是当前版）。
    """
    if not needle:
        return True
    current = versions_mod.current_version(record) or {}
    haystacks = (record["title"], current.get("body") or "", " ".join(record["tags"]))
    return any(needle in text.lower() for text in haystacks)


def list_prompts(
    *,
    kind: str | None = None,
    q: str | None = None,
    tag: str | None = None,
    starred: bool = False,
    sort: str = SORT_UPDATED,
) -> dict[str, Any]:
    """列表 + 筛选（§6.1：`kind` / `q` / `tag` / `starred` / `sort`）。

    筛选值非法 → `MediaPromptInputError`（形状错 400），而不是静默返回空列表
    ——静默空列表会让用户以为「库里没有」，排查方向整个跑偏。
    """
    if kind is not None:
        kind = kind.strip() if isinstance(kind, str) else kind
        if kind and kind not in model.KINDS:
            raise MediaPromptInputError(
                f"kind 必须是 {'/'.join(model.KINDS)} 之一: {kind!r}"
            )
    if sort not in SORTS:
        raise MediaPromptInputError(f"sort 必须是 {'/'.join(SORTS)} 之一: {sort!r}")
    needle = q.strip().lower() if isinstance(q, str) else ""
    wanted_tag = tag.strip() if isinstance(tag, str) else ""
    rows = [
        record
        for record in _load_all()
        if (not kind or record["kind"] == kind)
        and (not starred or record["starred"])
        and (not wanted_tag or wanted_tag in record["tags"])
        and _match(record, needle)
    ]
    if sort == SORT_TITLE:
        rows.sort(key=lambda record: record["title"])
    elif sort == SORT_CREATED:
        rows.sort(key=lambda record: (record["created_at"], record["id"]), reverse=True)
    else:
        rows.sort(key=lambda record: (record["updated_at"], record["id"]), reverse=True)
    return {"ok": True, "total": len(rows), "items": [_item(record) for record in rows]}


def tag_counts() -> dict[str, int]:
    """标签计数（列表面板底部「标签名 + 计数」的数据面；`_index.json` 的语义）。

    现算而非读索引：记录量是「几十条」量级，一次目录扫描比「索引可能过期」更
    值得信任；`_index.json` 仍会在每次写操作后刷新（外部工具可读）。
    """
    counts: dict[str, int] = {}
    for record in _load_all():
        for tag in record["tags"]:
            counts[tag] = counts.get(tag, 0) + 1
    return dict(sorted(counts.items(), key=lambda pair: (-pair[1], pair[0])))


def get_prompt(pid: Any) -> dict[str, Any]:
    """读一条记录（§6.1 `GET /api/prompt?id=`）。

    id 形状错 → `MediaPromptInputError`（400）；形状对但文件不在 → `MediaPromptError`
    （「提示词不存在」——业务态，前端据此从列表里剔掉该行）。
    """
    try:
        path = store.record_path(pid)
    except ValueError as exc:
        raise MediaPromptInputError(str(exc)) from None
    record = _load(path)
    if record is None:
        raise MediaPromptError(f"提示词不存在: {pid}")
    return {"ok": True, "record": record}


# ── 写面：索引刷新 ──────────────────────────────────────────────────


def _refresh_index(records: list[dict[str, Any]]) -> None:
    """刷新派生索引（§4.2：标签计数 + 更新时间；可随时重建，坏了一点不致命）。

    索引写失败不阻断业务写——它是派生面，下次写操作会再刷一次。
    """
    payload = {
        "total": len(records),
        "tags": tag_counts(),
        "updated_at": _now_iso(),
    }
    try:
        store.write_index(payload)
    except OSError:
        pass

