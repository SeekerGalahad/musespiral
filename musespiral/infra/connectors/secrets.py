"""通用凭据只读解析器（SecretResolver，L2，零明文落盘与零回显脱敏）。"""
from __future__ import annotations

import os
from pathlib import Path

from .spec import validate_env_var_name


class SecretResolver:
    """按优先级解析非敏感引用（显式参数 > 环境变量 > 只读文件），绝不写盘或回显。"""

    def resolve_token(
        self,
        *,
        token_env: str | None = None,
        token_file: str | None = None,
        explicit_token: str | None = None,
    ) -> str:
        if explicit_token and str(explicit_token).strip():
            return str(explicit_token).strip()
        if token_env and str(token_env).strip():
            env_name = validate_env_var_name(str(token_env))
            val = os.environ.get(env_name, "").strip()
            if val:
                return val
        if token_file and str(token_file).strip():
            path = Path(str(token_file).strip()).expanduser()
            if path.is_file():
                try:
                    val = path.read_text(encoding="utf-8").strip()
                    if val:
                        return val
                except OSError:
                    return ""
        return ""

    @staticmethod
    def redact(text: str, secret: str) -> str:
        """从错误消息或日志中擦除凭据内容，确保零回显。"""
        if not secret or not text:
            return text
        return text.replace(secret, "[REDACTED]")
