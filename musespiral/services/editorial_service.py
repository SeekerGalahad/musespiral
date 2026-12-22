"""多 Agent 对抗式编审委员会服务层（B5，L2 Service 层，零 studio 依赖）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-03-TierB2多Agent编审与多模态扇出设计-2026-12-03.md §3.2。

核心能力：
  - `run_board(article_path, material_ids=None, roles=None, persona=None, ...)`：
      Stage 0：LF 归一化 + `body_sha256` + 解析 `[@src]` + 加载绑定 `#material` + B4 `SlopReport`；
      Stage 1：`ThreadPoolExecutor(max_workers=3)` 并行派发三角色（事实核查员 / 逻辑唱反调者 /
               文风与去 AI 味编辑），工作线程严格只读不落盘；支持零 LLM 确定性降级与部分成功；
      Stage 2：主线程行号重锚（±3 行）+ 确定性去重排序 + 原子写入 `<stem>.editorial.json`；
      事件广播（严守 Q4 落盘先行）：单角色完成发布 `editorial.reviewer_done`，原子落盘后发布 `editorial.done`。
  - `load_latest(article_path)`：读取 `<stem>.editorial.json` 并附带 `body_sha256` 过期检测；
  - `resolve_annotation(article_path, annotation_id, resolution)`：更新单条批注人工裁决态并原子写盘；
  - `build_hunk_patch(article_path, annotation_ids=None)`：生成对接 Tier A3 `POST /api/article/apply`
    （`source="editorial", scope="hunks"`）的 0-based 半开 Hunk 列表。

红线：
  - 绝不 import `musespiral.studio`（遵守规则 1）；
  - 绝不覆写原文 `.md`（原文修改只能由用户显式经 Tier A3 Apply 触发）；
  - 提示词模板零模型或供应商字样（F45 方言守门合规）。
"""
from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Sequence

from ..core.content.citations import extract_citations, parse_frontmatter_sources
from ..core.content.parser import parse_article
from ..core.quality.editorial import (
    EDITORIAL_ROLES,
    EDITORIAL_SCHEMA_VERSION,
    RESOLUTIONS,
    EditorialAnnotation,
    EditorialConflictError,
    EditorialOverlapError,
    build_hunk_patch as _core_build_hunk_patch,
    compute_body_sha256,
    deduplicate_and_sort_annotations,
    deterministic_factcheck_annotations,
    normalize_lf,
    normalize_llm_annotation,
    slop_report_to_annotations,
)
from ..core.quality.slop import SlopReport, score_slop
from ..core.style.voice import load_voice_profile_from_home, resolve_persona
from ..infra.ai import AIError, ai_configured
from ..infra.ai.gateway import chat_policed
from ..infra.ai.prompts import load_override
from ..infra.events import default_bus
from ..infra.storage.filesystem import atomic_write_bytes
from ..jobs.store import now_iso as _now_iso, sanitize_error
from . import material_body, materials_service, voice_service
from .annotate_service import _read_article_text, _split_head_body

EDITORIAL_SUFFIX = ".editorial.json"

TASK_FACTCHECK = "editorial_factcheck"
TASK_LOGIC = "editorial_logic"
TASK_STYLE = "editorial_style"

_MAX_BODY_CHARS = 18000
_MAX_MATERIALS = 10
_MAX_MATERIALS_CHARS = 12000

ChatFn = Callable[..., str]

# Q5 并发边界：同一篇文章同时只允许一个运行中的编审委员会实例
_ACTIVE_LOCK = threading.Lock()
_ACTIVE_ARTICLES: set[str] = set()

# F45 方言守门：内置模板严禁出现任何模型或供应商名称
DEFAULT_FACTCHECK_PROMPT = """你是严格的事实核查编辑。请对照「已绑定参考素材」逐条核查「带行号文章正文」中的事实断言、数据、年份、引用归属与引用令牌 [@src_id]。

【带行号文章正文】
{{numbered_body}}

【已绑定参考素材】
{{materials_block}}

请严格只输出一个 JSON 数组（若无问题输出 []），不要附加任何解释或代码块围栏。每条元素格式如下：
[
  {
    "verdict": "CONTRADICTED | UNSUPPORTED | VERIFIED",
    "severity": "high | medium | low",
    "line_start": 12,
    "line_end": 12,
    "original_snippet": "正文原句的精确连续子串",
    "comment": "指出矛盾或缺少证据的具体原因",
    "evidence_refs": ["src_id#p1"],
    "suggested_replacement": "可选：若能依据素材给出精确改写则填写，否则省略或 null"
  }
]"""

DEFAULT_LOGIC_PROMPT = """你是敏锐的逻辑唱反调审稿人。请审视「文章标题与骨架」和「带行号文章正文」，找出论证跳跃、未证实前提、幸存者偏差、强因果断言与有力反例。

【文章标题与骨架】
{{outline_block}}

【带行号文章正文】
{{numbered_body}}

请严格只输出一个 JSON 数组（若无问题输出 []），不要附加任何解释或代码块围栏。每条元素格式如下：
[
  {
    "verdict": "LOGIC_GAP | COUNTER_ARG | UNPROVEN_PREMISE",
    "severity": "high | medium | low",
    "line_start": 18,
    "line_end": 19,
    "original_snippet": "正文原句的精确连续子串",
    "comment": "明确指出逻辑漏洞或反例",
    "evidence_refs": [],
    "suggested_replacement": "可选：补充限定条件或修正后的句子，否则 null"
  }
]"""

DEFAULT_STYLE_PROMPT = """你是专业的中文专栏文风与去套话编辑。请结合「作者文风档案」与「确定性检测命中」，审视「带行号文章正文」，指出 AI 腔、文风漂移与啰嗦冗余处，并给出贴合人设的精炼改写建议。

【作者文风档案】
{{voice_block}}

【确定性检测命中】
{{slop_block}}

【带行号文章正文】
{{numbered_body}}

请严格只输出一个 JSON 数组（若无问题输出 []），不要附加任何解释或代码块围栏。每条元素格式如下：
[
  {
    "verdict": "SLOP | VOICE_DRIFT | WORDY",
    "severity": "high | medium | low",
    "line_start": 8,
    "line_end": 8,
    "original_snippet": "正文原句的精确连续子串",
    "comment": "指出套话、腔调漂移或冗余问题",
    "evidence_refs": [],
    "suggested_replacement": "可选：贴合人设的直接替换句，否则 null"
  }
]"""


class EditorialCancelledError(RuntimeError):
    """编审任务被用户协作式取消。"""


def editorial_path(article_path: str | Path) -> Path:
    """编审批注旁车文件路径：`<stem>.editorial.json`（与原文同目录）。"""
    path = Path(article_path)
    return path.with_name(path.stem + EDITORIAL_SUFFIX)


_INTERNAL_ANCHOR_LINE_RE = re.compile(
    r"^\s*<!--(?:b:[A-Za-z0-9_-]+|/?ai:block\b[^>]*)-->\s*$"
)


def _format_numbered_body(body_lines: Sequence[str], max_chars: int = _MAX_BODY_CHARS) -> str:
    out: list[str] = []
    used = 0
    for idx, line in enumerate(body_lines, 1):
        # 屏蔽内部块锚点注释（保留原 1-based 行号不偏移），避免编审误报 HTML 注释残留
        display = "" if _INTERNAL_ANCHOR_LINE_RE.match(line) else line
        entry = f"{idx:04d} | {display}"
        if used + len(entry) + 1 > max_chars:
            break
        out.append(entry)
        used += len(entry) + 1
    return "\n".join(out)


def _extract_outline(title: str, body_lines: Sequence[str]) -> str:
    headings = [line.strip() for line in body_lines if re.match(r"^\s*#{1,3}\s+", line)]
    lines = [f"标题：{title or '（无标题）'}"]
    if headings:
        lines.append("章节骨架：")
        lines.extend(f"- {h}" for h in headings[:24])
    return "\n".join(lines)


def _load_bound_materials(
    bound_sources: dict[str, dict[str, Any]],
    explicit_material_ids: Sequence[str] | None,
    citation_src_ids: Sequence[str],
) -> tuple[dict[str, str], str]:
    """加载本文绑定的参考素材（≤10 篇，总预算 ≤12,000 字），返回 `(material_texts, prompt_block)`。"""
    ordered_keys: list[tuple[str, str]] = []  # (display_id, material_id)
    seen_mat: set[str] = set()

    for key, binding in bound_sources.items():
        mid = str(binding.get("material_id") or key).strip()
        if mid and mid not in seen_mat:
            seen_mat.add(mid)
            ordered_keys.append((key, mid))

    for mid in explicit_material_ids or ():
        clean = str(mid).strip()
        if clean and clean not in seen_mat:
            seen_mat.add(clean)
            ordered_keys.append((clean, clean))

    for src_id in citation_src_ids:
        clean = str(src_id).strip()
        if clean and clean not in seen_mat:
            seen_mat.add(clean)
            ordered_keys.append((clean, clean))

    material_texts: dict[str, str] = {}
    blocks: list[str] = []
    remaining = _MAX_MATERIALS_CHARS

    for display_id, mid in ordered_keys[:_MAX_MATERIALS]:
        if remaining <= 0:
            break
        text = ""
        title = display_id
        try:
            mat = materials_service.get_material(mid)
        except Exception:
            mat = None
        if isinstance(mat, dict):
            origin = mat.get("origin") if isinstance(mat.get("origin"), dict) else {}
            payload = mat.get("payload") if isinstance(mat.get("payload"), dict) else {}
            title = str(origin.get("title") or display_id).strip() or display_id
            try:
                text = material_body.material_text(mat)
            except material_body.MaterialTextError:
                text = str(payload.get("text") or payload.get("summary") or "")
        elif display_id in bound_sources:
            b = bound_sources[display_id]
            title = str(b.get("title") or display_id)
            text = str(b.get("excerpt") or "")

        text = normalize_lf(text).strip()
        if not text:
            continue
        clipped = text[:remaining]
        remaining -= len(clipped)
        material_texts[display_id] = clipped
        if mid != display_id:
            material_texts[mid] = clipped
        # 附段落锚 p1, p2...
        paras = [p.strip() for p in re.split(r"\n\s*\n", clipped) if p.strip()]
        anchored = "\n".join(f"[{display_id}#p{i}] {p}" for i, p in enumerate(paras, 1))
        blocks.append(f"### 素材 {display_id}（{title}）\n{anchored}")

    return material_texts, ("\n\n".join(blocks) if blocks else "（本文未绑定外部参考素材）")


def _extract_json_array(raw: str) -> list[dict[str, Any]]:
    """容错解析 LLM 输出的 JSON 数组（支持围栏或包裹对象）。"""
    text = (raw or "").strip()
    if not text:
        return []
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("[")
        end = text.rfind("]")
        if start == -1 or end <= start:
            return []
        try:
            parsed = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return []
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)]
    if isinstance(parsed, dict):
        items = parsed.get("annotations")
        if isinstance(items, list):
            return [item for item in items if isinstance(item, dict)]
    return []


def _render_template(task: str, default_template: str, variables: dict[str, str]) -> str:
    tpl = load_override(task) or default_template
    rendered = tpl
    for k, v in variables.items():
        rendered = rendered.replace("{{" + k + "}}", v)
    return rendered


def _format_voice_block(voice_dict: dict[str, Any], resolved_persona_id: str) -> str:
    personas = voice_dict.get("personas") if isinstance(voice_dict.get("personas"), dict) else {}
    p = personas.get(resolved_persona_id) if isinstance(personas.get(resolved_persona_id), dict) else {}
    lines = [
        f"- 生效人设：{resolved_persona_id}（{p.get('label', '')}）",
        f"- 语气：{p.get('tone', '')}",
        f"- 句长目标：{p.get('sentence_len_target', [14, 28])}",
    ]
    rules = p.get("rhetoric_rules") or []
    if rules:
        lines.append("- 修辞规则：" + "；".join(str(r) for r in rules[:6]))
    bl = voice_dict.get("blacklist") if isinstance(voice_dict.get("blacklist"), dict) else {}
    flat_bl = [w for words in bl.values() for w in (words or ())]
    if flat_bl:
        lines.append("- 禁用词：" + "、".join(str(w) for w in flat_bl[:30]))
    return "\n".join(lines)


def _format_slop_block(slop_report: SlopReport) -> str:
    if not slop_report.hits:
        return f"总分 {slop_report.score}/100（{slop_report.grade}），无明显命中。"
    lines = [f"总分 {slop_report.score}/100（{slop_report.grade}），阈值 {slop_report.threshold}："]
    for h in slop_report.hits[:20]:
        lines.append(f"- 第 {h.line_start}-{h.line_end} 行 [{h.rule_id}] {h.detail}")
    return "\n".join(lines)


def _run_fact_checker(
    *,
    body_lf: str,
    body_lines: list[str],
    numbered_body: str,
    citations: list[Any],
    bound_sources: dict[str, dict[str, Any]],
    material_texts: dict[str, str],
    materials_block: str,
    use_llm: bool,
    chat_fn: ChatFn | None,
    cancel_event: threading.Event | None,
) -> tuple[dict[str, Any], list[EditorialAnnotation]]:
    if cancel_event is not None and cancel_event.is_set():
        return {"status": "cancelled", "source": "none", "count": 0}, []

    if not use_llm:
        anns = deterministic_factcheck_annotations(body_lf, citations, bound_sources, material_texts)
        return {"status": "done", "source": "deterministic", "count": len(anns)}, anns

    prompt = _render_template(
        TASK_FACTCHECK,
        DEFAULT_FACTCHECK_PROMPT,
        {"numbered_body": numbered_body, "materials_block": materials_block},
    )
    try:
        res = chat_policed(
            [{"role": "user", "content": prompt}],
            task=TASK_FACTCHECK,
            temperature=0.1,
            cache=False,
            chat_fn=chat_fn,
        )
        raw = str(res.get("text") or "") if isinstance(res, dict) else str(res or "")
    except AIError as exc:
        return {"status": "failed", "source": "llm", "count": 0, "error": sanitize_error(str(exc))}, []

    if cancel_event is not None and cancel_event.is_set():
        return {"status": "cancelled", "source": "llm", "count": 0}, []

    anns: list[EditorialAnnotation] = []
    for item in _extract_json_array(raw):
        norm = normalize_llm_annotation(item, role="fact_checker", body_lines=body_lines)
        if norm is not None:
            anns.append(norm)
    return {"status": "done", "source": "llm", "count": len(anns)}, anns


def _run_devils_advocate(
    *,
    title: str,
    body_lines: list[str],
    numbered_body: str,
    use_llm: bool,
    chat_fn: ChatFn | None,
    cancel_event: threading.Event | None,
) -> tuple[dict[str, Any], list[EditorialAnnotation]]:
    if cancel_event is not None and cancel_event.is_set():
        return {"status": "cancelled", "source": "none", "count": 0}, []

    if not use_llm:
        return {"status": "skipped_no_ai", "source": "none", "count": 0}, []

    outline_block = _extract_outline(title, body_lines)
    prompt = _render_template(
        TASK_LOGIC,
        DEFAULT_LOGIC_PROMPT,
        {"outline_block": outline_block, "numbered_body": numbered_body},
    )
    try:
        res = chat_policed(
            [{"role": "user", "content": prompt}],
            task=TASK_LOGIC,
            temperature=0.4,
            cache=False,
            chat_fn=chat_fn,
        )
        raw = str(res.get("text") or "") if isinstance(res, dict) else str(res or "")
    except AIError as exc:
        return {"status": "failed", "source": "llm", "count": 0, "error": sanitize_error(str(exc))}, []

    if cancel_event is not None and cancel_event.is_set():
        return {"status": "cancelled", "source": "llm", "count": 0}, []

    anns: list[EditorialAnnotation] = []
    for item in _extract_json_array(raw):
        norm = normalize_llm_annotation(item, role="devils_advocate", body_lines=body_lines)
        if norm is not None:
            anns.append(norm)
    return {"status": "done", "source": "llm", "count": len(anns)}, anns


def _run_style_editor(
    *,
    body_lines: list[str],
    numbered_body: str,
    voice_dict: dict[str, Any],
    resolved_persona_id: str,
    slop_report: SlopReport,
    use_llm: bool,
    chat_fn: ChatFn | None,
    cancel_event: threading.Event | None,
) -> tuple[dict[str, Any], list[EditorialAnnotation]]:
    if cancel_event is not None and cancel_event.is_set():
        return {"status": "cancelled", "source": "none", "count": 0}, []

    det_anns = slop_report_to_annotations(slop_report, body_lines)
    if not use_llm:
        return {"status": "done", "source": "deterministic", "count": len(det_anns)}, det_anns

    prompt = _render_template(
        TASK_STYLE,
        DEFAULT_STYLE_PROMPT,
        {
            "voice_block": _format_voice_block(voice_dict, resolved_persona_id),
            "slop_block": _format_slop_block(slop_report),
            "numbered_body": numbered_body,
        },
    )
    try:
        res = chat_policed(
            [{"role": "user", "content": prompt}],
            task=TASK_STYLE,
            temperature=0.3,
            cache=False,
            chat_fn=chat_fn,
        )
        raw = str(res.get("text") or "") if isinstance(res, dict) else str(res or "")
    except AIError as exc:
        return {
            "status": "failed",
            "source": "deterministic",
            "count": len(det_anns),
            "error": sanitize_error(str(exc)),
        }, det_anns

    if cancel_event is not None and cancel_event.is_set():
        return {"status": "cancelled", "source": "hybrid", "count": 0}, []

    llm_anns: list[EditorialAnnotation] = []
    for item in _extract_json_array(raw):
        norm = normalize_llm_annotation(item, role="style_editor", body_lines=body_lines)
        if norm is not None:
            llm_anns.append(norm)
    merged = llm_anns + det_anns
    return {"status": "done", "source": "hybrid", "count": len(merged)}, merged


def run_board(
    article_path: str | Path,
    material_ids: Sequence[str] | None = None,
    roles: Sequence[str] | None = None,
    persona: str | None = None,
    *,
    cancel_event: threading.Event | None = None,
    job_id: str | None = None,
    chat_fn: ChatFn | None = None,
    home_dir: Path | None = None,
    article_rel: str | None = None,
) -> dict[str, Any]:
    """运行三角色并行对抗式编审委员会，原子落盘 `<stem>.editorial.json` 并广播 SSE 事件。

    供 Studio Job 与 Tier B3 MCP 共用，返回值完全 JSON 可序列化，零 `studio.*` 依赖。
    """
    path = Path(article_path)
    if not path.is_file():
        raise FileNotFoundError(f"文章不存在: {path}")

    active_roles: list[str]
    if roles is None:
        active_roles = list(EDITORIAL_ROLES)
    else:
        active_roles = []
        for r in roles:
            if r not in EDITORIAL_ROLES:
                raise ValueError(f"不支持的编审角色: {r!r}（可选: {'/'.join(EDITORIAL_ROLES)}）")
            if r not in active_roles:
                active_roles.append(r)
        if not active_roles:
            raise ValueError("roles 不能为空")

    lock_key = str(path.resolve())
    with _ACTIVE_LOCK:
        if lock_key in _ACTIVE_ARTICLES:
            raise EditorialConflictError("该文章正在编审中，请等待当前任务完成")
        _ACTIVE_ARTICLES.add(lock_key)

    try:
        # ── Stage 0：准备上下文（纯只读）──
        raw_text = _read_article_text(path)
        _, raw_body = _split_head_body(raw_text)
        body_lf = normalize_lf(raw_body)
        body_lines = body_lf.splitlines()
        body_sha = compute_body_sha256(raw_body)

        parsed = parse_article(path)
        title = str(parsed.metadata.get("title") or path.stem)
        fm_persona = str(parsed.metadata.get("voice_persona") or "").strip() or None
        effective_persona_req = fm_persona or persona

        voice_dict = voice_service.load_voice_profile(effective_persona_req, home_dir=home_dir)
        voice_profile, _, _ = load_voice_profile_from_home(home_dir)
        resolved_persona = resolve_persona(voice_profile, effective_persona_req)
        slop_report = score_slop(body_lf, voice_profile, persona=resolved_persona.id)

        bound_sources = parse_frontmatter_sources(parsed.metadata)
        citations = extract_citations(body_lf, skip_frontmatter=False)
        material_texts, materials_block = _load_bound_materials(
            bound_sources,
            material_ids,
            [c.src_id for c in citations],
        )

        numbered_body = _format_numbered_body(body_lines)
        use_llm = (chat_fn is not None) or ai_configured()
        article_label = article_rel or path.name

        if cancel_event is not None and cancel_event.is_set():
            raise EditorialCancelledError("编审任务已取消")

        # ── Stage 1：三角色并行派发（严格只读，零写盘）──
        role_status: dict[str, dict[str, Any]] = {}
        collected: list[EditorialAnnotation] = []
        bus = default_bus()

        with ThreadPoolExecutor(max_workers=min(3, len(active_roles))) as pool:
            future_map = {}
            for role in active_roles:
                if role == "fact_checker":
                    fut = pool.submit(
                        _run_fact_checker,
                        body_lf=body_lf,
                        body_lines=body_lines,
                        numbered_body=numbered_body,
                        citations=citations,
                        bound_sources=bound_sources,
                        material_texts=material_texts,
                        materials_block=materials_block,
                        use_llm=use_llm,
                        chat_fn=chat_fn,
                        cancel_event=cancel_event,
                    )
                elif role == "devils_advocate":
                    fut = pool.submit(
                        _run_devils_advocate,
                        title=title,
                        body_lines=body_lines,
                        numbered_body=numbered_body,
                        use_llm=use_llm,
                        chat_fn=chat_fn,
                        cancel_event=cancel_event,
                    )
                else:
                    fut = pool.submit(
                        _run_style_editor,
                        body_lines=body_lines,
                        numbered_body=numbered_body,
                        voice_dict=voice_dict,
                        resolved_persona_id=resolved_persona.id,
                        slop_report=slop_report,
                        use_llm=use_llm,
                        chat_fn=chat_fn,
                        cancel_event=cancel_event,
                    )
                future_map[fut] = role

            for fut in as_completed(future_map):
                role = future_map[fut]
                try:
                    status_info, anns = fut.result()
                except Exception as exc:
                    status_info = {
                        "status": "failed",
                        "source": "llm" if use_llm else "deterministic",
                        "count": 0,
                        "error": sanitize_error(str(exc)),
                    }
                    anns = []
                role_status[role] = status_info
                collected.extend(anns)
                bus.publish(
                    "editorial.reviewer_done",
                    {
                        "job_id": job_id,
                        "article": article_label,
                        "role": role,
                        "status": status_info.get("status", "done"),
                        "count": int(status_info.get("count", 0)),
                    },
                )

        if cancel_event is not None and cancel_event.is_set():
            raise EditorialCancelledError("编审任务已取消")

        # ── Stage 2：主线程归并去重排序 + 原子落盘 + 落盘后广播 editorial.done ──
        final_anns = deduplicate_and_sort_annotations(collected)
        ordered_role_status = {r: role_status[r] for r in active_roles if r in role_status}

        payload: dict[str, Any] = {
            "schema_version": EDITORIAL_SCHEMA_VERSION,
            "article": article_label,
            "body_sha256": body_sha,
            "created_at": _now_iso(),
            "persona": resolved_persona.id,
            "slop_score": slop_report.score,
            "role_status": ordered_role_status,
            "annotations": [a.to_dict() for a in final_anns],
        }

        ed_file = editorial_path(path)
        atomic_write_bytes(
            ed_file,
            (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )

        # Q4 铁律：必须在原子落盘完成后再发布 editorial.done
        bus.publish(
            "editorial.done",
            {
                "job_id": job_id,
                "article": article_label,
                "body_sha256": body_sha,
                "slop_score": slop_report.score,
                "annotation_count": len(final_anns),
                "role_status": ordered_role_status,
            },
        )
        return payload
    finally:
        with _ACTIVE_LOCK:
            _ACTIVE_ARTICLES.discard(lock_key)


def load_latest(article_path: str | Path) -> dict[str, Any]:
    """读取 `<stem>.editorial.json` 最新编审结果，并比对当前正文 `body_sha256` 判断是否过期。"""
    path = Path(article_path)
    if not path.is_file():
        raise FileNotFoundError(f"文章不存在: {path}")
    _, raw_body = _split_head_body(_read_article_text(path))
    current_sha = compute_body_sha256(raw_body)

    ed_file = editorial_path(path)
    if not ed_file.is_file():
        return {
            "ok": True,
            "exists": False,
            "stale": False,
            "current_body_sha256": current_sha,
            "editorial": None,
        }
    try:
        data = json.loads(ed_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"编审批注文件损坏: {ed_file.name}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"编审批注文件格式非法: {ed_file.name}")

    saved_sha = str(data.get("body_sha256") or "")
    return {
        "ok": True,
        "exists": True,
        "stale": saved_sha.lower() != current_sha.lower(),
        "current_body_sha256": current_sha,
        "editorial": data,
    }


def resolve_annotation(
    article_path: str | Path,
    annotation_id: str,
    resolution: str,
) -> dict[str, Any]:
    """更新单条编审批注的人工裁决状态（`pending` / `accepted` / `rejected` / `dismissed`）并原子落盘。"""
    if resolution not in RESOLUTIONS:
        raise ValueError(f"resolution 必须是 {'|'.join(RESOLUTIONS)} 之一: {resolution!r}")
    if not isinstance(annotation_id, str) or not annotation_id.strip():
        raise ValueError("annotation_id 不能为空")

    ed_file = editorial_path(article_path)
    if not ed_file.is_file():
        raise FileNotFoundError(f"尚无编审批注文件: {ed_file.name}")

    data = json.loads(ed_file.read_text(encoding="utf-8"))
    annotations = data.get("annotations")
    if not isinstance(annotations, list):
        raise ValueError("编审批注文件缺少 annotations 数组")

    updated: dict[str, Any] | None = None
    for item in annotations:
        if isinstance(item, dict) and str(item.get("id") or "") == annotation_id:
            item["resolution"] = resolution
            updated = dict(item)
            break
    if updated is None:
        raise ValueError(f"批注不存在: {annotation_id}")

    atomic_write_bytes(
        ed_file,
        (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )
    return {"ok": True, "annotation": updated}


def build_hunk_patch(
    article_path: str | Path,
    annotation_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """基于 `<stem>.editorial.json` 与当前正文构造 Tier A3 Per-Hunk Apply 载荷。"""
    path = Path(article_path)
    if not path.is_file():
        raise FileNotFoundError(f"文章不存在: {path}")
    ed_file = editorial_path(path)
    if not ed_file.is_file():
        raise FileNotFoundError(f"尚无编审批注文件: {ed_file.name}")

    _, raw_body = _split_head_body(_read_article_text(path))
    current_sha = compute_body_sha256(raw_body)
    data = json.loads(ed_file.read_text(encoding="utf-8"))
    saved_sha = str(data.get("body_sha256") or "")
    raw_anns = data.get("annotations") if isinstance(data.get("annotations"), list) else []

    hunks = _core_build_hunk_patch(
        raw_anns,
        current_body_sha256=current_sha,
        editorial_body_sha256=saved_sha,
        annotation_ids=annotation_ids,
    )
    return {
        "ok": True,
        "source": "editorial",
        "scope": "hunks",
        "base_sha256": current_sha,
        "hunks": hunks,
    }


__all__ = [
    "EDITORIAL_SUFFIX",
    "EditorialCancelledError",
    "EditorialConflictError",
    "EditorialOverlapError",
    "TASK_FACTCHECK",
    "TASK_LOGIC",
    "TASK_STYLE",
    "build_hunk_patch",
    "editorial_path",
    "load_latest",
    "resolve_annotation",
    "run_board",
]
