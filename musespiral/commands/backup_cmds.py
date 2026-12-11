"""backup 命令。无子命令时仍走 F35 tar.gz；子命令是 Git 文本灾备。"""

from __future__ import annotations

import sys

import click

from ..services import backup_service, git_backup_service


def _articles_root():
    from ..services.discover_service import DEFAULT_ARTICLES_ROOT

    return DEFAULT_ARTICLES_ROOT


def _echo_fail(exc: BaseException) -> None:
    click.echo(f"❌ {exc}", err=True)
    sys.exit(1)


@click.group("backup", invoke_without_command=True)
@click.option("--output", "output_dir", default=None, type=click.Path(file_okay=False), help="备份目录（默认 ~/musespiral-backups/）")
@click.option("--keep", default=5, show_default=True, type=click.IntRange(min=1), help="轮转保留份数（最旧的超额份自动删除）")
@click.pass_context
def backup(ctx: click.Context, output_dir: str | None, keep: int) -> None:
    """无子命令：打包文章库与 ~/.musespiral（除 cookies/）为 tar.gz 并轮转（F35）。"""
    if ctx.invoked_subcommand is not None:
        return
    try:
        dst = backup_service.create_backup(output_dir=output_dir, keep=keep)
    except Exception as exc:
        _echo_fail(exc)
    size_mb = dst.stat().st_size / 1_048_576
    click.echo(f"✅ 备份完成：{dst}（{size_mb:.1f} MB）")


@backup.command("git-init")
@click.option("--remote", default=None)
def git_init(remote: str | None) -> None:
    """初始化文本灾备仓库。远程地址不能以 - 开头。"""
    try:
        status = git_backup_service.init_git_backup(remote)
    except Exception as exc:
        _echo_fail(exc)
    click.echo(f"✅ 灾备仓库：{status.get('repo_dir')}")


@backup.command("git-run")
@click.option("--push", is_flag=True, default=False)
def git_run(push: bool) -> None:
    """扫描白名单并提交。默认不推送。"""
    try:
        result = git_backup_service.run_git_backup(_articles_root(), push=push)
    except Exception as exc:
        _echo_fail(exc)
    click.echo(f"✅ 灾备完成：{result.get('commit_sha') or '无变更'}（{result.get('files_synced')} 个文件）")


@backup.command("git-status")
def git_status() -> None:
    """查看灾备仓库状态。"""
    status = git_backup_service.get_backup_status(_articles_root())
    click.echo(
        f"仓库 {status.get('repo_dir')} | 已初始化 {status.get('initialized')} | "
        f"待同步 {status.get('pending_changes')}"
    )


@backup.command("git-restore")
@click.option("--commit", "commit_sha", required=True)
@click.option("--dry-run/--apply", default=True)
def git_restore(commit_sha: str, dry_run: bool) -> None:
    """默认只列出将覆盖的文件。--apply 写前先落 .bak。"""
    try:
        result = git_backup_service.restore_git_backup(commit_sha, _articles_root(), dry_run=dry_run)
    except Exception as exc:
        _echo_fail(exc)
    files = result.get("files") or []
    verb = "预览" if result.get("dry_run") else "已恢复"
    click.echo(f"✅ {verb} {len(files)} 个文件")
    if result.get("dry_run"):
        for item in files:
            tag = "覆盖" if item.get("exists") else "新建"
            click.echo(f"  [{tag}] {item.get('path')} -> {item.get('dest')}")


@backup.command("schedule")
@click.option("--print", "do_print", is_flag=True)
@click.option("--install", "do_install", is_flag=True)
def schedule(do_print: bool, do_install: bool) -> None:
    """打印 launchd 片段。--install 不写入系统，避免静默注册定时任务。"""
    del do_print
    if do_install:
        click.echo("❌ 不会写入系统 launchd。请使用 --print 后自行决定是否安装。", err=True)
        sys.exit(2)
    click.echo(git_backup_service.generate_launchd_plist())
