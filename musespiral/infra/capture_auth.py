"""捕获窄门安全底层（Wave E E-S0，L1 infra，2026-12-10）。

设计正典=《musespiral-WaveE-移动端传书与碎片捕获-详细设计-2026-12-10》§3.1
L1 与 §四架构五问 Q1/Q5。四件套（仅 import `config` 与标准库；线程安全）：

  1. **持久令牌** `~/.musespiral/capture_token`（`0600` 原子写，`ms_cap_` + 43
     字符 base64url）；环境变量 `MUSESPIRAL_CAPTURE_TOKEN` 优先（CI/临时会话
     免落盘）。本模块从不回显明文——对外只给 `token_hint`（`ms_cap_***尾4`）；
  2. **一次性配对码**：进程内内存表（不落盘、重启即清），6 位去易混字符的字母
     数字、5 分钟 TTL、**单次消费即销毁**；连续失败达阈触发爆破锁；
  3. **`capture_config.json`**：CORS 白名单 `allowed_origins` 读写与严格校验
     （裸来源、scheme∈{http,https}）；
  4. **令牌桶限流** `CaptureRateLimiter`（默认通用 60、配对 5 req/min；每 key 独立桶）。

令牌 43 字符（≥256 位熵），与脱敏正则 `ms_cap_[A-Za-z0-9_\\-]{16,}`
（studio/security.py 同批补丁）对齐。
"""
from __future__ import annotations

import json
import os
import secrets
import stat
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .. import config

# 令牌形态（`ms_cap_` + base64url(32 字节) 去填充 = 50 字符）
TOKEN_PREFIX = "ms_cap_"
TOKEN_ENV = "MUSESPIRAL_CAPTURE_TOKEN"
TOKEN_FILE = "capture_token"
CONFIG_FILE = "capture_config.json"

# 一次性配对码：6 位、5 分钟 TTL、失败达阈锁窗；字母表去 0/O/1/I/L 易混字符
PAIR_CODE_LENGTH = 6
PAIR_CODE_TTL_SECONDS = 300.0
PAIR_MAX_FAILURES = 5
PAIR_LOCK_SECONDS = 300.0
_PAIR_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

# 限流默认（通用 60 req/min、配对 5 req/min）；合法 Origin = 裸来源、仅 http(s)
RATE_LIMIT_PER_MINUTE = 60
PAIR_RATE_LIMIT_PER_MINUTE = 5
_RATE_WINDOW_SECONDS = 60.0
_ALLOWED_SCHEMES = ("http", "https")


class CaptureAuthError(ValueError):
    """捕获鉴权/配置的可读错误（L4 端点层转 400/401/403）。"""


# ── 私有原子写（0600；父目录 0700）─────────────────────────────────


def _ensure_private_dir(path: Path) -> None:
    """确保 path 存在且仅属主可访问（新建时 0700；已存在不强改）。"""
    if path.is_dir():
        return
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:  # pragma: no cover - 权限面异常不阻断（单人本机）
        pass


def _atomic_write_private(path: Path, data: bytes) -> None:
    """同目录 tmp（`0600` 打开）→ `os.replace` → 兜底 chmod `0600`。"""
    _ensure_private_dir(path.parent)
    tmp = path.with_name(path.name + f".tmp-{os.getpid()}")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


# ── 令牌管理 ───────────────────────────────────────────────────────


def token_path() -> Path:
    """令牌文件路径（随 MUSESPIRAL_HOME 漂移）。"""
    return config.home_dir() / TOKEN_FILE


def generate_token() -> str:
    """新令牌：`ms_cap_` + base64url(32B) 去填充（43 字符）。"""
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def read_token() -> str | None:
    """当前令牌：环境变量优先，其次文件；均缺 → None（不生成）。"""
    env = os.environ.get(TOKEN_ENV, "").strip()
    if env:
        return env
    try:
        token = token_path().read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return token or None


def ensure_token() -> str:
    """取令牌，缺则生成并 `0600` 落盘（幂等）。返回明文供端点层内部使用。"""
    env = os.environ.get(TOKEN_ENV, "").strip()
    if env:
        return env
    existing = read_token()
    if existing:
        return existing
    return rotate_token()


def rotate_token() -> str:
    """轮换：生成新令牌并原子写 `0600`（旧令牌立即失效）。"""
    token = generate_token()
    _atomic_write_private(token_path(), (token + "\n").encode("utf-8"))
    return token


def token_hint(token: str | None = None) -> str:
    """掩码形态 `ms_cap_***尾4`（**绝不回显明文**；无令牌时给占位）。"""
    raw = token if token is not None else read_token()
    if not raw:
        return "（未初始化）"
    tail = raw[-4:] if len(raw) >= 4 else raw
    return f"{TOKEN_PREFIX}***{tail}"


def token_status() -> dict[str, Any]:
    """只读状态：是否配置 + 掩码 + 来源（env/file）——不含明文。"""
    env = os.environ.get(TOKEN_ENV, "").strip()
    if env:
        return {"configured": True, "hint": token_hint(env), "source": "env"}
    token = read_token()
    if token:
        return {"configured": True, "hint": token_hint(token), "source": "file"}
    return {"configured": False, "hint": "", "source": ""}


def verify_token(candidate: str | None) -> bool:
    """恒定时间比对候选令牌（缺失即 False）。"""
    expected = read_token()
    if not expected or not candidate:
        return False
    return secrets.compare_digest(expected, candidate)


def parse_bearer(header: str | None) -> str | None:
    """`Authorization: Bearer ms_cap_…` → 令牌；形态不符 → None。"""
    if not isinstance(header, str):
        return None
    parts = header.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1].strip() or None


# ── 一次性配对码（进程内内存表）────────────────────────────────────


class _PairCodes:
    """配对码表：`code → 过期时刻`；单次消费即删；失败达阈锁窗。线程安全。"""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._codes: dict[str, float] = {}
        self._failures = 0
        self._locked_until = 0.0

    def issue(self) -> str:
        """登记一个新码（TTL 5 分钟）并返回它；旧的**不**失效（可并存）。"""
        code = "".join(secrets.choice(_PAIR_ALPHABET) for _ in range(PAIR_CODE_LENGTH))
        now = self._clock()
        with self._lock:
            self._codes[code] = now + PAIR_CODE_TTL_SECONDS
        return code

    def consume(self, code: str) -> bool:
        """校验并**立即销毁**匹配码；错误/过期/锁窗内 → False（记一次失败）。"""
        candidate = (code or "").strip().upper()
        now = self._clock()
        with self._lock:
            if now < self._locked_until:
                return False
            expiry = self._codes.pop(candidate, None)  # 命中/过期都取走（单次消费）
            if expiry is None or now >= expiry:
                self._register_failure(now)
                return False
            self._failures = 0
            return True

    def _register_failure(self, now: float) -> None:
        self._failures += 1
        if self._failures >= PAIR_MAX_FAILURES:
            self._locked_until = now + PAIR_LOCK_SECONDS
            self._failures = 0

    def active_count(self) -> int:
        """当前有效码数（未过期；顺带清理过期项）——测试/诊断面。"""
        now = self._clock()
        with self._lock:
            expired = [c for c, exp in self._codes.items() if now >= exp]
            for c in expired:
                self._codes.pop(c, None)
            return len(self._codes)

    def is_locked(self) -> bool:
        with self._lock:
            return self._clock() < self._locked_until

    def reset(self) -> None:
        """清空全部状态（测试隔离 / Token 轮换后重置）。"""
        with self._lock:
            self._codes.clear()
            self._failures = 0
            self._locked_until = 0.0


_PAIR = _PairCodes()


def new_pair_code() -> str:
    """签发一次性配对码（窄门启动/桌面抽屉「刷新」时调用）。"""
    return _PAIR.issue()


def consume_pair_code(code: str) -> bool:
    """消费一次性配对码（**单次有效**：成功后该码立即销毁）。"""
    return _PAIR.consume(code)


def pair_state() -> dict[str, Any]:
    """配对表诊断快照（码数/是否锁窗）——不含码明文。"""
    return {"active": _PAIR.active_count(), "locked": _PAIR.is_locked()}


def reset_pair_state() -> None:
    """重置配对表（测试与 Token 轮换共用）。"""
    _PAIR.reset()


# ── CORS 白名单配置 ────────────────────────────────────────────────


def config_path() -> Path:
    return config.home_dir() / CONFIG_FILE


def normalize_origin(origin: str) -> str:
    """校验并规范化 Origin → `scheme://host[:port]`（非法即拒）。

    只接受裸来源：无 userinfo、无 path/query/fragment；host 小写、端口原样。
    """
    raw = (origin or "").strip().rstrip("/")
    if not raw or "://" not in raw:
        raise CaptureAuthError(f"Origin 非法（需 scheme://host[:port]）: {origin!r}")
    scheme, rest = raw.split("://", 1)
    if scheme.lower() not in _ALLOWED_SCHEMES:
        raise CaptureAuthError(f"Origin scheme 必须是 http/https: {origin!r}")
    if any(ch in rest for ch in ("/", "?", "#", "@")):
        raise CaptureAuthError(f"Origin 不得含 path/query/fragment/userinfo: {origin!r}")
    host, _, port = rest.partition(":")
    if not host:
        raise CaptureAuthError(f"Origin 缺少主机名: {origin!r}")
    if port and not port.isdigit():
        raise CaptureAuthError(f"Origin 端口非法: {origin!r}")
    return f"{scheme.lower()}://{host.lower()}" + (f":{port}" if port else "")


def _clean_origins(items: Any, *, strict: bool) -> list[str]:
    """Origin 列表 → 规范化去重表：strict 时非法即拒，否则坏条目跳过。"""
    if not isinstance(items, (list, tuple)):
        if strict:
            raise CaptureAuthError("allowed_origins 必须是字符串数组")
        return []
    clean: list[str] = []
    for item in items:
        try:
            norm = normalize_origin(str(item))
        except CaptureAuthError:
            if strict:
                raise
            continue  # 坏条目跳过（人工可编辑文件，读侧不崩）
        if norm not in clean:
            clean.append(norm)
    return clean


def load_capture_config() -> dict[str, Any]:
    """读 `capture_config.json`；缺失/坏 JSON → 缺省 `{allowed_origins: []}`。"""
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = None
    items = data.get("allowed_origins") if isinstance(data, dict) else None
    return {"allowed_origins": _clean_origins(items, strict=False)}


def save_capture_config(allowed_origins: Any) -> dict[str, Any]:
    """校验并原子写白名单（非列表/含非法项即拒 `400` 语义）。"""
    payload = {"allowed_origins": _clean_origins(allowed_origins, strict=True)}
    _atomic_write_private(
        config_path(), (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    )
    return payload


def allowed_origins() -> tuple[str, ...]:
    """当前白名单（缺省空表——空即「仅同源/回环，绝不 `*`」）。"""
    return tuple(load_capture_config()["allowed_origins"])


def is_origin_allowed(origin: str | None) -> bool:
    """请求 Origin 是否在白名单内：无 Origin（同源/非浏览器）恒放行；
    携带 Origin 时必须精确命中白名单（未登记一律拒 `403`）。"""
    if not origin:
        return True
    try:
        norm = normalize_origin(origin)
    except CaptureAuthError:
        return False
    return norm in allowed_origins()


# ── 令牌桶限流 ─────────────────────────────────────────────────────


class CaptureRateLimiter:
    """按 key 的令牌桶限流（满桶容量=limit，`window_seconds` 内线性回填；线程安全）。

    `allow(key)` 消费一个令牌返回是否放行；`retry_after(key)` 给建议等待秒数
    （供 `429` 的 `Retry-After`）。时钟可注入（测试免 sleep）。
    """

    def __init__(
        self,
        limit: int = RATE_LIMIT_PER_MINUTE,
        *,
        window_seconds: float = _RATE_WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if limit <= 0 or window_seconds <= 0:
            raise ValueError("limit 与 window_seconds 必须为正")
        self._limit = float(limit)
        self._rate = limit / window_seconds  # 每秒回填令牌数
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[str, list[float]] = {}  # key → [tokens, last_ts]

    def _refill(self, bucket: list[float], now: float) -> None:
        elapsed = max(0.0, now - bucket[1])
        bucket[0] = min(self._limit, bucket[0] + elapsed * self._rate)
        bucket[1] = now

    def allow(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = [self._limit, now]
                self._buckets[key] = bucket
            else:
                self._refill(bucket, now)
            if bucket[0] >= 1.0:
                bucket[0] -= 1.0
                return True
            return False

    def retry_after(self, key: str) -> int:
        """距下一个令牌的整秒等待（≥1）。"""
        now = self._clock()
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                return 0
            self._refill(bucket, now)
            if bucket[0] >= 1.0:
                return 0
            needed = 1.0 - bucket[0]
            return max(1, int(needed / self._rate + 0.999))

    def reset(self, key: str | None = None) -> None:
        """清桶（测试隔离；key=None 清全部）。"""
        with self._lock:
            if key is None:
                self._buckets.clear()
            else:
                self._buckets.pop(key, None)
