"""提示词库服务层 · 版本恢复、统计计数、预览回填与生成计划（L3）。"""
from __future__ import annotations

import re
from typing import Any

from ..core.prompts import model, versions as versions_mod
from ..infra import media_prompt_store as store
from ..jobs.store import now_iso as _now_iso
from .media_prompt_query import (
    MediaPromptError,
    MediaPromptInputError,
    MediaPromptMissingSlotsError,
    _load,
    _load_all,
    _refresh_index,
    _serialized,
    get_prompt,
)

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
    from .media_prompt_service import save_prompt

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

