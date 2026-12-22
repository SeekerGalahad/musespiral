"""既有 5 类内置信息源的 SourceConnector 适配器（rss / kb / dir / radar_hub / internal）。

职责：为既有 5 类源提供标准 ConnectorSpec（驱动 GET /api/sources/schema）
与统一 validate/probe/check_health/pull 委托，保持 100% 既有语义与错误信息兼容。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .spec import (
    ConnectorContext,
    ConnectorSpec,
    FieldSpec,
    reject_plaintext_secrets,
)
from ..sources import radarhub, registry as src_registry


class _BaseBuiltinAdapter:
    spec: ConnectorSpec

    def normalize_config(self, cfg: dict[str, Any], *, alias: str | None = None) -> dict[str, Any]:
        return dict(cfg) if isinstance(cfg, dict) else {}

    def validate_config(self, cfg: dict[str, Any], *, alias: str | None = None) -> None:
        reject_plaintext_secrets(cfg)

    def push(self, source: dict[str, Any], payload: dict[str, Any], ctx: ConnectorContext) -> dict[str, Any]:
        raise ValueError(f"连接器 {self.spec.type_id!r} 不支持 push 反哺能力")


class RssConnector(_BaseBuiltinAdapter):
    spec = ConnectorSpec(
        type_id="rss",
        name="订阅（RSS）",
        gets="文章链接",
        hint="博客、Newsletter、新闻站有 RSS 或 Atom 地址的，放进来就能按期拉。",
        net=True,
        mtype="link",
        capabilities=frozenset({"pull", "tick"}),
        security_policy="public_egress",
        addable=True,
        fields=(
            FieldSpec(
                key="url",
                label="订阅地址",
                kind="url",
                required=True,
                placeholder="RSS 或 Atom 完整地址",
                help="必须是公开可访问的域名（不支持 IP 字面量）。",
            ),
            FieldSpec(
                key="interval_minutes",
                label="轮询间隔（分钟）",
                kind="number",
                default=src_registry.RSS_DEFAULT_INTERVAL_MINUTES,
                min_value=src_registry.RSS_INTERVAL_BOUNDS[0],
                max_value=src_registry.RSS_INTERVAL_BOUNDS[1],
                help="15–10000 分钟，默认 360。",
                advanced=True,
            ),
            FieldSpec(
                key="max_items",
                label="单次拉取上限",
                kind="number",
                default=src_registry.RSS_DEFAULT_MAX_ITEMS,
                min_value=src_registry.RSS_MAX_ITEMS_BOUNDS[0],
                max_value=src_registry.RSS_MAX_ITEMS_BOUNDS[1],
                help="1–500 条，默认 50。",
                advanced=True,
            ),
        ),
    )

    def normalize_config(self, cfg: dict[str, Any], *, alias: str | None = None) -> dict[str, Any]:
        out = dict(cfg) if isinstance(cfg, dict) else {}
        out.setdefault("interval_minutes", src_registry.RSS_DEFAULT_INTERVAL_MINUTES)
        out.setdefault("max_items", src_registry.RSS_DEFAULT_MAX_ITEMS)
        return out

    def validate_config(self, cfg: dict[str, Any], *, alias: str | None = None) -> None:
        reject_plaintext_secrets(cfg)
        src_registry.validate_rss_url(str(cfg.get("url") or ""))
        for key, (low, high) in (
            ("interval_minutes", src_registry.RSS_INTERVAL_BOUNDS),
            ("max_items", src_registry.RSS_MAX_ITEMS_BOUNDS),
        ):
            value = cfg.get(key)
            if value is None:
                continue
            if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
                raise ValueError(f"{key} 必须是 {low}-{high} 的整数")

    def probe(self, cfg: dict[str, Any], ctx: ConnectorContext, *, alias: str | None = None) -> dict[str, Any]:
        self.validate_config(cfg)
        from .. import fetcher as _fetcher
        from ..sources import rss as _rss

        fr = _fetcher.fetch(str(cfg["url"]))
        feed = _rss.parse_feed(fr.body)
        n = len(feed.get("items") or [])
        return {
            "ok": True,
            "state": "ok",
            "checked": "拉取并解析订阅",
            "detail": f"连接成功：读到订阅，{n} 篇文章。",
        }

    def check_health(self, source: dict[str, Any], ctx: ConnectorContext) -> str:
        raw = (source.get("config") or {}).get("path")
        path = Path(str(raw)) if isinstance(raw, str) and raw.strip() else None
        return "ok" if (path is not None and path.is_dir()) else "down"

    def pull(self, source: dict[str, Any], ctx: ConnectorContext, *, articles_root: Any = None) -> dict[str, Any]:
        raise NotImplementedError("内置源拉取由 services.ingest_service 统一编排")


class _LocalDirBaseAdapter(_BaseBuiltinAdapter):
    path_key: str = "path"

    def validate_config(self, cfg: dict[str, Any], *, alias: str | None = None) -> None:
        reject_plaintext_secrets(cfg)
        if "base" in cfg:
            raise ValueError(f"type={self.spec.type_id} 源不接受 config.base（回环钉死只属 radar_hub）")
        if self.spec.type_id == "dir":
            path = cfg.get("path")
            if not isinstance(path, str) or not path.strip():
                raise ValueError("dir 源必须配置 config.path（本地目录绝对路径）")

    def probe(self, cfg: dict[str, Any], ctx: ConnectorContext, *, alias: str | None = None) -> dict[str, Any]:
        reject_plaintext_secrets(cfg)
        raw = cfg.get(self.path_key)
        if not isinstance(raw, str) or not raw.strip():
            return {
                "ok": True,
                "state": "down",
                "checked": "目录存在性",
                "detail": f"还没填目录（config.{self.path_key}）",
            }
        path = Path(raw).expanduser()
        if not path.is_dir():
            return {
                "ok": True,
                "state": "down",
                "checked": "目录存在性",
                "detail": f"找不到这个目录：{raw}",
            }
        try:
            n_md = sum(1 for _ in path.rglob("*.md"))
        except OSError:
            n_md = 0
        return {
            "ok": True,
            "state": "ok",
            "checked": "目录存在性",
            "detail": f"目录存在，里面有 {n_md} 篇 .md 文档。",
        }

    def check_health(self, source: dict[str, Any], ctx: ConnectorContext) -> str:
        raw = (source.get("config") or {}).get(self.path_key)
        path = Path(str(raw)) if isinstance(raw, str) and raw.strip() else None
        return "ok" if (path is not None and path.is_dir()) else "down"


class KbConnector(_LocalDirBaseAdapter):
    path_key = "root"
    spec = ConnectorSpec(
        type_id="kb",
        name="知识库",
        gets="知识文档",
        hint="指一个本地文件夹，里面是你长期积累的 .md 文档；只记引用，不复制。",
        net=False,
        mtype="text",
        capabilities=frozenset({"pull"}),
        security_policy="local_fs",
        addable=True,
        fields=(
            FieldSpec(
                key="root",
                label="知识库文件夹",
                kind="path",
                required=True,
                placeholder="/Users/you/notes",
                help="填绝对路径，目录里的 .md 会按引用登记。",
            ),
        ),
    )

    def pull(self, source: dict[str, Any], ctx: ConnectorContext, *, articles_root: Any = None) -> dict[str, Any]:
        raise NotImplementedError("内置源拉取由 services.ingest_service 统一编排")


class DirConnector(_LocalDirBaseAdapter):
    path_key = "path"
    spec = ConnectorSpec(
        type_id="dir",
        name="本地文件夹",
        gets="本地文档",
        hint="随便一个存 .md 的文件夹，不需要按知识库组织。",
        net=False,
        mtype="text",
        capabilities=frozenset({"pull"}),
        security_policy="local_fs",
        addable=True,
        fields=(
            FieldSpec(
                key="path",
                label="本地文件夹",
                kind="path",
                required=True,
                placeholder="/Users/you/docs",
                help="扫描其中的 .md 文档；只记路径和正文索引。",
            ),
        ),
    )

    def pull(self, source: dict[str, Any], ctx: ConnectorContext, *, articles_root: Any = None) -> dict[str, Any]:
        raise NotImplementedError("内置源拉取由 services.ingest_service 统一编排")


class InternalConnector(_LocalDirBaseAdapter):
    path_key = "scan_root"
    spec = ConnectorSpec(
        type_id="internal",
        name="已发文章库",
        gets="站内文章",
        hint="你自己写过的文章也能反哺成素材，供后续创作引用。",
        net=False,
        mtype="text",
        capabilities=frozenset({"pull"}),
        security_policy="local_fs",
        addable=False,
        fields=(
            FieldSpec(
                key="scan_root",
                label="文章根目录",
                kind="path",
                required=True,
                placeholder="/Users/you/articles",
                help="本地文章根目录绝对路径。",
            ),
        ),
    )

    def pull(self, source: dict[str, Any], ctx: ConnectorContext, *, articles_root: Any = None) -> dict[str, Any]:
        raise ValueError("源类型 'internal' 暂不支持刷新（请使用 /api/sources/internal/refresh）")


class RadarHubConnector(_BaseBuiltinAdapter):
    spec = ConnectorSpec(
        type_id="radar_hub",
        name="雷达枢纽",
        gets="热点信号",
        hint="接你本机跑着的雷达服务，按订阅条件筛选热点信号。",
        net=False,
        mtype="radar_signal",
        capabilities=frozenset({"pull"}),
        security_policy="loopback_only",
        addable=True,
        fields=(
            FieldSpec(
                key="base",
                label="雷达服务地址",
                kind="url",
                required=True,
                default=src_registry.DEFAULT_RADARHUB_BASE,
                placeholder=src_registry.DEFAULT_RADARHUB_BASE,
                help="只认本机回环地址（127.0.0.1）。",
            ),
            FieldSpec(
                key="subs",
                label="订阅筛选（可选）",
                kind="textarea",
                required=False,
                placeholder="line=embedded & grade=S",
                help="每行一条筛选表达式，留空就全部拉取。",
            ),
        ),
    )

    def validate_config(self, cfg: dict[str, Any], *, alias: str | None = None) -> None:
        reject_plaintext_secrets(cfg)
        base = cfg.get("base")
        if not isinstance(base, str) or not base.strip():
            raise ValueError("radar_hub 源必须配置 config.base")
        src_registry.validate_base_url(base)

    def probe(self, cfg: dict[str, Any], ctx: ConnectorContext, *, alias: str | None = None) -> dict[str, Any]:
        self.validate_config(cfg)
        base = str(cfg["base"])
        health = radarhub.RadarHubClient(base).health()
        ok = health.get("ok") is True
        return {
            "ok": True,
            "state": "ok" if ok else "down",
            "checked": "雷达服务探活",
            "detail": "雷达枢纽在线，可以读。" if ok else f"雷达服务没有响应（{base}）",
        }

    def check_health(self, source: dict[str, Any], ctx: ConnectorContext) -> str:
        base = (source.get("config") or {}).get("base")
        if not isinstance(base, str) or not base.strip():
            return str((source.get("health") or {}).get("status") or "unknown")
        health = radarhub.RadarHubClient(base).health()
        return "ok" if health.get("ok") is True else "down"

    def pull(self, source: dict[str, Any], ctx: ConnectorContext, *, articles_root: Any = None) -> dict[str, Any]:
        raise NotImplementedError("内置源拉取由 services.ingest_service 统一编排")


def builtin_connectors() -> tuple[Any, ...]:
    from .digest_dir import DigestDirConnector
    from .http_bus import HttpBusConnector

    return (
        RssConnector(),
        KbConnector(),
        DirConnector(),
        RadarHubConnector(),
        InternalConnector(),
        HttpBusConnector(),
        DigestDirConnector(),
    )
