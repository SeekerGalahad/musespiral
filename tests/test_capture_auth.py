"""infra/capture_auth 单测（Wave E E-S0，2026-12-10）。

覆盖：令牌文件 `0600` 原子写与环境变量优先、掩码不回显明文、一次性配对码
单次消费/过期/爆破锁、CORS 白名单规范化与校验、令牌桶限流（含时钟注入）。

设计正典=《musespiral-WaveE-移动端传书与碎片捕获-详细设计-2026-12-10》§3.1
L1 与 §四 Q1/Q5。全部本机临时目录/内存，零真实出网。
"""
from __future__ import annotations

import stat

import pytest

from musespiral.infra import capture_auth


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    """每例独立 MUSESPIRAL_HOME + 清空配对表（模块级进程内状态）。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path))
    monkeypatch.delenv(capture_auth.TOKEN_ENV, raising=False)
    capture_auth.reset_pair_state()
    yield
    capture_auth.reset_pair_state()


# ── 令牌：0600 原子写 + 环境变量优先 ───────────────────────────────


def test_ensure_token_writes_0600_and_is_stable() -> None:
    token = capture_auth.ensure_token()
    assert token.startswith(capture_auth.TOKEN_PREFIX)
    assert len(token) == len(capture_auth.TOKEN_PREFIX) + 43
    path = capture_auth.token_path()
    mode = stat.S_IMODE(path.stat().st_mode)
    assert mode == 0o600, oct(mode)
    assert capture_auth.ensure_token() == token  # 幂等：不重生成
    assert capture_auth.read_token() == token


def test_env_token_takes_priority_and_no_file(monkeypatch) -> None:
    monkeypatch.setenv(capture_auth.TOKEN_ENV, "ms_cap_envtoken_envtoken_envtoken_envtoken1234")
    assert capture_auth.read_token() == "ms_cap_envtoken_envtoken_envtoken_envtoken1234"
    assert capture_auth.ensure_token().startswith("ms_cap_envtoken")
    assert not capture_auth.token_path().exists()  # env 优先：不落盘


def test_read_token_none_when_absent() -> None:
    assert capture_auth.read_token() is None
    assert capture_auth.token_status() == {"configured": False, "hint": "", "source": ""}


def test_rotate_token_changes_and_persists() -> None:
    first = capture_auth.ensure_token()
    second = capture_auth.rotate_token()
    assert second != first
    assert capture_auth.read_token() == second
    assert stat.S_IMODE(capture_auth.token_path().stat().st_mode) == 0o600


def test_token_hint_never_leaks_plaintext() -> None:
    token = capture_auth.ensure_token()
    hint = capture_auth.token_hint(token)
    assert hint == f"{capture_auth.TOKEN_PREFIX}***{token[-4:]}"
    assert token not in hint and "***" in hint
    assert capture_auth.token_status()["hint"] == hint


def test_verify_token_and_parse_bearer() -> None:
    token = capture_auth.ensure_token()
    assert capture_auth.verify_token(token) is True
    assert capture_auth.verify_token("ms_cap_wrong") is False
    assert capture_auth.verify_token(None) is False
    assert capture_auth.parse_bearer(f"Bearer {token}") == token
    assert capture_auth.parse_bearer(f"bearer {token}") == token
    assert capture_auth.parse_bearer("Token abc") is None
    assert capture_auth.parse_bearer(None) is None


# ── 一次性配对码 ───────────────────────────────────────────────────


def test_pair_code_single_consumption() -> None:
    code = capture_auth.new_pair_code()
    assert len(code) == capture_auth.PAIR_CODE_LENGTH
    assert capture_auth.consume_pair_code(code) is True
    assert capture_auth.consume_pair_code(code) is False  # 已销毁，二次即拒
    assert capture_auth.pair_state()["active"] == 0


def test_pair_code_accepts_lowercase_input() -> None:
    code = capture_auth.new_pair_code()
    assert capture_auth.consume_pair_code(code.lower()) is True


def test_pair_code_expiry() -> None:
    now = [0.0]
    table = capture_auth._PairCodes(clock=lambda: now[0])
    code = table.issue()
    now[0] = capture_auth.PAIR_CODE_TTL_SECONDS + 1
    assert table.consume(code) is False
    assert table.active_count() == 0


def test_pair_code_brute_force_lock() -> None:
    now = [0.0]
    table = capture_auth._PairCodes(clock=lambda: now[0])
    table.issue()
    for _ in range(capture_auth.PAIR_MAX_FAILURES):
        assert table.consume("WRONG1") is False
    assert table.is_locked() is True
    # 锁窗内即使是正码也拒
    code = table.issue()
    assert table.consume(code) is False
    now[0] = capture_auth.PAIR_LOCK_SECONDS + 1
    assert table.is_locked() is False


# ── CORS 白名单 ───────────────────────────────────────────────────


def test_origin_normalization_and_validation() -> None:
    assert capture_auth.normalize_origin("HTTP://LocalHost:8766/") == "http://localhost:8766"
    assert capture_auth.normalize_origin("https://example.com") == "https://example.com"
    for bad in ("ftp://x.com", "http://x.com/path", "http://u@x.com", "x.com", "http://"):
        with pytest.raises(capture_auth.CaptureAuthError):
            capture_auth.normalize_origin(bad)


def test_save_load_and_is_origin_allowed() -> None:
    saved = capture_auth.save_capture_config(["http://127.0.0.1:8766", "http://127.0.0.1:8766/", "https://ok.com"])
    assert saved["allowed_origins"] == ["http://127.0.0.1:8766", "https://ok.com"]
    assert capture_auth.allowed_origins() == ("http://127.0.0.1:8766", "https://ok.com")
    assert capture_auth.is_origin_allowed("http://127.0.0.1:8766") is True
    assert capture_auth.is_origin_allowed("http://evil.com") is False
    assert capture_auth.is_origin_allowed(None) is True  # 无 Origin（同源/非浏览器）放行
    with pytest.raises(capture_auth.CaptureAuthError):
        capture_auth.save_capture_config("not-a-list")


def test_load_capture_config_skips_bad_entries(tmp_path) -> None:
    capture_auth.config_path().write_text(
        '{"allowed_origins": ["http://ok.com", "garbage", "https://ok.com/path"]}',
        encoding="utf-8",
    )
    assert capture_auth.allowed_origins() == ("http://ok.com",)


def test_load_capture_config_missing_is_empty() -> None:
    assert capture_auth.allowed_origins() == ()


# ── 令牌桶限流 ─────────────────────────────────────────────────────


def test_rate_limiter_allows_up_to_limit_then_rejects() -> None:
    now = [0.0]
    rl = capture_auth.CaptureRateLimiter(3, window_seconds=60.0, clock=lambda: now[0])
    assert [rl.allow("ip") for _ in range(3)] == [True, True, True]
    assert rl.allow("ip") is False
    assert rl.retry_after("ip") >= 1
    now[0] = 60.0  # 一窗后回满
    assert rl.allow("ip") is True


def test_rate_limiter_isolates_keys() -> None:
    rl = capture_auth.CaptureRateLimiter(1, window_seconds=60.0, clock=lambda: 0.0)
    assert rl.allow("a") is True
    assert rl.allow("a") is False
    assert rl.allow("b") is True  # 独立桶
    rl.reset("a")
    assert rl.allow("a") is True


def test_rate_limiter_rejects_bad_config() -> None:
    with pytest.raises(ValueError):
        capture_auth.CaptureRateLimiter(0)


def test_pair_rate_limiter_defaults() -> None:
    assert capture_auth.PAIR_RATE_LIMIT_PER_MINUTE == 5
    assert capture_auth.RATE_LIMIT_PER_MINUTE == 60
