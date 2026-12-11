"""备份安全门（Domain 纯层，零 I/O）。"""

from .secret_scan import (
    MAX_BACKUP_FILE_BYTES,
    is_forbidden_path,
    render_backup_gitignore,
    scan_text_for_secrets,
)

__all__ = [
    "MAX_BACKUP_FILE_BYTES",
    "is_forbidden_path",
    "render_backup_gitignore",
    "scan_text_for_secrets",
]
