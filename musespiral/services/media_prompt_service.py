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


# ── 写面：保存 ──────────────────────────────────────────────────────


def _new_id(title: str, existing: set[str]) -> str:
    """标题 → 未占用的 kebab id。

    中文标题 `model.slug_id` 规范化后为空（ASCII 字母数字才保留），全部落到
    fallback 会让每条中文提示词都叫 `prompt`/`prompt-2`/`prompt-3`——列表里
    看不出谁是谁、URL 里也毫无意义。所以**取不到可读 slug 时用短散列**：
    `prompt-<sha1(标题) 前 6 位>`，稳定（同标题同 id）且仍是 kebab 形状。
    重名（同标题再建）继续加 -2/-3 后缀（`model.unique_id`，与导入改名共用）。
    """
    ascii_slug = model.slug_id(title, fallback="")
    if ascii_slug:
        base = ascii_slug
    else:
        digest = hashlib.sha1(title.strip().encode("utf-8")).hexdigest()[:6]
        base = f"prompt-{digest}"
    return model.unique_id(base, existing)


def _merged_meta(
    current: dict[str, Any],
    *,
    kind: str | None,
    title: str,
    tags: list[Any] | None,
    notes: str | None,
    slots: dict[str, Any] | None,
    params: dict[str, Any] | None = None,
    origin: str | None = None,
    ref: str | None = None,
) -> dict[str, Any]:
    """把入参合并到记录级字段（只覆盖**显式给了**的键——见 save_prompt 口径）。

    tags / slots 走 `core.prompts.model` 的归一函数再落盘：读侧会归一，写侧
    不归一就会出现「存 `[" 配图 "]`、读回 `["配图"]`」的假变更（同一批标签在
    两版之间反复往返）。归一是**写窄门**的一部分，不是读侧的宽容。

    `source`（origin/ref）同为记录级字段，不进版本快照（`snapshot_matches` /
    `append_version` 只认正文/负向/参数），所以与标题同一口径：显式给了才覆盖、
    原地更新不追加版本。入参处的 `origin` / `ref` 已 strip；None = 没给。
    """
    merged = {
        "kind": kind if kind is not None else current["kind"],
        "title": title,
        "tags": (
            model.normalize_tags(tags) if tags is not None else list(current["tags"])
        ),
        "notes": notes if notes is not None else current["notes"],
        "slots": (
            model.normalize_slots(slots) if slots is not None else dict(current["slots"])
        ),
        # 记录级 params 是「当前生效的画幅/档案」（前端编辑器与 W2 的默认值都读
        # 它，§6.2「记录的 params 作默认值」）。版本快照里的 params 只是历史，
        # 不刷新记录级就会「存了 16:9、重新载入显示 1:1、再存一次回退」。
        "params": (
            model.normalize_params(params) if params is not None
            else dict(current["params"])
        ),
        "source": {
            "origin": origin if origin is not None else current["source"]["origin"],
            "ref": ref if ref is not None else current["source"]["ref"],
        },
    }
    return merged


@_serialized
def save_prompt(
    *,
    title: Any,
    body: Any,
    pid: Any = None,
    negative: Any = None,
    params: Any = None,
    tags: Any = None,
    notes: Any = None,
    slots: Any = None,
    message: Any = None,
    kind: Any = None,
    origin: Any = None,
    ref: Any = None,
) -> dict[str, Any]:
    """保存（新建或追加一版）——§6.1 `prompt_save`。

    - `pid` 缺省 = 新建：id 由标题派生（重名加 -2/-3 后缀）；`created=True`；
    - `pid` 给了 = 改已有：字段按「**显式给了才覆盖**」合并，正文/负向/参数
      三键与当前版完全相同 → `MediaPromptError("内容无变化")`（§6.1 明文，
      不多追加一版）；否则追加一版（`versions.append_version`，50 版上限的
      出列由 core 处理并回报）；
    - `negative`/`params` 省略时**沿用当前版**而不是清空（§6.1 的 `?` 语义；
      否则「只改标题」会把负向与参数悄悄抹掉）。

    字符串入参（title/negative/notes/message/ref）在两条路径共用同一处归一
    （见函数体内「写侧统一归一」）；`origin`/`ref` 与标题同口径：显式给了才覆盖
    记录级 `source`，不追加版本。

    返回 `{ok, id, version, created, evicted}`——`evicted` 非空时前端提示
    「最旧的版本已出列」（§4.1）。
    """
    if not isinstance(title, str) or not title.strip():
        raise MediaPromptInputError("title 必须是非空字符串")
    if not isinstance(body, str) or not body.strip():
        raise MediaPromptInputError("body 必须是非空字符串")
    if kind is not None and kind not in model.KINDS:
        raise MediaPromptInputError(f"kind 必须是 {'/'.join(model.KINDS)} 之一: {kind!r}")
    if message is not None and not isinstance(message, str):
        raise MediaPromptInputError("message 必须是字符串（可省略）")
    if notes is not None and not isinstance(notes, str):
        raise MediaPromptInputError("notes 必须是字符串（可省略）")
    if tags is not None and not isinstance(tags, list):
        raise MediaPromptInputError("tags 必须是字符串列表（可省略）")
    if slots is not None and not isinstance(slots, dict):
        raise MediaPromptInputError("slots 必须是对象（可省略）")
    if params is not None and not isinstance(params, dict):
        raise MediaPromptInputError("params 必须是对象（可省略）")
    if negative is not None and not isinstance(negative, str):
        raise MediaPromptInputError("negative 必须是字符串（可省略）")
    if origin is not None and origin not in model.ORIGINS:
        raise MediaPromptInputError(
            f"origin 必须是 {'/'.join(model.ORIGINS)} 之一（可省略）: {origin!r}"
        )
    if ref is not None and not isinstance(ref, str):
        raise MediaPromptInputError("ref 必须是字符串（可省略）")

    # 写严：**先校验原始入参、再归一**。旧实现先归一后校验，core 里写好的边界
    # 规则（tags ≤20 个/≤24 字符、slots 声明三键、params 白名单）全成了不可达
    # 分支——超限标签被静默截断、未知键被静默丢弃，用户以为存进去了。归一仍要
    # 做（读侧会归一，写侧不归一就会造出假变更），但只在**通过校验之后**。
    errors = model.validate_record_shape(
        title=title, tags=tags, notes=notes, slots=slots, params=params,
        negative=negative, body=body,
    )
    if errors:
        raise MediaPromptInputError("记录不合法：" + "；".join(errors))

    # 写侧统一归一（读侧 normalize_record 用的是同一条 _clean_str）：字符串去首尾空白，
    # 新建与更新两条路径共用这一处；**None 保持 None**（「没给」沿用，「给了空串」清空）。
    # 正文除外：读侧不 strip 正文（保用户排版），写侧动它就成了另一条口径。
    # 不归一的后果：读回时被 strip 的负向/备注与带空白的入参永远「不相等」，同一载荷
    # 每重发一次就多一版（假版本），把真实历史往 50 版外挤。
    title, ref = _clean_str(title), None if ref is None else _clean_str(ref)
    negative = None if negative is None else _clean_str(negative)
    notes = None if notes is None else _clean_str(notes)
    message = None if message is None else _clean_str(message)

    now = _now_iso()
    # 新建时的「已占用 id」取自**磁盘上真实存在的文件**（record_paths 的文件名），
    # 不能取自 _load_all()：坏 JSON/非 dict/未知 schema 的记录读侧一律跳过（读宽），
    # 它们的 id 因此不在「能解析的记录」集合里，_new_id 会把用户手改坏的旧文件当成
    # 空闲 id 复用，写入时 os.replace 无条件把它整个顶掉——单线程即可复现，与并发
    # 窗口无关。文件名就是地址（_load 也以 path.stem 为准），所以「盘上有文件」与
    # 「id 被占用」是同一件事。
    # 遗留（不在本批实现）：这些读不出来的文件在列表里仍是隐形（list 只认可解析
    # 记录）。承接方=提示词中心列表面的「无法解析」占位行（W1 后续批次，与列表
    # 视图同一片改动）；在那之前，下面的 exists 守卫至少会报错并点名文件路径，
    # 不会静默丢失。
    occupied = {path.stem for path in store.record_paths()}

    if pid is None or (isinstance(pid, str) and not pid.strip()):
        new_id = _new_id(title, occupied)
        record = model.make_record(
            pid=new_id,
            title=title,
            body=body,
            kind=kind or "image",
            negative=negative or "",
            tags=model.normalize_tags(tags),
            notes=notes or "",
            slots=model.normalize_slots(slots),
            params=model.normalize_params(params),
            origin=origin or "manual",
            ref=ref or "",
            saved_at=now,
            message=message or "创建",
        )
        errors = model.validate_record(record)
        if errors:
            raise MediaPromptInputError("记录不合法：" + "；".join(errors))
        path = store.record_path(new_id)
        # 兜底：即便 occupied 因故漏掉了（未来新加的文件形态、竞态跨进程），也**绝不**
        # 用 os.replace 顶掉盘上已有的文件——宁可报错并点名路径，让用户先手工处理。
        if path.exists():
            raise MediaPromptError(
                f"提示词 id 已被占用，拒绝覆盖已有文件: {path}（请修复或移走该文件后重试）"
            )
        store.write_json(path, record)
        _refresh_index(_load_all())
        return {"ok": True, "id": new_id, "version": 1, "created": True, "evicted": None}

    try:
        path = store.record_path(pid)
    except ValueError as exc:
        raise MediaPromptInputError(str(exc)) from None
    current = _load(path)
    if current is None:
        raise MediaPromptError(f"提示词不存在: {pid}")

    resolved_negative = negative if negative is not None else (
        (versions_mod.current_version(current) or {}).get("negative") or ""
    )
    resolved_params = (
        params if isinstance(params, dict)
        else (versions_mod.current_version(current) or {}).get("params") or {}
    )
    meta = _merged_meta(
        current, kind=kind, title=title, tags=tags, notes=notes, slots=slots,
        params=params if isinstance(params, dict) else None,
        origin=origin, ref=ref,
    )
    if versions_mod.snapshot_matches(
        current, body=body, negative=resolved_negative, params=resolved_params
    ):
        # 三键与当前版一致 = 版本内容没变（§6.1「内容无变化」）。
        # 但记录级字段（标题/标签/备注/变量声明/kind/来源）可能在同一次保存里改了：
        # 它们**不进版本链**（一版=三键快照，§4.1），所以原地更新；
        # 只有连这些也没变时才真的是「什么都没动」。
        if meta == {
            "kind": current["kind"],
            "title": current["title"],
            "tags": current["tags"],
            "notes": current["notes"],
            "slots": current["slots"],
            "params": current["params"],
            "source": current["source"],
        }:
            raise MediaPromptError("内容无变化")
        out = {**current, **meta, "updated_at": now}
        errors = model.validate_record(out)
        if errors:
            raise MediaPromptInputError("记录不合法：" + "；".join(errors))
        store.write_json(path, out)
        _refresh_index(_load_all())
        return {
            "ok": True,
            "id": out["id"],
            "version": out["active"],  # 三键未变 → 版本号不动
            "created": False,
            "evicted": None,
        }
    appended = versions_mod.append_version(
        current,
        body=body,
        negative=resolved_negative,
        params=resolved_params,
        message=message or "",
        saved_at=now,
    )
    out = {**appended.record, **meta, "updated_at": now}
    errors = model.validate_record(out)
    if errors:
        raise MediaPromptInputError("记录不合法：" + "；".join(errors))
    store.write_json(path, out)
    _refresh_index(_load_all())
    return {
        "ok": True,
        "id": out["id"],
        "version": appended.version["v"],
        "created": False,
        "evicted": appended.evicted,
    }


# ── 写面：删除 / 星标 / 恢复 ────────────────────────────────────────


@_serialized
def delete_prompt(pid: Any) -> dict[str, Any]:
    """硬删（§6.1「硬删，界面二次确认」）——移除文件，不进墓碑。

    提示词是**用户手写资产**而非采集物：留墓碑只会让「同名再建」撞上一个看不见
    的占位（与素材库的 immutable 追加式语义不同，这里没有血统要保护）。
    """
    try:
        path = store.record_path(pid)
    except ValueError as exc:
        raise MediaPromptInputError(str(exc)) from None
    if not store.delete_file(path):
        raise MediaPromptError(f"提示词不存在: {pid}")
    _refresh_index(_load_all())
    return {"ok": True}


@_serialized
def star_prompt(pid: Any, starred: Any) -> dict[str, Any]:
    """星标（§6.1 `prompt_star`）——只改记录级 `starred`，不追加版本。

    星标是「怎么找」而非「写了什么」：进版本链会把 50 版配额消耗在整理动作上，
    改写 `updated_at` 则会让这一行在按 updated 排序的列表里跳到顶部——所以时钟
    不动，只有保存/恢复（内容真的变了）才推进它。
    """
    if not isinstance(starred, bool):
        raise MediaPromptInputError("starred 必须是布尔值")
    try:
        path = store.record_path(pid)
    except ValueError as exc:
        raise MediaPromptInputError(str(exc)) from None
    record = _load(path)
    if record is None:
        raise MediaPromptError(f"提示词不存在: {pid}")
    if record["starred"] == starred:
        return {"ok": True, "starred": starred}  # 幂等：同值不写盘
    store.write_json(path, {**record, "starred": starred})
    _refresh_index(_load_all())
    return {"ok": True, "starred": starred}


@_serialized
def restore_prompt(pid: Any, version: Any) -> dict[str, Any]:
    """恢复旧版 = 追加一个新版本（§6.1「追加一个新版本」）。

    版本号非真整数 → 400（形状错）；版本不存在 → 业务失败（「版本不存在」）。
    """
    if isinstance(version, bool) or not isinstance(version, int):
        raise MediaPromptInputError("version 必须是整数版本号")
    try:
        path = store.record_path(pid)
    except ValueError as exc:
        raise MediaPromptInputError(str(exc)) from None
    record = _load(path)
    if record is None:
        raise MediaPromptError(f"提示词不存在: {pid}")
    now = _now_iso()
    try:
        appended = versions_mod.restore_version(record, version, saved_at=now)
    except versions_mod.VersionError as exc:
        raise MediaPromptError(str(exc)) from None
    # 恢复=「这一版成为当前版」：记录级 params 同步跟随该版快照（否则编辑器与
    # W2 的默认值会继续拿恢复之前那套画幅/档案）。
    out = {
        **appended.record,
        "params": dict(appended.version.get("params") or {}),
        "updated_at": now,
    }
    # 恢复是**修复手段**，不能被记录级字段挡死（评审 2026-11-30 第 7 条）：一条经导入
    # 进来的人工编辑记录可能 title 90 字（导入是读宽口径），此时若按严校验，「恢复旧版」
    # 会直接失败且不告诉用户原因——用户正在处理的就是「这份内容怎么不对」，最需要的恰恰
    # 是恢复。所以只把**结构 / 类型**问题当致命（那是真写不了的坏记录），长度超限不阻断，
    # 改为在响应里如实回报 `warnings`，前端照此提示「记录级字段仍超限，保存前请改」。
    errors = model.validate_record(out)
    if errors:
        # 区分「结构/类型坏」（真写不了，拒）与「只是超长」（读宽进来的记录，放行并回报）
        fatal = model.validate_record(out, lax_limits=True)
        if fatal:
            raise MediaPromptError("恢复后记录不合法：" + "；".join(fatal))
    over_limit = [msg for msg in errors]
    store.write_json(path, out)
    _refresh_index(_load_all())
    result: dict[str, Any] = {
        "ok": True, "version": appended.version["v"], "evicted": appended.evicted,
    }
    if over_limit:
        result["warnings"] = over_limit
    return result


# ── 写面：统计计数（W2，§7.1：预览与采纳各 +1）─────────────────────


STAT_KEYS: tuple[str, ...] = ("previewed", "adopted")


@_serialized
def bump_stats(
    pid: Any, key: Any, *, now: str | None = None, version: Any = None
) -> dict[str, Any]:
    """给一条记录的统计计数 +1（`previewed` / `adopted`），并刷新 `last_used_at`。

    调用方是 `media_gen_service.preview/adopt`（经 `_bump_prompt_stat`）——两者
    都发生在生成动作的**成功路径**上，所以这里只处理「记录还在、能写」的正常面：
    记录不存在 → `MediaPromptError`（调用方吞掉，生成照常完成）；key 不在
    `STAT_KEYS` → `MediaPromptInputError`（编码错误，不是用户输入）。

    `version`（这次生成所用的版本号）给了就同批记进 `stats.versions[<v>]`
    （§4.4「按版本的预览/采纳拆行」）；没给只计记录级。

    **不动 `updated_at`**：统计是使用痕迹不是内容变化——把一条提示词用了一次
    就让它跳到「最近更新」最上面，会把列表排序变成「最近用过」。
    """
    if key not in STAT_KEYS:
        raise MediaPromptInputError(f"统计键必须是 {'/'.join(STAT_KEYS)} 之一: {key!r}")
    try:
        path = store.record_path(pid)
    except ValueError as exc:
        raise MediaPromptInputError(str(exc)) from None
    record = _load(path)
    if record is None:
        raise MediaPromptError(f"提示词不存在: {pid}")
    stats = dict(record["stats"])
    stats[key] = int(stats.get(key) or 0) + 1
    stats["last_used_at"] = now or _now_iso()
    version_no = versions_mod._version_number(version)
    if version_no is not None:
        per_version = dict(stats.get("versions") or {})
        counts = dict(per_version.get(str(version_no)) or {})
        counts[key] = int(counts.get(key) or 0) + 1
        per_version[str(version_no)] = counts
        stats["versions"] = per_version
    store.write_json(path, {**record, "stats": stats})
    return {"ok": True, "stats": stats}


# ── 写面：从预览回填（W2 §6.1 `prompt_from_preview` / §7.3）────────


_MATERIAL_ID_RE = re.compile(r"^[0-9a-f]{12}$")


def _sidecar_from_material(material_id: Any) -> dict[str, Any]:
    """已采纳预览的旁车替身（闭环收口验收 2026-12-02）：采纳即删旁车，采纳之后「存为提示词」
    只能从采纳产物的 meta 回填——`prompt` / `profile` / `prompt_id` 是旁车进 meta 的同名键
    （media_gen_service._sidecar_extras）。`size` 不回填：meta 只记成图实测像素，不是发给
    接口的画幅档，拿它当记录的画幅会被模型档位校验拒掉。素材不存在 / 形状错 →
    MediaPromptError / MediaPromptInputError。"""
    from . import materials_service

    if not isinstance(material_id, str) or not _MATERIAL_ID_RE.match(material_id):
        raise MediaPromptInputError(f"material_id 必须是 12 位 hex: {material_id!r}")
    row = materials_service.get_material(material_id)
    if row is None:
        raise MediaPromptError(f"素材不存在或已删除: {material_id}")
    meta = (row.get("payload") or {}).get("meta") or {}
    return {
        "prompt": str(meta.get("prompt") or ""),
        "profile": str(meta.get("profile") or ""),
        "prompt_id": str(meta.get("prompt_id") or ""),
    }


@_serialized
def prompt_from_preview(*, preview_id: Any, title: Any = None, material_id: Any = None) -> dict[str, Any]:
    """从素材库生成面板的预览建一条记录（`source.origin="history"`，§7.3）。

    `material_id`（可选）：预览已随采纳删除时按采纳产物回填（前端设计 §四「存为新提示词」
    是采纳之后的动作，而采纳即删旁车——§2.2-2）；旁车还在时以旁车为准。

    **并发**：本函数「查重（_load_all）→ save_prompt」是两次独立取锁的 check-then-act，
    不加锁时两线程同起会各自判定「无重」并各建一条（实测 40/40 轮出 2 条）。
    加 `@_serialized` 后整段串行；`_LOCK` 是 RLock，内层 save_prompt 重复取锁安全。

    **没有 `prompt_id`** 的预览（用户在素材库直接手写生成）→ 「存为提示词」：
    旁车里的 `prompt` 是那次真正发给模型的文本（`{{}}` 早已被替换或本来就
    没有变量），所以回填得到的是**无变量的正文**；`source.ref` 记的是预览 id
    （哪次生成来的）。老旁车（扩展键都没有）同样能回填。

    **带 `prompt_id`** 的预览（素材库「从提示词库选」后生成）→ 库里本就有这条：
    记录还在就回它本身（`existing=True`，不建重复记录——评审 2026-11-30）；记录
    已被删才按手写预览回填一条 history 记录。

    手写预览重复回填同样去重：已有一条 `source.origin="history"` 且 `source.ref`
    等于这个 `preview_id` 的记录 → 回它（`existing=True`），不再建第二条。

    预览不存在/过期/损坏 → `MediaPromptError`（业务失败：前端提示「预览已过期，
    请重新生成」）；`preview_id` 形状错 → `MediaPromptInputError`（400）。
    标题缺省取正文前 40 字（与服务层采纳的默认标题同口径）。
    """
    from . import media_gen_service  # 兄弟服务，延迟导入避免模块级环

    try:
        sidecar = media_gen_service.read_preview_sidecar(preview_id)
    except media_gen_service.MediaGenServiceError as exc:
        # 形状错与「预览不存在」在服务层是同一个异常类：按 preview_id 形状分流
        shaped = (
            isinstance(preview_id, str)
            and media_gen_service._PREVIEW_ID_RE.match(preview_id)
        )
        if not shaped:
            raise MediaPromptInputError(str(exc)) from None
        if material_id is None:
            raise MediaPromptError(str(exc)) from None
        sidecar = _sidecar_from_material(material_id)  # 采纳后旁车已删：按采纳产物回填
    from_id = sidecar.get("prompt_id")
    if isinstance(from_id, str) and from_id:
        try:
            origin = get_prompt(from_id)["record"]
        except (MediaPromptError, MediaPromptInputError):
            origin = None  # 原记录已删/坏：按手写预览回填
        if origin is not None:
            return {
                "ok": True,
                "id": origin["id"],
                "version": int(origin.get("active") or 0),
                "title": str(origin.get("title") or ""),
                "existing": True,
            }
    body = str(sidecar.get("prompt") or "").strip()
    if not body:
        raise MediaPromptError(f"预览里没有提示词文本，无法回填: {preview_id}")
    # 同一张手写预览重复「存为提示词」→ 回已有那条（按 source.ref 认）。回填故意不删
    # 预览，而按钮成功后即恢复可点：不查重会建出两条内容相同的 history（评审 2026-11-30）。
    for existing in _load_all():
        source = existing.get("source") or {}
        if source.get("origin") == "history" and source.get("ref") == str(preview_id):
            return {
                "ok": True,
                "id": existing["id"],
                "version": int(existing.get("active") or 0),
                "title": str(existing.get("title") or ""),
                "existing": True,
            }
    wanted_title = title.strip() if isinstance(title, str) else ""
    if not wanted_title:
        wanted_title = body[:40] + ("…" if len(body) > 40 else "")
    params: dict[str, str] = {}
    profile = sidecar.get("profile")
    if isinstance(profile, str) and profile:
        params["profile"] = profile
    size = sidecar.get("size")
    if isinstance(size, str) and size:
        params["size"] = size
    result = save_prompt(
        title=wanted_title,
        body=body,
        params=params,
        origin="history",
        ref=str(preview_id),
    )
    return {"ok": True, "id": result["id"], "version": result["version"]}


# ── 读面：生成计划（W2，§6.2 服务端渲染的唯一事实源）────────────────


def generation_plan(
    pid: Any,
    *,
    values: Any = None,
    size: Any = None,
    profile: Any = None,
    negative_prompt: Any = None,
) -> Any:
    """读记录 → 渲染 → 生成计划（返回 `core.prompts.generate.GenerationPlan`）。

    缺值 → `MediaPromptMissingSlotsError`（`MediaPromptInputError` 的子类，**不是**
    `MediaPromptError`——两者在表现层映射到不同状态面：400 vs 200 `{ok:false}`；
    文案「缺少变量：主题、风格」，§6.2 明文「缺值即 400」）；填值超长 →
    `MediaPromptInputError`（400，上限见 core/prompts/model）。请求显式给的
    `size/profile/negative_prompt` 覆盖记录里的（§6.2）；记录里的画幅若是
    比例（`16:9`）在 `generate.resolve_size` 换成像素串。
    """
    from ..core.prompts import generate as generate_mod
    from ..core.prompts.slots import SlotError, SlotValueError

    try:
        path = store.record_path(pid)
    except ValueError as exc:
        raise MediaPromptInputError(str(exc)) from None
    record = _load(path)
    if record is None:
        raise MediaPromptError(f"提示词不存在: {pid}")
    try:
        return generate_mod.plan_from_record(
            record,
            values=values,
            size=size.strip() if isinstance(size, str) and size.strip() else None,
            profile=profile.strip() if isinstance(profile, str) and profile.strip() else None,
            negative_prompt=(
                negative_prompt.strip()
                if isinstance(negative_prompt, str) and negative_prompt.strip()
                else None
            ),
        )
    except SlotError as exc:
        # 缺值是**可读的业务失败**（「缺少变量：…」），但 §6.2 要求它落在 400 面。
        # 用专门的子类让表现层分流：MediaPromptError → 200，本类 → 400。
        raise MediaPromptMissingSlotsError(str(exc), exc.missing) from None
    except SlotValueError as exc:
        raise MediaPromptInputError(str(exc)) from None


# ── 导出 / 导入 / 起步模板（W4，§3.1 F7/F8、§4.4、§6.1）────────────────


def _occupied_ids() -> set[str]:
    """盘上已占用的 id = 记录目录里的文件名（与 save_prompt 定新 id 同一真相源）。

    取文件名而不取 `_load_all()`：读不出来的坏文件也是「id 被占用」——漏掉它，
    导入就会用 os.replace 把它整个顶掉（W1 缺陷修复批的「坏文件不再被覆盖」
    在导入面同样成立）。
    """
    return {path.stem for path in store.record_paths()}


def _prepare_all(
    items: list[Any], *, origin: str, now: str, on_error: Callable[[Exception], ValueError]
) -> list[dict[str, Any]]:
    """逐项「外部记录 → 可落盘记录」；任一项不合法即抛（调用方决定它是 400 还是业务失败）。"""
    prepared: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        try:
            prepared.append(
                transfer.prepare_item(item, origin=origin, now=now, index=index)
            )
        except transfer.TransferError as exc:
            raise on_error(exc) from None
    return prepared


def export_prompts(*, ids: Any = None) -> dict[str, Any]:
    """导出（§6.1 `GET /api/prompts/export?ids=a,b`）→ `{ok, data:{schema, exported_at, items}}`。

    不给 `ids` = 全库，顺序同列表缺省（按更新时间倒序）；给了 = 只导这些，**按
    给的顺序**、重复的 id 只出一次。id 形状错 → `MediaPromptInputError`（400）；
    形状对但不存在 → `MediaPromptError`（业务失败：用户点名要的那条已经没了，
    不能静默给一份少一条的备份）。
    """
    if ids is None:
        rows = sorted(
            _load_all(),
            key=lambda record: (record["updated_at"], record["id"]),
            reverse=True,
        )
    else:
        if not isinstance(ids, list) or any(not isinstance(pid, str) for pid in ids):
            raise MediaPromptInputError("ids 必须是提示词 id 列表（逗号分隔，可省略）")
        rows, seen = [], set()
        for pid in ids:
            try:
                path = store.record_path(pid)
            except ValueError as exc:
                raise MediaPromptInputError(str(exc)) from None
            if path.stem in seen:
                continue
            record = _load(path)
            if record is None:
                raise MediaPromptError(f"提示词不存在: {path.stem}")
            seen.add(path.stem)
            rows.append(record)
    return {"ok": True, "data": transfer.export_envelope(rows, exported_at=_now_iso())}


@_serialized
def import_prompts(
    *, items: Any, on_conflict: Any = transfer.CONFLICT_SKIP
) -> dict[str, Any]:
    """导入（§6.1 `POST /api/action/prompt_import {items, on_conflict}`）→ `{ok, imported, skipped}`。

    **要么全进、要么一条不进**：先逐项校验、再规划冲突、最后才落盘——第 N 项
    坏了不会留下前 N-1 项已写入的半截导入。写盘阶段自身的 I/O 错误不在这个保证
    内（原样抛给上层成 500，此前已写入的文件保留）。

    冲突 = id 已被盘上的文件占用（含读不出来的坏文件，见 `transfer.plan_import`）：
    `skip` 跳过并计数；`rename` 改名落盘（`foo` → `foo-2`）。进库的记录来源
    一律记为 `import`。

    `items` 不是列表 / `on_conflict` 不在枚举内 / 任一项不合法 →
    `MediaPromptInputError`（400，带 `items[i]` 定位），此时**没有写任何文件**。
    """
    if not isinstance(items, list):
        raise MediaPromptInputError("items 必须是提示词记录列表（导出文件里 data.items 的内容）")
    if on_conflict not in transfer.CONFLICT_POLICIES:
        raise MediaPromptInputError(
            f"on_conflict 必须是 {'/'.join(transfer.CONFLICT_POLICIES)} 之一: {on_conflict!r}"
        )
    prepared = _prepare_all(
        items, origin="import", now=_now_iso(),
        on_error=lambda exc: MediaPromptInputError(str(exc)),
    )
    plan, skipped = transfer.plan_import(prepared, _occupied_ids(), on_conflict=on_conflict)
    for record in plan:
        path = store.record_path(record["id"])
        # 兜底同 save_prompt：规划与落盘之间盘上多了同名文件（跨进程）也绝不用 os.replace 顶掉
        if path.exists():
            raise MediaPromptError(
                f"提示词 id 已被占用，拒绝覆盖已有文件: {path}（请修复或移走该文件后重试）"
            )
        store.write_json(path, record)
    if plan:   # 一条都没进（空批 / 全部跳过）就不碰文件系统，连派生索引也不刷
        _refresh_index(_load_all())
    return {"ok": True, "imported": len(plan), "skipped": skipped}


def seed_templates() -> list[dict[str, Any]]:
    """包内起步模板 → 可落盘记录（`source.origin="seed"`）。纯读，不写盘。

    模板损坏（装包时漏装了键 / 文件被改坏）→ `MediaPromptError`：这是安装包的
    问题，不是用户的输入错，不该报 400。**单条坏也整批拒**（评审 2026-11-30 第
    2 条）：静默少载会让「6 条」变成 5 条而界面只看到 `{ok:true}`，用户无从判断
    是装包坏了还是本来就少——与「一条都读不到要报错」同一条理由。
    """
    raw = store.read_seed_templates()
    broken = [item for item in raw if isinstance(item, dict) and "seed_error" in item]
    if broken:
        names = "、".join(str(item.get("seed_file")) for item in broken)
        raise MediaPromptError(f"起步模板损坏：{names}（{broken[0].get('seed_error')}）")
    return _prepare_all(
        raw, origin="seed", now=_now_iso(),
        on_error=lambda exc: MediaPromptError(f"起步模板损坏：{exc}"),
    )


@_serialized
def seed_prompts() -> dict[str, Any]:
    """载入起步模板（§6.1 `POST /api/action/prompt_seed`）→ `{ok, added:[id…]}`。

    **幂等**（§6.1「已存在的不重复」）：按模板 id 认——盘上已有同 id 的文件就
    跳过，不覆盖、不另起一条，用户改过 / 星标过的那条原样保留；删掉之后再点
    一次会重新载入（它已经不在库里了）。`added` 只列这次新写入的 id。

    一条模板都读不到（package-data 漏装）→ `MediaPromptError`：回 `{added: []}`
    等于让「载入起步模板」静默地什么都没做，用户无从判断是模板都载过了还是装包坏了。
    """
    templates = seed_templates()
    if not templates:
        raise MediaPromptError(
            "起步模板缺失：安装包可能不完整（缺 core/prompts/seed_data），请重新安装"
        )
    occupied = _occupied_ids()
    added: list[str] = []
    for record in templates:
        if record["id"] in occupied:
            continue
        path = store.record_path(record["id"])
        if path.exists():  # pragma: no cover - occupied 取自同一份目录清单；跨进程兜底同 save_prompt
            raise MediaPromptError(
                f"提示词 id 已被占用，拒绝覆盖已有文件: {path}（请修复或移走该文件后重试）"
            )
        store.write_json(path, record)
        occupied.add(record["id"])
        added.append(record["id"])
    if added:
        _refresh_index(_load_all())
    return {"ok": True, "added": added}
