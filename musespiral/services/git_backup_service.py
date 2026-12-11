from __future__ import annotations

import fcntl
import shutil
import sys
import threading
from pathlib import Path
from typing import Any

from .. import config
from ..core.backup.secret_scan import (
    MAX_BACKUP_FILE_BYTES,
    is_forbidden_path,
    render_backup_gitignore,
    scan_text_for_secrets,
)
from ..infra.git_backup import (
    check_git_available,
    commit_snapshot,
    extract_commit_to_dir,
    init_repo,
    list_commit_files,
    repo_status,
    validate_remote_url,
)
from ..infra.storage.filesystem import atomic_write_bytes
from ..jobs.store import JobStore, now_iso

_PROCESS_LOCK = threading.Lock()
_KEEP_NAMES = {".gitignore", ".backup.lock"}

class BackupBusyError(RuntimeError):
    pass

class BackupSecretBlockedError(RuntimeError):
    def __init__(self, hits: list[dict[str, Any]]) -> None:
        self.hits = hits
        first = hits[0]
        super().__init__(
            f"密钥门拦截 {first.get('path')}:{first.get('line')} {first.get('rule')} {first.get('masked_preview')}"
        )

def repo_dir(home_dir: Path | None = None) -> Path:
    home = Path(home_dir) if home_dir is not None else config.home_dir()
    return home / "backup_repo"

_BOOK_REST = {"book.yaml", "tree.yaml", "style.md", "state/hooks.json", "state/knowledge.jsonl", "state/timeline.jsonl"}

def _article_wanted(rel: str) -> bool:
    if is_forbidden_path(rel):
        return False
    parts = rel.split("/")
    if not parts[0].endswith(".book") and rel.endswith(".md"):
        return True
    if rel.startswith("_deconstruct/templates/") and rel.endswith(".yaml") and rel.count("/") == 2:
        return True
    if len(parts) < 2 or not parts[0].endswith(".book"):
        return False
    rest = "/".join(parts[1:])
    one = rest.count("/") == 1
    node = one and rest.startswith("nodes/") and rest.endswith(".md")
    beat = one and rest.startswith("beats/") and rest.endswith(".yaml")
    codex = rest.startswith("codex/") and rest.endswith(".yaml")
    return rest in _BOOK_REST or node or beat or codex

def _within(path: Path, base_resolved: Path) -> bool:
    try:
        return path.resolve().is_relative_to(base_resolved)
    except OSError:
        return False

def _has_symlink_under(dest: Path, base: Path) -> bool:
    cur = dest
    while True:
        if cur.is_symlink():
            return True
        if cur == base or cur.parent == cur:
            break
        cur = cur.parent
    return False

def _home_files(home: Path) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    if home.is_symlink() or not home.is_dir():
        return found
    home_resolved = home.resolve()
    named = ["VOICE.md", "habits.json", "sources.json", "materials.jsonl"]
    folders = [("prompts.d", ".txt"), ("media_prompts.d", ".json"), ("visual_presets.d", ".json"), ("pipelines", ".json")]
    for name in named:
        path = home / name
        if not path.is_symlink() and path.is_file() and _within(path, home_resolved):
            found.append((f"home/{name}", path))
    for folder, suffix in folders:
        base = home / folder
        if not base.is_symlink() and base.is_dir() and _within(base, home_resolved):
            found.extend(
                (f"home/{folder}/{path.name}", path)
                for path in sorted(base.glob(f"*{suffix}"))
                if not path.is_symlink() and path.is_file() and _within(path, home_resolved)
            )
    return found

def collect_whitelist_files(root: Path, home: Path) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    root = Path(root)
    if not root.is_symlink() and root.is_dir():
        root_resolved = root.resolve()
        for path in sorted(root.rglob("*")):
            if path.is_symlink() or not path.is_file():
                continue
            if not _within(path, root_resolved):
                continue
            rel = path.relative_to(root).as_posix()
            if _article_wanted(rel):
                found.append((f"articles/{rel}", path))
    found.extend(_home_files(home))
    return found

def _read_clean(items: list[tuple[str, Path]]) -> list[tuple[str, bytes]]:
    hits: list[dict[str, Any]] = []
    clean: list[tuple[str, bytes]] = []
    for rel, path in items:
        if path.is_symlink() or is_forbidden_path(rel):
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size > MAX_BACKUP_FILE_BYTES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        hits.extend(scan_text_for_secrets(rel, text))
        clean.append((rel, text.encode("utf-8")))
    if hits:
        raise BackupSecretBlockedError(hits)
    return clean

def _sync(repo: Path, items: list[tuple[str, bytes]]) -> None:
    keep = {rel for rel, _data in items}
    for rel, data in items:
        dest = repo / rel
        if ".." in Path(rel).parts:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(dest, data)
    for path in list(repo.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(repo).as_posix()
        if rel.startswith(".git/") or path.name in _KEEP_NAMES:
            continue
        if rel not in keep:
            path.unlink(missing_ok=True)

class _Lock:
    def __init__(self, repo: Path) -> None:
        self.repo = repo
        self.handle: Any = None
        self.held = False

    def __enter__(self) -> "_Lock":
        if not _PROCESS_LOCK.acquire(blocking=False):
            raise BackupBusyError("已有 Git 灾备在运行")
        try:
            self.repo.mkdir(parents=True, exist_ok=True)
            self.handle = (self.repo / ".backup.lock").open("a+", encoding="utf-8")
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException as exc:
            if self.handle is not None:
                self.handle.close()
                self.handle = None
            _PROCESS_LOCK.release()
            if isinstance(exc, BlockingIOError):
                raise BackupBusyError("已有 Git 灾备在运行") from exc
            raise
        self.held = True
        return self

    def __exit__(self, *_args: object) -> None:
        if self.handle is not None:
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            self.handle.close()
        if self.held:
            _PROCESS_LOCK.release()

def backup_conflict(home_dir: Path | None = None) -> bool:
    for job in JobStore().list(limit=None):
        if job.get("kind") == "backup_run" and job.get("status") in {"queued", "running"}:
            return True
    repo = repo_dir(home_dir)
    lock = repo / ".backup.lock"
    if not lock.exists():
        return False
    try:
        with lock.open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except BlockingIOError:
        return True
    return False

def init_git_backup(remote_url: str | None = None, *, home_dir: Path | None = None) -> dict[str, Any]:
    if remote_url:
        validate_remote_url(remote_url)
    text = render_backup_gitignore() + ".backup.lock\n.restore-tmp/\n"
    return init_repo(repo_dir(home_dir), remote_url=remote_url, gitignore_text=text)

def _latest_tar() -> str | None:
    from .backup_service import DEFAULT_BACKUP_DIR

    if not DEFAULT_BACKUP_DIR.is_dir():
        return None
    files = sorted(path for path in DEFAULT_BACKUP_DIR.glob("musespiral-backup-*.tar.gz") if path.is_file())
    return str(files[-1]) if files else None


def get_backup_status(root: Path, *, home_dir: Path | None = None) -> dict[str, Any]:
    home = Path(home_dir) if home_dir is not None else config.home_dir()
    repo = repo_dir(home)
    available, detail = check_git_available()
    status = repo_status(repo)
    pending = 0
    items = collect_whitelist_files(Path(root), home) if root else []
    wanted: set[str] = set()
    for rel, path in items:
        wanted.add(rel)
        dest = repo / rel
        try:
            if not dest.is_file() or dest.stat().st_size != path.stat().st_size:
                pending += 1
            elif dest.read_bytes() != path.read_bytes():
                pending += 1
        except OSError:
            pending += 1
    if root and (repo / ".git").is_dir():
        for sub in ("articles", "home"):
            sub_dir = repo / sub
            if sub_dir.is_dir():
                for existing in sub_dir.rglob("*"):
                    if existing.is_file() and existing.relative_to(repo).as_posix() not in wanted:
                        pending += 1
    status.update({
        "ok": True,
        "git_available": available,
        "git_detail": detail,
        "remote_configured": bool(status.get("remote_url")),
        "pending_changes": pending,
        "tar_backup_latest": _latest_tar(),
    })
    return status


def run_git_backup(
    root: Path, *, push: bool = False, home_dir: Path | None = None, progress_cb: Any = None,
) -> dict[str, Any]:
    del progress_cb
    home = Path(home_dir) if home_dir is not None else config.home_dir()
    repo = repo_dir(home)
    with _Lock(repo):
        if not (repo / ".git").is_dir():
            init_repo(repo, gitignore_text=render_backup_gitignore() + ".backup.lock\n.restore-tmp/\n")
        clean = _read_clean(collect_whitelist_files(Path(root), home))
        _sync(repo, clean)
        committed = commit_snapshot(repo, "musespiral 文本资产快照", push=push)
        return {
            "ok": True,
            "changed": bool(committed.get("changed")),
            "commit_sha": committed.get("last_commit_sha") or "",
            "files_synced": len(clean),
            "pushed": bool(committed.get("pushed")),
            "scanned_files": len(clean),
            "blocked": [],
        }


def _dest_for(rel: str, root: Path, home: Path) -> tuple[Path, Path] | None:
    if rel.startswith("articles/"):
        return root / rel.removeprefix("articles/"), root
    if rel.startswith("home/"):
        return home / rel.removeprefix("home/"), home
    return None


def _safe_restore_dest(dest: Path, base: Path) -> bool:
    if _has_symlink_under(dest, base):
        return False
    return _within(dest, base.resolve())


def restore_git_backup(
    commit_sha: str, root: Path, *, dry_run: bool = True, home_dir: Path | None = None,
) -> dict[str, Any]:
    if not commit_sha or commit_sha.startswith("-") or ".." in commit_sha:
        raise ValueError("commit sha 非法")
    root_path = Path(root)
    home = Path(home_dir) if home_dir is not None else config.home_dir()
    repo = repo_dir(home)
    names = [name for name in list_commit_files(repo, commit_sha) if name.startswith(("articles/", "home/"))]
    plan = []
    for name in names:
        pair = _dest_for(name, root_path, home)
        if pair is None or ".." in Path(name).parts:
            continue
        dest, base = pair
        if not _safe_restore_dest(dest, base):
            continue
        plan.append({"path": name, "dest": str(dest), "exists": dest.exists()})
    if dry_run:
        return {"ok": True, "dry_run": True, "files": plan}
    stamp = now_iso().replace(":", "").replace("-", "")
    scratch = repo / ".restore-tmp"
    with _Lock(repo):
        if scratch.exists():
            shutil.rmtree(scratch)
        try:
            extract_commit_to_dir(repo, commit_sha, scratch)
            for name in names:
                pair = _dest_for(name, root_path, home)
                src = scratch / name
                if pair is None or not src.is_file() or ".." in Path(name).parts:
                    continue
                dest, base = pair
                if not _safe_restore_dest(dest, base):
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                if dest.exists():
                    shutil.copy2(dest, dest.with_name(dest.name + f".bak.{stamp}"))
                atomic_write_bytes(dest, src.read_bytes())
        finally:
            if scratch.exists():
                shutil.rmtree(scratch, ignore_errors=True)
    return {"ok": True, "dry_run": False, "files": plan}


def generate_launchd_plist(*, interval_hour: int = 23, minute: int = 30) -> str:
    hour, minute_n = int(interval_hour), int(minute)
    if not (0 <= hour <= 23):
        raise ValueError("interval_hour 必须在 0 到 23 之间")
    if not (0 <= minute_n <= 59):
        raise ValueError("minute 必须在 0 到 59 之间")
    exe = str(Path(sys.executable).resolve())
    body = (
        f"<key>Hour</key><integer>{hour}</integer><key>Minute</key><integer>{minute_n}</integer>"
    )
    return (
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>"
        "<plist version=\"1.0\"><dict><key>Label</key>"
        "<string>com.wagic.musespiral-git-backup</string>"
        f"<key>StartCalendarInterval</key><dict>{body}</dict>"
        f"<key>ProgramArguments</key><array><string>{exe}</string>"
        "<string>-m</string><string>musespiral</string>"
        "<string>backup</string><string>git-run</string></array></dict></plist>\n"
    )
