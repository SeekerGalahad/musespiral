"""文章素材绑定（Research Bundle）规范化与有界语境装配（Wave B-2 B2-S1，L2 纯层）。

正典：《musespiral-WaveB2-专栏与深度长文工作台-详细设计-2026-12-07》§3.1.1：
`SourceBinding` / `normalize_source_binding` / `merge_frontmatter_sources` /
`project_compose_sources` / `format_bundle_context`。红线：仅 import 标准库，
零写盘、零 services/infra——纯函数，任意层可安全复用。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

MAX_SOURCES_PER_ARTICLE = 50
MAX_BUNDLE_CONTEXT_CHARS = 1500
MAX_EXCERPT_CHARS = 180

_KIND_MATERIAL = "material"
_KIND_ARTICLE = "article"
_MATERIAL_URI = "material://"
_BUNDLE_HEADER = "【绑定素材参考】（正文用 [@id] 标注来源；改写时据实引用，不编造）"


@dataclass(frozen=True)
class SourceBinding:
    """一条素材绑定（frontmatter `sources` 的类型化形态）。"""

    id: str                    # 短引用键，如 "src_01" 或 material_id
    material_id: str           # 素材库 ID（外链手工源为空串）
    title: str                 # 标题
    url: str = ""              # 原始 URL / URI
    kind: str = _KIND_MATERIAL  # text | clip | image | video | book | article | material
    excerpt: str = ""          # 最多 180 字摘录

    def to_dict(self) -> dict[str, Any]:
        """frontmatter 落盘形态（空的可选键不落，避免把空串写给解析侧）。"""
        out = {"id": self.id, "material_id": self.material_id, "kind": self.kind}
        out.update({k: v for k in ("title", "url", "excerpt") if (v := getattr(self, k))})
        return out


def _clean(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def normalize_source_binding(raw: Mapping[str, Any], *, fallback_id: str = "") -> SourceBinding:
    """将任意 mapping 规范化为 SourceBinding；缺失 id 且无 fallback_id 抛 ValueError。"""
    if not isinstance(raw, Mapping):
        raise ValueError("sources 条目必须是对象（mapping）")
    material_id = _clean(raw.get("material_id"))
    sid = _clean(raw.get("id")) or material_id or _clean(fallback_id)
    if not sid:
        raise ValueError("sources 条目缺少 id，且未提供 fallback_id")
    return SourceBinding(
        id=sid,
        material_id=material_id,
        title=_clean(raw.get("title")) or sid,
        url=_clean(raw.get("url")),
        kind=_clean(raw.get("kind")) or _KIND_MATERIAL,
        excerpt=_clean(raw.get("excerpt"))[:MAX_EXCERPT_CHARS],
    )


def _entry_key(entry: Mapping[str, Any]) -> str:
    """去重键：material_id 优先、id 次之（设计 §3.1.1 合并口径）。"""
    return _clean(entry.get("material_id")) or _clean(entry.get("id"))


def _existing_entry(raw: Any) -> dict[str, Any] | None:
    """既有条目宽容归一（str 简写 → {id}；mapping 原样保留用户字段）。"""
    if isinstance(raw, str):
        return {"id": k, "material_id": k, "kind": _KIND_MATERIAL} if (k := raw.strip()) else None
    return dict(raw) if isinstance(raw, Mapping) else None


def merge_frontmatter_sources(
    existing: Sequence[Mapping[str, Any]] | None,
    incoming: Sequence[SourceBinding],
    *,
    max_items: int = MAX_SOURCES_PER_ARTICLE,
) -> list[dict[str, Any]]:
    """按 material_id 优先、id 次之去重合并，保留既有顺序并追加新条目；超上限抛 ValueError。"""
    merged: list[dict[str, Any]] = []
    keys: set[str] = set()
    for raw in existing or []:
        entry = _existing_entry(raw)
        if entry is not None:
            merged.append(entry)
            keys.add(_entry_key(entry))
    for binding in incoming:
        entry = binding.to_dict()
        key = _entry_key(entry)
        if key in keys:
            continue  # 已绑定：既有顺序与既有值优先，不重排不覆盖
        merged.append(entry)
        keys.add(key)
    if len(merged) > max_items:
        raise ValueError(
            f"绑定素材超上限：{len(merged)} 条 > {max_items} 条（先解绑不再引用的素材）"
        )
    return merged


def _file_title(path: str) -> str:
    name = path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    return name[:-3] if name.lower().endswith(".md") else name


def project_compose_sources(
    session_sources: Sequence[Mapping[str, Any]],
) -> list[SourceBinding]:
    """将 compose session.json 的 sources 列表投影为 frontmatter.sources 标准条目。

    素材库直引条（material_id 非空，或 path 是 `material://<id>` 虚拟定位符——
    存量 session.json 的两种形态）以素材 id 作引用键、标题留空，解析侧
    （citation_service）回退素材库真值取标题；文件素材以 `src_NN` 作引用键
    （`[@src_id]` 令牌只允许 [A-Za-z0-9_.-]，中文文件名不能直接当键）。
    """
    out: list[SourceBinding] = []
    seen: set[str] = set()
    for raw in session_sources or []:
        if not isinstance(raw, Mapping):
            continue
        material_id = _clean(raw.get("material_id"))
        path = _clean(raw.get("path"))
        if not material_id and path.startswith(_MATERIAL_URI):
            material_id = path[len(_MATERIAL_URI):].strip()
        if material_id:
            binding = SourceBinding(id=material_id, material_id=material_id, title="")
        elif path:  # 序号按已进入 out 的文件素材计（重复 path 不占号）
            seq = 1 + sum(1 for b in out if b.kind == _KIND_ARTICLE)
            binding = SourceBinding(f"src_{seq:02d}", "", _file_title(path), kind=_KIND_ARTICLE)
        else:
            continue
        if binding.id in seen:
            continue
        seen.add(binding.id)
        out.append(binding)
    return out


def format_bundle_context(
    bindings: Sequence[SourceBinding],
    *,
    max_chars: int = MAX_BUNDLE_CONTEXT_CHARS,
) -> str:
    """将绑定素材装配为有界纯文本参考块（≤ max_chars，零模型方言）。"""
    lines: list[str] = []
    for b in bindings:
        head = f"- [@{b.id}] {b.title or b.material_id or b.id}"
        if b.url:
            head += f"（{b.url}）"
        if b.excerpt:
            head += f"：{b.excerpt}"
        lines.append(head)
    if not lines:
        return ""
    text = "\n".join([_BUNDLE_HEADER, *lines])
    if len(text) <= max_chars:
        return text
    kept, used = [_BUNDLE_HEADER], len(_BUNDLE_HEADER)
    for line in lines:
        if used + len(line) + 1 <= max_chars:
            kept.append(line)
            used += len(line) + 1
            continue
        kept.append(line[: max_chars - used - 2] + "…")  # 收尾裁半行 + 省略号
        break
    return "\n".join(kept)


__all__ = [
    "MAX_BUNDLE_CONTEXT_CHARS",
    "MAX_EXCERPT_CHARS",
    "MAX_SOURCES_PER_ARTICLE",
    "SourceBinding",
    "format_bundle_context",
    "merge_frontmatter_sources",
    "normalize_source_binding",
    "project_compose_sources",
]
