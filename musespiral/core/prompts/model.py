"""提示词记录模型（W1 提示词库，L2 纯）：写严读宽 + kebab id + 全部长度上限。

设计正典=《musespiral-提示词中心-功能与后端设计-2026-11-29》§4.1（记录形状）、
§五（模块归属：core/prompts 纯逻辑）、§八（「所有长度上限在 core/prompts/model.py
一处定义」）、§6.4（记录只存档案键，不存模型名）。

两条纪律：
  - **写严读宽**。`validate_record` 是落盘前的最后一道（错误清单，服务层转 400，
    与 core/materials/model.py 同一形态）；`normalize_record` 是读侧归一——记录
    文件是人工可编辑的 JSON，脏数据只降级不崩读侧。
  - **读侧不做长度截断**（版本列表除外见下），只有写侧上限：读到 9,000 字的正文
    时保留原文（静默截断=丢用户内容），下次保存才由 `validate_record` 报出来。
    两处例外各有理由：tags 超 20 个时读侧保留前 20（标签是集合、无历史价值，
    留着会造出「读得到、存不进」的记录）；versions 不截断（历史丢失必须发生在
    追加时并回报，见 versions.append_version），故 50 版上限是**追加期规则**、
    不在 `validate_record` 里——否则读到一个 51 版的文件后连星标都存不了。

零 I/O：本模块不取时钟（`saved_at` 由调用方注入，服务层用 jobs.store.now_iso）、
不触文件系统（目录读写归 infra/media_prompt_store）。
"""
from __future__ import annotations

import re
from typing import Any, TypeGuard

from .slots import validate_slots

# 记录 schema 版本（§4.1；读侧遇到未知值 → 整条跳过，不猜结构）
SCHEMA = 1

# 类型枚举（§4.1：video 为预留值，字段不变，v2 才加 shots）
KINDS: tuple[str, ...] = ("image", "video")

# 来源枚举（§4.1：手写 / AI 起草 / 从预览回填 / 导入 / 起步模板）
ORIGINS: tuple[str, ...] = ("manual", "ai", "history", "import", "seed")

# ── 上限（§4.1 唯一事实源；服务层/前端不许各写一份）─────────────────────
TITLE_MAX_CHARS = 80
BODY_MAX_CHARS = 8000
NEGATIVE_MAX_CHARS = 2000
NOTES_MAX_CHARS = 2000
# 填值上限（评审 2026-11-30：正文/负向都有上限，values 却没有——渲染文本可任意长
# 直接出网）。单个变量的值 ≤ 2000（与负向/备注同档）；渲染后的最终文本 ≤ 16000
# （正文的两倍：给变量展开留余量，同时仍是有界的）
VALUE_MAX_CHARS = 2000
RENDERED_MAX_CHARS = 16000
TAGS_MAX = 20
TAG_MAX_CHARS = 24
VERSIONS_MAX = 50  # 追加期上限（超出时最旧的出列并回报，见 versions 模块）
# id 长度上限：kebab 正则本身不限长，但 id 直接拼文件名（§八 路径收敛），
# 超长会在写盘时变成 ENAMETOOLONG 的 500——在写侧就拦成可读 400
ID_MAX_CHARS = 64

# params 白名单（§4.1/§6.4）：只存画幅与档案键。`model` 不在表内——
# 「记录只存档案键，不存模型名」是方言守门的前提，进了记录就会把模型名
# 一路带进提示词组装面。
PARAM_KEYS: tuple[str, ...] = ("size", "profile")

# kebab id（与 services/visual_service.py:68 的预设 id 同形）
_KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
# 画幅：比例（前端芯片 16:9）或像素（生成接口口径 1024x1024）都合法——
# 两种口径的换算归 W2 的生成路径，记录层不替它选边
_SIZE_RE = re.compile(r"^(?:\d{1,3}:\d{1,3}|\d{2,5}x\d{2,5})$")


def _clean_str(value: Any) -> str:
    """宽容字符串化：非 str → ""，str 去首尾空白。"""
    return value.strip() if isinstance(value, str) else ""


def _is_int(value: Any) -> TypeGuard[int]:
    """真整数（bool 不算——JSON 的 true/false 与 1/0 不是一回事）。"""
    return isinstance(value, int) and not isinstance(value, bool)


def _count(value: Any) -> int:
    """计数归一：非整数或负数 → 0。"""
    return value if _is_int(value) and value >= 0 else 0


# ── id ─────────────────────────────────────────────────────────────


def validate_id(value: Any) -> list[str]:
    """id 校验（空列表=合法）：非空 kebab 形态且不超 `ID_MAX_CHARS`。

    公开给 infra 层做路径收敛前的最后一次判定（服务层落盘前也会过
    `validate_record`，两处同一实现）。
    """
    pid = value if isinstance(value, str) else ""
    if not pid:
        return ["id 必须是非空字符串（kebab 形态，如 article-hero-1）"]
    if len(pid) > ID_MAX_CHARS:
        return [f"id 超过 {ID_MAX_CHARS} 字符: {len(pid)}"]
    if not _KEBAB_RE.match(pid):
        return [f"id 必须是 kebab 形态（小写字母/数字，单连字符分隔）: {pid!r}"]
    return []


def slug_id(text: Any, *, fallback: str = "prompt") -> str:
    """标题 → kebab 候选 id（ASCII 字母数字保留，其余转连字符再收敛）。

    中文标题规范化后为空 → 回退 `fallback`；**唯一性归服务层**（要不要加
    序号/散列后缀取决于目录里已有什么，本层零 I/O 不查目录）。
    """
    lowered = text.lower() if isinstance(text, str) else ""
    mapped = "".join(ch if ch.isascii() and ch.isalnum() else "-" for ch in lowered)
    collapsed = re.sub(r"-{2,}", "-", mapped).strip("-")
    return (collapsed[:ID_MAX_CHARS].strip("-") or fallback)


def unique_id(base: str, existing: set[str]) -> str:
    """`base` 没被占用就用它；否则依次试 `-2`、`-3`…（W4 上提，两处共用）。

    共用它的两条路径：新建时同标题再建（服务层 `_new_id`）与导入撞名时的
    改名（`transfer.plan_import`）。后缀会撑长 id：先给后缀留位置再截断基名
    ——否则 64 字符 id 的第二次会撞上 `ID_MAX_CHARS`（写侧上限与派生规则打架）。
    `existing` 由调用方给**磁盘真相**（盘上已有的文件名），本层零 I/O 不查目录。
    """
    if base not in existing:
        return base
    number = 2
    while True:
        suffix = f"-{number}"
        stem = base[: ID_MAX_CHARS - len(suffix)].rstrip("-") or "prompt"
        candidate = f"{stem}{suffix}"
        if candidate not in existing:
            return candidate
        number += 1


# ── 构造（缺省补全；不校验——校验独立走 validate_record）───────────────


def make_version(
    *,
    v: int,
    body: str,
    negative: str = "",
    params: dict[str, Any] | None = None,
    message: str = "",
    saved_at: str,
) -> dict[str, Any]:
    """构造一版（§4.1 的六键；`saved_at` 由调用方注入，本层不取时钟）。"""
    return {
        "v": v,
        "body": body,
        "negative": negative,
        "params": dict(params or {}),
        "message": message,
        "saved_at": saved_at,
    }


def make_record(
    *,
    pid: str,
    title: str,
    body: str,
    kind: str = "image",
    negative: str = "",
    tags: list[str] | None = None,
    notes: str = "",
    slots: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    origin: str = "manual",
    ref: str = "",
    saved_at: str,
    message: str = "创建",
) -> dict[str, Any]:
    """构造一条完整记录（v1 同时就位；stats 三键零起步）。"""
    return {
        "schema": SCHEMA,
        "id": pid,
        "kind": kind,
        "title": title,
        "starred": False,
        "tags": list(tags or []),
        "notes": notes,
        "slots": dict(slots or {}),
        "params": dict(params or {}),
        "active": 1,
        "versions": [
            make_version(
                v=1, body=body, negative=negative, params=params,
                message=message, saved_at=saved_at,
            )
        ],
        "source": {"origin": origin, "ref": ref},
        "stats": {"previewed": 0, "adopted": 0, "last_used_at": ""},
        "created_at": saved_at,
        "updated_at": saved_at,
    }


# ── 读侧归一（宽容：脏字段降级，不崩）────────────────────────────────


def normalize_tags(value: Any) -> list[str]:
    """标签归一：非列表 → []；去空/超长/重复；保留出现序前 `TAGS_MAX` 个。

    公开面：**写侧也用它**（服务层保存前先把脏标签/脏变量声明归一再比
    「有没有变化」）——否则 `[" 配图 "]` 这类输入会原样落盘，下次读回来被
    读侧归一成 `["配图"]`，于是同一批标签产生了一个假变更（或在两版之间
    反复往返）。
    """
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        tag = _clean_str(item)
        if not tag or len(tag) > TAG_MAX_CHARS or tag in out:
            continue
        out.append(tag)
        if len(out) >= TAGS_MAX:
            break
    return out


def normalize_params(value: Any) -> dict[str, str]:
    """params 归一：只留白名单里的非空字符串值（未知键丢弃——含 model）。

    公开面：读侧归一、追加版本时的「参数快照」与「内容有无变化」比较共用
    同一口径（三处各写一份比较逻辑就会漂移）。
    """
    if not isinstance(value, dict):
        return {}
    out: dict[str, str] = {}
    for key in PARAM_KEYS:
        text = _clean_str(value.get(key))
        if text:
            out[key] = text
    return out


def _normalize_slot(decl: Any) -> dict[str, Any]:
    """单条变量声明归一：label 恒在（可空串），hint/choices 有值才出现。"""
    source = decl if isinstance(decl, dict) else {}
    out: dict[str, Any] = {"label": _clean_str(source.get("label"))}
    hint = _clean_str(source.get("hint"))
    if hint:
        out["hint"] = hint
    choices = source.get("choices")
    if isinstance(choices, list):
        options = [text for text in (_clean_str(c) for c in choices) if text]
        if options:
            out["choices"] = options
    return out


def normalize_slots(value: Any) -> dict[str, Any]:
    """变量声明表归一：主键去空白、空名丢弃、声明逐条降级（写侧同样消费）。"""
    if not isinstance(value, dict):
        return {}
    out: dict[str, Any] = {}
    for name, decl in value.items():
        key = _clean_str(name)
        if not key or key in out:
            continue
        out[key] = _normalize_slot(decl)
    return out


def _normalize_version(item: Any) -> dict[str, Any] | None:
    """单版归一；v 非法或 body 不是字符串 → None（该版丢弃）。"""
    if not isinstance(item, dict):
        return None
    v = item.get("v")
    if not _is_int(v) or v < 1:
        return None
    body = item.get("body")
    if not isinstance(body, str):
        return None
    return {
        "v": v,
        "body": body,
        "negative": _clean_str(item.get("negative")),
        "params": normalize_params(item.get("params")),
        "message": _clean_str(item.get("message")),
        "saved_at": _clean_str(item.get("saved_at")),
    }


def _normalize_versions(value: Any) -> list[dict[str, Any]]:
    """版本列表归一：丢坏版、同 v 取首个、按 v 升序；不截断（见模块头）。"""
    if not isinstance(value, list):
        return []
    seen: set[int] = set()
    out: list[dict[str, Any]] = []
    for item in value:
        version = _normalize_version(item)
        if version is None or version["v"] in seen:
            continue
        # 未知键原样带过（同记录级：读宽不该变成「读时丢数据」）。它们不在
        # 我们的命名空间里，校验不碰、写回不抹。
        for key, raw_value in item.items():
            if key not in version:
                version[key] = raw_value
        seen.add(version["v"])
        out.append(version)
    out.sort(key=lambda version: version["v"])
    return out


def _normalize_source(value: Any) -> dict[str, str]:
    source = value if isinstance(value, dict) else {}
    origin = source.get("origin")
    return {
        "origin": origin if origin in ORIGINS else "manual",
        "ref": _clean_str(source.get("ref")),
    }


def _normalize_stat_versions(value: Any) -> dict[str, dict[str, int]]:
    """按版本计数归一（§4.4「按版本的预览/采纳」）：`{"<v>": {previewed, adopted}}`。

    键是 ≥1 的版本号串；坏项（非数字键/负数/非对象）整项丢弃，不影响记录可读。
    """
    out: dict[str, dict[str, int]] = {}
    if not isinstance(value, dict):
        return out
    for raw_key, raw_counts in value.items():
        if not isinstance(raw_key, str) or not raw_key.isdigit() or int(raw_key) < 1:
            continue
        counts = raw_counts if isinstance(raw_counts, dict) else {}
        out[str(int(raw_key))] = {
            "previewed": _count(counts.get("previewed")),
            "adopted": _count(counts.get("adopted")),
        }
    return out


def _normalize_stats(value: Any) -> dict[str, Any]:
    stats = value if isinstance(value, dict) else {}
    out: dict[str, Any] = {
        "previewed": _count(stats.get("previewed")),
        "adopted": _count(stats.get("adopted")),
        "last_used_at": _clean_str(stats.get("last_used_at")),
    }
    # 按版本计数：有过至少一次计数才出现这个键（新建记录仍是三键形态）
    per_version = _normalize_stat_versions(stats.get("versions"))
    if per_version:
        out["versions"] = per_version
    return out


def normalize_record(row: Any) -> dict[str, Any] | None:
    """读侧归一：坏记录（非对象/无 id/未知 schema/无可用版本）→ None。

    其余字段逐项降级（类型不对取默认、未知枚举回退），返回**新 dict**（不
    改写调用方对象）。`active` 不指向任何版本时回退到最新一版。
    """
    if not isinstance(row, dict):
        return None
    pid = _clean_str(row.get("id"))
    if not pid:
        return None
    schema = row.get("schema", SCHEMA)
    if not _is_int(schema) or schema != SCHEMA:
        return None
    versions = _normalize_versions(row.get("versions"))
    if not versions:
        return None
    numbers = {version["v"] for version in versions}
    active = row.get("active")
    if not (_is_int(active) and active in numbers):
        active = versions[-1]["v"]
    kind = row.get("kind")
    return {
        "schema": SCHEMA,
        "id": pid,
        "kind": kind if kind in KINDS else "image",
        "title": _clean_str(row.get("title")),
        "starred": row.get("starred") is True,
        "tags": normalize_tags(row.get("tags")),
        "notes": _clean_str(row.get("notes")),
        "slots": normalize_slots(row.get("slots")),
        "params": normalize_params(row.get("params")),
        "active": active,
        "versions": versions,
        "source": _normalize_source(row.get("source")),
        "stats": _normalize_stats(row.get("stats")),
        "created_at": _clean_str(row.get("created_at")),
        "updated_at": _clean_str(row.get("updated_at")),
    }


# ── 写侧校验（严：返回错误清单，空列表=合法）──────────────────────────


def validate_tags(tags: Any) -> list[str]:
    """tags 校验：字符串列表、≤`TAGS_MAX` 个、单个 1..`TAG_MAX_CHARS`、不重复。"""
    if not isinstance(tags, list):
        return ["tags 必须是字符串列表"]
    errors: list[str] = []
    if len(tags) > TAGS_MAX:
        errors.append(f"tags 超过 {TAGS_MAX} 个: {len(tags)}")
    seen: set[str] = set()
    for index, tag in enumerate(tags):
        if not isinstance(tag, str) or not tag.strip():
            errors.append(f"tags[{index}] 必须是非空字符串: {tag!r}")
            continue
        name = tag.strip()
        if len(name) > TAG_MAX_CHARS:
            errors.append(f"tags[{index}] 超过 {TAG_MAX_CHARS} 字符: {len(name)}")
        if name in seen:
            errors.append(f"tags[{index}] 重复: {name!r}")
        seen.add(name)
    return errors


def validate_params(params: Any, where: str = "params") -> list[str]:
    """params 校验：键 ⊆ {size, profile}（`model` 在此被拒——§6.4 红线）。"""
    if not isinstance(params, dict):
        return [f"{where} 必须是对象"]
    errors: list[str] = []
    unknown = sorted(str(key) for key in params if key not in PARAM_KEYS)
    if unknown:
        errors.append(
            f"{where} 不接受键 {'、'.join(unknown)}（只允许 {'/'.join(PARAM_KEYS)}；"
            f"模型由档案决定，记录不存模型名）"
        )
    size = params.get("size")
    if size is not None and (not isinstance(size, str) or not _SIZE_RE.match(size.strip())):
        errors.append(f"{where}.size 必须是画幅（比例 16:9 或像素 1024x1024）: {size!r}")
    profile = params.get("profile")
    if profile is not None and (not isinstance(profile, str) or not profile.strip()):
        errors.append(f"{where}.profile 必须是非空档案名: {profile!r}")
    return errors


def validate_version(version: Any, index: int, *, check_limits: bool = True) -> list[str]:
    """单版校验：v/body/negative/params/message/saved_at 六键（§4.1）。

    `check_limits=False` 只查结构与类型、跳过长度上限（读宽口径，见
    `validate_record(lax_limits=…)` 的说明）。
    """
    where = f"versions[{index}]"
    if not isinstance(version, dict):
        return [f"{where} 必须是对象"]
    errors: list[str] = []
    v = version.get("v")
    if not _is_int(v) or v < 1:
        errors.append(f"{where}.v 必须是 ≥1 的整数: {v!r}")
    body = version.get("body")
    if not isinstance(body, str) or not body.strip():
        errors.append(f"{where}.body 必须是非空字符串")
    elif check_limits and len(body) > BODY_MAX_CHARS:
        errors.append(f"{where}.body 超过 {BODY_MAX_CHARS} 字符: {len(body)}")
    negative = version.get("negative", "")
    if not isinstance(negative, str):
        errors.append(f"{where}.negative 必须是字符串")
    elif check_limits and len(negative) > NEGATIVE_MAX_CHARS:
        errors.append(f"{where}.negative 超过 {NEGATIVE_MAX_CHARS} 字符: {len(negative)}")
    errors.extend(validate_params(version.get("params", {}), f"{where}.params"))
    if not isinstance(version.get("message"), str):
        errors.append(f"{where}.message 必须是字符串")
    saved_at = version.get("saved_at")
    if not isinstance(saved_at, str) or not saved_at.strip():
        errors.append(f"{where}.saved_at 必须是非空时间串（由调用方注入）")
    return errors


def _validate_versions_block(row: dict[str, Any], *, check_limits: bool = True) -> list[str]:
    """versions + active 的块校验：非空、v 严格递增不重复、active 命中。"""
    versions = row.get("versions")
    if not isinstance(versions, list) or not versions:
        return ["versions 必须是非空列表（至少一版）"]
    errors: list[str] = []
    numbers: list[int] = []
    for index, version in enumerate(versions):
        errors.extend(validate_version(version, index, check_limits=check_limits))
        if isinstance(version, dict) and _is_int(version.get("v")):
            numbers.append(version["v"])
    if numbers != sorted(set(numbers)):
        errors.append("versions 的 v 必须严格递增且不重复（追加式历史）")
    active = row.get("active")
    if not _is_int(active):
        errors.append(f"active 必须是版本号整数: {active!r}")
    elif active not in numbers:
        errors.append(f"active 指向不存在的版本: {active!r}")
    return errors


def _validate_stats(stats: Any) -> list[str]:
    if not isinstance(stats, dict):
        return ["stats 必须是对象（{previewed, adopted, last_used_at}）"]
    errors: list[str] = []
    for key in ("previewed", "adopted"):
        value = stats.get(key)
        if not _is_int(value) or value < 0:
            errors.append(f"stats.{key} 必须是 ≥0 的整数: {value!r}")
    if not isinstance(stats.get("last_used_at"), str):
        errors.append("stats.last_used_at 必须是字符串（可为空）")
    versions = stats.get("versions")
    if versions is not None and not isinstance(versions, dict):
        errors.append("stats.versions 必须是对象（版本号 → {previewed, adopted}）")
    elif isinstance(versions, dict):
        for key, counts in versions.items():
            if not isinstance(key, str) or not key.isdigit() or int(key) < 1:
                errors.append(f"stats.versions 的键必须是 ≥1 的版本号: {key!r}")
            elif not isinstance(counts, dict):
                errors.append(f"stats.versions[{key}] 必须是对象")
            else:
                for name in ("previewed", "adopted"):
                    if name in counts and (not _is_int(counts[name]) or counts[name] < 0):
                        errors.append(
                            f"stats.versions[{key}].{name} 必须是 ≥0 的整数: {counts[name]!r}"
                        )
    return errors


def validate_record_shape(
    *,
    title: Any,
    tags: Any = None,
    notes: Any = None,
    slots: Any = None,
    params: Any = None,
    negative: Any = None,
    body: Any = None,
) -> list[str]:
    """**写侧入参**校验（未归一的原始值；None = 未提供，跳过）。

    为什么需要它：服务层若先归一后校验，`validate_tags` / `validate_params` /
    `validate_slots` 的边界规则永远触发不到——超限标签被静默截断、未知键被静默
    丢弃、非字符串被静默改写，用户以为存进去了。本函数在归一**之前**按原值判，
    让 core 的规则真正成为写窄门（设计 §八「所有长度上限在一处定义」）。
    """
    errors: list[str] = []
    if not isinstance(title, str) or not title.strip():
        errors.append("title 必须是非空字符串")
    elif len(title) > TITLE_MAX_CHARS:
        errors.append(f"title 超过 {TITLE_MAX_CHARS} 字符: {len(title)}")
    if body is not None:
        if not isinstance(body, str) or not body.strip():
            errors.append("body 必须是非空字符串")
        elif len(body) > BODY_MAX_CHARS:
            errors.append(f"body 超过 {BODY_MAX_CHARS} 字符: {len(body)}")
    if negative is not None:
        if not isinstance(negative, str):
            errors.append("negative 必须是字符串")
        elif len(negative) > NEGATIVE_MAX_CHARS:
            errors.append(f"negative 超过 {NEGATIVE_MAX_CHARS} 字符: {len(negative)}")
    if notes is not None:
        if not isinstance(notes, str):
            errors.append("notes 必须是字符串")
        elif len(notes) > NOTES_MAX_CHARS:
            errors.append(f"notes 超过 {NOTES_MAX_CHARS} 字符: {len(notes)}")
    if tags is not None:
        errors.extend(validate_tags(tags))
    if slots is not None:
        errors.extend(validate_slots(slots))
    if params is not None:
        errors.extend(validate_params(params))
    return errors


def validate_record(row: Any, *, lax_limits: bool = False) -> list[str]:
    """完整记录校验（返回错误清单，空列表=合法）。服务层落盘前调用。

    校验项 = §4.1 的全部形状：schema / kebab id / kind / title / starred /
    tags / notes / slots（委托 slots.validate_slots）/ params / versions 与
    active / source / stats / 两个时间戳。版本数**不在此校验**（50 版是
    追加期规则，见模块头）。

    **`lax_limits=True` = 读宽口径**（W4 评审 2026-11-30 第 1 条）：只查结构与
    类型，跳过 title / notes / body / negative 的**长度**上限。用途只有一个——
    导入：读侧明确「读到 9,000 字的正文时保留原文」，导出这份文件再导入若按写
    侧严校验就会整批拒（实测 9,000 字正文 / 2,500 字备注 / 90 字标题三项全拒），
    「导出再导入得到同一组记录」对人工编辑过的记录便不成立。**不能**拿它当保存
    口子：保存与追加版本仍走默认的严口径，超限内容只经导入进库，之后任何一次保存
    都会被写侧拦下并要求用户处理——这正是模块头「读宽不截断、写严报出来」的原有分工。

    **恢复旧版是例外**（评审 2026-11-30 第 7 条）：恢复是修复手段，用户正在处理
    「这份内容怎么不对」时最需要它。`restore_prompt` 因此只把**结构/类型**错误当
    致命（那种记录真写不了），长度超限照常写入并在响应里回 `warnings`——否则一条
    90 字标题的导入记录连恢复都做不到，而且不告诉用户为什么。
    """
    if not isinstance(row, dict):
        return ["记录必须是对象"]
    errors: list[str] = []
    # 必须用真整数判定：`True == 1` / `1.0 == 1` 都成立，若只比相等就会写出
    # normalize_record 读不回来的文件（它用 _is_int 判 schema）。
    schema = row.get("schema")
    if not _is_int(schema) or schema != SCHEMA:
        errors.append(f"schema 必须是整数 {SCHEMA}: {schema!r}")
    errors.extend(validate_id(row.get("id")))
    if row.get("kind") not in KINDS:
        errors.append(f"kind 必须是 {KINDS} 之一: {row.get('kind')!r}")
    title = row.get("title")
    if not isinstance(title, str) or not title.strip():
        errors.append("title 必须是非空字符串")
    elif not lax_limits and len(title) > TITLE_MAX_CHARS:
        errors.append(f"title 超过 {TITLE_MAX_CHARS} 字符: {len(title)}")
    if not isinstance(row.get("starred"), bool):
        errors.append("starred 必须是布尔值")
    errors.extend(validate_tags(row.get("tags")))
    notes = row.get("notes")
    if not isinstance(notes, str):
        errors.append("notes 必须是字符串")
    elif not lax_limits and len(notes) > NOTES_MAX_CHARS:
        errors.append(f"notes 超过 {NOTES_MAX_CHARS} 字符: {len(notes)}")
    errors.extend(validate_slots(row.get("slots")))
    errors.extend(validate_params(row.get("params")))
    errors.extend(_validate_versions_block(row, check_limits=not lax_limits))
    source = row.get("source")
    if not isinstance(source, dict):
        errors.append("source 必须是对象（{origin, ref}）")
    else:
        if source.get("origin") not in ORIGINS:
            errors.append(f"source.origin 必须是 {ORIGINS} 之一: {source.get('origin')!r}")
        if not isinstance(source.get("ref"), str):
            errors.append("source.ref 必须是字符串")
    errors.extend(_validate_stats(row.get("stats")))
    for key in ("created_at", "updated_at"):
        value = row.get(key)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{key} 必须是非空时间串")
    return errors
