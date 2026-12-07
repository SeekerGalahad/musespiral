"""CLI 子命令：`musespiral mcp serve`（Tier B-1 B3）。"""
from __future__ import annotations

from pathlib import Path

import click

from .server import McpStdioServer


@click.group("mcp")
def mcp() -> None:
    """MCP 本地工作台枢纽（stdio JSON-RPC 2.0）。"""


@mcp.command("serve")
@click.option(
    "--root",
    type=click.Path(file_okay=False, dir_okay=True, path_type=Path),
    default=Path("."),
    show_default=True,
    help="文章工作目录根路径（所有文章相对路径读写边界）。",
)
@click.option(
    "--read-only",
    is_flag=True,
    default=False,
    help=(
        "严格只读模式（拒绝全部写入：run_editorial_check(mode=board) / generate_image / "
        "export_pack 的 confirm=true，以及候选工具 propose_state / stage_draft 整工具）。"
    ),
)
@click.option(
    "--allow-candidates",
    is_flag=True,
    default=False,
    help=(
        "开启候选写入面（D3 A/B 档）：允许 propose_state / stage_draft 的 confirm=true "
        "写入 state/patches/ 候选区（只写候选、不改真值，采纳仍在 Studio）。默认关闭。"
    ),
)
def serve(root: Path, read_only: bool, allow_candidates: bool) -> None:
    """通过 stdio 启动纯 Python MCP Server（供 Cursor / Claude Code / Antigravity / Obsidian 接入）。"""
    server = McpStdioServer(root=root, read_only=read_only, allow_candidates=allow_candidates)
    server.run()


__all__ = ["mcp", "serve"]
