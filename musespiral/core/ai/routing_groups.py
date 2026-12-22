"""任务路由四场景分组与预设方案（Studio 2.0 Phase 1 正典 §2.3/§4.1）——L2 纯函数。

完备性不变量（单测锁死）：四组互不相交、并集恒等于传入的全量任务表；未显式列举
的新任务键按确定性规则落入兜底组 writing_core，扩 TASKS 不必同步改本表。

「档案是否本机」不在此判定：core 不碰 base_url/网络，调用方（infra 层
is_local_endpoint）把结论以 `is_local` 标进 profiles，本模块只读该布尔。
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

# 分组表（§2.3 冻结形状；顺序即 UI 展示顺序）：(id, label, desc, tasks)
_GROUP_TABLE: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    (
        "writing_core", "主笔写作与深度审改", "文章起草、章节扩写、批注改写、文风蒸馏与三角色编审",
        ("compose", "rewrite", "adapt", "annotate_rewrite", "fiction_beats",
         "fiction_expand", "editorial_factcheck", "editorial_logic",
         "editorial_style", "voice_distill", "plugin_article_writer",
         "podcast_script"),
    ),
    (
        "bulk_extract", "大批量提取与拆书扫描",
        "单章事实抽取、RAPTOR 聚合、素材提炼与标签建议（推荐本机免费端点）",
        ("digest", "check_facts", "refine", "agent_extract", "tag_suggest",
         "chapter_digest", "material_distill", "plugin_key_segment",
         "plugin_refine_segment", "fiction_extract", "fiction_pov_audit",
         "fiction_speaker", "fiction_deconstruct_map", "fiction_deconstruct_arc",
         "feedback_cluster", "feedback_distill", "material_enrich", "evidence_extract",
         "bible_extract_ledger"),
    ),
    (
        "fast_assist", "轻快行内辅助", "行内续写、标题候选、短句微调、提示词助手与滚动摘要",
        ("title", "discover_suggest", "visual_suggest", "editor_expand",
         "editor_summarize", "editor_rewrite", "editor_continue", "editor_qa",
         "rolling_summary", "ghost_write", "novel_summary", "prompt_compose",
         "prompt_refine", "xhs_deck_outline"),
    ),
    (
        "analysis_reduce", "跨源综合与全局汇总",
        "拆书终盘汇总、全书综述、多源综合、分镜拆解与归因简报（推荐高推理档案）",
        ("agent_synthesize", "book_digest", "fiction_storyboard",
         "fiction_deconstruct_reduce", "attribution_brief",
         "bible_resolve_global", "bible_synthesize_axis"),
    ),
)

ROUTING_GROUPS: tuple[dict[str, Any], ...] = tuple(
    {"id": gid, "label": label, "desc": desc, "tasks": tasks}
    for gid, label, desc, tasks in _GROUP_TABLE
)

# 兜底组：未显式列举的任务键一律落此（扩 TASKS 不漏配的确定性规则）
FALLBACK_GROUP_ID = "writing_core"

# 预设方案（§三 Q3：前端先弹变更预览，确认后才 set_routes_batch 落盘）。
# targets 值 = 算力侧："local"=本机回环档案（免费），"cloud"=其余已配置档案。
PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "local_hybrid",
        "label": "本地免费 + 云端主笔",
        "desc": "大批量提取与轻快辅助走本机免费端点，主笔写作与汇总走主笔档案",
        "targets": {"writing_core": "cloud", "analysis_reduce": "cloud",
                    "bulk_extract": "local", "fast_assist": "local"},
    },
    {
        "id": "cloud_quality",
        "label": "全部走主笔档案",
        "desc": "全部任务统一走主笔档案（质量优先，调用成本最高）",
        "targets": {gid: "cloud" for gid, _l, _d, _t in _GROUP_TABLE},
    },
)


def _representative(names: Sequence[str]) -> str | None:
    """组内生效档案代表值：众数，同票取先出现者（确定性，不看 dict 序）。"""
    counts: dict[str, int] = {}
    best: str | None = None
    best_n = 0
    for name in names:
        counts[name] = counts.get(name, 0) + 1
        if counts[name] > best_n:
            best, best_n = name, counts[name]
    return best


def _buckets(all_tasks: Iterable[str]) -> dict[str, list[str]]:
    """全量任务 → 组 id → 任务清单（未列举键按原序追加进兜底组）。"""
    tasks = list(dict.fromkeys(all_tasks))  # 去重保序
    present = set(tasks)
    out = {
        gid: [t for t in group_tasks if t in present]
        for gid, _label, _desc, group_tasks in _GROUP_TABLE
    }
    listed = {t for bucket in out.values() for t in bucket}
    out[FALLBACK_GROUP_ID].extend(t for t in tasks if t not in listed)
    return out


def group_tasks_for_ui(
    all_tasks: Iterable[str],
    routing: Mapping[str, str] | None = None,
    default_profile: str | None = None,
) -> list[dict[str, Any]]:
    """全量任务 → 4 组 UI 模型（§2.3 `routing_groups`）。

    current_profile = 组内生效档案众数（routing[task] → default_profile）；
    mixed = 组内生效档案不止一个（前端据此提示「混合」）。
    """
    buckets = _buckets(all_tasks)
    route_map = routing or {}
    out: list[dict[str, Any]] = []
    for group in ROUTING_GROUPS:
        gid = str(group["id"])
        routed = [str(route_map.get(t) or default_profile or "") for t in buckets[gid]]
        effective = [name for name in routed if name]
        out.append({**group, "tasks": buckets[gid],
                    "current_profile": _representative(effective),
                    "mixed": len(set(effective)) > 1})
    return out


def _pick(
    profiles: Mapping[str, Mapping[str, Any]], *, local: bool,
    default_profile: str | None,
) -> str | None:
    """按算力侧挑档案：默认档案命中该侧则用它，否则取字典序最小者（确定性）。"""
    pool = sorted(
        name for name, prof in profiles.items() if bool(prof.get("is_local")) is local
    )
    if default_profile in pool:
        return default_profile
    return pool[0] if pool else None


def build_preset_routes(
    preset_id: str,
    all_tasks: Iterable[str],
    profiles: Mapping[str, Mapping[str, Any]],
    default_profile: str | None = None,
) -> dict[str, str]:
    """预设方案 → 全任务路由表（set_routes_batch 落盘前的预览数据）。

    profiles 须已由调用方标注 `is_local`（缺标注视作非本机）。任一侧无可用档案
    时抛 ValueError 可读说明——预设静默退化成「全走默认档案」等于骗用户。
    """
    preset = next((p for p in PRESETS if p["id"] == preset_id), None)
    if preset is None:
        raise ValueError(
            f"未知预设: {preset_id}（可用: {'/'.join(p['id'] for p in PRESETS)}）"
        )
    chosen = {side: _pick(profiles, local=side == "local",
                          default_profile=default_profile)
              for side in ("local", "cloud")}
    targets: Mapping[str, str] = preset["targets"]
    if any(chosen[side] is None for side in targets.values()):
        label = "本机回环端点档案" if chosen["local"] is None else "主笔档案"
        raise ValueError(f"预设需要至少一个{label}（当前无该侧可用档案）")
    routes: dict[str, str] = {}
    for gid, tasks in _buckets(all_tasks).items():
        side = targets.get(gid) or targets[FALLBACK_GROUP_ID]
        routes.update({t: str(chosen[side]) for t in tasks})
    return routes
