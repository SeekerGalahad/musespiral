"""素材库维护命令组：materials（compact）。

P0-3b（正典=拆书与素材架构补强详细设计 §3.2 B2）：压缩的 CLI 入口。
命令组由 cli.py 单点注册（Integrator 收口批；本模块只导出 `materials`）。
"""

from __future__ import annotations

import sys

import click

__all__ = ["materials"]


@click.group("materials")
def materials() -> None:
    """素材库维护（materials.jsonl 压缩压实、备份滚动）。"""


@materials.command("compact")
@click.option("--force", is_flag=True, default=False, help="跳过阈值判定强制压缩（仍先生成 .bak 备份）")
def compact_cmd(force: bool) -> None:
    """压缩素材库历史冗余行（每 id 留终态行/墓碑；保最近 5 份 .bak 备份）。"""
    from ..services.materials import compact as compact_service

    try:
        result = compact_service.compact_materials(force=force)
    except (OSError, ValueError) as exc:
        click.echo(f"❌ 压缩失败: {exc}", err=True)
        sys.exit(1)
    if result.get("compacted"):
        click.echo(
            "✅ 已压缩：{before_lines} → {after_lines} 行（活跃 {active_count} 条，"
            "节省 {bytes_saved} 字节，备份 {backup}）".format(**result)
        )
    else:
        click.echo(
            f"跳过（{result.get('reason')}）：当前 {result.get('raw_lines', 0)} 行，"
            f"活跃 {result.get('active_count', 0)} 条"
        )
