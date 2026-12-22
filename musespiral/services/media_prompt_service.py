"""提示词库服务层（L3 门面 + 写面核心：保存 / 删除 / 星标）。

读面与索引拆至 `media_prompt_query.py`，版本/回填/计划拆至 `media_prompt_versions.py`，
导入/导出/起步模板拆至 `media_prompt_transfer.py`；本模块保持 100% 向后兼容导出。
"""
from __future__ import annotations

import hashlib
from typing import Any

from ..core.prompts import model, versions as versions_mod
from ..core.prompts.model import _clean_str
from ..infra import media_prompt_store as store
from ..jobs.store import now_iso as _now_iso
from .media_prompt_query import (  # noqa: F401
    EXCERPT_CHARS,
    SORT_CREATED,
    SORT_TITLE,
    SORT_UPDATED,
    SORTS,
    MediaPromptError,
    MediaPromptInputError,
    MediaPromptMissingSlotsError,
    _LOCK,
    _excerpt,
    _item,
    _load,
    _load_all,
    _match,
    _refresh_index,
    _serialized,
    get_prompt,
    list_prompts,
    tag_counts,
)
from .media_prompt_versions import (  # noqa: F401
    STAT_KEYS,
    _MATERIAL_ID_RE,
    _sidecar_from_material,
    bump_stats,
    generation_plan,
    prompt_from_preview,
    restore_prompt,
)
from .media_prompt_transfer import (  # noqa: F401
    _occupied_ids,
    _prepare_all,
    export_prompts,
    import_prompts,
    seed_prompts,
    seed_templates,
)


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
