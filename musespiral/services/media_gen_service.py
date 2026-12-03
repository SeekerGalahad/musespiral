"""AI 文生图服务（G1）——preview 零落盘 / adopt 人工采纳 / verify 健康三态。

飞轮红线（调研 §4.4-3「AI 只标记不否决」延续，refine F57 同构）：

  - preview(prompt, …)：media_gen.generate_image（唯一出口）→ **服务端临时
    文件**（`~/.musespiral/media_preview/`，A-2 裁决——内存 b64 直传前端会在多张
    1MB+ 图时撑爆前端内存）+ 预览 URL。**零落 materials**（不进
    materials.jsonl / materials/files）；「拒绝即消失」——无拒绝动作面，
    陈旧预览由下次 preview 顺带 GC（PREVIEW_TTL_HOURS）。
  - adopt(preview_id)：人工「存为素材」唯一写面——临时文件**搬正**进
    materials/files（采纳即从 preview 目录消失）+ PNG tEXt 隐式标识
    （GB 45438-2025：prompt/provider/model/generated_at，A-5）+ 落库形状
    `license=AI-GENERATED / meta.ai_generated / chain generate /
    triage.enabled=false`（裁决 1/4）。闭环收口 C1（2026-12-01，§3.1）起落素材
    之后有**副作用阶段**：写 tags、按裁决①置 enabled（无 AI 判定→True）、并入
    集合——全部幂等、任一失败不回滚素材只进 `warnings`；回放命中时 tags/集合
    照常写，默认置真只在首次采纳生效（不覆盖此后的手动关闭，见 adopt）。
  - verify()：A-4 连接验证（media_gen.verify_connection 探活）→ health
    三态回写 `~/.musespiral/media_health.json`（源中枢同款语义）。

幂等锚 `generate://sha256:<指纹>`：同图（含 tEXt 后字节；`generated_at` 置空不计入——
它是每次预览都变的时间键，计入的话同图隔一秒就成了两个素材）重复采纳 →
dedup=true 返回既有行零追加、不覆盖既有文件（upload:// 同纪律）。

W2 接入生成（2026-11-30，§4.5/§7.1/§7.3）：旁车新增 `profile` / `prompt_id` /
`prompt_version` / `values` 四键（给了才写），采纳时这四个键进 `payload.meta`；
带 `prompt_id` 的预览与采纳各给该提示词记录的 `stats.previewed` / `stats.adopted`
+1（计数失败不阻断主流程，见 `_bump_prompt_stat`；**修图预览不计**——§7.3 规定
prompt_id/values 在修图里只作溯源）。老旁车没有这四个键时按键
缺失处理——素材 meta 不出现多余键、计数不触发（零回归）。

闭环收口 C2（2026-12-01，《musespiral-闭环收口-功能与后端设计-2026-12-01》§7.3/§7.4）：
`preview(op="edit", parent_*)` 走 `media_gen.edit_image`（指令修图，输入图取父预览
原图或父素材原图），旁车新增 `op` / `parent_preview_id` / `parent_material_id` /
`source_kind` / `root_preview_id` / `edit_instruction` / `aspect_ratio`（给了才写，
老旁车零变化）；采纳时 `provenance.chain` 的 op 可为 `edit`，多步修图史记
`payload.meta.edit_chain`（上限 8 段）。`preview_tree` 按 `root_preview_id` 汇总
未过期节点——版本树是**会话便利不是资产**（裁决⑤）：随预览 24h GC 消失，不单独
延长；已采纳节点的 preview→material 对应只活在进程内（采纳即删旁车）。
"""
from __future__ import annotations

import collections
import hashlib
import inspect
import io
import json
import logging
import os
import re
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from ..core.materials import model
from ..infra import media_store
from ..infra.media_gen import (
    CancelHandle,
    MediaGenCancelledError,
    MediaGenError,
    billing_for_stage,
    edit_image as _edit_image,
    generate_image as _generate_image,
    verify_connection as _verify_connection,
)
from ..jobs.store import now_iso as _now_iso
from . import materials_service

logger = logging.getLogger(__name__)

# 虚拟血统源（AI 生成物无上游素材；from_id 非素材 id 的显式标记）
GEN_FROM_ID = "ai"
# 生成素材虚拟源 id（洞察「源贡献」聚合面：AI 生成独立成源，与 upload/clip 同粒度）
GEN_SOURCE_ID = "ai_gen"
# 预览目录（服务端临时文件，A-2；素材文件不进 articles root 纪律同款——
# 预览不是素材，不进 materials/files）
PREVIEW_TTL_HOURS = 24.0
# 已采纳版本树磁盘持久化策略（A1.3，与未采纳 24h GC 解耦）
ADOPTED_TREE_TTL_DAYS = 30.0
ADOPTED_TREE_MAX = 512
TREE_INDEX_FILENAME = "tree_index.json"
TREE_INDEX_SCHEMA_VERSION = 1
# preview_id 形状（16 位小写 hex；URL 面的穿越/形状门共用）
_PREVIEW_ID_RE = re.compile(r"^[0-9a-f]{16}$")
# 素材 id 形状（12 位小写 hex，core/materials/model.make_material_id）：修图父节点与
# 版本树查询的 id 门（闭环收口 C2 §7.3）
_MATERIAL_ID_RE = re.compile(r"^[0-9a-f]{12}$")
# 旁车 op 取值（闭环收口 C2 §7.3）；老旁车无此键 → 视作 generate（§9.1）
PREVIEW_OPS: tuple[str, ...] = ("generate", "edit")
# tEXt 标识键集（A-5；测试断言面——四键恒在）
TEXT_KEYS: tuple[str, ...] = ("prompt", "provider", "model", "generated_at")


class MediaGenServiceError(ValueError):
    """业务校验错误（可读消息；Studio 转 400）。"""


def preview_dir() -> Any:
    """预览目录 `~/.musespiral/media_preview/`（随 MUSESPIRAL_HOME 隔离解析）。"""
    from .. import config

    return config.home_dir() / "media_preview"


def _gc_stale_previews() -> int:
    """顺带 GC：删超过 TTL 的预览文件（图像+sidecar），返回删除数。

    「拒绝时删」（A-2）的落地形态——单人本地无拒绝端点（refine「放弃不
    调 API」同款），陈旧文件由下一次生成顺带清理；失败静默（GC 不阻断主流程）。
    A1.3：显式跳过 `tree_index.json` 及其原子临时文件/坏文件备份。
    """
    removed = 0
    cutoff = time.time() - PREVIEW_TTL_HOURS * 3600
    try:
        entries = list(preview_dir().iterdir())
    except OSError:
        return 0
    for path in entries:
        name = path.name
        if (
            name == TREE_INDEX_FILENAME
            or name.startswith(".tree_index.")
            or name.startswith(f"{TREE_INDEX_FILENAME}.corrupt.")
        ):
            continue
        try:
            if path.is_file() and path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    return removed


def _publish_event(event_type: str, payload: dict[str, Any]) -> None:
    """向 Tier B2 SSE 事件总线发布事件（Q4：调用方须在原子落盘/清理与释锁之后调用）。

    若 `infra.events` 尚未加载或发布失败，静默跳过，绝不阻断主流程。
    """
    try:
        from ..infra import events as _events

        bus_fn = getattr(_events, "default_bus", None)
        if callable(bus_fn):
            bus_fn().publish(event_type, payload)
    except Exception:  # noqa: BLE001 - 观测面不阻断主事务
        pass


# ── 在途生图/修图取消注册表（A1.4）──────────────────────────────────────

_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT: dict[str, dict[str, Any]] = {}


def _call_with_cancel_handle(fn: Any, handle: CancelHandle, **kwargs: Any) -> Any:
    """调用 _generate_image/_edit_image：目标接受 cancel_handle 或 **kwargs 时透传。"""
    try:
        sig = inspect.signature(fn)
        params = sig.parameters
        accepts = "cancel_handle" in params or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        )
    except (TypeError, ValueError):
        accepts = False
    if accepts:
        kwargs["cancel_handle"] = handle
    return fn(**kwargs)


def cancel_inflight(request_id: str) -> dict[str, Any]:
    """中断在途生图/修图请求并明确返回计费状态（A1.4；重复取消幂等）。"""
    if not isinstance(request_id, str) or not _PREVIEW_ID_RE.match(request_id):
        raise MediaGenServiceError(f"request_id 必须是 16 位 hex: {request_id!r}")
    with _INFLIGHT_LOCK:
        entry = _INFLIGHT.get(request_id)
    if entry is None:
        return {
            "ok": True,
            "request_id": request_id,
            "cancelled": False,
            "stage": "finished_or_unknown",
            "billing_status": "unknown",
            "message": "该请求已结束或不存在",
        }
    handle: CancelHandle = entry["handle"]
    first_cancel, stage = handle.cancel()
    billing_status, message = billing_for_stage(stage)
    if first_cancel:
        _publish_event(
            "media.cancelled",
            {
                "request_id": request_id,
                "stage": stage,
                "billing_status": billing_status,
            },
        )
    return {
        "ok": True,
        "request_id": request_id,
        "cancelled": True,
        "stage": stage,
        "billing_status": billing_status,
        "message": message,
    }


# ── 预览（生成→服务端临时文件+预览 URL；零落 materials）──────────────


def preview(
    prompt: str,
    *,
    size: str = "1024x1024",
    seed: int | None = None,
    params: dict[str, Any] | None = None,
    profile: str | None = None,
    opener: Any = None,
    prompt_id: str = "",
    prompt_version: int | None = None,
    values: dict[str, str] | None = None,
    op: str | None = None,
    parent_preview_id: str = "",
    parent_material_id: str = "",
    edit_instruction: str = "",
    aspect_ratio: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """生成一张预览图 → `{preview_id, url, width, height, bytes, format,
    model, provider}`。

    产物只落 `~/.musespiral/media_preview/`（`<id>.<ext>` + `<id>.json` sidecar
    ——采纳时 tEXt/title 的数据面）；materials.jsonl 零追加（红线，测试
    字节断言锚）。MediaGenError 原样上抛（未配置/白名单拒/网络错——
    Studio 降级面 {ok:false}）。

    W2（2026-11-30，设计 §4.5/§7.1）：旁车新增四个可选键 `profile`、
    `prompt_id`、`prompt_version`、`values`——**给了才写**。老预览（四个键
    都不存在）的采纳路径原样工作（`_sidecar_extras` 按键缺失处理）。
    `values` 只放真正参与渲染的填值（调用方已归一，见 core/prompts/slots）。
    评审修正（2026-11-30）：`profile` 不再跟 `values` 一起门控——素材库手写
    生成显式选了档案时也写旁车，之后「存为提示词」回填的记录才带得上档案
    （设计 §4.5「旁车新增 profile」）。出参补 `size`（使用面板图下标注画幅）。

    闭环收口 C2（2026-12-01，§7.3）指令修图：`op="edit"` + 恰一个父节点
    （`parent_preview_id` 预览 / `parent_material_id` 素材，互斥）→ 走
    `media_gen.edit_image`，输入图取父预览原图 / 父素材原图（`read_material_file`
    "full"）。`prompt` 即修图指令（`edit_instruction` 缺省同 prompt）。旁车另写
    `op` / `parent_*` / `source_kind` / `root_preview_id` / `edit_instruction` /
    `aspect_ratio`（后六个给了才写；`aspect_ratio` 记**实际发给接口**的比例，dev 方言
    不发则不写）。`op` **恒写**（§9.1：纯生成写 `generate`；此前只在显式传入时写，
    读侧按缺键视作 generate——功能等价但与 §9.1 字面不符，验收修正 2026-12-02）。
    `root_preview_id` 从父旁车继承——父是根时即父 id；继承不到（父是素材 / 父旁车
    已不在）自己作根。出参带 `op` / `root_preview_id` / 父指针。
    """
    if not isinstance(prompt, str) or not prompt.strip():
        raise MediaGenServiceError("prompt 必须是非空字符串")
    if request_id is not None and request_id != "":
        if not isinstance(request_id, str) or not _PREVIEW_ID_RE.match(request_id):
            raise MediaGenServiceError(f"request_id 必须是 16 位 hex: {request_id!r}")
        rid = request_id
    else:
        rid = secrets.token_hex(8)
    op_name, parent_preview_id, parent_material_id = _validate_edit_params(
        op, parent_preview_id, parent_material_id
    )
    root_preview_id = ""
    handle = CancelHandle()
    with _INFLIGHT_LOCK:
        _INFLIGHT[rid] = {"handle": handle, "op": op_name, "started_at": _now_iso()}
    try:
        if op_name == "edit":
            image, image_format, root_preview_id = _read_edit_source(
                parent_preview_id, parent_material_id
            )
            handle.raise_if_cancelled()
            result = _call_with_cancel_handle(
                _edit_image,
                handle,
                prompt=prompt.strip(), image=image, image_format=image_format,
                aspect_ratio=aspect_ratio, seed=seed, profile=profile, opener=opener,
            )
        else:
            handle.raise_if_cancelled()
            result = _call_with_cancel_handle(
                _generate_image,
                handle,
                prompt=prompt, size=size, seed=seed, params=params,
                profile=profile, opener=opener,
            )
        # 被取消时绝不写预览文件、绝不增加 stats.previewed（A1.4 Q4）
        handle.raise_if_cancelled()
    finally:
        with _INFLIGHT_LOCK:
            _INFLIGHT.pop(rid, None)
    data = result["data"]
    info = media_store.inspect_image(data)  # 8MiB 门/魔数/Pillow verify 复检
    preview_id = secrets.token_hex(8)
    ts = _now_iso()
    if op_name == "edit":
        # 修图没有像素档：画幅记成图实测；根继承不到时自己作根
        size = f"{info['width']}x{info['height']}"
        root_preview_id = root_preview_id or preview_id
    else:
        # 实际发给接口的尺寸：硅基流动会折到该模型受支持的值（如 1536x864 → 1024x576），
        # 旁车记发出去的那个；width/height 仍是成图实测，两者各自如实。
        size = str(result.get("size") or size)
    sidecar = {
        "prompt": prompt.strip(),
        "provider": result["provider"],
        "model": result["model"],
        "generated_at": ts,
        "size": size,
        "format": info["ext"],
        "width": info["width"],
        "height": info["height"],
        "seed": seed,
    }
    if profile:
        sidecar["profile"] = str(profile)
    if values is not None:
        sidecar["prompt_id"] = str(prompt_id or "")
        sidecar["prompt_version"] = prompt_version
        sidecar["values"] = dict(values)
    sidecar["op"] = op_name  # 恒写（§9.1）；老旁车缺键 → 读侧视作 generate
    if op_name == "edit":
        if parent_preview_id:
            sidecar["parent_preview_id"] = parent_preview_id
        if parent_material_id:
            sidecar["parent_material_id"] = parent_material_id
        sidecar["source_kind"] = "preview" if parent_preview_id else "material"
        sidecar["root_preview_id"] = root_preview_id
        instruction = edit_instruction.strip() if isinstance(edit_instruction, str) else ""
        sidecar["edit_instruction"] = instruction or prompt.strip()
        sent_ratio = result.get("aspect_ratio")
        if sent_ratio:
            sidecar["aspect_ratio"] = sent_ratio
    directory = preview_dir()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{preview_id}.{info['ext']}").write_bytes(data)
    (directory / f"{preview_id}.json").write_text(
        json.dumps(sidecar, ensure_ascii=False), encoding="utf-8"
    )
    _gc_stale_previews()
    # 提示词记录的预览计数（W2 §7.1「写旁车 → stats.previewed += 1」）：只给
    # 带 prompt_id 的调用计——素材库手写生成不挂在任何记录上。生成已经成功
    # 才走到这里；计数失败不阻断（统计是观测面）。按版本拆行同批记（§4.4）。
    # 修图不计（§7.3：prompt_id/values 在修图里只作溯源，指令不是该记录渲染出来的）。
    if values is not None and op_name != "edit":
        _bump_prompt_stat(prompt_id, "previewed", version=prompt_version)
    _publish_event(
        "media.tree_updated",
        {
            "root_preview_id": root_preview_id or preview_id,
            "preview_id": preview_id,
            "parent_preview_id": parent_preview_id,
            "material_id": "",
            "op": op_name,
            "action": "edit" if op_name == "edit" else "generate",
        },
    )
    out = {
        "preview_id": preview_id,
        "url": f"/api/media/preview?id={preview_id}",
        "width": info["width"],
        "height": info["height"],
        "bytes": info["bytes"],
        "format": info["ext"],
        "size": size,
        "model": result["model"],
        "provider": result["provider"],
        "generated_at": ts,
    }
    if op_name == "edit":
        out.update({"op": "edit", "root_preview_id": root_preview_id,
                    "aspect_ratio": result.get("aspect_ratio")})
        _attach_parent(out, parent_preview_id, parent_material_id)
    return out


# ── 指令修图的入参门 / 输入图（闭环收口 C2 §7.3）─────────────────────────


def _validate_edit_params(
    op: Any, parent_preview_id: Any, parent_material_id: Any
) -> tuple[str, str, str]:
    """修图入参形状门 → (op, 父预览 id, 父素材 id)（空串=未给）。

    op 缺省 generate；edit 必须恰有一个父（预览 16hex / 素材 12hex，互斥）；
    给了父却不说 edit 同样拒——父指针只对修图有意义。
    """
    op_name = op or "generate"
    if op_name not in PREVIEW_OPS:
        raise MediaGenServiceError(f"op 只支持 {'/'.join(PREVIEW_OPS)}: {op!r}")
    parent_preview_id = parent_preview_id.strip() if isinstance(parent_preview_id, str) else ""
    parent_material_id = parent_material_id.strip() if isinstance(parent_material_id, str) else ""
    if parent_preview_id and not _PREVIEW_ID_RE.match(parent_preview_id):
        raise MediaGenServiceError(f"parent_preview_id 必须是 16 位 hex: {parent_preview_id!r}")
    if parent_material_id and not _MATERIAL_ID_RE.match(parent_material_id):
        raise MediaGenServiceError(f"parent_material_id 必须是 12 位 hex: {parent_material_id!r}")
    if parent_preview_id and parent_material_id:
        raise MediaGenServiceError("parent_preview_id 与 parent_material_id 互斥（父节点恰一个）")
    if op_name == "edit" and not (parent_preview_id or parent_material_id):
        raise MediaGenServiceError("op=edit 需要 parent_preview_id 或 parent_material_id 之一")
    if op_name == "generate" and (parent_preview_id or parent_material_id):
        raise MediaGenServiceError("给了父节点时 op 必须是 edit")
    return op_name, parent_preview_id, parent_material_id


def _read_edit_source(
    parent_preview_id: str, parent_material_id: str
) -> tuple[bytes, str, str]:
    """修图输入图 → (原图字节, 魔数 ext, 继承到的 root_preview_id；继承不到为空串)。

    父是预览：读预览原图，根从父旁车继承。父是素材：按 mid 读原图
    （`read_material_file(mid, "full")`，§7.3）；素材不携带会话根（preview id
    不进 meta，§9.1）→ 恒为空串（调用方自己作根）。两条路的不可读（已过期/
    已删/非图）都是业务校验错：MediaGenServiceError → Studio 400。
    """
    if parent_preview_id:
        try:
            image, _ctype = read_preview_image(parent_preview_id)
        except (FileNotFoundError, ValueError) as err:
            raise MediaGenServiceError(f"父预览不可读: {err}") from None
        return image, media_store.sniff_format(image[:64]), _inherited_root(parent_preview_id)
    try:
        image, _ctype = materials_service.read_material_file(parent_material_id, "full")
    except (FileNotFoundError, ValueError) as err:
        raise MediaGenServiceError(f"父素材不可读: {err}") from None
    return image, media_store.sniff_format(image[:64]), ""


def _read_sidecar(preview_id: Any) -> dict[str, Any] | None:
    """宽容读旁车（形状错/不存在/坏 JSON/非对象 → None）：修图回溯与版本树的读面。"""
    if not isinstance(preview_id, str) or not _PREVIEW_ID_RE.match(preview_id):
        return None
    try:
        sidecar = json.loads((preview_dir() / f"{preview_id}.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return sidecar if isinstance(sidecar, dict) else None


def _inherited_root(preview_id: str) -> str:
    """父旁车记的根（父自己就是根时=父 id）；旁车不在/损坏 → 空串（自己作根）。"""
    sidecar = _read_sidecar(preview_id)
    if sidecar is None:
        return ""
    return str(sidecar.get("root_preview_id") or preview_id)


def _attach_parent(node: dict[str, Any], parent_preview_id: Any, parent_material_id: Any) -> None:
    """节点/出参带父指针（只带有的那一个——前端画分叉连线用）。"""
    if isinstance(parent_preview_id, str) and parent_preview_id:
        node["parent_preview_id"] = parent_preview_id
    if isinstance(parent_material_id, str) and parent_material_id:
        node["parent_material_id"] = parent_material_id


def read_preview_image(preview_id: str) -> tuple[bytes, str]:
    """预览字节流读取（GET /api/media/preview 服务面）→ (bytes, content_type)。

    形状门（16 hex）+ 魔数复核（不信任扩展名，防 sidecar 目录夹带非图文件）；
    不存在/已 GC/形状非法 → ValueError（400）/FileNotFoundError（404）。
    """
    if not isinstance(preview_id, str) or not _PREVIEW_ID_RE.match(preview_id):
        raise ValueError(f"preview_id 形状非法（16 位 hex）: {preview_id!r}")
    directory = preview_dir()
    for ext in ("png", "jpeg", "gif", "webp"):
        path = directory / f"{preview_id}.{ext}"
        if path.is_file():
            data = path.read_bytes()
            fmt = media_store.sniff_format(data)
            if fmt != ext:
                raise ValueError(f"预览文件魔数与扩展名不符: {preview_id}.{ext}")
            return data, media_store.ALLOWED_FORMATS[ext]
    raise FileNotFoundError(f"预览不存在或已过期: {preview_id}")


def read_preview_sidecar(preview_id: str) -> dict[str, Any]:
    """预览 sidecar（W2 从预览回填的数据面）；形状/存在性错 → MediaGenServiceError。

    只读不删：回填后预览仍在（用户还可以继续采纳）。
    """
    if not isinstance(preview_id, str) or not _PREVIEW_ID_RE.match(preview_id):
        raise MediaGenServiceError(f"preview_id 形状非法（16 位 hex）: {preview_id!r}")
    sidecar_path = preview_dir() / f"{preview_id}.json"
    if not sidecar_path.is_file():
        raise MediaGenServiceError(f"预览不存在或已过期: {preview_id}")
    try:
        sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise MediaGenServiceError(f"预览元数据损坏: {preview_id}") from None
    if not isinstance(sidecar, dict):
        raise MediaGenServiceError(f"预览元数据损坏: {preview_id}")
    return sidecar


# 旁车扩展四键（W2 §4.5）：老旁车没有它们——按键缺失处理，绝不补空值
# （补了就等于宣称「这次是空档案/空填值」，与「没有这个信息」是两回事）。
# 闭环收口 C2（§9.1）扩为 8 键：修图四键 edit_instruction / aspect_ratio /
# source_kind / parent_material_id 进素材 meta（§9.2）；root_preview_id /
# parent_preview_id **不进** meta——那是会话便利（版本树聚合），不是溯源。
SIDECAR_PROMPT_KEYS: tuple[str, ...] = (
    "profile", "prompt_id", "prompt_version", "values",
    "edit_instruction", "aspect_ratio", "source_kind", "parent_material_id",
)


def _sidecar_extras(sidecar: dict[str, Any]) -> dict[str, Any]:
    """旁车的提示词溯源四键 + 修图四键（只取存在且形状对的；缺的键不出现）。"""
    extras: dict[str, Any] = {}
    profile = sidecar.get("profile")
    if isinstance(profile, str) and profile:
        extras["profile"] = profile
    prompt_id = sidecar.get("prompt_id")
    if isinstance(prompt_id, str) and prompt_id:
        extras["prompt_id"] = prompt_id
    version = sidecar.get("prompt_version")
    if isinstance(version, int) and not isinstance(version, bool) and version >= 1:
        extras["prompt_version"] = version
    values = sidecar.get("values")
    if isinstance(values, dict):
        # JSON 键恒为字符串；值只留非空字符串（数字/布尔/嵌套结构是脏旁车，丢掉）
        extras["values"] = {
            str(k): v for k, v in values.items() if isinstance(v, str) and v
        }
    for key in SIDECAR_PROMPT_KEYS[4:]:
        value = sidecar.get(key)
        if isinstance(value, str) and value:
            extras[key] = value
    return extras


# ── 采纳（人工「存为素材」——唯一写面）─────────────────────────────


def _png_bytes_with_text(data: bytes, meta: dict[str, str]) -> bytes:
    """字节 → 带 tEXt 的 PNG（A-5 隐式标识；GB 45438-2025）。

    png 原样重编码携带四键；非 png（jpeg/webp/gif）统一转码 PNG——保证
    **每张**采纳图都带 tEXt（合规标识不因上游格式而缺席）。
    """
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo

    png_info = PngInfo()
    for key in TEXT_KEYS:
        png_info.add_text(key, str(meta.get(key) or ""))
    try:
        with Image.open(io.BytesIO(data)) as img:
            frame = img.convert("RGBA") if img.mode not in ("RGB", "RGBA") else img.copy()
            buf = io.BytesIO()
            frame.save(buf, "PNG", pnginfo=png_info)
    except Exception as err:  # noqa: BLE001 - Pillow 异常族统一转可读
        raise MediaGenServiceError(f"生成图标识写入失败: {err}") from None
    return buf.getvalue()


# 采纳的并发收口（评审 2026-11-30）：同一预览被双击（间隔 10–90ms）时两次请求都
# 走到了落库之后——素材因内容寻址只落 1 行，但 adopted 计了 2 次（采纳率 200%）；
# 间隔 <10ms 时第二个请求撞在 store_original 的临时名上抛 FileNotFoundError。
# 一把锁把「读旁车 → 落盘 → 落库 → 删预览 → 计数」收成临界区；进程内记住每个
# 预览的首次结果，随后的同 id 请求直接回放（dedup=True、replayed=True，不再计数）。
_ADOPT_LOCK = threading.Lock()
_ADOPTED_MAX = 64
_adopted: "collections.OrderedDict[str, dict[str, Any]]" = collections.OrderedDict()
# 已采纳节点的树位置（A1.3 磁盘持久化）：唯一权威为 `preview_dir()/tree_index.json`
# （30 天 TTL、512 LRU），内存 `_ADOPTED_TREE` 为其受 `_ADOPT_LOCK` 保护的同步镜像，
# 路径变化自动重载（兼容测试 monkeypatch MUSESPIRAL_HOME）。
_ADOPTED_TREE: "collections.OrderedDict[str, dict[str, Any]]" = collections.OrderedDict()
_TREE_CACHE_PATH: Path | None = None


def _tree_index_path() -> Path:
    """已采纳版本树索引路径 `~/.musespiral/media_preview/tree_index.json`。"""
    return Path(preview_dir()) / TREE_INDEX_FILENAME


def _quarantine_corrupt_tree_index(target: Path) -> None:
    """坏文件宽容（A1.3）：JSON 损坏时重命名为 `.corrupt.<ts>` 并以空索引继续。"""
    corrupt = target.parent / f"{TREE_INDEX_FILENAME}.corrupt.{int(time.time())}"
    try:
        os.replace(target, corrupt)
    except OSError:
        pass


def _normalize_tree_node(preview_id: str, raw: dict[str, Any]) -> dict[str, Any] | None:
    """将磁盘或内存节点归一为完整内部表示（同时保留 root_preview_id 与 root 别名）。"""
    root_pid = str(raw.get("root_preview_id") or raw.get("root") or preview_id)
    if not _PREVIEW_ID_RE.match(root_pid):
        root_pid = preview_id
    try:
        mtime = float(raw.get("mtime") or 0.0)
    except (TypeError, ValueError):
        return None
    if mtime <= 0.0:
        return None
    return {
        "preview_id": preview_id,
        "root_preview_id": root_pid,
        "root": root_pid,
        "parent_preview_id": str(raw.get("parent_preview_id") or ""),
        "parent_material_id": str(raw.get("parent_material_id") or ""),
        "op": "edit" if raw.get("op") == "edit" else "generate",
        "edit_instruction": str(raw.get("edit_instruction") or ""),
        "material_id": str(raw.get("material_id") or ""),
        "mtime": mtime,
        "adopted_at": str(raw.get("adopted_at") or ""),
        "w": int(raw.get("w") or 0),
        "h": int(raw.get("h") or 0),
        "bytes": int(raw.get("bytes") or 0),
        "created_at": str(raw.get("created_at") or ""),
    }


def _serialize_tree_node(node: dict[str, Any]) -> dict[str, Any]:
    """内部树节点 → tree_index.json 落盘 Schema（不含内部 root 别名）。"""
    return {
        "preview_id": node["preview_id"],
        "root_preview_id": node["root_preview_id"],
        "parent_preview_id": node["parent_preview_id"],
        "parent_material_id": node["parent_material_id"],
        "op": node["op"],
        "edit_instruction": node["edit_instruction"],
        "material_id": node["material_id"],
        "mtime": node["mtime"],
        "adopted_at": node["adopted_at"],
        "w": node["w"],
        "h": node["h"],
        "bytes": node["bytes"],
        "created_at": node["created_at"],
    }


def _ensure_tree_loaded_locked() -> None:
    """路径感知懒加载（调用方须已持 `_ADOPT_LOCK`）：路径变化或首次访问时从盘加载。"""
    global _TREE_CACHE_PATH
    target = _tree_index_path()
    if _TREE_CACHE_PATH == target:
        return
    _ADOPTED_TREE.clear()
    _TREE_CACHE_PATH = target
    if not target.is_file():
        return
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("nodes"), dict):
            raise ValueError("tree_index schema invalid")
    except (OSError, json.JSONDecodeError, ValueError):
        _quarantine_corrupt_tree_index(target)
        return
    cutoff = time.time() - ADOPTED_TREE_TTL_DAYS * 86400
    items: list[tuple[str, dict[str, Any]]] = []
    for pid, raw in payload["nodes"].items():
        if not isinstance(pid, str) or not _PREVIEW_ID_RE.match(pid) or not isinstance(raw, dict):
            continue
        norm = _normalize_tree_node(pid, raw)
        if norm is None or norm["mtime"] < cutoff:
            continue
        items.append((pid, norm))
    items.sort(key=lambda kv: (kv[1]["adopted_at"], kv[1]["mtime"], kv[0]))
    if len(items) > ADOPTED_TREE_MAX:
        items = items[-ADOPTED_TREE_MAX:]
    for pid, norm in items:
        _ADOPTED_TREE[pid] = norm


def _flush_tree_index_locked() -> None:
    """原子落盘 `tree_index.json`（mkstemp → flush → fsync → os.replace；须持 `_ADOPT_LOCK`）。

    关键不变量：落盘失败（如磁盘满）仅记 warning，绝不回滚已成功入库的素材。
    """
    target = _tree_index_path()
    directory = target.parent
    tmp_path: str | None = None
    try:
        directory.mkdir(parents=True, exist_ok=True)
        cutoff = time.time() - ADOPTED_TREE_TTL_DAYS * 86400
        nodes_out: dict[str, dict[str, Any]] = {}
        for pid, node in _ADOPTED_TREE.items():
            if node.get("mtime", 0.0) >= cutoff:
                nodes_out[pid] = _serialize_tree_node(node)
        doc = {
            "schema_version": TREE_INDEX_SCHEMA_VERSION,
            "updated_at": _now_iso(),
            "nodes": nodes_out,
        }
        fd, tmp_path = tempfile.mkstemp(
            dir=str(directory), prefix=".tree_index.", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(doc, fh, ensure_ascii=False, indent=2)
                fh.flush()
                os.fsync(fh.fileno())
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        os.replace(tmp_path, target)
        tmp_path = None
    except OSError as err:
        logger.warning("tree_index.json 落盘失败（不回滚素材）: %s", err)
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def reset_tree_cache() -> None:
    """清空内存树缓存与路径标记（用于测试模拟进程重启）。"""
    global _TREE_CACHE_PATH
    with _ADOPT_LOCK:
        _adopted.clear()
        _ADOPTED_TREE.clear()
        _TREE_CACHE_PATH = None


def _tree_position(preview_id: str) -> dict[str, Any] | None:
    """读一个预览在版本树里的位置 {root_preview_id, parent_*, op, ...}（旁车不在/损坏 → None）。

    旁车随采纳删除，所以 adopt 在落库**之前**读、成功**之后**才登记。"""
    path = preview_dir() / f"{preview_id}.json"
    try:
        mtime = path.stat().st_mtime
        sidecar = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(sidecar, dict):
        return None
    root_pid = str(sidecar.get("root_preview_id") or preview_id)
    return {
        "preview_id": preview_id,
        "root_preview_id": root_pid,
        "root": root_pid,
        "parent_preview_id": str(sidecar.get("parent_preview_id") or ""),
        "parent_material_id": str(sidecar.get("parent_material_id") or ""),
        "op": "edit" if sidecar.get("op") == "edit" else "generate",
        "edit_instruction": str(sidecar.get("edit_instruction") or ""),
        "mtime": mtime,
        "w": int(sidecar.get("width") or 0),
        "h": int(sidecar.get("height") or 0),
        "created_at": str(sidecar.get("generated_at") or ""),
    }


def _remember_tree_node(
    preview_id: str, position: dict[str, Any], adopted_base: dict[str, Any] | None = None
) -> dict[str, Any]:
    """登记树位置并原子落盘（调用方 adopt 已持锁，且该预览已落库成功）。"""
    row = (adopted_base or {}).get("material") or {}
    meta = (row.get("payload") or {}).get("meta") or {}
    root_pid = str(position.get("root_preview_id") or position.get("root") or preview_id)
    node = {
        "preview_id": preview_id,
        "root_preview_id": root_pid,
        "root": root_pid,
        "parent_preview_id": str(position.get("parent_preview_id") or ""),
        "parent_material_id": str(position.get("parent_material_id") or ""),
        "op": "edit" if position.get("op") == "edit" else "generate",
        "edit_instruction": str(position.get("edit_instruction") or meta.get("edit_instruction") or ""),
        "material_id": str((adopted_base or {}).get("id") or row.get("id") or ""),
        "mtime": float(position.get("mtime") or time.time()),
        "adopted_at": _now_iso(),
        "w": int(meta.get("width") or position.get("w") or 0),
        "h": int(meta.get("height") or position.get("h") or 0),
        "bytes": int(meta.get("bytes") or 0),
        "created_at": str(meta.get("generated_at") or position.get("created_at") or ""),
    }
    _ADOPTED_TREE.pop(preview_id, None)
    _ADOPTED_TREE[preview_id] = node
    while len(_ADOPTED_TREE) > ADOPTED_TREE_MAX:
        _ADOPTED_TREE.popitem(last=False)
    _flush_tree_index_locked()
    return node


def adopt(
    preview_id: str,
    *,
    title: str = "",
    fetched_at: str | None = None,
    tags: list[str] | None = None,
    enabled: bool | None = None,
    collection_id: str = "",
    collection_name: str = "",
    collection_color: str | None = None,
) -> dict[str, Any]:
    """采纳预览为正式素材：tEXt 标注 → 搬正 materials/files → 落库（对同一预览幂等）。

    同一 `preview_id` 的重复请求（双击、重放、跨重启重放）回首次结果：`{ok, id, material,
    dedup:True, replayed:True}`——不另落素材、不再计数。形状/存在性错误与单次
    采纳同口径（`MediaGenServiceError`）。

    闭环收口 C1（2026-12-01，§3.1）采纳参数化——落素材**之后**的副作用阶段
    （`_adopt_side_effects`）按本次入参执行，回放命中同样执行（§2.2-3：回放
    若直接回首次结果，第二次点采纳带的集合/标签会被静默忽略）。返回值扩展
    `{…, collection: {id, name} | null, tags: [...], warnings: [str]}`；`material`
    与 `tags` 反映盘上当前状态。形状校验在动作层（400），本层只做业务。

    回放的幂等口径（评审修正 2026-12-01）：回放是「再采纳一次」——tags/集合
    这些显式入参照常写（全量替换/并集，重复应用结果不变）；**默认置真只在首次
    采纳那一次生效**（落素材或同图去重命中），回放不重复应用，否则会把用户此后
    的手动关闭改回去。副作用一律以盘上当前行为基准，不用首次采纳的缓存行。
    """
    if not isinstance(preview_id, str) or not _PREVIEW_ID_RE.match(preview_id):
        raise MediaGenServiceError(f"preview_id 形状非法（16 位 hex）: {preview_id!r}")
    event_node: dict[str, Any] | None = None
    with _ADOPT_LOCK:
        _ensure_tree_loaded_locked()
        base = _adopted.get(preview_id)
        if base is None:
            # A1.3 跨重启幂等重放：临时预览文件已删且 tree_index 命中 + 素材仍在库
            sidecar_exists = (preview_dir() / f"{preview_id}.json").is_file()
            persisted = _ADOPTED_TREE.get(preview_id) if not sidecar_exists else None
            if persisted is not None:
                mid = str(persisted.get("material_id") or "")
                row = materials_service.get_material(mid) if _MATERIAL_ID_RE.match(mid) else None
                if row is not None:
                    base = {"ok": True, "id": row["id"], "material": row, "dedup": True}
                    _adopted[preview_id] = base
                    while len(_adopted) > _ADOPTED_MAX:
                        _adopted.popitem(last=False)
        if base is None:
            position = _tree_position(preview_id)  # 旁车随采纳删除：落库前先读出树位置
            base = _adopt_once(preview_id, title=title, fetched_at=fetched_at)
            _adopted[preview_id] = base  # 缓存的是落素材结果本体，不含任何副作用产物
            while len(_adopted) > _ADOPTED_MAX:
                _adopted.popitem(last=False)
            # 落库成功才登记树位置并原子落盘 tree_index.json
            if position is not None:
                event_node = _remember_tree_node(preview_id, position, base)
            result = dict(base)
            replayed = False
        else:
            result = {**base, "dedup": True, "replayed": True}
            replayed = True
        # 副作用阶段也在锁内：与首次/回放判定同一路径，并发重放不会各自追加重复 triage 行
        result.update(
            _adopt_side_effects(
                result["material"],
                tags=tags, enabled=enabled, fresh=not replayed,
                collection_id=collection_id, collection_name=collection_name,
                collection_color=collection_color,
            )
        )
    # Q4：在原子 os.replace 落盘与释锁之后发布 SSE 事件
    if event_node is not None:
        _publish_event(
            "media.tree_updated",
            {
                "root_preview_id": event_node["root_preview_id"],
                "preview_id": preview_id,
                "parent_preview_id": event_node["parent_preview_id"],
                "material_id": event_node["material_id"],
                "op": event_node["op"],
                "action": "adopt",
            },
        )
    return result


# 采纳副作用新建集合的缺省色（与前端「+集合」对话框缺省同色，C1 §3.1）
DEFAULT_COLLECTION_COLOR = "indigo"


def _resolve_collection(
    collection_id: str, collection_name: str, collection_color: str | None
) -> tuple[str, str]:
    """副作用要并入的集合 → (id, name)：按 id 取既有；按名复用、不存在才新建。"""
    from . import collections_service  # 函数体内导入（层内解耦）

    if collection_name:
        for row in collections_service.list_collections():
            if row.get("name") == collection_name:
                return row["id"], row["name"]
        created = collections_service.create_collection(
            collection_name, collection_color or DEFAULT_COLLECTION_COLOR
        )
        return created["id"], created["name"]
    row = collections_service.get_collection(collection_id)
    if row is None:
        raise ValueError(f"集合不存在: {collection_id!r}")
    return row["id"], row["name"]


def _adopt_side_effects(
    material: dict[str, Any],
    *,
    tags: list[str] | None,
    enabled: bool | None,
    fresh: bool,
    collection_id: str,
    collection_name: str,
    collection_color: str | None,
) -> dict[str, Any]:
    """落素材之后的副作用阶段（闭环收口 C1 §3.1-4，顺序固定：tags → enabled → 集合）。

    全部幂等、互相独立；任一步失败**不回滚素材**，如实进 `warnings`（形态同
    media_prompt_service.prompt_restore 的 warnings）。tags 走 triage 窄门的全量
    替换语义（规范化由 tags.normalize_tags 单一契约负责）。enabled 默认策略
    （待裁决①）：采纳是人工动作即「创作者认可」，只在 `triage.confidence` 为空
    （无 AI 判定）时置真——已有 AI 判定（不论置信高低）保持关闭；入参显式 False 不置真。只写
    True 不写 False（落地形状本就是关闭态）。

    基准行取**盘上当前行**（`fresh` 为假即回放时，调用方传入的是首次采纳的缓存
    落地行）：用户此后可能已手动改分诊、素材可能已获得 AI 置信判定，拿缓存行
    判定会覆盖人工意图、让低置信素材被置真。默认置真只在 `fresh`（首次采纳）
    生效，回放只认显式 `enabled=True`。素材已被删（盘上无行）时回退到传入行，
    带参副作用会各自失败进 warnings。返回的 `material`/`tags` 恒为盘上现状。
    """
    from . import collections_service  # 函数体内导入（层内解耦）

    mid = material["id"]
    row = materials_service.get_material(mid) or material
    warnings: list[str] = []
    if tags is not None:
        try:
            row = materials_service.update_triage(mid, {"tags": tags})
        except (ValueError, OSError) as err:
            warnings.append(f"标签写入失败：{err}")
    wants_enable = (enabled is not False) if fresh else (enabled is True)
    if wants_enable and (row.get("triage") or {}).get("confidence") is None:
        try:
            row = materials_service.update_triage(mid, {"enabled": True})
        except (ValueError, OSError) as err:
            warnings.append(f"启用标记写入失败：{err}")
    collection: dict[str, str] | None = None
    if collection_id or collection_name:
        try:
            cid, name = _resolve_collection(collection_id, collection_name, collection_color)
            collections_service.append_members(cid, [mid])
            collection = {"id": cid, "name": name}
        except (ValueError, OSError) as err:
            warnings.append(f"并入集合失败：{err}")
    return {
        "material": row,
        "collection": collection,
        "tags": list((row.get("triage") or {}).get("tags") or []),
        "warnings": warnings,
    }


def _adopt_once(
    preview_id: str, *, title: str = "", fetched_at: str | None = None
) -> dict[str, Any]:
    """单次采纳的执行体（调用方 `adopt` 已持锁并做过回放判定）。

    落库形状（G1 契约）：type=image、license=AI-GENERATED、
    payload.meta.ai_generated=true、provenance.chain=[{from_id:"ai",
    op:"generate"}]、triage.enabled=false（裁决 4 的**落地形状**；闭环收口 C1 起
    紧随的副作用阶段按裁决①把它置真——见 adopt / _adopt_side_effects）。
    预览临时文件随采纳搬正删除（拒绝语义 = 不调本函数，文件由 GC 收）。

    W2（2026-11-30，§4.5/§7.1）：旁车带 `profile`/`prompt_id`/`prompt_version`/
    `values` 时写进 `payload.meta` 同名四键（`_sidecar_extras`，缺的键不出现）；
    带 `prompt_id` 时把该提示词记录的 `stats.adopted` +1（按版本拆行同批记；修图
    预览不计——§7.3 prompt_id/values 只作溯源，与 preview 的 previewed 同判例）。

    计数只落在**成功路径**上：去重命中（素材零追加）与真落库各计一次——
    用户点了一次「存为素材」就是一次采纳；落库抛错时不计数（没有可指认的
    采纳结果）。去重命中时**不写 meta**——素材行是既有的那一行，它的溯源四键
    来自第一次采纳的那次生成；改写既有行的 meta 会污染「这张图是从哪次预览来的」。

    闭环收口 C2（2026-12-01，§7.4）：旁车 `op=edit`（老旁车无 op → generate）时
    `provenance.chain` 仍一段 `{from_id: 父素材 id | "ai", op: "edit"}`（校验器
    的 image 单链 / derived_from 必空零放宽）；多步修图史记 `payload.meta.edit_chain`
    （从旁车向上回溯，`_edit_history`；上限 8 段，`model.truncate_edit_chain`）；
    `edit_instruction` / `aspect_ratio` / `source_kind` / `parent_material_id` 经
    `_sidecar_extras` 进 meta（缺键不出现）。
    """
    directory = preview_dir()
    sidecar_path = directory / f"{preview_id}.json"
    if not sidecar_path.is_file():
        raise MediaGenServiceError(f"预览不存在或已过期: {preview_id}")
    try:
        sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise MediaGenServiceError(f"预览元数据损坏: {preview_id}") from None
    if not isinstance(sidecar, dict):
        raise MediaGenServiceError(f"预览元数据损坏: {preview_id}")
    raw = None
    for ext in ("png", "jpeg", "gif", "webp"):
        path = directory / f"{preview_id}.{ext}"
        if path.is_file():
            raw = path.read_bytes()
            break
    if raw is None:
        raise MediaGenServiceError(f"预览图缺失（元数据孤立）: {preview_id}")

    info = media_store.inspect_image(raw)  # 8MiB/魔数/verify（与上传同链）
    texts = {k: str(sidecar.get(k) or "") for k in TEXT_KEYS}
    png = _png_bytes_with_text(raw, texts)
    if len(png) > media_store.MAX_UPLOAD_BYTES:
        raise MediaGenServiceError(
            f"标注后超过 {media_store.MAX_UPLOAD_BYTES // (1024 * 1024)}MiB 上限，拒绝采纳"
        )
    sha256 = hashlib.sha256(png).hexdigest()  # 落盘文件的指纹（meta.sha256）
    # 幂等指纹（2026-12-01 修）：generated_at 是每次预览都会变的秒级时间键，计入
    # 指纹的话同一张图隔一秒再采纳就成了另一个素材（内容寻址名存实亡）。指纹取
    # 「时间键置空后的标注字节」；落盘文件与 meta.sha256 仍是带真实时间戳的那份。
    fingerprint = hashlib.sha256(
        _png_bytes_with_text(raw, {**texts, "generated_at": ""})
    ).hexdigest()
    uri = f"generate://sha256:{fingerprint}"
    mid = model.make_material_id(GEN_SOURCE_ID, "image", uri)
    extras = _sidecar_extras(sidecar)
    op = "edit" if sidecar.get("op") == "edit" else "generate"  # 老旁车无 op → generate
    # 修图采纳不计 stats.adopted（§7.3：prompt_id/values 只作溯源；见 preview 的同类判例）
    counts_prompt = extras.get("prompt_id") if op == "generate" else None
    # 幂等前置判定（add_uploaded_image 同款）：同图重复采纳命中既有行，
    # 不构造新行——fetched_at 等时间键差异不会触发 immutable 冲突
    existing = materials_service.get_material(mid)
    if existing is not None:
        # 文件缺失才自愈：既有文件是首次采纳那份（像素相同、时间戳不同），不覆盖
        # ——覆盖会让磁盘字节与既有行的 meta.sha256 对不上
        if not (media_store.files_dir() / f"{mid}.png").is_file():
            media_store.store_original(mid, "png", png)
        if not (media_store.files_dir() / f"{mid}.thumb.webp").is_file():
            media_store.make_thumbnail(mid, png)
        _drop_preview_files(preview_id)
        # 提示词记录的采纳计数（W2 §7.1）：去重命中同样计一次（用户点了一次
        # 「存为素材」就是一次采纳）；放在搬正之后=只在成功路径上计数
        _bump_prompt_stat(counts_prompt, "adopted", version=extras.get("prompt_version"))
        return {"ok": True, "id": existing["id"], "material": existing, "dedup": True}
    prompt_text = str(sidecar.get("prompt") or "").strip()
    parent_mid = str(sidecar.get("parent_material_id") or "")
    ts = fetched_at or _now_iso()
    meta = {
        "width": info["width"],
        "height": info["height"],
        "bytes": len(png),
        "format": "PNG",
        "sha256": sha256,
        "ai_generated": True,
        "prompt": prompt_text,
        "provider": str(sidecar.get("provider") or ""),
        "model": str(sidecar.get("model") or ""),
        "generated_at": str(sidecar.get("generated_at") or ts),
    }
    meta.update(extras)  # W2 四键 + 修图四键：缺的键不出现（老旁车零变化）
    if op == "edit":
        meta["edit_chain"] = model.truncate_edit_chain(_edit_history(preview_id, sidecar))
    material = model.make_material(
        mtype="image",
        source_id=GEN_SOURCE_ID,
        uri=uri,
        title=(title.strip() if isinstance(title, str) else "")
        or (prompt_text[:40] + ("…" if len(prompt_text) > 40 else ""))
        or f"ai-gen-{sha256[:8]}",
        license="AI-GENERATED",
        payload={
            "local_path": media_store.local_rel_path(mid, "png"),
            "meta": meta,
        },
        provenance={
            "chain": [{
                "from_id": parent_mid if _MATERIAL_ID_RE.match(parent_mid) else GEN_FROM_ID,
                "op": op,
            }],
            "derived_from": [],
        },
        triage={"read": False, "starred": False, "enabled": False, "tags": []},
        fetched_at=ts,
    )
    media_store.store_original(mid, "png", png)
    media_store.make_thumbnail(mid, png)
    try:
        saved = materials_service.add_material(material)
    finally:
        # 搬正收尾：采纳后预览即从临时目录消失（拒绝语义=不调本函数）
        _drop_preview_files(preview_id)
    # 落库成功才计（放在 add_material 之后；抛错时不计数——没有可指认的采纳结果）
    _bump_prompt_stat(counts_prompt, "adopted", version=extras.get("prompt_version"))
    return {"ok": True, "id": saved["id"], "material": saved, "dedup": False}


def _bump_prompt_stat(prompt_id: Any, key: str, *, version: Any = None) -> None:
    """给提示词记录的一次性计数 +1（`previewed` / `adopted`，§7.1）。

    `version` 是这次生成所用的版本号（旁车 `prompt_version`）：给了就同批记进
    按版本拆行（§4.4「按版本的预览/采纳」）；没给（老旁车/手写路径）只计记录级。

    延迟导入服务层（同层内互相依赖但只在调用时用，避免模块级环——media_gen_service
    与 media_prompt_service 是兄弟服务，谁也不在对方顶层 import）；计数失败**绝不**
    阻断生成/采纳主流程：统计是观测面，不是正确性面（记录被删/文件名坏都算「没这条」）。
    """
    if not isinstance(prompt_id, str) or not prompt_id:
        return
    from . import media_prompt_service as prompts

    try:
        prompts.bump_stats(prompt_id, key, version=version)
    except (prompts.MediaPromptError, prompts.MediaPromptInputError):
        pass
    except OSError:  # pragma: no cover - 盘满/权限：统计让位于主流程
        pass


def _drop_preview_files(preview_id: str) -> None:
    """删除一组预览临时文件（sidecar + 四扩展位图像；missing_ok 幂等）。"""
    directory = preview_dir()
    (directory / f"{preview_id}.json").unlink(missing_ok=True)
    for ext in ("png", "jpeg", "gif", "webp"):
        (directory / f"{preview_id}.{ext}").unlink(missing_ok=True)


# ── 修图史回溯（闭环收口 C2 §7.4：payload.meta.edit_chain 的原料）──────────


def _chain_step(sidecar: dict[str, Any]) -> dict[str, Any]:
    """旁车 → 链上一步：generate 记 prompt，edit 记 instruction（§7.4 形状）。"""
    if sidecar.get("op") == "edit":
        return {"op": "edit", "instruction": str(sidecar.get("edit_instruction") or "")}
    return {"op": "generate", "prompt": str(sidecar.get("prompt") or "")}


def _material_steps(row: dict[str, Any]) -> list[dict[str, Any]]:
    """素材作为祖先时的那几步：有 edit_chain 用链；AI 生成图记一步 generate；其余不记。"""
    meta = (row.get("payload") or {}).get("meta") or {}
    chain = [step for step in (meta.get("edit_chain") or []) if isinstance(step, dict)]
    if chain:
        return chain
    if meta.get("ai_generated"):
        return [{"op": "generate", "prompt": str(meta.get("prompt") or "")}]
    return []


def _edit_history(preview_id: str, sidecar: dict[str, Any]) -> list[dict[str, Any]]:
    """本预览的修图史（根→叶）：从旁车向上回溯（调用方 `_adopt_once` 已读过本旁车，
    且外层 adopt 已持 `_ADOPT_LOCK`——下面读 `_adopted` 不必再取锁，也不能再取）。

    父是预览 → 接它的旁车继续向上；父预览**已被采纳**（旁车随采纳删除，§2.2-2）→
    进程内回放缓存 `_adopted` 里有它对应的素材，接那条素材的 `meta.edit_chain`
    （评审修正 2026-12-01：此前在这里直接断链，「生成→修图→先采纳原图→再采纳修图」
    的修图会丢掉 generate 根）；父是素材 → 接该素材的链；祖先既不在盘上也不在缓存
    （被 GC 且从未采纳）→ 史断在那里，不杜撰。`seen` 防旁车互相指认成环。
    """
    steps = [_chain_step(sidecar)]
    current, seen = sidecar, {preview_id}
    while True:
        parent_id = str(current.get("parent_preview_id") or "")
        fresh = bool(parent_id) and parent_id not in seen
        parent = _read_sidecar(parent_id) if fresh else None
        if parent is not None:
            steps.append(_chain_step(parent))
            seen.add(parent_id)
            current = parent
            continue
        ancestor = (_adopted.get(parent_id) or {}).get("material") if fresh else None
        if ancestor is None and fresh:
            persisted = _ADOPTED_TREE.get(parent_id)
            if persisted is not None:
                persisted_mid = str(persisted.get("material_id") or "")
                if _MATERIAL_ID_RE.match(persisted_mid):
                    ancestor = materials_service.get_material(persisted_mid)
        parent_mid = str(current.get("parent_material_id") or "")
        if ancestor is None and _MATERIAL_ID_RE.match(parent_mid):
            ancestor = materials_service.get_material(parent_mid)
        if ancestor is not None:
            steps.extend(reversed(_material_steps(ancestor)))
        return list(reversed(steps))


# ── 预览版本树（闭环收口 C2 §7.3 + A1.3 磁盘持久化：GET /api/media/preview/tree）────


def preview_tree(ref: str) -> dict[str, Any]:
    """版本树查询 → `{ok, root, nodes}`（节点按生成先后；节点形状见 `_adopted_node`）。

    `ref` = 任一预览 id（16 hex）或素材 id（12 hex）。按根（旁车 `root_preview_id`；
    老旁车无此键即自己是根）汇总 `media_preview/*.json` 里**未过期（24h）**的节点；
    已采纳节点旁车已删，由持久化索引 `tree_index.json`（30d TTL / 512 LRU）补回，
    以 `adopted=true` + `material_id` 呈现。素材若仍在库则优先以素材当前元数据补全，
    若素材已被删则降级用索引快照字段呈现并标记 `material_deleted: true`。
    """
    if not isinstance(ref, str) or not (_PREVIEW_ID_RE.match(ref) or _MATERIAL_ID_RE.match(ref)):
        raise MediaGenServiceError(
            f"id 必须是 16 位 hex 预览 id 或 12 位 hex 素材 id: {ref!r}"
        )
    adopted_cutoff = time.time() - ADOPTED_TREE_TTL_DAYS * 86400
    with _ADOPT_LOCK:  # 快照：与采纳的写入互斥（OrderedDict 迭代中被改会炸）
        _ensure_tree_loaded_locked()
        remembered = [
            (pid, dict(tree))
            for pid, tree in _ADOPTED_TREE.items()
            if float(tree.get("mtime") or 0.0) >= adopted_cutoff
        ]
        adopted = {pid: _adopted[pid] for pid, _tree in remembered if pid in _adopted}
    live = _live_sidecars()
    root = _tree_root(ref, live, dict(remembered), adopted)
    nodes: list[tuple[float, dict[str, Any]]] = []
    for pid, (sidecar, _image, mtime) in live.items():
        if _sidecar_root(pid, sidecar) != root:
            continue
        try:
            size = _image.stat().st_size
        except OSError:
            # 快照在锁外、stat 在其后：其间节点被并发采纳/删除（文件已不在）。已登记采纳的
            # 按已采纳呈现，否则跳过——读面不 500（C2 评审加固项 b）
            node = _adopted_node_locked(pid)
            if node is not None:
                nodes.append((mtime, node))
            continue
        node = {
            "preview_id": pid,
            "op": "edit" if sidecar.get("op") == "edit" else "generate",
            "edit_instruction": str(sidecar.get("edit_instruction") or ""),
            "w": sidecar.get("width") or 0,
            "h": sidecar.get("height") or 0,
            "bytes": size,
            "created_at": str(sidecar.get("generated_at") or ""),
            "adopted": False,
        }
        _attach_parent(node, sidecar.get("parent_preview_id"), sidecar.get("parent_material_id"))
        nodes.append((mtime, node))
    for pid, tree in remembered:
        node_root = str(tree.get("root_preview_id") or tree.get("root") or pid)
        if node_root == root and pid not in live:
            rendered = _adopted_node(pid, tree, adopted.get(pid))
            if rendered is not None:
                nodes.append((float(tree["mtime"]), rendered))
    nodes.sort(key=lambda item: (item[0], item[1]["preview_id"]))
    return {"ok": True, "root": root, "nodes": [node for _mtime, node in nodes]}


def _adopted_node_locked(preview_id: str) -> dict[str, Any] | None:
    """锁内取一个已采纳节点的树呈现（未登记树位置 / 已过 30d TTL → None）。"""
    cutoff = time.time() - ADOPTED_TREE_TTL_DAYS * 86400
    with _ADOPT_LOCK:
        _ensure_tree_loaded_locked()
        tree = _ADOPTED_TREE.get(preview_id)
        tree_copy = dict(tree) if tree is not None else None
        entry = _adopted.get(preview_id)
    if tree_copy is None or float(tree_copy.get("mtime") or 0.0) < cutoff:
        return None
    return _adopted_node(preview_id, tree_copy, entry)


def _live_sidecars() -> dict[str, tuple[dict[str, Any], Any, float]]:
    """未过期预览 → {preview_id: (旁车, 图像路径, 旁车 mtime)}（TTL 内、JSON 对象、图像在）。"""
    cutoff = time.time() - PREVIEW_TTL_HOURS * 3600
    out: dict[str, tuple[dict[str, Any], Any, float]] = {}
    try:
        entries = list(preview_dir().iterdir())
    except OSError:
        return out
    for path in entries:
        if path.suffix != ".json" or not _PREVIEW_ID_RE.match(path.stem):
            continue
        try:
            mtime = path.stat().st_mtime
            sidecar = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if mtime < cutoff or not isinstance(sidecar, dict):
            continue
        for ext in ("png", "jpeg", "gif", "webp"):
            image = path.with_suffix(f".{ext}")
            if image.is_file():
                out[path.stem] = (sidecar, image, mtime)
                break
    return out


def _sidecar_root(preview_id: str, sidecar: dict[str, Any]) -> str:
    """节点所在树的根：旁车记的 root_preview_id；没记（纯生成 / 老旁车）即自己是根。"""
    return str(sidecar.get("root_preview_id") or preview_id)


def _tree_root(
    ref: str,
    live: dict[str, tuple[dict[str, Any], Any, float]],
    remembered: dict[str, dict[str, Any]],
    adopted: dict[str, dict[str, Any] | None],
) -> str | None:
    """tree?id= 的 id → 树根（预览 id：自己旁车 / 持久化树根 / 子节点的父指针反查；
    素材 id：它由哪个预览采纳来 / 以它为父再修的节点）；查不到 → None。"""
    if _PREVIEW_ID_RE.match(ref):
        if ref in live:
            return _sidecar_root(ref, live[ref][0])
        if ref in remembered:
            return str(remembered[ref].get("root_preview_id") or remembered[ref].get("root") or ref)
        for pid, (sidecar, _image, _mtime) in live.items():
            if sidecar.get("parent_preview_id") == ref:  # 已采纳或缺失的根：靠子节点的父指针反查
                return _sidecar_root(pid, sidecar)
        return ref
    # 素材是内容寻址的：同图多次采纳（去重命中）会对应多个预览——取最近一次采纳的那棵树
    for pid in reversed(remembered):
        entry = adopted.get(pid)
        mid = (entry.get("id") if entry else None) or remembered[pid].get("material_id")
        if mid == ref:
            return _tree_root(pid, live, remembered, adopted)
    for pid, (sidecar, _image, _mtime) in live.items():
        if sidecar.get("parent_material_id") == ref:
            return _sidecar_root(pid, sidecar)
    return None


def _adopted_node(
    preview_id: str, tree: dict[str, Any], entry: dict[str, Any] | None
) -> dict[str, Any] | None:
    """已采纳节点：优先以 materials_service 当前素材元数据补全；素材已删则降级快照字段并标 material_deleted。"""
    mid = str((entry.get("id") if entry else None) or tree.get("material_id") or "")
    if not mid:
        return None
    row: dict[str, Any] | None = None
    if _MATERIAL_ID_RE.match(mid):
        row = materials_service.get_material(mid)
    material_deleted = False
    if row is None and entry is not None:
        # 进程内缓存有素材行但磁盘未查到（极罕见/测试夹具）：按已删处理还是用缓存？
        # 若库里确实已删（非首次），标 material_deleted 并回退快照/缓存字段
        material_deleted = True
        row = entry.get("material") or {}
    elif row is None:
        material_deleted = True

    if row:
        meta = (row.get("payload") or {}).get("meta") or {}
        chain = (row.get("provenance") or {}).get("chain") or [{}]
        node: dict[str, Any] = {
            "preview_id": preview_id,
            "op": "edit" if (chain[0] or {}).get("op") == "edit" else "generate",
            "edit_instruction": str(meta.get("edit_instruction") or tree.get("edit_instruction") or ""),
            "w": meta.get("width") or tree.get("w") or 0,
            "h": meta.get("height") or tree.get("h") or 0,
            "bytes": meta.get("bytes") or tree.get("bytes") or 0,
            "created_at": str(meta.get("generated_at") or tree.get("created_at") or ""),
            "adopted": True,
            "material_id": mid,
        }
    else:
        node = {
            "preview_id": preview_id,
            "op": "edit" if tree.get("op") == "edit" else "generate",
            "edit_instruction": str(tree.get("edit_instruction") or ""),
            "w": int(tree.get("w") or 0),
            "h": int(tree.get("h") or 0),
            "bytes": int(tree.get("bytes") or 0),
            "created_at": str(tree.get("created_at") or ""),
            "adopted": True,
            "material_id": mid,
        }
    if material_deleted:
        node["material_deleted"] = True
    _attach_parent(node, tree.get("parent_preview_id"), tree.get("parent_material_id"))
    return node


# ── 连接验证（A-4：health 三态回写）─────────────────────────────────


def _health_path() -> Any:
    from .. import config

    return config.home_dir() / "media_health.json"


def verify(*, profile: str | None = None, opener: Any = None) -> dict[str, Any]:
    """探活 media 档案 → `{ok, health:{status, detail, profile, checked_at}}`。

    status ∈ ok/down/unconfigured（三态）；结果回写 `~/.musespiral/
    media_health.json`（源中枢健康灯同款「回写」语义——设置面验证按钮的
    持久数据面）。永不抛错（down 是返回值不是异常）。
    """
    health = _verify_connection(profile=profile, opener=opener)
    path = _health_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(health, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "health": health}


def read_health() -> dict[str, Any] | None:
    """上次验证快照（缺文件/坏 JSON → None，读侧宽容）。"""
    try:
        raw = json.loads(_health_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return raw if isinstance(raw, dict) else None
