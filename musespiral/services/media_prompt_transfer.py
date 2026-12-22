"""提示词库服务层 · 导出、导入与起步模板编排（L3）。"""
from __future__ import annotations

from typing import Any, Callable

from ..core.prompts import transfer
from ..infra import media_prompt_store as store
from ..jobs.store import now_iso as _now_iso
from .media_prompt_query import (
    MediaPromptError,
    MediaPromptInputError,
    _load,
    _load_all,
    _refresh_index,
    _serialized,
)


# ── 导出 / 导入 / 起步模板（W4，§3.1 F7/F8、§4.4、§6.1）────────────────


def _occupied_ids() -> set[str]:
    """盘上已占用的 id = 记录目录里的文件名（与 save_prompt 定新 id 同一真相源）。

    取文件名而不取 `_load_all()`：读不出来的坏文件也是「id 被占用」——漏掉它，
    导入就会用 os.replace 把它整个顶掉（W1 缺陷修复批的「坏文件不再被覆盖」
    在导入面同样成立）。
    """
    return {path.stem for path in store.record_paths()}


def _prepare_all(
    items: list[Any], *, origin: str, now: str, on_error: Callable[[Exception], ValueError]
) -> list[dict[str, Any]]:
    """逐项「外部记录 → 可落盘记录」；任一项不合法即抛（调用方决定它是 400 还是业务失败）。"""
    prepared: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        try:
            prepared.append(
                transfer.prepare_item(item, origin=origin, now=now, index=index)
            )
        except transfer.TransferError as exc:
            raise on_error(exc) from None
    return prepared


def export_prompts(*, ids: Any = None) -> dict[str, Any]:
    """导出（§6.1 `GET /api/prompts/export?ids=a,b`）→ `{ok, data:{schema, exported_at, items}}`。

    不给 `ids` = 全库，顺序同列表缺省（按更新时间倒序）；给了 = 只导这些，**按
    给的顺序**、重复的 id 只出一次。id 形状错 → `MediaPromptInputError`（400）；
    形状对但不存在 → `MediaPromptError`（业务失败：用户点名要的那条已经没了，
    不能静默给一份少一条的备份）。
    """
    if ids is None:
        rows = sorted(
            _load_all(),
            key=lambda record: (record["updated_at"], record["id"]),
            reverse=True,
        )
    else:
        if not isinstance(ids, list) or any(not isinstance(pid, str) for pid in ids):
            raise MediaPromptInputError("ids 必须是提示词 id 列表（逗号分隔，可省略）")
        rows, seen = [], set()
        for pid in ids:
            try:
                path = store.record_path(pid)
            except ValueError as exc:
                raise MediaPromptInputError(str(exc)) from None
            if path.stem in seen:
                continue
            record = _load(path)
            if record is None:
                raise MediaPromptError(f"提示词不存在: {path.stem}")
            seen.add(path.stem)
            rows.append(record)
    return {"ok": True, "data": transfer.export_envelope(rows, exported_at=_now_iso())}


@_serialized
def import_prompts(
    *, items: Any, on_conflict: Any = transfer.CONFLICT_SKIP
) -> dict[str, Any]:
    """导入（§6.1 `POST /api/action/prompt_import {items, on_conflict}`）→ `{ok, imported, skipped}`。

    **要么全进、要么一条不进**：先逐项校验、再规划冲突、最后才落盘——第 N 项
    坏了不会留下前 N-1 项已写入的半截导入。写盘阶段自身的 I/O 错误不在这个保证
    内（原样抛给上层成 500，此前已写入的文件保留）。

    冲突 = id 已被盘上的文件占用（含读不出来的坏文件，见 `transfer.plan_import`）：
    `skip` 跳过并计数；`rename` 改名落盘（`foo` → `foo-2`）。进库的记录来源
    一律记为 `import`。

    `items` 不是列表 / `on_conflict` 不在枚举内 / 任一项不合法 →
    `MediaPromptInputError`（400，带 `items[i]` 定位），此时**没有写任何文件**。
    """
    if not isinstance(items, list):
        raise MediaPromptInputError("items 必须是提示词记录列表（导出文件里 data.items 的内容）")
    if on_conflict not in transfer.CONFLICT_POLICIES:
        raise MediaPromptInputError(
            f"on_conflict 必须是 {'/'.join(transfer.CONFLICT_POLICIES)} 之一: {on_conflict!r}"
        )
    prepared = _prepare_all(
        items, origin="import", now=_now_iso(),
        on_error=lambda exc: MediaPromptInputError(str(exc)),
    )
    plan, skipped = transfer.plan_import(prepared, _occupied_ids(), on_conflict=on_conflict)
    for record in plan:
        path = store.record_path(record["id"])
        # 兜底同 save_prompt：规划与落盘之间盘上多了同名文件（跨进程）也绝不用 os.replace 顶掉
        if path.exists():
            raise MediaPromptError(
                f"提示词 id 已被占用，拒绝覆盖已有文件: {path}（请修复或移走该文件后重试）"
            )
        store.write_json(path, record)
    if plan:   # 一条都没进（空批 / 全部跳过）就不碰文件系统，连派生索引也不刷
        _refresh_index(_load_all())
    return {"ok": True, "imported": len(plan), "skipped": skipped}


def seed_templates() -> list[dict[str, Any]]:
    """包内起步模板 → 可落盘记录（`source.origin="seed"`）。纯读，不写盘。

    模板损坏（装包时漏装了键 / 文件被改坏）→ `MediaPromptError`：这是安装包的
    问题，不是用户的输入错，不该报 400。**单条坏也整批拒**（评审 2026-11-30 第
    2 条）：静默少载会让「6 条」变成 5 条而界面只看到 `{ok:true}`，用户无从判断
    是装包坏了还是本来就少——与「一条都读不到要报错」同一条理由。
    """
    raw = store.read_seed_templates()
    broken = [item for item in raw if isinstance(item, dict) and "seed_error" in item]
    if broken:
        names = "、".join(str(item.get("seed_file")) for item in broken)
        raise MediaPromptError(f"起步模板损坏：{names}（{broken[0].get('seed_error')}）")
    return _prepare_all(
        raw, origin="seed", now=_now_iso(),
        on_error=lambda exc: MediaPromptError(f"起步模板损坏：{exc}"),
    )


@_serialized
def seed_prompts() -> dict[str, Any]:
    """载入起步模板（§6.1 `POST /api/action/prompt_seed`）→ `{ok, added:[id…]}`。

    **幂等**（§6.1「已存在的不重复」）：按模板 id 认——盘上已有同 id 的文件就
    跳过，不覆盖、不另起一条，用户改过 / 星标过的那条原样保留；删掉之后再点
    一次会重新载入（它已经不在库里了）。`added` 只列这次新写入的 id。

    一条模板都读不到（package-data 漏装）→ `MediaPromptError`：回 `{added: []}`
    等于让「载入起步模板」静默地什么都没做，用户无从判断是模板都载过了还是装包坏了。
    """
    templates = seed_templates()
    if not templates:
        raise MediaPromptError(
            "起步模板缺失：安装包可能不完整（缺 core/prompts/seed_data），请重新安装"
        )
    occupied = _occupied_ids()
    added: list[str] = []
    for record in templates:
        if record["id"] in occupied:
            continue
        path = store.record_path(record["id"])
        if path.exists():  # pragma: no cover - occupied 取自同一份目录清单；跨进程兜底同 save_prompt
            raise MediaPromptError(
                f"提示词 id 已被占用，拒绝覆盖已有文件: {path}（请修复或移走该文件后重试）"
            )
        store.write_json(path, record)
        occupied.add(record["id"])
        added.append(record["id"])
    if added:
        _refresh_index(_load_all())
    return {"ok": True, "added": added}
