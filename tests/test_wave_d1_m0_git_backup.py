"""D1-M0：Git 灾备只在临时目录里提交，并拒绝选项注入。"""

from pathlib import Path

import pytest

from musespiral.core.backup.secret_scan import scan_text_for_secrets
from musespiral.infra.git_backup import (
    commit_snapshot,
    extract_commit_to_dir,
    init_repo,
    list_commit_files,
    validate_remote_url,
)


def test_remote_url_rejects_option_injection(tmp_path: Path):
    with pytest.raises(ValueError):
        validate_remote_url("--upload-pack=evil")
    assert validate_remote_url("https://example.com/repo.git") == "https://example.com/repo.git"
    assert validate_remote_url(str(tmp_path)) == str(tmp_path)


def test_commit_is_idempotent_and_extracts_only_the_temp_repo(tmp_path: Path):
    repo = tmp_path / "backup"
    leaked = "sk-abcdefghijklmnopqrstuvwxyz"
    (tmp_path / "secret.md").write_text(leaked, encoding="utf-8")
    assert scan_text_for_secrets("secret.md", leaked)
    init_repo(repo, gitignore_text="*.key\n")
    (repo / "note.md").write_text("第一章\n", encoding="utf-8")
    first = commit_snapshot(repo, "首次快照")
    assert first["changed"] is True
    assert first["commit_count"] == 1
    again = commit_snapshot(repo, "没有新内容")
    assert again["changed"] is False
    assert again["commit_count"] == 1
    names = list_commit_files(repo, first["last_commit_sha"])
    assert "note.md" in names
    out = tmp_path / "restore"
    extract_commit_to_dir(repo, first["last_commit_sha"], out)
    assert (out / "note.md").read_text(encoding="utf-8") == "第一章\n"
    assert not (repo / "secret.md").exists()


def test_non_ascii_filenames_not_octal_escaped(tmp_path: Path):
    from musespiral.infra.git_backup import repo_status

    repo = tmp_path / "backup_cn"
    init_repo(repo)
    (repo / "第一篇.md").write_text("中文正文\n", encoding="utf-8")
    dirty = repo_status(repo)["dirty_files"]
    assert "第一篇.md" in dirty
    first = commit_snapshot(repo, "中文快照")
    names = list_commit_files(repo, first["last_commit_sha"])
    assert "第一篇.md" in names
