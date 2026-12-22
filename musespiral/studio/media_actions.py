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
  - POST /api/action/adopt_generated：同步瞬时本地搬正（零网络）。闭环收口
    C1（2026-12-01，§3.1）入参增 collection_id/collection_name/collection_color/
    tags/enabled（形状校验 400 在本层），出参增 collection/tags/warnings。
  - POST /api/action/edit_image：同步指令修图（闭环收口 C2，§10.1）——服务层
    preview(op="edit")，仍不建 job（与「预览不建 job」同一裁决）。MediaGenError
    → 200 {ok:false}；父节点不可读/形状错 → 400。
  - POST /api/action/media_verify：探活三态，永不 4xx/5xx 业务失败。
  - GET /api/media/preview?id=：预览字节流（A-2 服务端临时文件的消费面——
    前端 <img src> 直指，不过 b64；与 /api/materials/file 同构不同域）。
  - GET /api/media/preview/tree?id=：预览版本树（闭环收口 C2 §7.3）——按根
    汇总未过期节点，已采纳节点以 adopted+material_id 呈现。
  - POST /api/action/prompt_from_preview：预览 → 提示词记录（W2 §7.3；
    旁车读正文与档案，`source.origin="history"`）。

confirm 闸门由 server.py 全局收口（§1.2）；参数校验 400 在本层，业务
失败 200 {ok:false} 在服务层（错误双层语义 §1.3）。
"""
from __future__ import annotations

import math
import re
from typing import Any

from ..core.materials.tags import normalize_tags
from ..infra.ai import profiles as ai_profiles
from ..infra.media_gen import MediaGenCancelledError, MediaGenError
from ..services import collections_service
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
# 素材 id 形状（core/materials/model.make_material_id：sha1 前 12 位）——修图父节点 base 的 id 门
_MATERIAL_ID_RE = re.compile(r"^[0-9a-f]{12}$")
# 修图比例形状（W:H；官方比例之外的由传输层就近折算）
_ASPECT_RE = re.compile(r"^\d{1,3}:\d{1,3}$")
# 透传参数白名单（P-2 2026-11-29，设计 §6.2）：只认负向提示，其余一律 400
_PARAMS_KEYS: tuple[str, ...] = ("negative_prompt",)
NEGATIVE_PROMPT_MAX_CHARS = 2000
# 采纳标题上限（闭环收口 §3.1 入参表「title ≤ 80」）：与面板输入框的 maxlength=80、提示词
# 记录的 core/prompts/model.TITLE_MAX_CHARS 同口径。此前只有前端兜底，直连 API 可落任意长度。
TITLE_MAX_CHARS = 80


# 画幅比例别名表（OPT-09：兼容 ratio / aspect 别名；表外比例 400 明确提示而非静默回落）
_RATIO_SIZES: dict[str, str] = {
    "1:1": "1024x1024",
    "3:2": "1536x1024",
    "2:3": "1024x1536",
    "3:4": "768x1024",
    "4:3": "1024x768",
    "16:9": "1536x864",
    "9:16": "864x1536",
}


def _resolve_size_input(data: dict[str, Any]) -> tuple[str, bool]:
    """解析画幅入参 → (像素串 WxH, 是否显式提供)。兼容 size / ratio / aspect 别名。"""
    if data.get("size") is not None:
        size = data["size"]
        if not isinstance(size, str) or not _SIZE_RE.match(size.strip()):
            raise _HttpError(400, f"size 必须是 WxH 形态（如 1024x1024）: {size!r}")
        return size.strip(), True
    for alias in ("ratio", "aspect"):
        if data.get(alias) is not None:
            raw = data[alias]
            if not isinstance(raw, str) or raw.strip() not in _RATIO_SIZES:
                supported = "/".join(_RATIO_SIZES)
                raise _HttpError(400, f"{alias} 不支持: {raw!r}（支持: {supported}）")
            return _RATIO_SIZES[raw.strip()], True
    return "1024x1024", False


def _optional_size(data: dict[str, Any]) -> str:
    size, _explicit = _resolve_size_input(data)
    return size


def _require_positive_size(size: str) -> str:
    """宽或高为 0 的像素串 → 400（形状门只认位数）。generate_image 与 edit_image 同一口径：
    文生图的 size 原样发给服务商，`00x00` 此前既不 400 也不在提交期报可读错（验收加固
    2026-12-02）；修图只在 size 参与约分时校验（给了 aspect_ratio 则 size 不参与）。"""
    width, height = (int(part) for part in size.lower().split("x", 1))
    if not width or not height:
        raise _HttpError(400, f"size 的宽和高必须大于 0: {size!r}")
    return size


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


def _optional_request_id(data: dict[str, Any]) -> str | None:
    """可选取消关联 ID（A1.4：16 位小写 hex，省略或空串视为未给）。"""
    rid = data.get("request_id")
    if rid is None:
        return None
    if not isinstance(rid, str):
        raise _HttpError(400, "request_id 必须是 16 位 hex 字符串（可省略）")
    rid = rid.strip()
    if not rid:
        return None
    if not _PREVIEW_ID_RE.match(rid):
        raise _HttpError(400, f"request_id 必须是 16 位 hex: {rid!r}")
    return rid


def _cancelled_payload(err: MediaGenCancelledError) -> dict[str, Any]:
    """在途生图/修图被取消时的 200 业务降级响应体（A1.4）。"""
    return {
        "ok": False,
        "cancelled": True,
        "stage": err.stage,
        "billing_status": err.billing_status,
        "error": str(err),
    }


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

    size, explicit_size = _resolve_size_input(data)
    seed = _optional_seed(data)
    params = _optional_params(data)
    profile = _optional_profile(data)
    request_id = _optional_request_id(data)
    negative_prompt = (params or {}).get("negative_prompt")

    plan = None
    if prompt_id:
        plan = _prompt_plan(
            prompt_id, values=values, size=size if explicit_size else None, profile=profile,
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
    size = _require_positive_size(size)  # 生效画幅（记录默认或请求覆盖）宽高须 > 0：不出网、400 可读

    # 方言取舍：只有计划走负向判定（不给 prompt_id 的老路径保持原样——它本来
    # 就没有记录级负向，`params.negative_prompt` 透传是既有行为，P-2 已把它
    # 限定成一个键）。
    effective_params = params
    if plan is not None:
        effective_params = _negative_by_dialect(profile, negative_prompt or plan.negative)
    try:
        preview_kwargs: dict[str, Any] = {
            "size": size,
            "seed": seed,
            "params": effective_params,
            "profile": profile,
            "prompt_id": prompt_id,
            "prompt_version": plan.prompt_version if plan is not None else None,
            "values": plan.values if plan is not None else None,
        }
        if request_id is not None:
            preview_kwargs["request_id"] = request_id
        bk_id = data.get("brand_kit_id")
        if bk_id is not None:
            if not isinstance(bk_id, str):
                raise _HttpError(400, "brand_kit_id 必须是字符串（可省略）")
            if bk_id.strip():
                preview_kwargs["brand_kit_id"] = bk_id.strip()
        use_bk = data.get("use_brand_kit")
        if use_bk is not None:
            if not isinstance(use_bk, bool):
                raise _HttpError(400, "use_brand_kit 必须是布尔值（可省略）")
            preview_kwargs["use_brand_kit"] = use_bk
        dna_id = data.get("style_dna_id")
        if dna_id is not None:
            if not isinstance(dna_id, str):
                raise _HttpError(400, "style_dna_id 必须是字符串（可省略）")
            if dna_id.strip():
                preview_kwargs["style_dna_id"] = dna_id.strip()
        if "style_dna_id" not in preview_kwargs and data.get("use_style_dna", True) is not False:
            from ..services import style_dna_service
            from .security import _resolve_file

            resolved_dna: dict[str, Any] | None = None
            art_rel = data.get("article")
            if isinstance(art_rel, str) and art_rel.strip():
                try:
                    resolved_dna = style_dna_service.resolve_style_dna_for_article(
                        _resolve_file(ctx.root, art_rel.strip())
                    )
                except _HttpError:
                    resolved_dna = None
            if resolved_dna is None:
                bslug = data.get("book_slug")
                if isinstance(bslug, str) and bslug.strip() and ".." not in bslug and "/" not in bslug and "\\" not in bslug:
                    bdir = ctx.root / f"{bslug.strip()}.book"
                    if bdir.is_dir():
                        resolved_dna = style_dna_service.resolve_style_dna_for_book(bdir)
            if resolved_dna is None and style_dna_service.style_dna_path().is_file():
                listed = style_dna_service.list_style_dna()
                def_id = str(listed.get("default_id") or "")
                if def_id and (def_id != style_dna_service.DEFAULT_DNA_ID or len(listed.get("items") or []) > 1):
                    resolved_dna = style_dna_service.get_style_dna(def_id)
            if resolved_dna and resolved_dna.get("id"):
                preview_kwargs["style_dna_id"] = str(resolved_dna["id"])
        result = media_gen_service.preview(prompt_text, **preview_kwargs)
    except media_gen_service.MediaGenServiceError as err:
        raise _HttpError(400, str(err)) from None
    except MediaGenCancelledError as err:
        return _cancelled_payload(err)
    except MediaGenError as err:
        return _error_payload(err, ctx.root)
    out = {"ok": True, **result}
    if plan is not None:
        out["rendered"] = plan.prompt
        out["prompt_version"] = plan.prompt_version
    return out


def _edit_base(data: dict[str, Any]) -> dict[str, str]:
    """修图父节点 `base` → 服务层的 parent 入参（16 hex 预览 / 12 hex 素材，恰一形状）。"""
    base = data.get("base")
    if not isinstance(base, str) or not base.strip():
        raise _HttpError(400, "缺少必填字段 base（父节点：预览 id 或素材 id）")
    base = base.strip()
    if _PREVIEW_ID_RE.match(base):
        return {"parent_preview_id": base}
    if _MATERIAL_ID_RE.match(base):
        return {"parent_material_id": base}
    raise _HttpError(400, f"base 必须是 16 位 hex 预览 id 或 12 位 hex 素材 id: {base!r}")


def _ratio_from_size(size: str) -> str:
    """像素串 WxH → 约分后的比例串（1536x864 → 16:9）：修图画幅走 aspect_ratio（§7.2）。

    宽或高为 0 → 400：形状门只认位数，`00x00` 此前在这里 gcd(0,0)=0 再整除崩成 500，
    `00x768` 会约分成无意义的 0:1（C2 评审加固项 a）。
    """
    _require_positive_size(size)
    width, height = (int(part) for part in size.lower().split("x", 1))
    divisor = math.gcd(width, height)
    return f"{width // divisor}:{height // divisor}"


def _action_edit_image(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/edit_image {prompt, base, prompt_id?, values?, size?, aspect_ratio?,
    seed?, profile?}（闭环收口 C2 §10.1）。

    `prompt` 即修图指令（必填）；`base` = 父节点 id——预览 id（16 hex，未采纳的
    预览）或素材 id（12 hex，已采纳过的图：采纳即删预览，只能从素材再修，§2.2-2）。
    `aspect_ratio`（W:H）缺省时若显式给了 `size` 则由像素串约分出比例；两者都不给
    → 保持原图比例。`prompt_id` / `values` 只作溯源写旁车（指令不做服务端渲染）。
    同步、不建 job（与「预览不建 job」同一裁决）。形状错 / 父节点不可读 → 400；
    MediaGenError（未配置 / 档案拒修图 / 网络错）→ 200 {ok:false} 降级面。
    出参 = preview() 结果 + `op` / `root_preview_id` / 父指针 / `aspect_ratio`。
    """
    prompt = data.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise _HttpError(400, "缺少必填字段 prompt（修图指令）")
    parent = _edit_base(data)
    aspect_ratio = data.get("aspect_ratio")
    if aspect_ratio is None:
        aspect_ratio = data.get("aspect") if data.get("aspect") is not None else data.get("ratio")
    if aspect_ratio is not None:
        if not isinstance(aspect_ratio, str) or not _ASPECT_RE.match(aspect_ratio.strip()):
            raise _HttpError(400, f"aspect_ratio 必须是 W:H 形态（如 16:9）: {aspect_ratio!r}")
        aspect_ratio = aspect_ratio.strip()
    size = _optional_size({"size": data["size"]}) if data.get("size") is not None else "1024x1024"
    if aspect_ratio is None and data.get("size") is not None:
        aspect_ratio = _ratio_from_size(size)
    prompt_id = data.get("prompt_id", "")
    if prompt_id is None:
        prompt_id = ""
    if not isinstance(prompt_id, str):
        raise _HttpError(400, "prompt_id 必须是字符串（可省略）")
    values = data.get("values")
    if values is not None and not isinstance(values, dict):
        raise _HttpError(400, "values 必须是对象（变量名 → 文本，可省略）")
    request_id = _optional_request_id(data)
    try:
        preview_kwargs: dict[str, Any] = {
            "size": size,
            "seed": _optional_seed(data),
            "profile": _optional_profile(data),
            "prompt_id": prompt_id.strip(),
            "values": values,
            "op": "edit",
            "edit_instruction": prompt,
            "aspect_ratio": aspect_ratio,
            **parent,
        }
        if request_id is not None:
            preview_kwargs["request_id"] = request_id
        result = media_gen_service.preview(prompt, **preview_kwargs)
    except media_gen_service.MediaGenServiceError as err:
        raise _HttpError(400, str(err)) from None
    except MediaGenCancelledError as err:
        return _cancelled_payload(err)
    except MediaGenError as err:
        return _error_payload(err, ctx.root)
    return {"ok": True, **result}


def _action_media_cancel(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/media_cancel {confirm: true, request_id: "<16-hex>"}（A1.4）。

    中断在途生图/修图请求并明确返回计费状态（not_billed / provider_dependent /
    likely_billed / unknown）。重复取消幂等；缺参或非 16 位 hex → 400。
    """
    rid = data.get("request_id")
    if not isinstance(rid, str) or not _PREVIEW_ID_RE.match(rid.strip()):
        raise _HttpError(400, f"request_id 必须是 16 位 hex: {rid!r}")
    try:
        return media_gen_service.cancel_inflight(rid.strip())
    except media_gen_service.MediaGenServiceError as err:
        raise _HttpError(400, str(err)) from None


def _action_prompt_from_preview(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/prompt_from_preview {preview_id, title?, material_id?}（W2 §6.1/§7.3）。

    素材库手写生成（没有 prompt_id）的预览 → 「存为提示词」：读旁车建一条
    `source.origin="history"` 的记录。预览过期/不存在 → 400 可读（预览是临时
    态，用户需要重新生成——这是形参失效，不是业务态）。`material_id`（可选，
    闭环收口验收 2026-12-02）：预览已随采纳删除时按采纳产物回填——采纳后的
    「存为新提示词」（前端设计 §四）此前必然 400。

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
    material_id = data.get("material_id")
    if material_id is not None and not isinstance(material_id, str):
        raise _HttpError(400, "material_id 必须是字符串或省略")
    try:
        return prompts.prompt_from_preview(
            preview_id=preview_id, title=title, material_id=(material_id or "").strip() or None,
        )
    except prompts.MediaPromptInputError as err:
        raise _HttpError(400, _sanitize_error(err, ctx.root)) from None
    except prompts.MediaPromptError as err:
        raise _HttpError(400, _sanitize_error(err, ctx.root)) from None


def _optional_tags(data: dict[str, Any]) -> list[str] | None:
    """采纳副作用的 tags（闭环收口 C1 §3.1）：list[str]，规范化/限额走 tags 面唯一契约。"""
    tags = data.get("tags")
    if tags is None:
        return None
    if not isinstance(tags, list):
        raise _HttpError(400, "tags 必须是字符串列表（可省略）")
    try:
        return normalize_tags(tags)
    except ValueError as err:
        raise _HttpError(400, f"tags 不合法：{err}") from None


def _optional_collection(data: dict[str, Any]) -> tuple[str, str, str | None]:
    """采纳副作用的集合参数 → (collection_id, collection_name, collection_color)。

    空串/纯空白视同未给；id 与 name 互斥（给了名就新建/复用，给 id 就并入既有）；
    名 ≤ collections_service.MAX_NAME_CHARS；色只在新建（给了名）时可用且须在
    COLLECTION_COLORS 枚举内——全部 400 可读（§3.1-1 形状校验在动作层）。
    """
    cid = data.get("collection_id")
    if cid is None:
        cid = ""
    if not isinstance(cid, str):
        raise _HttpError(400, "collection_id 必须是集合 id 字符串（可省略）")
    name = data.get("collection_name")
    if name is None:
        name = ""
    if not isinstance(name, str):
        raise _HttpError(400, "collection_name 必须是字符串（可省略）")
    cid, name = cid.strip(), name.strip()
    if cid and name:
        raise _HttpError(400, "collection_id 与 collection_name 互斥（并入既有 / 新建复用，二选一）")
    if len(name) > collections_service.MAX_NAME_CHARS:
        raise _HttpError(
            400,
            f"collection_name 上限 {collections_service.MAX_NAME_CHARS} 字符: {len(name)}",
        )
    color = data.get("collection_color")
    if color is not None:
        if not name:
            raise _HttpError(400, "collection_color 只在新建集合（给 collection_name）时可用")
        if color not in collections_service.COLLECTION_COLORS:
            raise _HttpError(
                400,
                f"collection_color 必须是 {collections_service.COLLECTION_COLORS} 之一: {color!r}",
            )
    return cid, name, color


def _action_adopt_generated(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/adopt_generated {preview_id, title?, tags?, enabled?,
    collection_id? | collection_name?+collection_color?}。

    形状/存在性 → 400（preview_id 16hex / 预览过期可读错误 / 副作用参数形状错 /
    title 超 TITLE_MAX_CHARS）；
    成功返回 `{ok, id, material, dedup, collection, tags, warnings}`（落库形状与
    副作用阶段见 media_gen_service.adopt；`material`/`tags` 为盘上现状）。同一
    预览的重复请求（双击/重放）回首次结果并带 `dedup:true, replayed:true`——不
    另落素材、不重复计数（评审 2026-11-30），tags/集合按本次入参照常执行
    （闭环收口 C1 §3.1-6）；默认置真只在首次采纳生效，回放不覆盖此后的手动关闭。

    服务层漏出的裸 `ValueError`（collections_service / add_material 的 immutable
    冲突等）显式映射 400——不漏成 500（§10.2）。`warnings` 经脱敏（副作用失败
    文本可能带 home 下路径，与错误面同纪律）。
    """
    preview_id = data.get("preview_id")
    if not isinstance(preview_id, str) or not _PREVIEW_ID_RE.match(preview_id):
        raise _HttpError(400, f"preview_id 必须是 16 位 hex: {preview_id!r}")
    title = data.get("title", "")
    if title is not None and not isinstance(title, str):
        raise _HttpError(400, "title 必须是字符串或省略")
    if title is not None and len(title.strip()) > TITLE_MAX_CHARS:
        raise _HttpError(400, f"title 上限 {TITLE_MAX_CHARS} 字符: {len(title.strip())}")
    tags = _optional_tags(data)
    enabled = data.get("enabled")
    if enabled is not None and not isinstance(enabled, bool):
        raise _HttpError(400, f"enabled 必须是布尔值（可省略）: {enabled!r}")
    collection_id, collection_name, collection_color = _optional_collection(data)
    try:
        out = media_gen_service.adopt(
            preview_id, title=title or "", tags=tags, enabled=enabled,
            collection_id=collection_id, collection_name=collection_name,
            collection_color=collection_color,
        )
    except media_gen_service.MediaGenServiceError as err:
        raise _HttpError(400, str(err)) from None
    except ValueError as err:
        raise _HttpError(400, _sanitize_error(err, ctx.root)) from None
    out["warnings"] = [_sanitize_error(warning, ctx.root) for warning in out.get("warnings") or []]
    return out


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


def _media_preview_tree_payload(
    ctx: _StudioContext, query: dict[str, list[str]]
) -> dict[str, Any]:
    """GET /api/media/preview/tree?id=<preview_id|material_id>：预览版本树（闭环收口 C2 §7.3）。

    `{ok, root, nodes:[{preview_id, op, edit_instruction, w, h, bytes, created_at,
    adopted, material_id?, parent_preview_id?, parent_material_id?}]}`——节点按生成
    先后；已采纳节点以 `adopted=true` + `material_id` 呈现。缺 id / 形状错 → 400；
    查不到 → 200 空树（`root:null, nodes:[]`，不是错误）。纯读、零写、零网络。
    """
    ref = _query_str(query, "id")
    if ref is None:
        raise _HttpError(400, "缺少必填参数 id")
    try:
        return media_gen_service.preview_tree(ref)
    except media_gen_service.MediaGenServiceError as err:
        raise _HttpError(400, str(err)) from None
