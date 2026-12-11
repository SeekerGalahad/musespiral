"""碎片捕获领域模型（Wave E E-S0，L2 纯，2026-12-10）。

设计正典=《musespiral-WaveE-移动端传书与碎片捕获-详细设计-2026-12-10》§3.1
L2 与 §二 D-5：手机随手剪藏/灵感快捕把「一段文本 / 一条 URL / 分享口令」归一为
一条可落素材库的行——本模块是**纯函数**层（零 I/O、零网络、零三方依赖），
只做分类、抽取、规范化与 `make_material` 组行；落库（先查重再 add）归
`services/capture_service.py`（E-S1）。

三条不可动的纪律（设计 D-5 + §3.1）：
  - **MATERIAL_TYPES 冻结**：灵感绝不写 `type="spark"`——一律
    `mtype="text"` + `payload.meta.sub_type="spark"`；剪藏带正文同理落 text
    载体 + `sub_type="clip"`。类型枚举不动（读侧未命中者按普通 text 零回归）。
  - `payload.meta.capture_status="inbox"`：捕获态标记，供收件箱读面筛选。
  - **与现役 F61 互通去重**：视频 URL 复用同款 `video://<规范化URL>` 幂等锚
    （`services/materials/upload.py::register_video`），且 source_id 取同一人工
    虚拟源 `manual`——同一条视频在「桌面登记」与「手机剪藏」两条路径下命中
    同一素材 id，天然零重复行。
"""
from __future__ import annotations

import hashlib
import ipaddress
import re
from typing import Any
from urllib.parse import urlsplit

from ..materials import model as material_model

# 捕获素材的虚拟源（不入 sources.json——与 spark / register_video 同款人工源口径）
CAPTURE_SOURCE_ID = "manual"

# meta 语义标注（不扩 MATERIAL_TYPES 枚举）
CAPTURE_SUB_TYPE_SPARK = "spark"
CAPTURE_SUB_TYPE_CLIP = "clip"
CAPTURE_STATUS_INBOX = "inbox"

# 可显式声明的 kind（缺省 "auto" 自动判定）
CAPTURE_KINDS: tuple[str, ...] = ("auto", "spark", "link", "clip", "video")

# 分享文案首条 URL 抽取（微信/小红书/知乎的「复制口令 + 链接」形态；遇常见
# 中英文定界符即止，避免把尾随标点吞进 URL）
_URL_RE = re.compile(r"https?://[^\s<>\"'）)】\]，,；;、]+", re.IGNORECASE)

# 分享文案「除 URL 外的残留」长度上限：残留 ≤ 此值判定为「只有口令+链接」（link），
# 否则判「正文+链接」（clip）。口令文案多为「复制本条信息，打开 App 查看」一二十字。
_SHARE_RESIDUE_MAX = 40

# 视频平台域名表（与 F61 `services/materials/upload._VIDEO_DOMAINS` 同集同序）
_VIDEO_DOMAINS: tuple[tuple[str, str], ...] = (
    ("bilibili.com", "bilibili"), ("b23.tv", "bilibili"),
    ("youtube.com", "youtube"), ("youtu.be", "youtube"),
)

# 文本字段上限（与 F61 一致的展示面约束，防超长标题撑爆清单）
_TEXT_FIELD_MAX = 200
_TITLE_FALLBACK_CHARS = 24


class CaptureError(ValueError):
    """捕获载荷可读错误（服务层转 400）。"""


# ── URL 抽取与判定 ─────────────────────────────────────────────────


def extract_first_url(text: str) -> str:
    """分享文案里抽首条 http(s) URL（无则空串）。

    微信/小红书/知乎的「复制口令 → 打开 App」文案把链接夹在中文里，本函数
    只认 `https?://` 起头、到空白/引号/中文标点为止的一段——正文解析不在
    此层（零出网），只解出「有没有链接、是哪条」。
    """
    if not isinstance(text, str):
        return ""
    m = _URL_RE.search(text)
    return m.group(0).strip() if m else ""


def video_platform(url: str) -> str:
    """视频域名 → 平台码（bilibili/youtube）；其余空串（非视频站）。"""
    host = (urlsplit(url).hostname or "").lower()
    if not host:
        return ""
    for domain, platform in _VIDEO_DOMAINS:
        if host == domain or host.endswith("." + domain):
            return platform
    return ""


def is_video_url(url: str) -> bool:
    """是否视频站 URL（域名表命中）。"""
    return bool(video_platform(url))


def normalize_video_url(url: str) -> str:
    """视频 URL 校验 + 规范化（与 F61 同口径，纯函数）→ 规范化 URL。

    校验：scheme ∈ {http,https}；无 userinfo；host 非回环/内网/保留字面量。
    规范化：host 小写 + 去末尾斜杠 + query 原样保留 + 丢弃 fragment。
    与 `services/materials/upload._normalize_video_url` 输出**逐字节一致**
    ——这是「手机与桌面互通去重」的锚（同 URL 必得同 uri）。
    """
    parsed = urlsplit((url or "").strip())
    if parsed.scheme not in ("http", "https"):
        raise CaptureError(f"URL scheme 必须是 http/https: {parsed.scheme!r}")
    host = parsed.hostname or ""
    if not host:
        raise CaptureError("URL 缺少主机名")
    if parsed.username is not None or parsed.password is not None:
        raise CaptureError("URL 不得携带 user:pass@ 用户信息")
    if host == "localhost" or host.endswith(".localhost"):
        raise CaptureError("URL 主机不得是回环地址: localhost")
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        pass  # 域名：登记零出网，不在此门做解析
    else:
        if not addr.is_global:
            raise CaptureError(f"URL 主机不得是回环/内网/保留地址: {host}")
    netloc = host + (f":{parsed.port}" if parsed.port else "")
    normalized = f"{parsed.scheme}://{netloc}{parsed.path.rstrip('/')}"
    if parsed.query:
        normalized += f"?{parsed.query}"
    return normalized


def video_uri(url: str) -> str:
    """视频 URL → 幂等锚 uri（`video://<规范化URL>`，与 F61 同锚）。"""
    return f"video://{normalize_video_url(url)}"


# ── 分类 ───────────────────────────────────────────────────────────


def _residue_after_urls(text: str) -> str:
    """去掉全部 URL 后的残留文本（判「口令+链接」还是「正文+链接」）。"""
    return _URL_RE.sub(" ", text or "").strip()


def classify_kind(*, text: str = "", url: str = "", kind: str = "auto") -> str:
    """判定捕获种类 → ``spark | link | clip | video``。

    `kind != "auto"` 时按显式声明（非法值拒；显式 link/video/clip 要求有 URL）。
    自动判定：显式/抽取得到 URL 后——视频站 → video；仅口令+链接（URL 外残留
    空或极短）→ link；正文+链接 → clip；无链接纯文本 → spark。
    """
    text = text if isinstance(text, str) else ""
    url = (url or "").strip()
    k = (kind or "auto").strip().lower()
    if k not in CAPTURE_KINDS:
        raise CaptureError(f"kind 必须是 {CAPTURE_KINDS} 之一: {kind!r}")
    resolved_url = url or extract_first_url(text)
    if k == "auto":
        if resolved_url:
            if is_video_url(resolved_url):
                return "video"
            residue = _residue_after_urls(text)
            return "link" if len(residue) <= _SHARE_RESIDUE_MAX else "clip"
        return "spark"
    if k in ("link", "clip", "video") and not resolved_url:
        raise CaptureError(f"kind={k} 需要提供 url（或文本内含 http(s) 链接）")
    return k


# ── 载荷归一与组行 ─────────────────────────────────────────────────


def _as_str(value: Any) -> str:
    """宽容字符串化：非 str → ""，str 去首尾空白（读侧永不因脏类型崩）。"""
    return value.strip() if isinstance(value, str) else ""


def _clean_tags(tags: Any) -> list[str]:
    if not isinstance(tags, (list, tuple)):
        return []
    out: list[str] = []
    for t in tags:
        if isinstance(t, str) and t.strip() and t.strip() not in out:
            out.append(t.strip())
    return out


def normalize_capture_payload(raw: Any) -> dict[str, Any]:
    """原始捕获请求 → 归一载荷 ``{kind, text, url, title, tags, client}``。

    宽容读入 + 严格判定：文本/URL/标题/客户端取 str（截上限），tags 取非空
    去重字符串表；`kind` 走 `classify_kind`。**无文本也无 URL → 拒**（空捕获
    没有落库意义）。
    """
    if not isinstance(raw, dict):
        raise CaptureError("捕获载荷必须是对象")
    text, url = _as_str(raw.get("text")), _as_str(raw.get("url"))
    title, client = _as_str(raw.get("title")), _as_str(raw.get("client"))
    if not text and not url:
        raise CaptureError("至少需要 text 或 url 之一（空捕获）")
    kind = classify_kind(text=text, url=url, kind=str(raw.get("kind") or "auto"))
    if not url and kind in ("link", "clip", "video"):
        url = extract_first_url(text)  # 分享文案里的链接落到规范 url 字段
    return {
        "kind": kind,
        "text": text[:_TEXT_FIELD_MAX * 100],  # 上限保护（正文可长，仍设硬顶）
        "url": url[:_TEXT_FIELD_MAX * 10],
        "title": title[:_TEXT_FIELD_MAX],
        "tags": _clean_tags(raw.get("tags")),
        "client": client[:_TEXT_FIELD_MAX],
    }


def _default_title(payload: dict[str, Any]) -> str:
    """缺省标题：显式 > 正文首行前 24 字 > URL（仅作清单展示）。"""
    explicit = _as_str(payload.get("title"))
    if explicit:
        return explicit
    text = _as_str(payload.get("text"))
    first = text.splitlines()[0].strip() if text else ""
    if first:
        return first[:_TITLE_FALLBACK_CHARS]
    return _as_str(payload.get("url"))[:_TEXT_FIELD_MAX]


def _meta(payload: dict[str, Any], *, sub_type: str) -> dict[str, Any]:
    """payload.meta：sub_type（非空时）+ capture_status=inbox + client。"""
    meta: dict[str, Any] = {"capture_status": CAPTURE_STATUS_INBOX}
    if sub_type:
        meta["sub_type"] = sub_type
    if payload.get("client"):
        meta["client"] = payload["client"]
    return meta


def build_capture_material(payload: dict[str, Any], *, fetched_at: str) -> dict[str, Any]:
    """归一载荷 → 素材行（L2 纯函数；不改写枚举、不落库）。

    - spark：`text` 载体 + `meta.sub_type=spark`；uri 复用
      `spark://sha1:<全文散列>`（与 `add_spark` 同锚——同句重发天然同 id）；
    - link：`link` 载体，uri=URL 原文；
    - clip：`text` 载体 + `meta.sub_type=clip`，uri=URL（有链接才成 clip）；
    - video：`video` 载体，uri=`video://<规范化URL>`（与 F61 同锚互通去重）。

    provenance 恒空链（原始素材，血统只由采纳动作写入——`model` 红线）。
    """
    kind = payload.get("kind") or "spark"
    text = payload.get("text") or ""
    url = payload.get("url") or ""
    tags = payload.get("tags") or []
    fetched = fetched_at or ""
    title = _default_title(payload)

    if kind == "spark":
        uri = f"spark://sha1:{hashlib.sha1(text.encode('utf-8')).hexdigest()}"
        mtype, sub = "text", CAPTURE_SUB_TYPE_SPARK
        body: dict[str, Any] = {"text": text}
    elif kind == "video":
        normalized = normalize_video_url(url)
        uri, mtype, sub = f"video://{normalized}", "video", ""
        body = {"url": normalized}
    elif kind == "clip":
        uri, mtype, sub = url, "text", CAPTURE_SUB_TYPE_CLIP
        body = {"text": text, "url": url}
    else:  # link
        uri, mtype, sub = url, "link", ""
        body = {"url": url}

    return material_model.make_material(
        mtype=mtype,
        source_id=CAPTURE_SOURCE_ID,
        uri=uri,
        title=title,
        license="UNKNOWN",
        payload={**body, "meta": _meta(payload, sub_type=sub)},
        triage={
            "read": False, "starred": False, "enabled": True, "tags": list(tags),
            "verified": False, "confidence": None,
        },
        fetched_at=fetched,
    )


__all__ = [
    "CAPTURE_KINDS",
    "CAPTURE_SOURCE_ID",
    "CAPTURE_STATUS_INBOX",
    "CAPTURE_SUB_TYPE_CLIP",
    "CAPTURE_SUB_TYPE_SPARK",
    "CaptureError",
    "build_capture_material",
    "classify_kind",
    "extract_first_url",
    "is_video_url",
    "normalize_capture_payload",
    "normalize_video_url",
    "video_platform",
    "video_uri",
]
