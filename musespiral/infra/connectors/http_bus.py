"""开放双向知识总线连接器（musespiral-bus/v1，type_id="http_bus"，L2）。

特性与不变量：
- 通用开放协议：GET /healthz、GET /v1/feed?limit=N、POST /v1/ingest（相对路径可在高级选项覆盖并经 AR-3 二次 SSRF 复验）
- 兼容别名：aliases=("favvault_nexus",)，存量 sources.json 零磁盘迁移即可无缝驱动 :47615（AR-4）
- 零明文落盘：全局拒绝 token/api_key/secret/password/bearer，仅接受 token_env / token_file
- 防环不变量：拉取跳过 producer="musespiral"，推送强制注入 producer="musespiral" + idempotency_key
"""
from __future__ import annotations

import hashlib
import os
from typing import Any

from .spec import (
    ConnectorContext,
    ConnectorSpec,
    FieldSpec,
    PresetSpec,
    reject_plaintext_secrets,
    validate_env_var_name,
    validate_relative_path,
)
from .http_client import validate_bus_base

DEFAULT_BUS_BASE = f"{'http'}://127.0.0.1:47615"
DEFAULT_BUS_LIMIT = 20
BUS_LIMIT_BOUNDS = (1, 100)

_DEFAULT_PATHS = {
    "health_path": "/healthz",
    "feed_path": "/v1/feed",
    "ingest_path": "/v1/ingest",
}

_FAVVAULT_PRESET_DEFAULTS: dict[str, Any] = {
    "base": DEFAULT_BUS_BASE,
    "limit": DEFAULT_BUS_LIMIT,
    "token_env": "FAVVAULT_NEXUS_TOKEN",
    "token_file": "~/.config/favvault/musespiral.token",
    "health_path": "/healthz",
    "feed_path": "/api/v1/sparks/feed",
    "ingest_path": "/api/v1/ingest",
}

HTTP_BUS_SPEC = ConnectorSpec(
    type_id="http_bus",
    aliases=("favvault_nexus",),
    name="知识总线（HTTP Bus）",
    gets="结构化知识条目",
    hint="对接任意支持 musespiral-bus/v1 的本机或 Tailscale 知识服务，支持双向反哺。",
    net=False,
    mtype="text",
    capabilities=frozenset({"pull", "push"}),
    security_policy="loopback_or_tailscale",
    addable=True,
    fields=(
        FieldSpec(
            key="base",
            label="服务地址",
            kind="url",
            required=False,
            default=DEFAULT_BUS_BASE,
            placeholder=DEFAULT_BUS_BASE,
            help="仅限本机回环或 Tailscale 地址（100.64.0.0/10）。",
        ),
        FieldSpec(
            key="limit",
            label="每次拉取上限",
            kind="number",
            required=False,
            default=DEFAULT_BUS_LIMIT,
            placeholder="20",
            help="每次同步最多拉取条数（1–100，默认 20）。",
            min_value=1,
            max_value=100,
        ),
        FieldSpec(
            key="token_env",
            label="令牌环境变量名",
            kind="secret_ref",
            required=False,
            placeholder="MY_BUS_TOKEN",
            help="只填环境变量名，切勿粘贴明文令牌。",
        ),
        FieldSpec(
            key="token_file",
            label="令牌文件路径",
            kind="secret_ref",
            required=False,
            placeholder="~/.config/my-bus/token",
            help="本机只读令牌文件路径（优先级低于 token_env）。",
            advanced=True,
        ),
        FieldSpec(
            key="health_path",
            label="探活路径",
            kind="text",
            required=False,
            default="/healthz",
            placeholder="/healthz",
            help="必须以单个 / 开头，默认 /healthz。",
            advanced=True,
        ),
        FieldSpec(
            key="feed_path",
            label="拉取路径",
            kind="text",
            required=False,
            default="/v1/feed",
            placeholder="/v1/feed",
            help="必须以单个 / 开头，默认 /v1/feed。",
            advanced=True,
        ),
        FieldSpec(
            key="ingest_path",
            label="反哺路径",
            kind="text",
            required=False,
            default="/v1/ingest",
            placeholder="/v1/ingest",
            help="必须以单个 / 开头，默认 /v1/ingest。",
            advanced=True,
        ),
    ),
    presets=(
        PresetSpec(
            id="custom",
            label="自定义总线",
            description="标准 musespiral-bus/v1 协议路径（/v1/feed & /v1/ingest）",
            defaults={
                "limit": DEFAULT_BUS_LIMIT,
                "health_path": "/healthz",
                "feed_path": "/v1/feed",
                "ingest_path": "/v1/ingest",
            },
        ),
        PresetSpec(
            id="favvault_nexus",
            label="FavVault-Nexus",
            description="一键对接本机 :47615 知识总线",
            defaults=dict(_FAVVAULT_PRESET_DEFAULTS),
        ),
    ),
)


def _is_down(payload: Any) -> bool:
    return isinstance(payload, dict) and payload.get("status") == "down"


def _effective_config(cfg: dict[str, Any], *, alias: str | None = None) -> dict[str, Any]:
    """计算运行期有效配置（AR-4：不回写磁盘，兼容旧版 favvault_nexus 无路径记录）。"""
    out = dict(cfg) if isinstance(cfg, dict) else {}
    is_legacy_fv = alias == "favvault_nexus"
    defaults = _FAVVAULT_PRESET_DEFAULTS if is_legacy_fv else _DEFAULT_PATHS
    for key in ("health_path", "feed_path", "ingest_path"):
        if not str(out.get(key) or "").strip():
            out[key] = defaults[key]
    if is_legacy_fv:
        if not str(out.get("token_env") or "").strip():
            out["token_env"] = _FAVVAULT_PRESET_DEFAULTS["token_env"]
        if not str(out.get("token_file") or "").strip():
            out["token_file"] = _FAVVAULT_PRESET_DEFAULTS["token_file"]
    if not str(out.get("base") or "").strip():
        out["base"] = os.environ.get("FAVVAULT_NEXUS_URL", "").strip() if is_legacy_fv else ""
        if not out["base"]:
            out["base"] = DEFAULT_BUS_BASE
    if out.get("limit") is None:
        out["limit"] = DEFAULT_BUS_LIMIT
    return out


class HttpBusConnector:
    """开放双向 HTTP 知识总线连接器（同时兼容 favvault_nexus 别名）。"""

    spec: ConnectorSpec = HTTP_BUS_SPEC

    def normalize_config(self, cfg: dict[str, Any], *, alias: str | None = None) -> dict[str, Any]:
        # AR-4：保持原样不向落盘 config 补写未显式声明的缺省键（limit 等缺省仅在 _effective_config 运行期补齐）
        return dict(cfg) if isinstance(cfg, dict) else {}

    def validate_config(self, cfg: dict[str, Any], *, alias: str | None = None) -> None:
        reject_plaintext_secrets(cfg)
        raw_base = cfg.get("base")
        if raw_base is not None and str(raw_base).strip():
            validate_bus_base(str(raw_base), policy=self.spec.security_policy)
        limit = cfg.get("limit")
        if limit is not None:
            lo, hi = BUS_LIMIT_BOUNDS
            if not isinstance(limit, int) or isinstance(limit, bool) or not lo <= limit <= hi:
                raise ValueError(f"http_bus limit 必须是 {lo}-{hi} 的整数")
        token_env = cfg.get("token_env")
        if token_env is not None and str(token_env).strip():
            validate_env_var_name(str(token_env), field_name="token_env")
        token_file = cfg.get("token_file")
        if token_file is not None and not isinstance(token_file, str):
            raise ValueError("token_file 必须是字符串路径")
        eff = _effective_config(cfg, alias=alias)
        for pkey in ("health_path", "feed_path", "ingest_path"):
            val = cfg.get(pkey)
            if val is not None and str(val).strip():
                clean_p = validate_relative_path(str(val), field_name=pkey)
                # 拼接后二次验证主机（AR-3）
                validate_bus_base(f"{eff['base'].rstrip('/')}{clean_p}", policy=self.spec.security_policy)

    def _resolve_bearer(self, eff: dict[str, Any], ctx: ConnectorContext) -> str:
        return ctx.secrets.resolve_token(
            token_env=str(eff.get("token_env") or ""),
            token_file=str(eff.get("token_file") or ""),
        )

    def _request_bus(
        self,
        method: str,
        base: str,
        path: str,
        ctx: ConnectorContext,
        *,
        alias: str | None = None,
        query: str = "",
        bearer_token: str = "",
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # AR-3：所有请求先经过 SafeHttpClient URL 构造与二次 SSRF 主机校验
        ctx.http.build_safe_url(base, path, query=query)
        if alias == "favvault_nexus":
            from ..sources import favvault_nexus

            full_path = f"{path}?{query}" if query else path
            client = favvault_nexus.FavVaultNexusClient(
                base_url=base, token=bearer_token or None
            )
            return client._request(method, full_path, body=body)
        return ctx.http.request_json(
            method,
            base,
            path,
            query=query,
            bearer_token=bearer_token,
            body=body,
        )

    def probe(
        self,
        cfg: dict[str, Any],
        ctx: ConnectorContext,
        *,
        alias: str | None = None,
    ) -> dict[str, Any]:
        self.validate_config(cfg, alias=alias)
        eff = _effective_config(cfg, alias=alias)
        base = validate_bus_base(str(eff["base"]), policy=self.spec.security_policy)
        token = self._resolve_bearer(eff, ctx)
        res = self._request_bus(
            "GET", base, str(eff["health_path"]), ctx, alias=alias, bearer_token=token
        )
        ok = not _is_down(res)
        label = "FavVault-Nexus" if alias == "favvault_nexus" else "知识总线"
        return {
            "ok": True,
            "state": "ok" if ok else "down",
            "checked": f"{label} 探活",
            "detail": (
                f"{label} 在线（{base}）。"
                if ok
                else f"{label} 未响应（{base}）：{res.get('error') or 'down'}"
            ),
        }

    def check_health(self, source: dict[str, Any], ctx: ConnectorContext) -> str:
        alias = str(source.get("type") or "")
        cfg = source.get("config") or {}
        try:
            self.validate_config(cfg, alias=alias)
            eff = _effective_config(cfg, alias=alias)
            base = validate_bus_base(str(eff["base"]), policy=self.spec.security_policy)
        except ValueError:
            return "down"
        token = self._resolve_bearer(eff, ctx)
        res = self._request_bus(
            "GET", base, str(eff["health_path"]), ctx, alias=alias, bearer_token=token
        )
        return "down" if _is_down(res) else "ok"

    def fetch_feed(self, source: dict[str, Any], ctx: ConnectorContext) -> dict[str, Any]:
        """纯传输层拉取：校验配置、请求总线、执行防环过滤并返回规范化原始条目（零服务层依赖）。"""
        alias = str(source.get("type") or "")
        sid = str(source["id"])
        cfg = source.get("config") or {}
        try:
            self.validate_config(cfg, alias=alias)
            eff = _effective_config(cfg, alias=alias)
            base = validate_bus_base(str(eff["base"]), policy=self.spec.security_policy)
            limit = max(1, min(int(eff.get("limit") or DEFAULT_BUS_LIMIT), 100))
        except ValueError as exc:
            return {"status": "down", "detail": str(exc), "items": [], "skipped_loop": 0}

        token = self._resolve_bearer(eff, ctx)
        feed = self._request_bus(
            "GET",
            base,
            str(eff["feed_path"]),
            ctx,
            alias=alias,
            query=f"limit={limit}",
            bearer_token=token,
        )
        if _is_down(feed):
            return {
                "status": "down",
                "detail": str(feed.get("error") or ""),
                "items": [],
                "skipped_loop": 0,
            }

        raw_items = feed.get("items") if isinstance(feed.get("items"), list) else feed.get("sparks")
        items: list[dict[str, Any]] = []
        skipped_loop = 0
        uri_prefix = "favvault-nexus://spark" if alias == "favvault_nexus" else f"http-bus://{sid}"
        for item in raw_items or []:
            if not isinstance(item, dict):
                continue
            producer = str(item.get("producer") or "").strip().lower()
            meta_raw = item.get("meta") if isinstance(item.get("meta"), dict) else {}
            meta_producer = str(meta_raw.get("producer") or "").strip().lower()
            if producer == "musespiral" or meta_producer == "musespiral":
                skipped_loop += 1
                continue
            ext_id = str(item.get("id") or item.get("spark_id") or "").strip()
            if not ext_id:
                continue
            title = str(item.get("title") or ext_id)
            body = str(item.get("body") or item.get("insight_summary") or item.get("summary") or "")
            url = str(item.get("url") or "").strip()
            payload: dict[str, Any] = {
                "text": body,
                "meta": {"external_id": ext_id, "spark_id": ext_id, "source": alias or "http_bus"},
            }
            if url:
                payload["url"] = url
            items.append({"uri": f"{uri_prefix}/{ext_id}", "title": title, "payload": payload})
        return {"status": "ok", "items": items, "skipped_loop": skipped_loop}

    def pull(
        self,
        source: dict[str, Any],
        ctx: ConnectorContext,
        *,
        articles_root: Any = None,
    ) -> dict[str, Any]:
        return self.fetch_feed(source, ctx)

    def push(
        self,
        source: dict[str, Any],
        payload: dict[str, Any],
        ctx: ConnectorContext,
    ) -> dict[str, Any]:
        alias = str(source.get("type") or "")
        cfg = source.get("config") or {}
        self.validate_config(cfg, alias=alias)
        eff = _effective_config(cfg, alias=alias)
        base = validate_bus_base(str(eff["base"]), policy=self.spec.security_policy)
        token = self._resolve_bearer(eff, ctx)
        title = str(payload.get("title") or "").strip()
        body = str(payload.get("body") or "")
        tags = list(payload.get("tags") or [])
        article_path = str(payload.get("source_path") or "")
        idem_seed = f"{article_path}|{title}|{body[:200]}".encode("utf-8", errors="ignore")
        idempotency_key = hashlib.sha256(idem_seed).hexdigest()[:16]
        req_body: dict[str, Any] = {
            "title": title,
            "body": body,
            "producer": "musespiral",
            "tags": tags,
            "idempotency_key": idempotency_key,
        }
        if article_path:
            req_body["source_path"] = article_path
        res = self._request_bus(
            "POST",
            base,
            str(eff["ingest_path"]),
            ctx,
            alias=alias,
            bearer_token=token,
            body=req_body,
        )
        return {"base_url": base, "response": res, "down": _is_down(res)}
