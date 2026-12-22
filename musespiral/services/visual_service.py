"""F70-F74 视觉创作服务层（L3 单一持有者）——设计稿 CRUD、渲染、AI 参数建议与向后兼容门面。

子模块拆分至 ``musespiral/services/visual/``：
  - ``svg_check.py``：SVG 白名单复验（F72-T5）、背景双门与图层状态表执法；
  - ``presets.py``：视觉预设目录读写（纯 JSON 零代码）；
  - ``export.py``：单张/批量 PNG 导出编排与封面写回；
  - ``extract.py``：F73 信息图三路抽数。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..core.content.themes import load_theme
from ..core.visual import cover
from ..core.visual.cards import deck as deck_core
from ..core.visual.canvas import (
    REGISTRY,
    SEMANTIC_COLOR_SLOTS,
    Background,
    layout_document,
    relayout_vertical,
    render_svg,
    resolve,
    validate_params,
)
from ..core.visual.canvas.model import SPECS
from ..infra.storage.filesystem import atomic_write_bytes, backup_article
from ..jobs.store import now_iso as _now_iso
from .visual.export import (
    _ROUTE_BROWSER,
    _ROUTE_PILLOW,
    _next_social_n,
    _platform_spec,
    _raster_or_pillow,
    export_design,
    export_file_name,
    export_social_batch,
    generate_cover_from_design,
)
from .visual.extract import (
    build_infographic,
    extract_points,
    extract_radar,
    extract_sources,
)
from .visual.presets import (
    KINDS,
    PRESETS_SUBDIR,
    _KEBAB_RE,
    _load_preset_file,
    _preset_params,
    _preset_path,
    list_presets,
    presets_dir,
    save_preset,
)
from .visual.svg_check import (
    _LAYER_HEX,
    _LAYER_KEYS,
    _SVG_TAGS,
    _URL_ATTRS,
    _apply_background,
    _check_layers,
    _check_svg_url_values,
    _is_network_url,
    verify_svg,
)

DESIGN_SUFFIX = ".design"
DESIGN_JSON = "design.json"

_SLOT_FALLBACK = {
    "primary": "#2563eb",
    "text": "#1f2937",
    "muted": "#6b7280",
    "background": "#ffffff",
    "accent": "#dc2626",
    "border": "#e5e7eb",
    "code_bg": "#f3f4f6",
    "code_text": "#1f2937",
    "quote_bg": "#eff6ff",
    "quote_border": "#2563eb",
}
_SVG_NAME = {"cover": "cover.svg", "infographic": "infographic.svg", "article": "article.svg"}


def design_dir(article_path: str | Path) -> Path:
    """文章旁 `<stem>.design/` 目录。"""
    article = Path(article_path)
    return article.parent / f"{article.stem}{DESIGN_SUFFIX}"


def design_json_path(article_path: str | Path) -> Path:
    return design_dir(article_path) / DESIGN_JSON


def theme_colors(theme: str = "lapis") -> dict[str, str]:
    """主题 → 语义色槽 hex 表（缺槽回退 _SLOT_FALLBACK，accent 沿 quote_border）。"""
    colors = dict(load_theme(theme).get("colors") or {})
    out: dict[str, str] = {}
    for slot in SEMANTIC_COLOR_SLOTS:
        raw = colors.get(slot)
        if slot == "accent" and not raw:
            raw = colors.get("quote_border") or colors.get("primary")
        out[slot] = str(raw or _SLOT_FALLBACK[slot])
    return out


def render(
    *,
    template: str,
    params: dict[str, Any] | None = None,
    spec: str,
    theme: str = "lapis",
    preset_params: dict[str, Any] | None = None,
    params_overrides: dict[str, Any] | None = None,
    article_path: str | Path | None = None,
    background: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """{template, params, spec, background?} → (SVG 字符串, 合并后最终 params)。"""
    template = str(template or "").strip()
    if template not in REGISTRY:
        raise ValueError(
            f"未知模板: {template!r}（注册表: {'/'.join(sorted(REGISTRY))}）"
        )
    spec = str(spec or "").strip()
    if spec not in SPECS:
        raise ValueError(f"未知规格: {spec!r}（可选: {'/'.join(SPECS)}）")
    meta = REGISTRY[template]
    if spec not in meta.specs:
        raise ValueError(
            f"规格 {spec!r} 不适用模板 {template!r}"
            f"（适用: {'/'.join(meta.specs)}）"
        )
    merged_in = dict(params or {})
    if article_path is not None:
        _fill_article_defaults(merged_in, meta, Path(article_path))
    _meta, merged = resolve(
        REGISTRY, template, preset_params=preset_params,
        params=merged_in, overrides=params_overrides,
    )
    doc = meta.build(merged, theme_colors(theme), spec)
    _apply_background(doc, meta, background)
    layout_document(doc)
    relayout_vertical(doc)
    svg = render_svg(doc)
    return svg, merged


def _fill_article_defaults(params: dict[str, Any], meta: Any, article: Path) -> None:
    """封面/社媒/长图文模板缺省键自动取材。"""
    if meta.kind == "article":
        from ..core.content.parser import parse_article as _pa

        _a = _pa(article)
        _body = str(_a.raw_body or "").replace("```", "")
        _body = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", _body)
        _body = re.sub(r"</?[a-zA-Z][^>]*>", "", _body)
        _body = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", _body)
        _body = re.sub(r":::video\{[^}]*\}", "", _body)
        _body = re.sub(r"<!--b:[^>]*-->", "", _body)
        _body = re.sub(r"^---$", "", _body, flags=re.M)
        _paras = [s.strip() for s in _body.split("\n\n") if s.strip() and not s.strip().startswith("#")]
        _paras = [s for s in _paras if len(s.strip()) > 4][:8]
        if not params.get("title"):
            params["title"] = str(_a.metadata.get("title") or Path(article).stem)
        if not params.get("subtitle") and _paras:
            params["subtitle"] = _paras[0][:60] + ("…" if len(_paras[0]) > 60 else "")
            _paras = _paras[1:]
        if not params.get("paragraphs"):
            params["paragraphs"] = "\n\n".join(_paras[:8])
        if not params.get("footer"):
            params["footer"] = "musespiral · 生成于 " + __import__("datetime").date.today().isoformat()
        return
    if meta.kind not in ("cover", "social"):
        return
    title = params.get("title")
    hook = params.get("hook")
    if title and hook:
        return
    t, h = cover.title_and_hook(article, title or None, hook or None)
    if not title:
        params["title"] = t
    if "hook" in meta.params_schema and not hook:
        params["hook"] = h


def switch_spec(
    article_path: str | Path, *, new_spec: str, theme: str = "lapis"
) -> tuple[str, dict[str, Any]]:
    """F72-T1 多尺寸切换：读 design.json params 按新 spec 重建（非拉伸重渲）。"""
    design = load_design(article_path)
    if design is None:
        raise ValueError("无设计稿，先存稿（缺少 design.json）")
    return render(
        template=design["template"],
        params=design["params"],
        params_overrides=design.get("params_overrides"),
        spec=new_spec,
        theme=theme,
        preset_params=_preset_params(design.get("preset_id")),
        background=design.get("background"),
    )


def load_design(article_path: str | Path) -> dict[str, Any] | None:
    """读 design.json（缺文件 → None；坏结构 → 可读 ValueError；SVG 重过白名单）。"""
    path = design_json_path(article_path)
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"设计稿 design.json 读取失败: {exc}") from None
    if not isinstance(raw, dict):
        raise ValueError("设计稿 design.json 应为 JSON 对象")
    kind = raw.get("kind")
    if kind not in KINDS:
        raise ValueError(f"设计稿 kind 非法: {kind!r}（可选: {'/'.join(KINDS)}）")
    template = raw.get("template")
    if template not in REGISTRY:
        raise ValueError(f"设计稿模板不在注册表: {template!r}")
    spec = raw.get("spec")
    if spec not in SPECS:
        raise ValueError(f"设计稿 spec 非法: {spec!r}（可选: {'/'.join(SPECS)}）")
    if not isinstance(raw.get("params"), dict):
        raise ValueError("设计稿 params 应为对象")
    overrides = raw.get("params_overrides")
    if overrides is not None and not isinstance(overrides, dict):
        raise ValueError("设计稿 params_overrides 应为对象或 null")
    raw["style_lock"] = deck_core.normalize_style_lock(raw.get("style_lock"))
    if "version" not in raw or raw["version"] == 1:
        raw["version"] = 1
        raw["background"] = None
        raw["elements"] = []
    else:
        if raw.get("version") != 2:
            raise ValueError(f"设计稿 version 非法: {raw.get('version')!r}（可选: 1/2）")
        bg = raw.get("background")
        if bg is not None:
            raw["background"] = Background.from_dict(bg).to_dict()
        raw["elements"] = _check_layers(raw.get("elements"))
    svg_path = _svg_path_for(article_path, kind, raw.get("svg"))
    if svg_path is not None and svg_path.exists():
        verify_svg(svg_path.read_text(encoding="utf-8"))
    return raw


def save_design(
    article_path: str | Path,
    *,
    kind: str,
    template: str,
    params: dict[str, Any] | None = None,
    params_overrides: dict[str, Any] | None = None,
    spec: str | None = None,
    preset_id: str | None = None,
    svg: str | None = None,
    theme: str = "lapis",
    background: dict[str, Any] | None = None,
    elements: list[dict[str, Any]] | None = None,
    style_lock: dict[str, Any] | None = None,
    style_lock_given: bool = True,
) -> dict[str, Any]:
    """设计稿落盘（design.json v2 + 可再生 SVG）；版本池先行 + 原子写。"""
    meta, spec, merged, bg_norm, layers, lock_norm = _validate_save_request(
        article_path, kind=kind, template=template, spec=spec, params=params,
        params_overrides=params_overrides, preset_id=preset_id,
        background=background, elements=elements, style_lock=style_lock,
    )
    if not style_lock_given and lock_norm is None:
        try:
            previous = load_design(article_path)
        except ValueError:
            previous = None
        lock_norm = (previous or {}).get("style_lock") if previous else None
    if lock_norm is not None and not lock_norm.get("locked_at"):
        lock_norm["locked_at"] = _now_iso()
    svg_text = svg if svg is not None else _build_svg(meta, merged, spec, theme, background=bg_norm)
    if svg is not None:
        verify_svg(svg)
    out_dir = Path(article_path).parent / f"{Path(article_path).stem}{DESIGN_SUFFIX}"
    return _write_design(
        out_dir, kind=kind, meta=meta, spec=spec, params=merged,
        params_overrides=params_overrides, preset_id=preset_id, svg_text=svg_text,
        background=bg_norm, elements=layers, style_lock=lock_norm,
    )


def _validate_save_request(
    article_path: str | Path, *, kind: str, template: str, spec: str | None,
    params: dict[str, Any] | None, params_overrides: dict[str, Any] | None,
    preset_id: str | None, background: dict[str, Any] | None = None,
    elements: list[dict[str, Any]] | None = None,
    style_lock: dict[str, Any] | None = None,
) -> tuple[Any, str, dict[str, Any], dict[str, Any] | None, list[dict[str, Any]],
           dict[str, Any] | None]:
    resolved_kind = str(kind or "").strip()
    if resolved_kind not in KINDS:
        raise ValueError(f"kind 非法: {kind!r}（可选: {'/'.join(KINDS)}）")
    if not Path(article_path).is_file():
        raise FileNotFoundError(f"文章不存在: {article_path}")
    meta = REGISTRY.get(str(template or "").strip())
    if meta is None:
        raise ValueError(f"未知模板: {template!r}（注册表: {'/'.join(sorted(REGISTRY))}）")
    if resolved_kind != meta.kind:
        raise ValueError(f"模板 {meta.id!r} 属 {meta.kind} 类，与 kind={kind!r} 不符")
    resolved_spec = str(spec or "").strip() or meta.specs[0]
    if resolved_spec not in SPECS:
        raise ValueError(f"未知规格: {spec!r}（可选: {'/'.join(SPECS)}）")
    if resolved_spec not in meta.specs:
        raise ValueError(f"规格 {resolved_spec!r} 不适用模板 {meta.id!r}（适用: {'/'.join(meta.specs)}）")
    preset = _load_preset_file(preset_id) if preset_id else None
    preset_params = (preset or {}).get("params") if preset else None
    _meta, merged = resolve(
        REGISTRY, meta.id, preset_params=preset_params,
        params=dict(params or {}), overrides=dict(params_overrides or {}),
    )
    if background is not None:
        bg = Background.from_dict(background)
        if bg.kind not in meta.backgrounds:
            raise ValueError(
                f"模板 {meta.id!r} 不允许背景种类 {bg.kind!r}"
                f"（允许: {'/'.join(meta.backgrounds)}）"
            )
        bg_norm: dict[str, Any] | None = bg.to_dict()
    else:
        bg_norm = None
    layers = _check_layers(elements)
    lock_norm = deck_core.normalize_style_lock(style_lock)
    return meta, resolved_spec, merged, bg_norm, layers, lock_norm


def _build_svg(
    meta: Any, merged: dict[str, Any], spec: str, theme: str,
    *, background: dict[str, Any] | None = None,
) -> str:
    doc = meta.build(merged, theme_colors(theme), spec)
    _apply_background(doc, meta, background)
    layout_document(doc)
    relayout_vertical(doc)
    return render_svg(doc)


def _write_design(
    out_dir: Path, *, kind: str, meta: Any, spec: str, params: dict[str, Any],
    params_overrides: dict[str, Any] | None, preset_id: str | None, svg_text: str,
    background: dict[str, Any] | None = None, elements: list[dict[str, Any]] | None = None,
    style_lock: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """落盘 design.json（v2）+ SVG：版本池先行 + 原子写。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    svg_name = _next_svg_name(out_dir, kind)
    design = {
        "version": 2,
        "kind": kind, "template": meta.id, "params": params,
        "params_overrides": dict(params_overrides or {}), "preset_id": preset_id,
        "spec": spec, "svg": svg_name, "updated_at": _now_iso(),
        "background": background,
        "elements": elements or [],
        "style_lock": style_lock,
    }
    json_path = out_dir / DESIGN_JSON
    if json_path.exists():
        backup_article(json_path)
    atomic_write_bytes(json_path, json.dumps(design, ensure_ascii=False, indent=2).encode("utf-8"))
    atomic_write_bytes(out_dir / svg_name, svg_text.encode("utf-8"))
    return {"dir": str(out_dir), "files": [DESIGN_JSON, svg_name], "updated_at": design["updated_at"]}


def _next_svg_name(out_dir: Path, kind: str) -> str:
    fixed = _SVG_NAME.get(kind)
    if fixed:
        return fixed
    n = 1
    while (out_dir / f"social-{n}.svg").exists():
        n += 1
    return f"social-{n}.svg"


def _svg_path_for(article_path: str | Path, kind: str, recorded: Any) -> Path | None:
    name = recorded if isinstance(recorded, str) and recorded else _SVG_NAME.get(kind)
    if not name or "/" in name or ".." in name:
        return None
    return design_dir(article_path) / name


_SUGGEST_PROMPT = (
    "你是视觉版式顾问。基于下列设计稿上下文，给出一组**参数建议**（只给参数，"
    "不要产出 SVG 或成品稿）：\n"
    "模板: {template}（kind={kind}）\n"
    "当前 params: {params}\n"
    "可用色槽: {slots}\n"
    "请只输出一个 JSON 对象，键限定为模板槽位（如 title/hook/font_size/align/"
    "background_slot——font_size 取 S/M/L、align 取 left/center/right、"
    "background_slot 取色槽名）。"
)


def suggest_params(
    *, template: str, kind: str, params: dict[str, Any] | None = None,
    chat_fn: Any | None = None,
) -> dict[str, Any]:
    """M4 AI 参数建议（chat task=visual_suggest）：只产参数建议 JSON，不产成品稿。"""
    from ..core.habits import load_habits
    from ..infra.ai.habits_inject import load_style_samples, style_block

    meta = REGISTRY.get(str(template or "").strip())
    if meta is None:
        raise ValueError(f"未知模板: {template!r}（注册表: {'/'.join(sorted(REGISTRY))}）")
    system = "你是资深视觉版式顾问。"
    style = style_block(load_habits(), load_style_samples())
    if style:
        system = f"{system}\n\n{style}"
    prompt = _SUGGEST_PROMPT.format(
        template=meta.id, kind=kind, params=json.dumps(params or {}, ensure_ascii=False),
        slots="/".join(SEMANTIC_COLOR_SLOTS),
    )
    if chat_fn is None:
        from ..infra.ai import chat as chat_fn
    from ..infra.ai import AIError

    try:
        raw = chat_fn(
            [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            task="visual_suggest", temperature=0.4,
        )
    except AIError as exc:
        return {"ok": False, "reason": f"AI 未配置或调用失败: {exc}", "params": {}}
    try:
        data = _parse_suggest_json(raw)
        validated = validate_params(meta.params_schema, data, where="visual_suggest")
    except ValueError as exc:
        return {"ok": False, "reason": str(exc), "params": {}, "raw": raw}
    return {"ok": True, "params": validated, "raw": raw}


def _parse_suggest_json(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("建议响应不含 JSON 对象（AI 输出不可解析，人工手改即可）")
    try:
        obj = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"建议 JSON 解析失败: {exc}") from None
    if not isinstance(obj, dict):
        raise ValueError("建议 JSON 应为对象（槽位→参数值）")
    return obj


__all__ = [
    "DESIGN_JSON",
    "DESIGN_SUFFIX",
    "KINDS",
    "PRESETS_SUBDIR",
    "build_infographic",
    "design_dir",
    "design_json_path",
    "export_design",
    "export_file_name",
    "export_social_batch",
    "extract_points",
    "extract_radar",
    "extract_sources",
    "generate_cover_from_design",
    "list_presets",
    "load_design",
    "presets_dir",
    "render",
    "save_design",
    "save_preset",
    "suggest_params",
    "switch_spec",
    "theme_colors",
    "verify_svg",
]
