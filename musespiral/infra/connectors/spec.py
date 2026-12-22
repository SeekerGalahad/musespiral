"""Source Connector SPI v1 契约与安全校验（纯 stdlib，零 I/O）。

设计正典：docs/项目方案/musespiral/musespiral-v1.5架构解耦与连接器插件化详细设计-2026-12-22.md §2.2
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

Capability = Literal["pull", "push", "brief", "tick"]
SecurityPolicy = Literal[
    "local_fs",
    "loopback_only",
    "loopback_or_tailscale",
    "public_egress",
]
FieldKind = Literal["text", "url", "path", "number", "textarea", "select", "secret_ref"]
ConnectorOrigin = Literal["builtin", "entrypoint", "local"]

# 框架级写侧红线：任意连接器 config 中均禁止写入明文凭据键（AR-1）
FORBIDDEN_SECRET_KEYS: frozenset[str] = frozenset(
    {
        "token",
        "api_key",
        "apikey",
        "secret",
        "password",
        "passwd",
        "bearer",
        "access_token",
    }
)

_ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
_WHITESPACE_RE = re.compile(r"\s")


def reject_plaintext_secrets(cfg: dict[str, Any], *, context: str = "sources.json") -> None:
    """框架级明文凭据写侧硬拦截：任何连接器 config 均不得携带非空明文密钥字段。"""
    if not isinstance(cfg, dict):
        return
    for key, value in cfg.items():
        if str(key).strip().lower() in FORBIDDEN_SECRET_KEYS:
            if value is not None and str(value).strip():
                raise ValueError(
                    f"明文凭据字段 {key!r} 属于敏感令牌不得写入 {context}，请改用 token_env（环境变量名）或 token_file（只读文件路径）"
                )


def validate_env_var_name(name: str, *, field_name: str = "token_env") -> str:
    """校验环境变量名格式（仅允许大写字母/数字/下划线，防止误填明文密钥）。"""
    raw = str(name or "").strip()
    if not raw:
        return ""
    if not _ENV_NAME_RE.fullmatch(raw):
        raise ValueError(
            f"{field_name} 必须是合法环境变量名（大写字母/数字/下划线，2–64 位，如 MY_BUS_TOKEN）: {raw!r}"
        )
    return raw


def validate_relative_path(path: str, *, field_name: str = "path") -> str:
    """校验 HTTP 相对路径（AR-3 防 SSRF 绕过：单 `/` 开头，禁双斜杠、`..`、`@`、`://`、空白）。"""
    if not isinstance(path, str) or not path.strip():
        raise ValueError(f"{field_name} 不能为空")
    raw = path.strip()
    if not raw.startswith("/"):
        raise ValueError(f"{field_name} 必须以单个 '/' 开头: {raw!r}")
    if raw.startswith("//") or "//" in raw:
        raise ValueError(f"{field_name} 不得包含双斜杠: {raw!r}")
    if ".." in raw or "@" in raw or "://" in raw or _WHITESPACE_RE.search(raw):
        raise ValueError(f"{field_name} 包含非法路径字符（禁止 '..'/'@'/'://' 或空白）: {raw!r}")
    return raw


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    kind: FieldKind
    required: bool = False
    default: str | int | None = None
    placeholder: str = ""
    help: str = ""
    min_value: int | None = None
    max_value: int | None = None
    options: tuple[str, ...] = ()
    advanced: bool = False


@dataclass(frozen=True)
class PresetSpec:
    id: str
    label: str
    description: str
    defaults: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ConnectorSpec:
    type_id: str
    aliases: tuple[str, ...] = ()
    name: str = ""
    gets: str = ""
    hint: str = ""
    net: bool = False
    mtype: str = "text"
    capabilities: frozenset[Capability] = frozenset({"pull"})
    security_policy: SecurityPolicy = "local_fs"
    addable: bool = True
    fields: tuple[FieldSpec, ...] = ()
    presets: tuple[PresetSpec, ...] = ()
    origin: ConnectorOrigin = "builtin"


class ConnectorContext(Protocol):
    """框架注入给连接器的受控运行时上下文（SSRF 安全 HTTP + 只读凭据解析）。"""

    http: Any
    secrets: Any


@runtime_checkable
class SourceConnector(Protocol):
    """信息源连接器统一运行时协议（内置源与外部插件共走同一契约）。"""

    spec: ConnectorSpec

    def normalize_config(self, cfg: dict[str, Any], *, alias: str | None = None) -> dict[str, Any]: ...

    def validate_config(self, cfg: dict[str, Any], *, alias: str | None = None) -> None: ...

    def probe(self, cfg: dict[str, Any], ctx: ConnectorContext, *, alias: str | None = None) -> dict[str, Any]: ...

    def check_health(self, source: dict[str, Any], ctx: ConnectorContext) -> str: ...

    def pull(
        self,
        source: dict[str, Any],
        ctx: ConnectorContext,
        *,
        articles_root: Any = None,
    ) -> dict[str, Any]: ...

    def push(
        self,
        source: dict[str, Any],
        payload: dict[str, Any],
        ctx: ConnectorContext,
    ) -> dict[str, Any]: ...


def spec_to_schema_dict(spec: ConnectorSpec) -> dict[str, Any]:
    """将 ConnectorSpec 序列化为 GET /api/sources/schema 的前端消费 JSON 字典。"""
    return {
        "type_id": spec.type_id,
        "aliases": list(spec.aliases),
        "name": spec.name,
        "gets": spec.gets,
        "hint": spec.hint,
        "net": spec.net,
        "mtype": spec.mtype,
        "addable": spec.addable,
        "capabilities": sorted(spec.capabilities),
        "security_policy": spec.security_policy,
        "origin": spec.origin,
        "fields": [
            {
                "key": f.key,
                "label": f.label,
                "kind": f.kind,
                "required": f.required,
                "default": f.default,
                "placeholder": f.placeholder,
                "help": f.help,
                "min_value": f.min_value,
                "max_value": f.max_value,
                "options": list(f.options),
                "advanced": f.advanced,
            }
            for f in spec.fields
        ],
        "presets": [
            {
                "id": p.id,
                "label": p.label,
                "description": p.description,
                "defaults": dict(p.defaults),
            }
            for p in spec.presets
        ],
    }
