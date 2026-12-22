"""轨道 D2 CLI 命令组：`musespiral radar preview|import`。

单向只读消费 `knowledge-hub` 产出的 `docs/资讯雷达/资讯雷达-YYYY-MM-DD.md`，
硬拒绝 `99-敏感归档.md` 及任何敏感路径，幂等导入 musespiral 素材池。
"""
from __future__ import annotations

import json
from typing import Any

import click

from ..services import radar_bridge_service


def _parse_tiers_option(raw: str) -> list[str]:
    return [t.strip() for t in raw.split(",") if t.strip()]


@click.group("radar")
def radar() -> None:
    """资讯雷达桥接（只读预览 / 幂等导入素材池，敏感归档硬隔离）。"""


@radar.command("preview")
@click.option("--source", default=None, help="资讯雷达日报文件或目录路径（默认自动定位 docs/资讯雷达）")
@click.option("--date", "day", default=None, help="按日期 YYYY-MM-DD 定位日报（仅传目录时生效）")
@click.option("--tiers", default="synthesis,S", show_default=True, help="逗号分隔的层级白名单（synthesis,S,A,B）")
@click.option("--limit", default=15, show_default=True, type=int, help="最多返回条目数（1–100）")
@click.option("--json", "as_json", is_flag=True, help="输出机器可读 JSON")
def radar_preview(
    source: str | None,
    day: str | None,
    tiers: str,
    limit: int,
    as_json: bool,
) -> None:
    """只读预览资讯雷达日报的候选条目与去重状态（零落盘）。"""
    try:
        res: dict[str, Any] = radar_bridge_service.preview_radar_digest(
            source,
            date=day,
            tiers=_parse_tiers_option(tiers),
            limit=limit,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from None

    if as_json:
        click.echo(json.dumps(res, ensure_ascii=False, indent=2))
        return

    click.echo(
        f"来源: {res['source_file']}（日期 {res['date'] or '-'}）| "
        f"解析 {res['total_parsed']} 条，筛选 {res['selected']} 条，"
        f"待导入 {res['would_import']} 条，已存在 {res['already_imported']} 条"
    )
    for idx, item in enumerate(res["items"], start=1):
        flag = "[已入池]" if item["already_imported"] else "[待导入]"
        click.echo(f"  {idx:02d}. {flag} [{item['tier']}] {item['title']}")


@radar.command("import")
@click.option("--source", default=None, help="资讯雷达日报文件或目录路径（默认自动定位 docs/资讯雷达）")
@click.option("--date", "day", default=None, help="按日期 YYYY-MM-DD 定位日报（仅传目录时生效）")
@click.option("--tiers", default="synthesis,S", show_default=True, help="逗号分隔的层级白名单（synthesis,S,A,B）")
@click.option("--limit", default=15, show_default=True, type=int, help="最多导入条目数（1–100）")
@click.option("--tag", "tags", multiple=True, help="附加自定义标签（可重复传入）")
@click.option("--dry-run", is_flag=True, help="仅预演，不写入素材库")
@click.option("--json", "as_json", is_flag=True, help="输出机器可读 JSON")
def radar_import(
    source: str | None,
    day: str | None,
    tiers: str,
    limit: int,
    tags: tuple[str, ...],
    dry_run: bool,
    as_json: bool,
) -> None:
    """将资讯雷达日报的合规条目幂等导入 musespiral 素材池。"""
    try:
        res: dict[str, Any] = radar_bridge_service.import_radar_digest(
            source,
            date=day,
            tiers=_parse_tiers_option(tiers),
            limit=limit,
            dry_run=dry_run,
            tags=tags,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from None

    if as_json:
        click.echo(json.dumps(res, ensure_ascii=False, indent=2))
        return

    mode = "预演（未写盘）" if res["dry_run"] else "已导入"
    click.echo(
        f"{mode} | 来源: {res['source_file']}（日期 {res['date'] or '-'}）| "
        f"新增 {res['imported']} 条，幂等跳过 {res['skipped_dup']} 条"
    )


@radar.command("draft")
@click.option("--root", default=".", show_default=True, help="文章工作区根目录（草稿写入 <root>/drafts/）")
@click.option("--source", default=None, help="资讯雷达日报文件或目录路径（默认自动定位 docs/资讯雷达）")
@click.option("--date", "day", default=None, help="按日期 YYYY-MM-DD 定位日报（仅传目录时生效）")
@click.option("--tiers", default="synthesis,S", show_default=True, help="逗号分隔的层级白名单（synthesis,S,A,B）")
@click.option("--topic-index", default=0, show_default=True, type=int, help="选择导入条目中的第 N 条起稿（0 起）")
@click.option("--style-dna", "style_dna_id", default=None, help="可选：显式指定 Style DNA ID（省略用默认）")
@click.option("--json", "as_json", is_flag=True, help="输出机器可读 JSON")
def radar_draft(
    root: str,
    source: str | None,
    day: str | None,
    tiers: str,
    topic_index: int,
    style_dna_id: str | None,
    as_json: bool,
) -> None:
    """从资讯雷达条目生成 status: draft 初稿（自动串联 Style DNA 与启用反馈约束）。"""
    try:
        res: dict[str, Any] = radar_bridge_service.draft_from_radar(
            root,
            path_or_dir=source,
            date=day,
            tiers=_parse_tiers_option(tiers),
            topic_index=topic_index,
            style_dna_id=style_dna_id,
            use_ai=False,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from None

    if as_json:
        click.echo(json.dumps(res, ensure_ascii=False, indent=2))
        return

    click.echo(
        f"已生成草稿（status: {res['status']}）: {res['article_path']} | "
        f"Style DNA: {res.get('style_dna_id') or '-'} | "
        f"约束数: {len(res.get('applied_constraint_ids') or [])}"
    )
