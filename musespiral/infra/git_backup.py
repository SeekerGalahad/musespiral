"""Git 灾备子进程出口。只操作调用方给的目录，不上探 Domain。"""

from __future__ import annotations

import os
import tarfile
from io import BytesIO
from pathlib import Path
from typing import Any

_TIMEOUT = 120


def validate_remote_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw or raw.startswith("-"):
        raise ValueError("remote URL 不能以 - 开头")
    if raw.startswith(("https://", "ssh://", "git@")):
        return raw
    path = Path(raw)
    if path.is_absolute() and path.is_dir():
        return str(path)
    raise ValueError("remote URL 必须是 https、ssh、git@ 或已存在的本地目录")


def _env() -> dict[str, str]:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("GIT_AUTHOR_NAME", "musespiral")
    env.setdefault("GIT_AUTHOR_EMAIL", "musespiral@localhost")
    env.setdefault("GIT_COMMITTER_NAME", env["GIT_AUTHOR_NAME"])
    env.setdefault("GIT_COMMITTER_EMAIL", env["GIT_AUTHOR_EMAIL"])
    return env


def _git(repo_dir: Path, *args: str) -> tuple[int, str, str]:
    import subprocess
    proc = subprocess.run(
        ["git", *args],
        cwd=repo_dir,
        capture_output=True,
        text=True,
        check=False,
        shell=False,
        timeout=_TIMEOUT,
        env=_env(),
    )
    return proc.returncode, proc.stdout, proc.stderr


def check_git_available() -> tuple[bool, str]:
    import subprocess
    try:
        proc = subprocess.run(
            ["git", "--version"],
            capture_output=True,
            text=True,
            check=False,
            shell=False,
            timeout=10,
            env=_env(),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    return proc.returncode == 0, (proc.stdout or proc.stderr).strip()


def _remote_url(repo_dir: Path) -> str:
    code, out, _err = _git(repo_dir, "remote", "get-url", "origin")
    return out.strip() if code == 0 else ""


def repo_status(repo_dir: Path) -> dict[str, Any]:
    initialized = (repo_dir / ".git").is_dir()
    if not initialized:
        return {
            "initialized": False,
            "repo_dir": str(repo_dir),
            "remote_url": "",
            "last_commit_sha": "",
            "last_commit_at": "",
            "commit_count": 0,
            "dirty_files": [],
        }
    code, log, _err = _git(repo_dir, "log", "-1", "--format=%H%n%cI")
    sha, when = "", ""
    if code == 0 and log.strip():
        lines = log.strip().splitlines()
        sha = lines[0]
        when = lines[1] if len(lines) > 1 else ""
    count_code, count_out, _err = _git(repo_dir, "rev-list", "--count", "HEAD")
    dirty_code, dirty_out, _err = _git(repo_dir, "-c", "core.quotepath=false", "status", "--porcelain")
    return {
        "initialized": True,
        "repo_dir": str(repo_dir),
        "remote_url": _remote_url(repo_dir),
        "last_commit_sha": sha,
        "last_commit_at": when,
        "commit_count": int(count_out.strip() or 0) if count_code == 0 else 0,
        "dirty_files": [line[3:] for line in dirty_out.splitlines() if line.strip()],
    }


def init_repo(
    repo_dir: Path,
    *,
    remote_url: str | None = None,
    gitignore_text: str = "",
) -> dict[str, Any]:
    repo_dir.mkdir(parents=True, exist_ok=True)
    if not (repo_dir / ".git").is_dir():
        code, _out, err = _git(repo_dir, "init", "-b", "main")
        if code != 0:
            raise RuntimeError(err.strip() or "git init 失败")
    if gitignore_text:
        (repo_dir / ".gitignore").write_text(gitignore_text, encoding="utf-8")
    if remote_url:
        url = validate_remote_url(remote_url)
        if _remote_url(repo_dir):
            code, _out, err = _git(repo_dir, "remote", "set-url", "origin", url)
        else:
            code, _out, err = _git(repo_dir, "remote", "add", "origin", url)
        if code != 0:
            raise RuntimeError(err.strip() or "设置 remote 失败")
    return repo_status(repo_dir)


def commit_snapshot(repo_dir: Path, message: str, *, push: bool = False) -> dict[str, Any]:
    if not message or message.startswith("-"):
        raise ValueError("提交说明不能为空或以 - 开头")
    code, _out, err = _git(repo_dir, "add", "-A")
    if code != 0:
        raise RuntimeError(err.strip() or "git add 失败")
    quiet, _out, err = _git(repo_dir, "diff", "--cached", "--quiet")
    if quiet == 0:
        status = repo_status(repo_dir)
        status.update({"ok": True, "changed": False, "pushed": False})
        return status
    code, _out, err = _git(repo_dir, "commit", "-m", message)
    if code != 0:
        raise RuntimeError(err.strip() or "git commit 失败")
    pushed = False
    if push:
        code, _out, err = _git(repo_dir, "push", "-u", "origin", "HEAD")
        if code != 0:
            raise RuntimeError(err.strip() or "git push 失败")
        pushed = True
    status = repo_status(repo_dir)
    status.update({"ok": True, "changed": True, "pushed": pushed})
    return status


def list_commit_files(repo_dir: Path, commit_sha: str) -> list[str]:
    if not commit_sha or commit_sha.startswith("-"):
        raise ValueError("commit sha 非法")
    code, out, err = _git(repo_dir, "-c", "core.quotepath=false", "ls-tree", "-r", "--name-only", commit_sha)
    if code != 0:
        raise RuntimeError(err.strip() or "读取提交文件失败")
    return [line for line in out.splitlines() if line]


def extract_commit_to_dir(repo_dir: Path, commit_sha: str, target_dir: Path) -> list[str]:
    import subprocess
    if not commit_sha or commit_sha.startswith("-"):
        raise ValueError("commit sha 非法")
    target_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["git", "archive", "--format=tar", commit_sha],
        cwd=repo_dir,
        capture_output=True,
        check=False,
        shell=False,
        timeout=_TIMEOUT,
        env=_env(),
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace").strip() or "git archive 失败")
    with tarfile.open(fileobj=BytesIO(proc.stdout), mode="r:") as archive:
        archive.extractall(target_dir, filter="data")
    return list_commit_files(repo_dir, commit_sha)
