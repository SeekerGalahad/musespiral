"""MCP Resources 与 Resource Templates 路由（Tier B-1 B3）。

暴露 3 个静态资源（`resources/list`）+ 2 个资源模板（`resources/templates/list`）：
  1. `musespiral://voice/profile`       (`text/markdown`)
  2. `musespiral://articles`            (`application/json`)
  3. `musespiral://health`              (`application/json`)
  4. `musespiral://articles/{rel_path}` (`text/markdown`)
  5. `musespiral://materials/{material_id}` (`text/markdown`)

安全红线：
  - `musespiral://articles/{rel_path}` 严格走 `articles_service.resolve_article_path` 穿越拦截。
  - `musespiral://health` 严禁输出任何凭证/API Key/绝对家目录路径。
"""
from __future__ import annotations

import importlib.metadata
import json
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from ... import __version__, config
from ...infra.ai import budget as ai_budget
from ...services import articles_service, material_body, materials_service
from .protocol import INVALID_PARAMS, JsonRpcError

STATIC_RESOURCES: list[dict[str, Any]] = [
    {
        "uri": "musespiral://voice/profile",
        "name": "Voice Profile",
        "description": "当前 VOICE.md（或降级 style_samples.md）全文",
        "mimeType": "text/markdown",
    },
    {
        "uri": "musespiral://articles",
        "name": "Articles Index",
        "description": "当前 --root 下的文章清单索引",
        "mimeType": "application/json",
    },
    {
        "uri": "musespiral://health",
        "name": "Environment Health",
        "description": "环境健康、AI 预算状态与版本信息（零凭证）",
        "mimeType": "application/json",
    },
]

RESOURCE_TEMPLATES: list[dict[str, Any]] = [
    {
        "uriTemplate": "musespiral://articles/{rel_path}",
        "name": "Article Markdown",
        "description": "指定文章 Markdown 源码（只读，含路径穿越拦截）",
        "mimeType": "text/markdown",
    },
    {
        "uriTemplate": "musespiral://materials/{material_id}",
        "name": "Material Markdown",
        "description": "指定素材的元数据头 + 正文",
        "mimeType": "text/markdown",
    },
]


def _installed_version() -> str:
    try:
        return importlib.metadata.version("musespiral")
    except importlib.metadata.PackageNotFoundError:
        return __version__


def _read_voice_markdown() -> str:
    """读取 VOICE.md（优先 voice_service）或降级读取 style_samples.md。"""
    try:
        from ...services import voice_service  # type: ignore[attr-defined]

        loader = getattr(voice_service, "load_voice_profile", None)
        if callable(loader):
            data = loader()
            if isinstance(data, dict) and data.get("raw_markdown"):
                return str(data["raw_markdown"])
    except ImportError:
        pass
    except Exception:
        pass

    voice_file = config.home_dir() / "VOICE.md"
    if voice_file.is_file():
        try:
            return voice_file.read_text(encoding="utf-8")
        except OSError:
            pass

    legacy = config.home_dir() / "style_samples.md"
    if legacy.is_file():
        try:
            return legacy.read_text(encoding="utf-8")
        except OSError:
            pass
    return "# Voice Profile\n\n（尚未配置 VOICE.md 或 style_samples.md）\n"


def _read_material_markdown(material_id: str) -> str:
    mat = materials_service.get_material(material_id)
    if mat is None:
        raise JsonRpcError(INVALID_PARAMS, f"素材不存在: {material_id}")
    origin = mat.get("origin") or {}
    triage = mat.get("triage") or {}
    title = str(origin.get("title") or material_id)
    tags = triage.get("tags") if isinstance(triage.get("tags"), list) else []
    uri = str(origin.get("uri") or "")
    try:
        body = material_body.material_text(mat)
    except material_body.MaterialTextError:
        payload = mat.get("payload") or {}
        body = str(payload.get("summary") or payload.get("text") or "")

    header_lines = [
        "---",
        f"id: {mat.get('id', material_id)}",
        f"title: {title}",
        f"type: {mat.get('type', '')}",
        f"tags: {json.dumps(tags, ensure_ascii=False)}",
    ]
    if uri:
        header_lines.append(f"source_url: {uri}")
    header_lines.append("---")
    return "\n".join(header_lines) + "\n\n" + body


def _health_payload(root: Path, *, read_only: bool = False) -> dict[str, Any]:
    """零凭证环境健康与预算信息（同 /api/healthz 口径 + AI 预算概况）。"""
    try:
        materials_total = len(materials_service.list_materials())
    except Exception:
        materials_total = 0

    try:
        budget_cfg = ai_budget.load()
        budget_summary: dict[str, Any] = {
            "daily_calls_limit": budget_cfg.get("daily_calls"),
            "daily_out_chars_limit": budget_cfg.get("daily_out_chars"),
        }
    except Exception:
        budget_summary = {"daily_calls_limit": None, "daily_out_chars_limit": None}

    return {
        "ok": True,
        "version": _installed_version(),
        "root_name": root.expanduser().resolve().name,
        "read_only": read_only,
        "materials_total": materials_total,
        "ai_budget": budget_summary,
    }


def read_resource(
    uri: str,
    root: Path,
    *,
    read_only: bool = False,
) -> dict[str, Any]:
    """路由 `resources/read` 请求，返回 MCP `{contents: [...]}` 结构。"""
    raw_uri = (uri or "").strip()
    if not raw_uri:
        raise JsonRpcError(INVALID_PARAMS, "uri 不能为空")

    if raw_uri == "musespiral://voice/profile":
        return {
            "contents": [
                {
                    "uri": raw_uri,
                    "mimeType": "text/markdown",
                    "text": _read_voice_markdown(),
                }
            ]
        }

    if raw_uri == "musespiral://articles":
        listing = articles_service.list_articles(root, limit=100)
        return {
            "contents": [
                {
                    "uri": raw_uri,
                    "mimeType": "application/json",
                    "text": json.dumps(listing, ensure_ascii=False, indent=2),
                }
            ]
        }

    if raw_uri == "musespiral://health":
        payload = _health_payload(root, read_only=read_only)
        return {
            "contents": [
                {
                    "uri": raw_uri,
                    "mimeType": "application/json",
                    "text": json.dumps(payload, ensure_ascii=False, indent=2),
                }
            ]
        }

    article_prefix = "musespiral://articles/"
    if raw_uri.startswith(article_prefix):
        rel_path = unquote(raw_uri[len(article_prefix) :])
        try:
            text = articles_service.read_article_raw(root, rel_path)
        except (articles_service.ArticlePathError, articles_service.ArticleNotFoundError) as exc:
            raise JsonRpcError(INVALID_PARAMS, str(exc)) from None
        return {
            "contents": [
                {
                    "uri": raw_uri,
                    "mimeType": "text/markdown",
                    "text": text,
                }
            ]
        }

    material_prefix = "musespiral://materials/"
    if raw_uri.startswith(material_prefix):
        material_id = unquote(raw_uri[len(material_prefix) :]).strip()
        if not material_id:
            raise JsonRpcError(INVALID_PARAMS, "material_id 不能为空")
        text = _read_material_markdown(material_id)
        return {
            "contents": [
                {
                    "uri": raw_uri,
                    "mimeType": "text/markdown",
                    "text": text,
                }
            ]
        }

    raise JsonRpcError(INVALID_PARAMS, f"未知资源 URI: {raw_uri}")


__all__ = [
    "RESOURCE_TEMPLATES",
    "STATIC_RESOURCES",
    "read_resource",
]
