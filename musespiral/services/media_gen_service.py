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
    triage.enabled=false`（裁决 1/4：生成物默认不进发现页推荐）。
  - verify()：A-4 连接验证（media_gen.verify_connection 探活）→ health
    三态回写 `~/.musespiral/media_health.json`（源中枢同款语义）。

幂等锚 `generate://sha256:<指纹>`：同图（含 tEXt 后字节；`generated_at` 置空不计入——
它是每次预览都变的时间键，计入的话同图隔一秒就成了两个素材）重复采纳 →
dedup=true 返回既有行零追加、不覆盖既有文件（upload:// 同纪律）。

W2 接入生成（2026-11-30，§4.5/§7.1/§7.3）：旁车新增 `profile` / `prompt_id` /
`prompt_version` / `values` 四键（给了才写），采纳时这四个键进 `payload.meta`；
带 `prompt_id` 的预览与采纳各给该提示词记录的 `stats.previewed` / `stats.adopted`
+1（计数失败不阻断主流程，见 `_bump_prompt_stat`）。老旁车没有这四个键时按键
缺失处理——素材 meta 不出现多余键、计数不触发（零回归）。
"""
from __future__ import annotations

import collections
import hashlib
import io
import json
import re
import secrets
import threading
import time
from typing import Any

from ..core.materials import model
from ..infra import media_store
from ..infra.media_gen import (
    MediaGenError,
    generate_image as _generate_image,
    verify_connection as _verify_connection,
)
from ..jobs.store import now_iso as _now_iso
from . import materials_service

# 虚拟血统源（AI 生成物无上游素材；from_id 非素材 id 的显式标记）
GEN_FROM_ID = "ai"
# 生成素材虚拟源 id（洞察「源贡献」聚合面：AI 生成独立成源，与 upload/clip 同粒度）
GEN_SOURCE_ID = "ai_gen"
# 预览目录（服务端临时文件，A-2；素材文件不进 articles root 纪律同款——
# 预览不是素材，不进 materials/files）
PREVIEW_TTL_HOURS = 24.0
# preview_id 形状（16 位小写 hex；URL 面的穿越/形状门共用）
_PREVIEW_ID_RE = re.compile(r"^[0-9a-f]{16}$")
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
    """
    removed = 0
    cutoff = time.time() - PREVIEW_TTL_HOURS * 3600
    try:
        entries = list(preview_dir().iterdir())
    except OSError:
        return 0
    for path in entries:
        try:
            if path.is_file() and path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    return removed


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
    """
    if not isinstance(prompt, str) or not prompt.strip():
        raise MediaGenServiceError("prompt 必须是非空字符串")
    result = _generate_image(
        prompt=prompt, size=size, seed=seed, params=params,
        profile=profile, opener=opener,
    )
    data = result["data"]
    info = media_store.inspect_image(data)  # 8MiB 门/魔数/Pillow verify 复检
    preview_id = secrets.token_hex(8)
    ts = _now_iso()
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
    if values is not None:
        _bump_prompt_stat(prompt_id, "previewed", version=prompt_version)
    return {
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
SIDECAR_PROMPT_KEYS: tuple[str, ...] = ("profile", "prompt_id", "prompt_version", "values")


def _sidecar_extras(sidecar: dict[str, Any]) -> dict[str, Any]:
    """旁车的提示词溯源四键（只取存在且形状对的；缺的键不出现）。"""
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


def adopt(preview_id: str, *, title: str = "", fetched_at: str | None = None) -> dict[str, Any]:
    """采纳预览为正式素材：tEXt 标注 → 搬正 materials/files → 落库（对同一预览幂等）。

    同一 `preview_id` 的重复请求（双击、重放）回首次结果：`{ok, id, material,
    dedup:True, replayed:True}`——不另落素材、不再计数。形状/存在性错误与单次
    采纳同口径（`MediaGenServiceError`）。
    """
    if not isinstance(preview_id, str) or not _PREVIEW_ID_RE.match(preview_id):
        raise MediaGenServiceError(f"preview_id 形状非法（16 位 hex）: {preview_id!r}")
    with _ADOPT_LOCK:
        first = _adopted.get(preview_id)
        if first is not None:
            return {**first, "dedup": True, "replayed": True}
        result = _adopt_once(preview_id, title=title, fetched_at=fetched_at)
        _adopted[preview_id] = result
        while len(_adopted) > _ADOPTED_MAX:
            _adopted.popitem(last=False)
        return result


def _adopt_once(
    preview_id: str, *, title: str = "", fetched_at: str | None = None
) -> dict[str, Any]:
    """单次采纳的执行体（调用方 `adopt` 已持锁并做过回放判定）。

    落库形状（G1 契约）：type=image、license=AI-GENERATED、
    payload.meta.ai_generated=true、provenance.chain=[{from_id:"ai",
    op:"generate"}]、triage.enabled=false（裁决 4：默认不进发现页推荐）。
    预览临时文件随采纳搬正删除（拒绝语义 = 不调本函数，文件由 GC 收）。

    W2（2026-11-30，§4.5/§7.1）：旁车带 `profile`/`prompt_id`/`prompt_version`/
    `values` 时写进 `payload.meta` 同名四键（`_sidecar_extras`，缺的键不出现）；
    带 `prompt_id` 时把该提示词记录的 `stats.adopted` +1（按版本拆行同批记）。

    计数只落在**成功路径**上：去重命中（素材零追加）与真落库各计一次——
    用户点了一次「存为素材」就是一次采纳；落库抛错时不计数（没有可指认的
    采纳结果）。去重命中时**不写 meta**——素材行是既有的那一行，它的溯源四键
    来自第一次采纳的那次生成；改写既有行的 meta 会污染「这张图是从哪次预览来的」。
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
        _bump_prompt_stat(extras.get("prompt_id"), "adopted", version=extras.get("prompt_version"))
        return {"ok": True, "id": existing["id"], "material": existing, "dedup": True}
    prompt_text = str(sidecar.get("prompt") or "").strip()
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
    meta.update(extras)  # W2 四键：缺的键不出现（老旁车零变化）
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
        provenance={"chain": [{"from_id": GEN_FROM_ID, "op": "generate"}], "derived_from": []},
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
    _bump_prompt_stat(extras.get("prompt_id"), "adopted", version=extras.get("prompt_version"))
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
