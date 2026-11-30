"""Studio G1 媒体动作（文生图三动作 + 预览字节流）+ W2 从预览回填。

  - POST /api/action/generate_image：同步生成（refine preview 同判例——
    图像生成秒级~十秒级、**不建 job**（调研 §7.1「图像同步不建 job（正确）」；
    job result 持久化=预览留痕，违反「拒绝即消失不留痕」）。MediaGenError
    → 200 {ok:false} 降级面（AI 未配置/白名单拒/网络错，同 refine AIError 面）。
    可选 profile=媒体档案名（D3 2026-11-29：模型由档案决定，前端不再发
    params.model）——档案不存在/未配置 → 400 可读（形参错误，不是业务降级）。
    W2（2026-11-30）：可选 prompt_id + values——以记录为准，服务端渲染
    （缺值 400「缺少变量：…」），记录 params 作默认、请求 size/profile 可覆盖，
    负向按方言表决定是否随请求发送；出参 +rendered/+prompt_version。
  - POST /api/action/adopt_generated：同步瞬时本地搬正（零网络）。
  - POST /api/action/media_verify：探活三态，永不 4xx/5xx 业务失败。
  - GET /api/media/preview?id=：预览字节流（A-2 服务端临时文件的消费面——
    前端 <img src> 直指，不过 b64；与 /api/materials/file 同构不同域）。
  - POST /api/action/prompt_from_preview：预览 → 提示词记录（W2 §7.3；
    旁车读正文与档案，`source.origin="history"`）。

confirm 闸门由 server.py 全局收口（§1.2）；参数校验 400 在本层，业务
失败 200 {ok:false} 在服务层（错误双层语义 §1.3）。
"""
from __future__ import annotations

import re
from typing import Any

from ..infra.ai import profiles as ai_profiles
from ..infra.media_gen import MediaGenError
from ..services import media_gen_service
from ..core.prompts.dialects import negative_policy
from .security import (
    _HttpError,
    _StudioContext,
    _error_payload,
    _query_str,
    _sanitize_error,
)

# 尺寸形状（WxH，边 2-5 位数字——SiliconFlow/OpenAI 风格 size 串）
_SIZE_RE = re.compile(r"^\d{2,5}x\d{2,5}$")
# preview_id 形状（与 media_gen_service._PREVIEW_ID_RE 同款；HTTP 面独立声明）
_PREVIEW_ID_RE = re.compile(r"^[0-9a-f]{16}$")
# 透传参数白名单（P-2 2026-11-29，设计 §6.2）：只认负向提示，其余一律 400
_PARAMS_KEYS: tuple[str, ...] = ("negative_prompt",)
NEGATIVE_PROMPT_MAX_CHARS = 2000


def _optional_size(data: dict[str, Any]) -> str:
    size = data.get("size", "1024x1024")
    if not isinstance(size, str) or not _SIZE_RE.match(size.strip()):
        raise _HttpError(400, f"size 必须是 WxH 形态（如 1024x1024）: {size!r}")
    return size.strip()


def _optional_seed(data: dict[str, Any]) -> int | None:
    seed = data.get("seed")
    if seed is None:
        return None
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise _HttpError(400, "seed 必须是整数（可省略）")
    return seed


def _optional_params(data: dict[str, Any]) -> dict[str, Any] | None:
    """可选透传参数（P-2 白名单：只认 negative_prompt）。

    2026-11-29 收紧：旧实现只查「键非空」，`size`/`seed`/`n` 能被 params 覆盖、
    未知键静默放行——透传面没有类型就没有边界。现只认 `negative_prompt`
    （字符串，≤ 2000 字符），其余键/类型一律 400 可读中文（设计 §6.2）。
    空串/纯空白视同未给（不向生成 API 发空字段）。
    """
    params = data.get("params")
    if params is None:
        return None
    if not isinstance(params, dict):
        raise _HttpError(400, "params 必须是对象（只允许键 negative_prompt）")
    unknown = [k for k in params if k != "negative_prompt"]
    if unknown:
        allowed = "/".join(_PARAMS_KEYS)
        raise _HttpError(
            400,
            f"params 不接受键 {'、'.join(sorted(str(k) for k in unknown))}"
            f"（只允许 {allowed}——size/seed/model 走顶层字段或媒体档案）",
        )
    negative = params.get("negative_prompt")
    if negative is None:
        return None
    if not isinstance(negative, str):
        raise _HttpError(400, "params.negative_prompt 必须是字符串")
    text = negative.strip()
    if not text:
        return None
    if len(text) > NEGATIVE_PROMPT_MAX_CHARS:
        raise _HttpError(
            400,
            f"params.negative_prompt 过长（{len(text)} 字符，上限 {NEGATIVE_PROMPT_MAX_CHARS}）",
        )
    return {"negative_prompt": text}


def _optional_profile(data: dict[str, Any]) -> str | None:
    """可选媒体档案名（D3：模型由档案决定，前端不再发 params.model）。

    缺省/空串 = 回退 media_default（media_gen 同口径）；显式给名时必须在
    media 域档案表里且 base_url+model 齐全——不存在/未配置 → 400 可读
    （形参错误，不是生成业务失败，故不进 200 {ok:false} 降级面）。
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
    if name not in known:
        available = "/".join(sorted(known)) or "（空）"
        raise _HttpError(400, f"媒体档案不存在: {name}（可用: {available}）")
    cfg = ai_profiles.load_media_profile(name)
    if not (cfg.get("base_url") and cfg.get("model")):
        raise _HttpError(
            400,
            f"媒体档案「{name}」未配置：缺 base_url 或 model"
            f"（musespiral media config --profile {name}）",
        )
    return name


def _negative_policy(profile: str | None) -> dict[str, Any]:
    """生效档案的负向取舍 `{send, dialect, negative, hint}`（§4.3，W2）。

    模型名取**生效档案**（`profile` 显式时用它，否则 media_default）——记录里
    只存档案键（§4.1/§6.4），方言判定因此在这一层读一次档案表，不把模型名
    带进提示词记录或请求体。判定点唯一：发请求（`_negative_by_dialect`）与
    读面（`GET /api/prompt` 把 `hint` 带给前端，§4.3「界面给出一句说明」——
    前端直接显示，不自行拼文案）都从这里取。
    """
    name = profile if profile is not None else ai_profiles.resolve_media_profile_name()
    cfg = ai_profiles.load_media_profile(name) if name else ai_profiles.load_media_config()
    return negative_policy(cfg.get("model"))


def _negative_by_dialect(profile: str | None, negative: str | None) -> dict[str, Any] | None:
    """按方言表决定负向要不要随请求发出（§4.3，W2）：没有负向文本 → None；
    有则只在方言判定 `supported` 时成 `{"negative_prompt": …}`。"""
    if not negative:
        return None
    return {"negative_prompt": negative} if _negative_policy(profile)["send"] else None


def _prompt_plan(
    prompt_id: str,
    *,
    values: Any,
    size: Any,
    profile: str | None,
    negative_prompt: str | None,
) -> Any:
    """服务端渲染的唯一入口：记录 → 计划（缺值 → 400「缺少变量：…」，§6.2）。"""
    from ..services import media_prompt_service as prompts

    try:
        return prompts.generation_plan(
            prompt_id, values=values, size=size, profile=profile,
            negative_prompt=negative_prompt,
        )
    except prompts.MediaPromptInputError as err:
        raise _HttpError(400, _sanitize_error(err, None)) from None
    except prompts.MediaPromptError as err:
        # 记录不存在/预览侧问题：都是「给定 id 查不到东西」的形参面，400 更贴切
        raise _HttpError(400, _sanitize_error(err, None)) from None


def _action_generate_image(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/generate_image {prompt?, prompt_id?, values?, size?, seed?,
    params?, profile?}。

    W2（2026-11-30，§6.2）：给了 `prompt_id` 时以记录为准——服务端渲染，缺值
    即 400（「缺少变量：主题、风格」），记录的 `params` 作默认值、请求里的
    `size / seed / profile` 可覆盖，负向按方言表决定是否随请求发送；出参增加
    `rendered` 与 `prompt_version`。不给 `prompt_id` 时行为不变（`prompt` 必填，
    老调用方零回归）。同时给了 `prompt_id` 与 `prompt` 时以记录为准——记录是
    唯一事实源，否则前端自己拼完就发等于绕过服务端渲染。

    评审修正（2026-11-30）：出参带生效 `size`（使用面板图下标注画幅；此前只有
    旁车里有）；填值超长（单值 > 2,000 或渲染后 > 16,000，上限在
    core/prompts/model）→ 400 可读。
    """
    prompt_id = data.get("prompt_id", "")
    if prompt_id is None:
        prompt_id = ""
    if not isinstance(prompt_id, str):
        raise _HttpError(400, "prompt_id 必须是字符串（可省略）")
    prompt_id = prompt_id.strip()
    values = data.get("values")
    if values is not None and not isinstance(values, dict):
        raise _HttpError(400, "values 必须是对象（变量名 → 文本，可省略）")

    size = _optional_size(data)
    seed = _optional_seed(data)
    params = _optional_params(data)
    profile = _optional_profile(data)
    negative_prompt = (params or {}).get("negative_prompt")

    plan = None
    if prompt_id:
        plan = _prompt_plan(
            prompt_id, values=values, size=data.get("size"), profile=profile,
            negative_prompt=negative_prompt,
        )
        # 计划里的 size 已换算成像素串；显式 profile 已在 `_optional_profile` 验过，
        # 计划里的 profile 只是记录默认值（未验证的档案名交给 media_gen 报可读错）。
        size = plan.size or size
        profile = profile or (plan.profile or None)
        prompt_text = plan.prompt
    else:
        prompt = data.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise _HttpError(400, "缺少必填字段 prompt（生成提示词）")
        prompt_text = prompt

    # 方言取舍：只有计划走负向判定（不给 prompt_id 的老路径保持原样——它本来
    # 就没有记录级负向，`params.negative_prompt` 透传是既有行为，P-2 已把它
    # 限定成一个键）。
    effective_params = params
    if plan is not None:
        effective_params = _negative_by_dialect(profile, negative_prompt or plan.negative)
    try:
        result = media_gen_service.preview(
            prompt_text,
            size=size, seed=seed, params=effective_params, profile=profile,
            prompt_id=prompt_id,
            prompt_version=plan.prompt_version if plan is not None else None,
            values=plan.values if plan is not None else None,
        )
    except media_gen_service.MediaGenServiceError as err:
        raise _HttpError(400, str(err)) from None
    except MediaGenError as err:
        return _error_payload(err, ctx.root)
    out = {"ok": True, **result}
    if plan is not None:
        out["rendered"] = plan.prompt
        out["prompt_version"] = plan.prompt_version
    return out


def _action_prompt_from_preview(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/prompt_from_preview {preview_id, title?}（W2 §6.1/§7.3）。

    素材库手写生成（没有 prompt_id）的预览 → 「存为提示词」：读旁车建一条
    `source.origin="history"` 的记录。预览过期/不存在 → 400 可读（预览是临时
    态，用户需要重新生成——这是形参失效，不是业务态）。

    预览来自库里的某条记录（旁车带 prompt_id 且记录还在）→ 不建重复记录：
    `{ok, id, version, title, existing:true}`，前端提示「已在提示词库里」并给跳转。
    """
    from ..services import media_prompt_service as prompts

    preview_id = data.get("preview_id")
    if not isinstance(preview_id, str) or not _PREVIEW_ID_RE.match(preview_id):
        raise _HttpError(400, f"preview_id 必须是 16 位 hex: {preview_id!r}")
    title = data.get("title")
    if title is not None and not isinstance(title, str):
        raise _HttpError(400, "title 必须是字符串或省略")
    try:
        return prompts.prompt_from_preview(preview_id=preview_id, title=title)
    except prompts.MediaPromptInputError as err:
        raise _HttpError(400, _sanitize_error(err, ctx.root)) from None
    except prompts.MediaPromptError as err:
        raise _HttpError(400, _sanitize_error(err, ctx.root)) from None


def _action_adopt_generated(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/adopt_generated {preview_id, title?}。

    形状/存在性 → 400（preview_id 16hex / 预览过期可读错误）；成功返回
    `{ok, id, material, dedup}`（落库形状见 media_gen_service.adopt）。同一预览的
    重复请求（双击/重放）回首次结果并带 `dedup:true, replayed:true`——不另落素材、
    不重复计数（评审 2026-11-30）。
    """
    preview_id = data.get("preview_id")
    if not isinstance(preview_id, str) or not _PREVIEW_ID_RE.match(preview_id):
        raise _HttpError(400, f"preview_id 必须是 16 位 hex: {preview_id!r}")
    title = data.get("title", "")
    if title is not None and not isinstance(title, str):
        raise _HttpError(400, "title 必须是字符串或省略")
    try:
        return media_gen_service.adopt(preview_id, title=title or "")
    except media_gen_service.MediaGenServiceError as err:
        raise _HttpError(400, str(err)) from None


def _action_media_verify(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/media_verify {}：连接验证（A-4，health 三态回写）。

    down/unconfigured 是返回值不是异常（源中枢 verify 同语义）；响应含
    last 快照（上次验证时间，设置面灯的持久数据面）。
    """
    result = media_gen_service.verify()
    result["last"] = media_gen_service.read_health() or None
    return result


def _media_preview_response(
    ctx: _StudioContext, query: dict[str, list[str]]
) -> tuple[int, str, bytes]:
    """GET /api/media/preview?id=：预览图字节流（Content-Type 按魔数）。

    形状非法 → 400；不存在/已 GC → 404；魔数不符 → 400（三道门与
    /api/materials/file 同纪律，域=media_preview 目录）。预览是临时态，
    不发 immutable 缓存头（与素材内容寻址语义相反——同 id 不会复用）。
    """
    preview_id = _query_str(query, "id")
    if preview_id is None:
        raise _HttpError(400, "缺少必填参数 id")
    try:
        body, ctype = media_gen_service.read_preview_image(preview_id)
    except FileNotFoundError as exc:
        raise _HttpError(404, _sanitize_error(exc, ctx.root)) from None
    except ValueError as exc:
        raise _HttpError(400, _sanitize_error(exc, ctx.root)) from None
    return 200, ctype, body
