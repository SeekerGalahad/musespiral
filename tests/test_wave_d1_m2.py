"""D1-M2：归因样本不足零模型，灾备密钥零提交，无子命令备份仍打 tar。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from click.testing import CliRunner

from musespiral.cli import cli
from musespiral.infra.git_backup import repo_status
from musespiral.services import attribution_service, backup_service, git_backup_service
from musespiral.studio.backup_actions import ROUTES as BACKUP_ROUTES
from musespiral.studio.backup_actions import backup_status_payload
from musespiral.studio.insight_actions import ROUTES as INSIGHT_ROUTES
from musespiral.studio.insight_actions import attribution_payload
from musespiral.studio.security import _HttpError, _StudioContext


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("MUSESPIRAL_HOME", str(folder))
    monkeypatch.setattr(backup_service, "DEFAULT_BACKUP_DIR", tmp_path / "tars")
    return folder


def _log(root: Path, rows: list[dict]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(row, ensure_ascii=False) for row in rows]
    (root / "publish_log.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _row(article: str, reads: int, days_ago: int = 1) -> dict:
    ts = (datetime.now() - timedelta(days=days_ago)).isoformat(timespec="seconds")
    return {"ts": ts, "action": "publish", "article": article, "title": article, "platform": "wechat", "reads": reads, "shares": 1}


def test_backup_without_subcommand_still_makes_tar(tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arts = tmp_path / "articles"
    arts.mkdir()
    (arts / "第一篇.md").write_text("---\ntitle: 第一篇\n---\n\n正文\n", encoding="utf-8")
    monkeypatch.setattr(backup_service, "DEFAULT_ARTICLES_ROOT", arts)
    out = tmp_path / "out"
    result = CliRunner().invoke(cli, ["backup", "--output", str(out), "--keep", "2"])
    assert result.exit_code == 0, result.output
    assert list(out.glob("musespiral-backup-*.tar.gz"))
    del home


def test_git_init_rejects_option_injection(home: Path) -> None:
    result = CliRunner().invoke(cli, ["backup", "git-init", "--remote", "-upload-pack=evil"])
    assert result.exit_code != 0
    assert not (home / "backup_repo" / ".git").exists()


def test_secret_blocks_commit(tmp_path: Path, home: Path) -> None:
    root = tmp_path / "articles"
    root.mkdir()
    (root / "密钥.md").write_text("sk-abcdefghijklmnopqrstuvwxyz\n", encoding="utf-8")
    with pytest.raises(git_backup_service.BackupSecretBlockedError):
        git_backup_service.run_git_backup(root, home_dir=home)
    repo = home / "backup_repo"
    blob = "\n".join(path.read_text(encoding="utf-8", errors="ignore") for path in repo.rglob("*") if path.is_file() and ".git" not in path.parts)
    assert "sk-" not in blob
    assert repo_status(repo)["commit_count"] == 0


def test_second_backup_is_409(tmp_path: Path, home: Path) -> None:
    root = tmp_path / "articles"
    root.mkdir()
    (home / "jobs.jsonl").write_text(
        json.dumps({"id": "bak1", "kind": "backup_run", "status": "queued", "params": {}}) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(_HttpError) as caught:
        BACKUP_ROUTES["/api/backup/run"](_StudioContext(root=root), {"confirm": True})
    assert caught.value.code == 409


def test_days_out_of_range_is_400(tmp_path: Path, home: Path) -> None:
    del home
    ctx = _StudioContext(root=tmp_path)
    with pytest.raises(_HttpError) as caught:
        attribution_payload(ctx, {"days": ["6"]})
    assert caught.value.code == 400
    with pytest.raises(_HttpError) as missing:
        INSIGHT_ROUTES["/api/insight/attribution_brief"](ctx, {})
    assert missing.value.code == 400


def test_one_sample_does_not_call_model(tmp_path: Path, home: Path) -> None:
    root = tmp_path / "articles"
    (root).mkdir()
    (root / "a.md").write_text("---\ntitle: 为什么这样\n---\n\n正文\n", encoding="utf-8")
    _log(root, [_row("a.md", 10)])
    calls = {"n": 0}

    def _chat(_text: str) -> str:
        calls["n"] += 1
        return "{}"

    report = attribution_payload(_StudioContext(root=root), {"days": ["90"]})
    assert report["sufficient"] is False
    brief = attribution_service.generate_attribution_brief(root, chat_fn=_chat, home_dir=home)
    assert brief["ok"] is False
    assert calls["n"] == 0


def test_five_samples_do_not_rewrite_articles(tmp_path: Path, home: Path) -> None:
    root = tmp_path / "articles"
    root.mkdir()
    rows = []
    for index in range(5):
        name = f"p{index}.md"
        (root / name).write_text(f"---\ntitle: 标题{index}\n---\n\n正文{index}\n", encoding="utf-8")
        rows.append(_row(name, 100 * (index + 1)))
    _log(root, rows)
    before = {path.name: path.read_text(encoding="utf-8") for path in root.glob("*.md")}
    calls = {"n": 0}

    def _chat(_text: str) -> str:
        calls["n"] += 1
        return json.dumps({"suggestions": [{"title": "沿用数字式", "rationale": "倍率高", "action_hint": "下一篇继续"}]})

    report = attribution_service.build_attribution_report(root, home_dir=home)
    assert report["sufficient"] is True
    brief = attribution_service.generate_attribution_brief(root, chat_fn=_chat, home_dir=home)
    assert brief["mode"] == "ai"
    assert calls["n"] == 1
    after = {path.name: path.read_text(encoding="utf-8") for path in root.glob("*.md")}
    assert after == before


def test_restore_preview_then_apply_writes_bak(tmp_path: Path, home: Path) -> None:
    root = tmp_path / "articles"
    root.mkdir()
    article = root / "第一篇.md"
    article.write_text("旧正文\n", encoding="utf-8")
    first = git_backup_service.run_git_backup(root, home_dir=home)
    article.write_text("新正文\n", encoding="utf-8")
    preview = git_backup_service.restore_git_backup(first["commit_sha"], root, dry_run=True, home_dir=home)
    assert preview["dry_run"] is True
    assert article.read_text(encoding="utf-8") == "新正文\n"
    applied = git_backup_service.restore_git_backup(first["commit_sha"], root, dry_run=False, home_dir=home)
    assert applied["dry_run"] is False
    assert article.read_text(encoding="utf-8") == "旧正文\n"
    assert list(root.glob("第一篇.md.bak.*"))
    status = backup_status_payload(_StudioContext(root=root), {})
    assert status["initialized"] is True


def test_symlink_escape_rejected_on_backup_and_restore(tmp_path: Path, home: Path) -> None:
    root = tmp_path / "articles"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("TOP_SECRET_DATA\n", encoding="utf-8")
    (root / "escape.md").symlink_to(outside)
    (root / "sub").mkdir()
    (root / "sub" / "nested.md").write_text("嵌套文章\n", encoding="utf-8")
    (home / "VOICE.md").symlink_to(outside)

    res = git_backup_service.run_git_backup(root, home_dir=home)
    assert res["files_synced"] == 1
    repo = home / "backup_repo"
    assert (repo / "articles" / "sub" / "nested.md").is_file()
    assert not (repo / "articles" / "escape.md").exists()
    assert not (repo / "home" / "VOICE.md").exists()

    # Restore symlink parent guard: replace sub/ with a symlink to outside_dir
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    (root / "sub" / "nested.md").unlink()
    (root / "sub").rmdir()
    (root / "sub").symlink_to(outside_dir)
    applied = git_backup_service.restore_git_backup(res["commit_sha"], root, dry_run=False, home_dir=home)
    assert applied["files"] == []
    assert not (outside_dir / "nested.md").exists()


def test_pending_changes_detects_equal_length_edit_and_deletion(tmp_path: Path, home: Path) -> None:
    root = tmp_path / "articles"
    root.mkdir()
    a = root / "a.md"
    b = root / "b.md"
    a.write_text("12345\n", encoding="utf-8")
    b.write_text("hello\n", encoding="utf-8")
    git_backup_service.run_git_backup(root, home_dir=home)
    assert git_backup_service.get_backup_status(root, home_dir=home)["pending_changes"] == 0

    a.write_text("abcde\n", encoding="utf-8")  # equal length edit
    assert git_backup_service.get_backup_status(root, home_dir=home)["pending_changes"] == 1

    b.unlink()  # deletion
    assert git_backup_service.get_backup_status(root, home_dir=home)["pending_changes"] == 2


def test_f35_tar_backup_excludes_backup_repo(tmp_path: Path, home: Path) -> None:
    import tarfile

    root = tmp_path / "articles"
    root.mkdir()
    (root / "a.md").write_text("正文\n", encoding="utf-8")
    git_backup_service.run_git_backup(root, home_dir=home)
    assert (home / "backup_repo" / ".git").is_dir()

    out = tmp_path / "tar_out"
    dst = backup_service.create_backup(output_dir=out, keep=2, articles_root=root, musespiral_home=home)
    with tarfile.open(dst, "r:gz") as tar:
        names = tar.getnames()
    assert not any("backup_repo" in name for name in names)


def test_cli_git_restore_dry_run_prints_file_list_and_launchd_validation(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    root = tmp_path / "articles"
    root.mkdir()
    (root / "第一篇.md").write_text("旧正文\n", encoding="utf-8")
    first = git_backup_service.run_git_backup(root, home_dir=home)
    monkeypatch.setattr("musespiral.commands.backup_cmds._articles_root", lambda: root)
    res = CliRunner().invoke(cli, ["backup", "git-restore", "--commit", first["commit_sha"], "--dry-run"])
    assert res.exit_code == 0, res.output
    assert "articles/第一篇.md" in res.output

    plist = git_backup_service.generate_launchd_plist(interval_hour=22, minute=15)
    assert str(Path(sys.executable).resolve()) in plist
    assert "<string>-m</string><string>musespiral</string>" in plist
    with pytest.raises(ValueError):
        git_backup_service.generate_launchd_plist(interval_hour=24, minute=0)
    with pytest.raises(ValueError):
        git_backup_service.generate_launchd_plist(interval_hour=12, minute=60)


def test_attribution_hoists_radar_and_caches_slop(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "articles"
    root.mkdir()
    rows = []
    for i in range(5):
        name = f"p{i}.md"
        (root / name).write_text(f"---\ntitle: 标题{i}\n---\n\n正文内容{i}\n", encoding="utf-8")
        rows.append(_row(name, 100 * (i + 1)))
    _log(root, rows)

    radar_calls = {"n": 0}
    orig_radar = attribution_service._radar_titles

    def _counted_radar(h: Path):
        radar_calls["n"] += 1
        return orig_radar(h)

    monkeypatch.setattr(attribution_service, "_radar_titles", _counted_radar)
    attribution_service._SLOP_CACHE.clear()
    report = attribution_service.build_attribution_report(root, home_dir=home)
    assert report["sufficient"] is True
    assert radar_calls["n"] == 1
    assert len(attribution_service._SLOP_CACHE) == 5
