"""Source Connector 中央注册表（ConnectorRegistry，L2）。

管理：
1. 内置 7 类连接器 + 兼容别名解析；
2. 通道 A：Python 包 `entry_points(group="musespiral.connectors")` 发现（内置优先，禁止覆盖）；
3. 通道 B：本地目录 `~/.musespiral/connectors/<name>/`（随 `MUSESPIRAL_HOME` 解析）显式白名单加载：
   - 未在 `~/.musespiral/connectors.json` 中显式设置 `enabled.<id> = true` 时，仅只读 `manifest.json`
     并暴露于 `disabled_local`，**零 Python 代码导入与执行**；
   - 任意外部连接器导入/实例化异常均捕获进 `load_errors`，不影响主进程与其他连接器。
"""
from __future__ import annotations

import importlib
import importlib.metadata
import importlib.util
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Iterable

from .spec import (
    ConnectorSpec,
    SourceConnector,
    spec_to_schema_dict,
)
from ... import config as _cfg
from .http_client import SafeHttpClient
from .secrets import SecretResolver

_PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_ENTRY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*:[A-Za-z_][A-Za-z0-9_]*$")
_VALID_POLICIES = frozenset({"local_fs", "loopback_only", "loopback_or_tailscale", "public_egress"})


@dataclass
class DefaultConnectorContext:
    http: SafeHttpClient
    secrets: SecretResolver


def connectors_dir(home: Path | None = None) -> Path:
    base = home if home is not None else _cfg.home_dir()
    return base / "connectors"


def connectors_whitelist_path(home: Path | None = None) -> Path:
    base = home if home is not None else _cfg.home_dir()
    return base / "connectors.json"


def _read_enabled_whitelist(home: Path | None = None) -> dict[str, bool]:
    path = connectors_whitelist_path(home)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    enabled = raw.get("enabled")
    if not isinstance(enabled, dict):
        return {}
    return {str(k): bool(v) for k, v in enabled.items() if isinstance(k, str)}


def _override_origin(connector: SourceConnector, origin: str) -> SourceConnector:
    """确保外部连接器 spec.origin 被强制标记为 entrypoint/local，防止伪装成 builtin。"""
    spec = getattr(connector, "spec", None)
    if not isinstance(spec, ConnectorSpec):
        raise ValueError("连接器缺少合法 ConnectorSpec 实例")
    if spec.origin != origin:
        try:
            setattr(connector, "spec", replace(spec, origin=origin))  # type: ignore[arg-type]
        except Exception:
            # 不可变连接器包装一层薄代理，确保 origin 始终诚实标记
            connector = _OriginWrappedConnector(connector, replace(spec, origin=origin))  # type: ignore[arg-type]
    return connector


class _OriginWrappedConnector:
    def __init__(self, inner: SourceConnector, spec: ConnectorSpec) -> None:
        self._inner = inner
        self.spec = spec

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _iter_entry_points() -> Iterable[Any]:
    eps = importlib.metadata.entry_points()
    if hasattr(eps, "select"):
        return eps.select(group="musespiral.connectors")
    return eps.get("musespiral.connectors", ())  # type: ignore[union-attr]


def _load_local_factory(plugin_dir: Path, entry: str, plugin_id: str) -> Callable[[], Any]:
    mod_name, attr_name = entry.split(":", 1)
    rel_parts = mod_name.split(".")
    py_file = (plugin_dir.joinpath(*rel_parts)).with_suffix(".py")
    pkg_init = plugin_dir.joinpath(*rel_parts) / "__init__.py"
    target = py_file if py_file.is_file() else (pkg_init if pkg_init.is_file() else None)
    if target is None:
        raise FileNotFoundError(f"未找到入口模块文件: {mod_name!r}")
    resolved_root = plugin_dir.resolve()
    resolved_target = target.resolve()
    if not resolved_target.is_relative_to(resolved_root):
        raise ValueError(f"入口模块越出插件目录: {entry!r}")

    unique_mod = f"_musespiral_local_conn_{plugin_id}_{abs(hash(str(resolved_target)))}"
    spec = importlib.util.spec_from_file_location(unique_mod, str(resolved_target))
    if spec is None or spec.loader is None:
        raise ImportError(f"无法构建模块加载规范: {resolved_target.name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    factory = getattr(module, attr_name, None)
    if not callable(factory):
        raise TypeError(f"入口符号不可调用: {entry!r}")
    return factory


class ConnectorRegistry:
    """信息源连接器注册表（内置优先、别名映射、双通道扩展、单插件故障隔离）。"""

    def __init__(self) -> None:
        self._connectors: dict[str, SourceConnector] = {}
        self._aliases: dict[str, str] = {}
        self.disabled_local: list[dict[str, Any]] = []
        self.load_errors: list[dict[str, Any]] = []

    def register(self, connector: SourceConnector, *, allow_override: bool = False) -> None:
        spec = connector.spec
        tid = spec.type_id.strip()
        if not tid:
            raise ValueError("ConnectorSpec.type_id 不能为空")
        if tid in self._connectors and not allow_override:
            existing = self._connectors[tid]
            if existing.spec.origin == "builtin" and spec.origin != "builtin":
                raise ValueError(f"外部插件禁止覆盖内置连接器: {tid!r}")
            raise ValueError(f"连接器已存在: {tid!r}")
        if tid in self._aliases and spec.origin != "builtin":
            raise ValueError(f"外部插件禁止劫持内置别名: {tid!r}")
        self._connectors[tid] = connector
        for alias in spec.aliases:
            a = alias.strip()
            if a and a not in self._connectors and a not in self._aliases:
                self._aliases[a] = tid

    def resolve(self, type_or_alias: str) -> SourceConnector | None:
        key = str(type_or_alias or "").strip()
        if not key:
            return None
        if key in self._connectors:
            return self._connectors[key]
        canonical = self._aliases.get(key)
        return self._connectors.get(canonical) if canonical else None

    def is_known_type(self, type_or_alias: str) -> bool:
        return self.resolve(type_or_alias) is not None

    def all_type_ids(self) -> tuple[str, ...]:
        """返回全部合法类型名（含规范 type_id 与兼容 aliases）。"""
        keys: list[str] = list(self._connectors.keys())
        for alias in self._aliases:
            if alias not in keys:
                keys.append(alias)
        return tuple(keys)

    def list_specs(self) -> list[ConnectorSpec]:
        return [c.spec for c in self._connectors.values()]

    def build_context(self, connector: SourceConnector) -> DefaultConnectorContext:
        return DefaultConnectorContext(
            http=SafeHttpClient(policy=connector.spec.security_policy),
            secrets=SecretResolver(),
        )

    def load_entry_points(self, entry_points: Iterable[Any] | None = None) -> None:
        """通道 A：加载通过 pyproject.toml entry_points 注册的外部连接器。"""
        eps = _iter_entry_points() if entry_points is None else entry_points
        for ep in eps:
            ep_name = str(getattr(ep, "name", "") or "unknown")
            try:
                factory = ep.load()
                conn = factory() if callable(factory) else factory
                conn = _override_origin(conn, "entrypoint")
                self.register(conn)
            except Exception as exc:
                self.load_errors.append({
                    "id": ep_name,
                    "origin": "entrypoint",
                    "error": f"{type(exc).__name__}: {exc}",
                })

    def load_local_plugins(self, home: Path | None = None) -> None:
        """通道 B：扫描 ~/.musespiral/connectors/<name>/，严格执行显式白名单（AR-2）。"""
        cdir = connectors_dir(home)
        if not cdir.is_dir():
            return
        whitelist = _read_enabled_whitelist(home)
        for child in sorted(cdir.iterdir(), key=lambda p: p.name):
            if not child.is_dir() or child.name.startswith("."):
                continue
            manifest_path = child / "manifest.json"
            if not manifest_path.is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                if not isinstance(manifest, dict):
                    raise ValueError("manifest.json 必须是 JSON 对象")
                pid = str(manifest.get("id") or "").strip()
                entry = str(manifest.get("entry") or "").strip()
                version = str(manifest.get("version") or "0.0.0").strip()
                desc = str(manifest.get("description") or "").strip()
                policy = str(manifest.get("security_policy") or "local_fs").strip()
                if not _PLUGIN_ID_RE.fullmatch(pid):
                    raise ValueError(f"非法连接器 id: {pid!r}")
                if not _ENTRY_RE.fullmatch(entry):
                    raise ValueError(f"非法入口声明 entry: {entry!r}")
                if policy not in _VALID_POLICIES:
                    raise ValueError(f"非法安全策略 security_policy: {policy!r}")
            except Exception as exc:
                self.load_errors.append({
                    "id": child.name,
                    "origin": "local",
                    "error": f"manifest 无效: {exc}",
                })
                continue

            if whitelist.get(pid) is not True:
                # AR-2：未在 connectors.json 显式启用，仅暴露只读元数据，零代码导入
                self.disabled_local.append({
                    "id": pid,
                    "version": version,
                    "security_policy": policy,
                    "description": desc,
                })
                continue

            try:
                factory = _load_local_factory(child, entry, pid)
                conn = factory()
                conn = _override_origin(conn, "local")
                self.register(conn)
            except Exception as exc:
                self.load_errors.append({
                    "id": pid,
                    "origin": "local",
                    "error": f"{type(exc).__name__}: {exc}",
                })

    def schema_payload(self) -> dict[str, Any]:
        return {
            "ok": True,
            "types": [spec_to_schema_dict(c.spec) for c in self._connectors.values()],
            "disabled_local": list(self.disabled_local),
            "load_errors": list(self.load_errors),
        }


_SINGLETON: ConnectorRegistry | None = None
_SINGLETON_HOME: Path | None = None


def get_connector_registry(*, reload: bool = False) -> ConnectorRegistry:
    global _SINGLETON, _SINGLETON_HOME
    cur_home = _cfg.home_dir()
    if _SINGLETON is None or reload or _SINGLETON_HOME != cur_home:
        reg = ConnectorRegistry()
        from .builtin_adapters import builtin_connectors

        for conn in builtin_connectors():
            reg.register(conn)
        reg.load_entry_points()
        reg.load_local_plugins(home=cur_home)
        _SINGLETON = reg
        _SINGLETON_HOME = cur_home
    return _SINGLETON
