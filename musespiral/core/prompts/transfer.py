"""提示词导入导出与起步模板的纯逻辑（W4 收尾，L2 纯）。

设计正典=《musespiral-提示词中心-功能与后端设计-2026-11-29》§3.1 F7（「导出为
JSON；导入同格式，冲突可跳过或改名」）、F8（起步模板）、§4.4（模板形态与许可）、
§6.1（`prompt_import` / `prompts/export` / `prompt_seed` 三条契约）、§10.1（P4 验收：
导出再导入得到同一组记录）。

本模块只做三件事，零 I/O、零时钟（时间戳由调用方注入；目录读写归
`infra/media_prompt_store`，编排归 `services/media_prompt_service`）：

  - `export_envelope`   记录列表 → 导出信封 `{schema, exported_at, items}`；
  - `prepare_item`      一条外部记录（导出文件里的一项 / 包内起步模板）→ 可直接
                        落盘的记录；
  - `plan_import`       一批备好的记录 × 盘上已占用的 id × 冲突策略 → 落盘清单
                        与跳过条数。

**写严读宽在导入面的落点**（与 `save_prompt` 同一纪律）：外部记录里**给了**的键
按原值严校验（脏标签 / 带模型键的 params / 超 8,000 字的正文一律拒，不静默截断
或丢弃），**没给**的键补缺省（手写的极简项与包内模板不必写全记录级的 13 个键）；校验
通过后才归一（读侧会归一，写侧不归一就造出假变更）。任何一项不合法整批拒——
校验与落盘分两步，由服务层保证「要么全进、要么一条不进」。

**来源改写**：进库的记录 `source` 一律改成这次进库的方式（导入 → `import`、
起步模板 → `seed`，§4.1 的来源枚举），外部记录自带的 `source` 不读不校验。
`source` 回答的是「这条记录怎么进的这个库」，不是「原作者当初怎么写的」。
"""
from __future__ import annotations

from typing import Any

from . import model

# 导出格式版本（§6.1 `data.schema`）。与记录的 `model.SCHEMA` 同为 1，但各管各的：
# 将来导出格式变了（比如信封里加索引）只动这里，记录形状不动。
EXPORT_SCHEMA = 1

# 冲突策略（§6.1 `on_conflict: skip|rename`）
CONFLICT_SKIP = "skip"
CONFLICT_RENAME = "rename"
CONFLICT_POLICIES: tuple[str, ...] = (CONFLICT_SKIP, CONFLICT_RENAME)

# 记录级键（§4.1）：外部记录给了就严校验，没给就补缺省。`id` 单独校验，`source`
# 由调用方指定（见模块头「来源改写」），都不在表内。
_RECORD_KEYS: tuple[str, ...] = (
    "schema", "kind", "title", "starred", "tags", "notes", "slots", "params",
    "active", "versions", "stats", "created_at", "updated_at",
)


class TransferError(ValueError):
    """导入项不合法（可读中文，带 `items[i]` 定位；服务层转 400）。"""


def export_envelope(
    records: list[dict[str, Any]], *, exported_at: str
) -> dict[str, Any]:
    """记录列表 → 导出信封 `{schema, exported_at, items}`（§6.1 `prompts/export`）。

    items 是完整记录的原样拷贝（id / 全部版本 / 统计 / 两个时间戳 / 读侧保留
    下来的未知键）——备份要在另一台机器上还原出「同一组记录」，少一个键就少
    一样。只拷贝一层：记录是从文件读出来的新对象，调用方不会再改它。
    """
    return {
        "schema": EXPORT_SCHEMA,
        "exported_at": exported_at,
        "items": [dict(record) for record in records],
    }


def _filled_time(value: Any, now: str, *, where: str) -> str:
    """时间戳：**没给**（键缺失 / None / 空串 / 纯空白）→ now；**给了别的**就报错。

    不能再把任意非法值静默换成 now（W4 评审 2026-11-30 第 7 条）：模块头承诺
    「给了的键按原值严校验」，而 `created_at: 123456` 曾被悄悄写成当前时间——
    属于「给了但不合法本该报错」的情形。这里只判「形状」（非空字符串），
    时间串本身的格式与 `validate_record` 其余时间戳同口径，不在这里加严。
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return now
    if not isinstance(value, str):
        raise TransferError(f"{where} 必须是时间串（可省略）: {value!r}")
    return value


def _true_int(value: Any) -> bool:
    """真整数（bool 不算——与 `model` 判 schema / v 的口径一致）。"""
    return isinstance(value, int) and not isinstance(value, bool)


def _latest_version(versions: Any) -> int | None:
    """版本列表里最大的合法版本号（列表不可用 / 一个都没有 → None）。"""
    if not isinstance(versions, list):
        return None
    numbers = [
        version["v"] for version in versions
        if isinstance(version, dict) and _true_int(version.get("v")) and version["v"] >= 1
    ]
    return max(numbers) if numbers else None


def prepare_item(item: Any, *, origin: str, now: str, index: int = 0) -> dict[str, Any]:
    """一条外部记录 → 可直接落盘的记录（导入项与包内起步模板共用一条路）。

    - `id` 必须是合法 kebab（不给 id 的项拒收：导出文件与模板都带 id，改名只在
      撞名时由 `plan_import` 做）；
    - 其余键按模块头的「给了严校验、没给补缺省」合并，时间戳缺了用 `now` 补；
    - 合并结果过 `validate_record(lax_limits=True)`（读宽口径：结构/类型严，长度
      上限放行——见 `model.validate_record` 的同名参数说明），有错整条拒；通过后
      归一（读侧同口径）并把外部记录里的未知键原样带过（读宽不该变成读时丢数据）。
    """
    where = f"items[{index}]"
    if not isinstance(item, dict):
        raise TransferError(f"{where} 必须是对象（一条提示词记录）")
    errors = model.validate_id(item.get("id"))
    if errors:
        raise TransferError(f"{where}.{errors[0]}")
    record: dict[str, Any] = {
        "id": item["id"],
        "schema": model.SCHEMA,
        "kind": "image",
        "title": "",               # 没给标题 → validate_record 报「title 必须是非空字符串」
        "starred": False,
        "tags": [],
        "notes": "",
        "slots": {},
        "params": {},
        "versions": [],            # 没给 → validate_record 报「至少一版」
        "stats": {"previewed": 0, "adopted": 0, "last_used_at": ""},
        # created_at / updated_at 不设缺省：下面统一补（详见 _filled_time 的口径）
        "source": {"origin": origin, "ref": ""},
    }
    for key in _RECORD_KEYS:
        if key in item:
            record[key] = item[key]
    versions = record["versions"]
    if "active" not in record:
        # 没给指针 = 最新一版（读侧同口径）；版本列表本身不可用时留 1，错误由
        # validate_record 报在 versions 上
        record["active"] = _latest_version(versions) or 1
    for key in ("created_at", "updated_at"):
        record[key] = _filled_time(record.get(key), now, where=f"{where}.{key}")
    if isinstance(versions, list):
        # 版本级同理：没给的键补自然缺省（负向空串 / 参数空对象 / 说明空串）与
        # 时间戳；给了的键保持原值，留给 validate_record 严判
        record["versions"] = [
            {
                "negative": "", "params": {}, "message": "",
                **version,
                "saved_at": _filled_time(
                    version.get("saved_at"), now, where=f"{where}.versions[{i}].saved_at"
                ),
            }
            if isinstance(version, dict) else version
            for i, version in enumerate(versions)
        ]
    errors = model.validate_record(record, lax_limits=True)
    if errors:
        raise TransferError(f"{where} 记录不合法：" + "；".join(errors))
    normalized = model.normalize_record(record)
    if normalized is None:  # pragma: no cover - 过了 validate_record 的记录必然归一得出来
        raise TransferError(f"{where} 记录不合法")
    for key, value in item.items():
        if key not in normalized:
            normalized[key] = value
    return normalized


def plan_import(
    records: list[dict[str, Any]], occupied: set[str], *, on_conflict: str
) -> tuple[list[dict[str, Any]], int]:
    """冲突规划：哪些记录以什么 id 落盘、跳过几条。

    冲突 = id 已被占用。`occupied` 是**盘上已有的文件名**（服务层取自
    `record_paths()`，与新建时定 id 同一真相源）——读不出来的坏文件也算占用，
    否则导入会用 `os.replace` 把它整个顶掉。同一批里重复的 id 算后一条撞前一条。

    - `skip`：不落盘，计入跳过；
    - `rename`：改用 `model.unique_id` 找出的空闲 id（`foo` → `foo-2` → `foo-3`…），
      内容原样。
    """
    if on_conflict not in CONFLICT_POLICIES:
        raise TransferError(
            f"on_conflict 必须是 {'/'.join(CONFLICT_POLICIES)} 之一: {on_conflict!r}"
        )
    taken = set(occupied)
    plan: list[dict[str, Any]] = []
    skipped = 0
    for record in records:
        pid = record["id"]
        if pid in taken:
            if on_conflict == CONFLICT_SKIP:
                skipped += 1
                continue
            record = {**record, "id": model.unique_id(pid, taken)}
        plan.append(record)
        taken.add(record["id"])
    return plan, skipped
