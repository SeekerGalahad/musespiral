"""studio/security.py 脱敏补丁单测（Wave E E-S0，2026-12-10）。

覆盖：捕获窄门令牌 `ms_cap_<43 字符>` 在 `_sanitize_error` 管道中被遮住（错误
JSON / 日志 / SSE 共用同一条脱敏）；既有 `sk-`/`Bearer` 面零回退；普通英文不
误伤。

设计正典=《musespiral-WaveE-移动端传书与碎片捕获-详细设计-2026-12-10》§3.1
L4（`_SECRET_TOKEN_RE` 增补 `ms_cap_[A-Za-z0-9_\\-]{16,}`）。
"""
from __future__ import annotations

from musespiral.infra.capture_auth import generate_token


def test_sanitize_error_masks_capture_token() -> None:
    from musespiral.studio import _sanitize_error

    token = generate_token()
    out = _sanitize_error(RuntimeError(f"配对失败：Authorization: Bearer {token} 无效"))
    assert token not in out
    assert "***" in out


def test_sanitize_error_masks_bare_capture_token() -> None:
    from musespiral.studio import _sanitize_error

    token = generate_token()
    out = _sanitize_error(RuntimeError(f"回显泄漏 => {token}"))
    assert token not in out and "***" in out


def test_sanitize_error_keeps_existing_faces() -> None:
    from musespiral.studio import _sanitize_error

    # 既有 sk-/Bearer 面不回退
    out = _sanitize_error(RuntimeError("Incorrect API key provided: sk-abc123def456ghi"))
    assert "sk-abc123def456ghi" not in out and "***" in out
    # 普通英文不误伤
    keep = "上游做了 task-123 与 risk-averse 两件事"
    assert _sanitize_error(RuntimeError(keep)) == keep
