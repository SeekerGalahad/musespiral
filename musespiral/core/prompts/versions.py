"""提示词版本链：追加 / 恢复到新一版 / 两版差异（W1，L2 纯）。

设计正典=《musespiral-提示词中心-功能与后端设计-2026-11-29》§3.1 F2（「每次保存
追加新版本（正文 + 负向 + 参数快照 + 一句说明），可查看差异、恢复到旧版（恢复
也是追加）」）、§4.1（50 版上限「超出时最旧的出列并提示」）、§6.1
（`prompt_save` 正文与当前版相同时 `{ok:false, error:"内容无变化"}`；`prompt_restore`
「追加一个新版本」）。

**差异引擎复用** `core/version/diff`（`diff_result` / `render_diff_html`）——
E-6 的那份实现已服务四个消费面（版本对比 / 打磨史 / 插件版本 / 物料包并排），
提示词版本页用同一份，不另写一套行切分与 HTML 着色。

本模块不改写入参（返回新记录 dict）；时间戳由调用方注入；零 I/O。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..version.diff import DEFAULT_CONTEXT, DiffResult, diff_result, render_diff_html
from .model import VERSIONS_MAX, make_version, normalize_params


class VersionError(ValueError):
    """版本业务错误（可读中文；服务层转 400 / `{ok:false, error}`）。"""


@dataclass(frozen=True)
class AppendResult:
    """追加一版的结果：新记录 + 新版本 + 出列的版本号（未出列 → None）。

    `evicted` 非空时服务层/前端要给一句提示（§4.1「超出时最旧的出列并提示」）
    ——静默丢历史是不可接受的。
    """

    record: dict[str, Any]
    version: dict[str, Any]
    evicted: int | None


def _version_number(value: Any) -> int | None:
    """版本号归一：真整数且 ≥1 才算（`True`/`1.0`/`"1"` 都不算——防 bool 撞 1）。"""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _versions(record: Any) -> list[dict[str, Any]]:
    """记录里的版本列表（宽容）：非列表 → 空；元素非 dict 或版本号非真整数 → 跳过。

    版本号脏的条目（`true`/`"1"`/`0`）按**不存在**对待——与读侧
    `model.normalize_record` 同一纪律（那里也逐条丢弃）。留着它只会让追加出的
    记录过不了 `validate_record`：`True == 1` 在 Python 里为真，脏号与 v1 撞号，
    严格递增校验随即拒收整条。服务层读记录时已归一过，这里防的是未归一的入参。
    """
    raw = record.get("versions") if isinstance(record, dict) else None
    if not isinstance(raw, list):
        return []
    return [
        item
        for item in raw
        if isinstance(item, dict) and _version_number(item.get("v")) is not None
    ]


def current_version(record: Any) -> dict[str, Any] | None:
    """当前版（`active` 指针所指）；指针缺失/失配 → 最新一版；空记录 → None。"""
    versions = _versions(record)
    if not versions:
        return None
    active = record.get("active") if isinstance(record, dict) else None
    wanted = _version_number(active)
    if wanted is not None:
        for version in versions:
            if _version_number(version.get("v")) == wanted:
                return version
    return versions[-1]


def find_version(record: Any, v: Any) -> dict[str, Any] | None:
    """按版本号取一版；不存在/版本号非真整数 → None（不抛——调用方给 400 文案）。"""
    number = _version_number(v)
    if number is None:
        return None
    for version in _versions(record):
        if _version_number(version.get("v")) == number:
            return version
    return None


def snapshot_matches(
    record: Any,
    *,
    body: str,
    negative: str = "",
    params: dict[str, Any] | None = None,
) -> bool:
    """三键快照（正文/负向/参数）与当前版是否一致——「内容无变化」的判定面。

    比设计 §6.1 的字面（只说正文）宽一格，理由：§4.1 的一版就是这三键的
    快照，只比正文时「只改了负向提示」会被误报成「内容无变化」而存不进去。
    参数比较走 `model.normalize_params`（白名单归一后比——记录只存档案键，
    `{"model": "x"}` 这类未知键在被拒之前不该影响「有没有变化」的判定）。

    **调用口径**（§6.1 的 `params?` 是可选入参）：`prompt_save` 省略 `params` 时
    传当前版的 params（「没给就是沿用」，不是「清空」），省略 `negative` 时传
    当前版的负向。否则「只改正文」的一次保存会因为负向/参数被默认成空而被判
    成有变化（凭空追加一版），或反过来把用户存的负向悄悄清掉。
    """
    current = current_version(record)
    if current is None:
        return False
    return (
        current.get("body") == body
        and (current.get("negative") or "") == (negative or "")
        and normalize_params(current.get("params")) == normalize_params(params)
    )


def _next_number(versions: list[dict[str, Any]]) -> int:
    """下一个版本号：现有最大号 +1（出列不回收号——号是标签不是下标）。

    脏版本号（bool/非整数）不参与取最大——`True` 若被当成 1，追加出的 v2 会
    与已有 v1 撞号（`versions` 的严格递增校验随即拒收整条记录）。
    """
    numbers = [
        number
        for number in (_version_number(v.get("v")) for v in versions)
        if number is not None
    ]
    return max(numbers) + 1 if numbers else 1


def append_version(
    record: dict[str, Any],
    *,
    body: str,
    negative: str = "",
    params: dict[str, Any] | None = None,
    message: str = "",
    saved_at: str,
    updated_at: str | None = None,
) -> AppendResult:
    """追加一版（返回新记录；不改入参）。

    - 版本号 = 现有最大号 +1；`active` 指向新版；`params` 存**白名单归一后**的
      快照（§4.1：只存档案键）；
    - 版本数达 `VERSIONS_MAX` 时最旧的一版出列（`evicted` 回报请调用方提示）；
    - `updated_at` 缺省沿用 `saved_at`（正常调用传同一值）。
    """
    if not isinstance(record, dict):
        raise VersionError("记录必须是对象")
    versions = [dict(v) for v in _versions(record)]
    number = _next_number(versions)
    version = make_version(
        v=number,
        body=body,
        negative=negative,
        params=normalize_params(params),
        message=message,
        saved_at=saved_at,
    )
    versions.append(version)
    evicted: int | None = None
    while len(versions) > VERSIONS_MAX:
        oldest = min(versions, key=lambda item: item["v"])
        evicted = oldest["v"]
        versions.remove(oldest)
    out = dict(record)
    out["versions"] = versions
    out["active"] = number
    out["updated_at"] = updated_at if updated_at is not None else saved_at
    return AppendResult(record=out, version=version, evicted=evicted)


def restore_version(
    record: dict[str, Any],
    v: Any,
    *,
    saved_at: str,
    message: str = "",
    updated_at: str | None = None,
) -> AppendResult:
    """恢复到旧版 = **追加一个新版本**，内容取自 v（历史一字不改）。

    `message` 缺省「恢复到 v{n}」（版本页一眼看出这次改动的来历）；被恢复的
    那一版不消耗（版本链只增 + 滚动出列）。v 不存在 → `VersionError`。
    """
    source = find_version(record, v)
    if source is None:
        raise VersionError(f"版本不存在: {v!r}")
    return append_version(
        record,
        body=source.get("body") or "",
        negative=source.get("negative") or "",
        params=source.get("params") if isinstance(source.get("params"), dict) else {},
        message=message or f"恢复到 v{v}",
        saved_at=saved_at,
        updated_at=updated_at,
    )


def version_diff(
    record: dict[str, Any],
    v1: Any,
    v2: Any,
    context: int = DEFAULT_CONTEXT,
) -> dict[str, Any]:
    """两版正文差异（v1 旧侧红删 / v2 新侧绿增）。

    形状与 `services/version_service.diff_versions` 同构（少掉「读磁盘」那半：
    `v1/v2` 直接是版本号，`bytes` 换 `chars`——提示词是短文本，字数比字节更
    可读）。同一对版本 → `VersionError`（「请选择两个不同的版本再对比」）。
    缺版本 / 版本号非法 → `VersionError`。

    **当前没有 HTTP 调用方**（W1 的版本页走前端本地前后缀对比：视图脚本距
    体积预算极近，再引一个 336 行的 difflib 渲染不划算）。保留理由：这是服务端
    的规范差异面，W2 接入生成后若要做「按版本对比采纳率」或导出需要逐行 hunks
    时直接可用；已由 `tests/test_media_prompt_core.py` 五条用例覆盖，不是无主
    代码。若长期无人消费，删除时应同时删那五条用例。
    """
    if v1 == v2:
        raise VersionError("请选择两个不同的版本再对比")
    old, new = find_version(record, v1), find_version(record, v2)
    if old is None:
        raise VersionError(f"版本不存在: {v1!r}")
    if new is None:
        raise VersionError(f"版本不存在: {v2!r}")
    old_text = old.get("body") or ""
    new_text = new.get("body") or ""
    result: DiffResult = diff_result(
        old_text, new_text, f"v{v1}", f"v{v2}", context=context
    )
    return {
        "v1": {"v": v1, "chars": len(old_text)},
        "v2": {"v": v2, "chars": len(new_text)},
        "added": result.added,
        "removed": result.removed,
        "identical": result.identical,
        "hunks": [hunk.to_dict() for hunk in result.hunks],
        "html": render_diff_html(result, f"v{v1}", f"v{v2}"),
    }
