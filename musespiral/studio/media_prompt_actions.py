"""Studio 提示词中心（W1）——四条 POST 动作 + 两条 GET 读面（契约 §6.1 本批范围）。

本批交付（设计 §6.1 中除 copilot / from_preview / import / export / seed 之外全部）：

  POST /api/action/prompt_save     {id?, title, body, negative?, params?, tags?,
                                    notes?, slots?, message?} → {ok, id, version, created, evicted}
  POST /api/action/prompt_delete   {id}                       → {ok}
  POST /api/action/prompt_star     {id, starred}              → {ok, starred}
  POST /api/action/prompt_restore  {id, version}              → {ok, version, evicted}
  GET  /api/prompts?kind=&q=&tag=&starred=&sort=              → {ok, total, items}
  GET  /api/prompt?id=                                        → {ok, record, negative_policy}

W2 评审修正（2026-11-30，端到端场景 6）：`GET /api/prompt` 多带 `negative_policy`
（这条记录生效档案的负向取舍 `{send, dialect, negative, hint}`）——§4.3「界面给出
一句说明」的数据面，前端在使用面板直接显示 `hint`，不自行拼文案。

W3 AI 起草（2026-11-30，设计 §6.1/§6.4/§7.2）：本文件 +1（`prompt_copilot`，起草与
打磨两个任务键的 HTTP 面）。结果只是草稿，本文件没有任何动作替用户写库——入库只
发生在 `prompt_save`。

W4 导入导出与起步模板（2026-11-30，设计 §3.1 F7/F8、§4.4、§6.1）：本文件 +3——

  POST /api/action/prompt_import  {items, on_conflict?}        → {ok, imported, skipped}
  POST /api/action/prompt_seed    无                          → {ok, added:[id…]}（幂等）
  GET  /api/prompts/export?ids=    可空                       → {ok, data:{schema, exported_at, items}}

导入与导出是同一种 JSON（导出信封的 `items` 原样 POST 回来）；入参错 400 且**一条
不写**（服务层先全量校验再落盘）。

错误双层语义（沿用 media_actions 的分层，设计 §6.1 第 1 段）：
  - `MediaPromptInputError` / `_HttpError(400)` = 形参不合法 → 400；
  - `MediaPromptError` = 业务失败（「内容无变化」「提示词不存在」「版本不存在」；
    copilot 另加「LLM 返回的结构不可用」）→ **200 + {ok:false, error}**（前端在
    各自的表单/行上显示，不是整页报错）；
  - `AIError`（copilot 独有：对话能力未配置 / 预算触顶 / 调用失败）同样是
    200 + `{ok:false, error}`，同 generate_image 与 editor ai-action 的降级面。

confirm 闸门由 server.py 全局收口（POST 一律 confirm:true，契约 §1.2）；入参形状
校验在本层，业务规则全在 `services/media_prompt_service` 与
`services/media_prompt_copilot`（它们再委托 core/prompts）。

GET 载荷放同一模块而非独立 `*_payload.py`：这两条读面的投影（items 八键 + excerpt）
已经由服务层的 `list_prompts` 定形，本层只做 query 解析与错误分层，没有第二个
职责需要分文件（visual_payload 的分家理由是「载荷构造复杂」，这里不是）。
"""
from __future__ import annotations

from typing import Any

from ..core.prompts import transfer
from ..core.prompts import versions as versions_mod
from ..infra.ai import AIError
from ..infra.ai import profiles as ai_profiles
from ..services import media_prompt_copilot as copilot
from ..services import media_prompt_service as prompts
from .media_actions import _negative_policy
from .security import (
    _HttpError,
    _StudioContext,
    _error_payload,
    _query_str,
    _sanitize_error,
)

# starred query 的真值串（`?starred=1`；其余一律按假——列表筛选不缺省为「只看星标」）
_TRUE_STRS: tuple[str, ...] = ("1", "true", "yes", "on")


def _business(fn, ctx: _StudioContext, *args, **kwargs):
    """调用服务层并把可读错误映射到各自的状态面。

    `MediaPromptInputError`（形参/形状）→ 400；`MediaPromptError`（业务语义）
    → 200 `{ok:false, error}`（「内容无变化」「版本不存在」这类要显示在表单/
    行上，不是整页报错）；`AIError`（copilot 的未配置 / 预算触顶 / 调用失败）
    → 同样 200 `{ok:false, error}`。

    三类都过脱敏管道：全仓 20+ 处业务失败载荷都走它（路径/密钥打码 +
    200 字符截断），这里手写 `{"ok": False, "error": str(exc)}` 会让本域成为
    唯一不过脱敏管道的出口。
    """
    try:
        return fn(*args, **kwargs)
    except prompts.MediaPromptInputError as exc:
        raise _HttpError(400, _sanitize_error(exc, ctx.root)) from None
    except (prompts.MediaPromptError, AIError) as exc:
        return _error_payload(exc, ctx.root)


# ── POST 动作 ──────────────────────────────────────────────────────


def _action_prompt_save(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/prompt_save（新建或追加一版）。

    `id` 缺省=新建（id 由标题派生）；给了=改已有。正文/负向/参数三键与当前版
    完全相同 → 200 `{ok:false, error:"内容无变化"}`（§6.1 明文，不多追加一版）。
    """
    pid = data.get("id")
    if pid is not None and not isinstance(pid, str):
        raise _HttpError(400, "id 必须是字符串（可省略——省略即新建）")
    # 这里不做非空校验：服务层区分「空串 = 新建」与「非空 = 改已有」，
    # 校验只留一处（避免两处口径漂移）
    return _business(
        prompts.save_prompt, ctx,
        pid=pid,
        title=data.get("title"),
        body=data.get("body"),
        negative=data.get("negative"),
        params=data.get("params"),
        tags=data.get("tags"),
        notes=data.get("notes"),
        slots=data.get("slots"),
        message=data.get("message"),
        kind=data.get("kind"),
        origin=data.get("origin"),
        ref=data.get("ref"),
    )


def _action_prompt_delete(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/prompt_delete {id}——硬删（界面二次确认；confirm 闸门在 server）。"""
    pid = data.get("id")
    if not isinstance(pid, str) or not pid.strip():
        raise _HttpError(400, "缺少必填字段 id")
    return _business(prompts.delete_prompt, ctx, pid.strip())


def _action_prompt_star(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/prompt_star {id, starred}——记录级星标，不追加版本。"""
    pid = data.get("id")
    if not isinstance(pid, str) or not pid.strip():
        raise _HttpError(400, "缺少必填字段 id")
    if "starred" not in data:
        raise _HttpError(400, "缺少必填字段 starred（布尔值）")
    return _business(prompts.star_prompt, ctx, pid.strip(), data.get("starred"))


def _action_prompt_restore(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/prompt_restore {id, version}——恢复=追加一个新版本。"""
    pid = data.get("id")
    if not isinstance(pid, str) or not pid.strip():
        raise _HttpError(400, "缺少必填字段 id")
    version = data.get("version")
    # 形状与值域一起判：0/-1 不是「版本不存在」（那是业务态），而是根本不可能
    # 存在的版本号——与字符串/布尔同属形参错误，统一 400，避免同一端点里
    # 「非整数 → 400 / 0 与 -1 → 200」的分裂。
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise _HttpError(400, "version 必须是 ≥1 的整数版本号")
    return _business(prompts.restore_prompt, ctx, pid.strip(), version)


def _note_profile(data: dict[str, Any]) -> str | None:
    """起草 / 打磨的 `profile` → 用来查方言说明的媒体档案名（缺省 = media_default）。

    **与 generate_image 的 `_optional_profile` 故意不同**：那里档案必须存在且配齐
    （它决定真的出图，配错就出不了图，400 是对的）；这里 `profile` 只决定拼进消息的
    一句「目标模型说明」——方言说明**与起草无关**，用错的档案名最多让那句说明不够准。
    提示词记录里存着已删除 / 半配置的档案键是常态（记录只存档案键，档案可以后删；
    编辑器下拉会把该值原样选中并发出来），若照 `_optional_profile` 的做法 400，起草
    会被一个毫不相干的媒体配置问题挡住（评审 2026-11-30 第 3 条实测：`half` → 400
    「媒体档案未配置」、`stale` → 400「档案不存在」）。

    所以这里只在**类型**上严格（非字符串 400），档案名找不到或没配齐就**回落到
    media_default**（返回 None，与「没给」同一语义）——不阻断、也不静默假装用上了
    那个档案（回落本身是方言判定的既有缺省，不是猜）。
    """
    profile = data.get("profile")
    if profile is None:
        return None
    if not isinstance(profile, str):
        raise _HttpError(400, "profile 必须是媒体档案名（字符串，可省略）")
    name = profile.strip()
    if not name:
        return None
    known = ai_profiles.list_media_profiles().get("profiles") or {}
    cfg = ai_profiles.load_media_profile(name) if name in known else {}
    if not (cfg.get("base_url") and cfg.get("model")):
        return None   # 不存在 / 没配齐：方言说明回落到 media_default
    return name


def _action_prompt_copilot(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/prompt_copilot（W3，设计 §6.1/§6.4/§7.2）。

    `{mode: compose|refine, kind?, idea?, prompt?, feedback?, reroll?, count?, lang?,
    profile?}` → `{ok, candidates:[{title, body, negative}], critique?}`。起草给
    `idea`（一句话想法），打磨给 `prompt`（当前提示词）；`reroll:true` 是「换一批」。
    **结果只是草稿**：本动作不写提示词库，入库只发生在用户点「保存」（prompt_save）。

    可选 `profile`（媒体档案名）只决定拼进消息的「目标模型说明」取哪个档案的方言
    ——模型差异以数据形式进消息（§6.4），判定走 `_negative_policy` 这个唯一点；
    省略 = media_default。**档案不存在 / 没配齐不 400**（只回落 media_default）：
    这个字段与起草无关，不能被一个不相干的媒体配置问题挡住（见 `_note_profile`）。
    """
    profile = _note_profile(data)
    return _business(
        copilot.draft, ctx,
        mode=data.get("mode"),
        kind=data.get("kind"),
        idea=data.get("idea"),
        prompt=data.get("prompt"),
        feedback=data.get("feedback"),
        reroll=data.get("reroll", False),
        count=data.get("count"),
        lang=data.get("lang"),
        negative_policy=_negative_policy(profile),
    )


def _action_prompt_import(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/prompt_import {items, on_conflict?}（W4，设计 §6.1）。

    `items` = 导出文件里 `data.items` 的内容（提示词记录列表）；`on_conflict`
    省略 = `skip`。枚举值域归服务层判（一处口径），本层只拦类型错。
    """
    items = data.get("items")
    if not isinstance(items, list):
        raise _HttpError(400, "缺少必填字段 items（提示词记录列表，即导出文件里的 data.items）")
    on_conflict = data.get("on_conflict", transfer.CONFLICT_SKIP)
    if not isinstance(on_conflict, str):
        raise _HttpError(400, "on_conflict 必须是 skip 或 rename（可省略，缺省 skip）")
    return _business(prompts.import_prompts, ctx, items=items, on_conflict=on_conflict)


def _action_prompt_seed(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/prompt_seed（W4，设计 §6.1）——载入包内起步模板，幂等。

    无入参。已存在的模板（按 id 认）不重复写入，`added` 只列这次新进的。
    """
    return _business(prompts.seed_prompts, ctx)


# ── GET 读面 ───────────────────────────────────────────────────────


def _prompts_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/prompts：列表 + 筛选（kind / q / tag / starred / sort）。

    筛选值非法 → 400（服务层 `MediaPromptInputError`）；静默空列表会让用户以为
    「库里没有」，排查方向整个跑偏。
    """
    starred_raw = _query_str(query, "starred")
    starred = (starred_raw or "").lower() in _TRUE_STRS
    return _business(
        prompts.list_prompts, ctx,
        kind=_query_str(query, "kind"),
        q=_query_str(query, "q"),
        tag=_query_str(query, "tag"),
        starred=starred,
        sort=_query_str(query, "sort") or prompts.SORT_UPDATED,
    )


def _prompt_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/prompt?id=：单条记录（含全部版本与当前版指针）+ 负向取舍。

    id 缺失 → 400；形状错 → 400；形状对但不存在 → 200 `{ok:false, error:"提示词不存在"}`
    （前端从列表里剔掉该行，而不是整页报错）。

    `negative_policy` = 这条记录生效档案的负向取舍（当前版 params.profile →
    记录 params.profile → media_default；与生成路径 `plan_from_record` 同一取值
    顺序）。前端据 `send=false` 且当前版带负向文本时显示 `hint`（§4.3）。
    """
    pid = _query_str(query, "id")
    if not pid:
        raise _HttpError(400, "缺少必填参数 id")
    payload = _business(prompts.get_prompt, ctx, pid)
    record = payload.get("record") if isinstance(payload, dict) else None
    if isinstance(record, dict):
        current = versions_mod.current_version(record) or {}
        params = current.get("params") or record.get("params") or {}
        profile = params.get("profile") if isinstance(params, dict) else None
        # 手改文件里的档案键可能不是字符串：按「没指定档案」走 media_default，不 500
        payload["negative_policy"] = _negative_policy(
            profile if isinstance(profile, str) and profile else None
        )
    return payload


def _prompts_export_payload(
    ctx: _StudioContext, query: dict[str, list[str]]
) -> dict[str, Any]:
    """GET /api/prompts/export?ids=a,b：导出（W4，设计 §6.1）。

    `ids` 省略 / 空 = 全库；逗号分隔的多余空白与空段忽略（`ids=a,,b` 与 `a,b`
    同义）。id 形状错 → 400；形状对但不存在 → 200 `{ok:false, error:"提示词不存在"}`
    ——与单条详情同一分流。
    """
    raw = _query_str(query, "ids")
    ids = [part.strip() for part in raw.split(",") if part.strip()] if raw else None
    return _business(prompts.export_prompts, ctx, ids=ids or None)
