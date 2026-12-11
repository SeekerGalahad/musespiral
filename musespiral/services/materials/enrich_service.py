"""素材预加工服务（P1-2，L3）：候选 sidecar 落盘 + 批次编排，严守 HITL 隔离。

候选真源 = ``<home>/materials/enrich/<material_id>.json``（原子写）；本模块
**绝不写 materials.jsonl**、绝不改 triage。人工采纳标签唯一路径＝既有
POST /api/materials/triage（前端完成）。AI 唯一出口 = gateway.chat_policed
（task=material_enrich；TASKS 扩键归收口单元——未注册时 gateway 回退
default 档案，链路不因本切片未收口而中断）。

批次：limit 钳 [1,50]；sidecar 哈希一致 → skipped_cached 零 LLM；空文本
→ skipped_empty；单条失败隔离；循环前查 runner.is_cancelled 协作式取消
（保留已完成）；BudgetExceeded 立即终止；AIError 提前返回已完成计数。
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Sequence

from ... import config
from ...core.materials.enrich import build_enrich_input, normalize_enrich_output
from ...infra.ai.gateway import BudgetExceeded, chat_policed
from ...infra.ai.profiles import AIError
from ...infra.storage.filesystem import atomic_write_bytes
from ...jobs.store import now_iso as _now_iso
from .crud import MATERIALS_DIR, get_material, list_materials

TASK_ENRICH = "material_enrich"
JOB_KIND = "material_enrich"
MAX_BATCH_LIMIT = 50
DEFAULT_BATCH_LIMIT = 20
MAX_READ_BATCH = 100
ENRICH_DIRNAME = "enrich"

_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
# LLM 围栏响应解析（```json / ```yaml）——L2 core 白名单禁 json，解析归本层
# （先例：services/media_prompt_copilot.py:218 同职责 JSON 抽取）。
_FENCE_RE = re.compile(r"```(?:json|yaml)?\s*(.*?)\s*```", re.DOTALL)


def _extract_json(raw: str) -> Any:
    text = str(raw or "").strip()
    m = _FENCE_RE.search(text)
    if m:
        text = m.group(1).strip()
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        lo, hi = text.find("{"), text.rfind("}")
        if lo < 0 or hi <= lo:
            raise ValueError("预加工输出无法解析为 JSON 对象") from None
        try:
            return json.loads(text[lo : hi + 1])
        except json.JSONDecodeError:
            raise ValueError("预加工输出无法解析为 JSON 对象") from None


def parse_enrich_output(raw: str) -> dict[str, Any]:
    """AI 原始响应（可包裹围栏/散文）→ 归一化候选；解析失败或非对象抛 ValueError。

    抽取 JSON 对象后交 L2 `core.materials.enrich.normalize_enrich_output`
    做校验/截断/标签规范化（core 零 I/O、零 json）。
    """
    return normalize_enrich_output(_extract_json(raw))

DEFAULT_ENRICH_PROMPT = (
    "你是素材整理助手。阅读下面的素材，给出预加工候选（仅供人工采纳参考）。\n"
    "只输出一个 JSON 对象（可包裹在 ```json 代码围栏中），字段：\n"
    '- "ai_summary"：120 字以内的一句话摘要（非空）；\n'
    '- "suggested_tags"：最多 5 个建议标签（短词，优先复用素材已有主题词）；\n'
    '- "key_points"：最多 3 条关键要点（每条 80 字以内）。\n\n'
    "【素材】\n{{body}}\n"
)


def is_safe_material_id(material_id: str) -> bool:
    """落盘 id 安全校验：白名单字符且不含路径穿越形态。"""
    return bool(
        isinstance(material_id, str)
        and _ID_RE.match(material_id)
        and ".." not in material_id
        and "/" not in material_id
        and "\\" not in material_id
    )


def enrich_sidecar_path(material_id: str, *, home_dir: Path | None = None) -> Path:
    base = Path(home_dir) if home_dir is not None else config.home_dir()
    return base / MATERIALS_DIR / ENRICH_DIRNAME / f"{material_id}.json"


def _read_sidecar(material_id: str, home_dir: Path | None) -> dict[str, Any] | None:
    path = enrich_sidecar_path(material_id, home_dir=home_dir)
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def read_enrichment(material_id: str, *, home_dir: Path | None = None) -> dict[str, Any] | None:
    """宽容读 sidecar：非法 id / 缺文件 / 坏 JSON 一律 None（读面零报错）。"""
    if not is_safe_material_id(material_id):
        return None
    return _read_sidecar(material_id, home_dir)


def read_enrichments_batch(
    ids: Sequence[str], *, home_dir: Path | None = None
) -> dict[str, dict[str, Any]]:
    """批量轻读（上限 100 个 id），仅返回已存在条目。"""
    out: dict[str, dict[str, Any]] = {}
    for mid in list(ids)[:MAX_READ_BATCH]:
        if not isinstance(mid, str):
            continue
        item = read_enrichment(mid, home_dir=home_dir)
        if item is not None:
            out[mid] = item
    return out


def _resolve_targets(
    ids: list[str] | None, *, unprocessed_only: bool, limit: int, home_dir: Path | None
) -> list[dict[str, Any]]:
    if ids:
        targets = []
        for mid in ids[:MAX_BATCH_LIMIT * 4]:
            if not isinstance(mid, str) or not is_safe_material_id(mid):
                continue
            row = get_material(mid)  # config.home_dir() 真源（MUSESPIRAL_HOME 隔离同 compact 判例）
            if row is not None:
                targets.append(row)
        return targets[:limit]
    rows = list_materials()
    if unprocessed_only:
        rows = [r for r in rows if read_enrichment(str(r.get("id") or ""), home_dir=home_dir) is None]
    return rows[:limit]


def enrich_materials(
    ids: list[str] | None = None,
    *,
    unprocessed_only: bool = True,
    limit: int = DEFAULT_BATCH_LIMIT,
    home_dir: Path | None = None,
    chat_fn: Any = None,
    runner: Any = None,
    job_id: str | None = None,
) -> dict[str, Any]:
    """批次预加工：逐条 取消检查→输入提取→缓存跳过→chat_policed→解析→原子落 sidecar。

    返回 {ok, processed, skipped_cached, skipped_empty, failed, cancelled,
    items:[id...], errors:{id: msg}}。单条失败隔离；BudgetExceeded 终止整批
    （已完成保留）；AIError 记录后提前返回。**绝不写 materials.jsonl**。
    """
    from ...infra.ai.prompts import load_override  # 函数体内导入（同 feedback 判例）

    lim = max(1, min(MAX_BATCH_LIMIT, int(limit) if isinstance(limit, int) else DEFAULT_BATCH_LIMIT))
    targets = _resolve_targets(ids, unprocessed_only=unprocessed_only, limit=lim, home_dir=home_dir)
    template = load_override(TASK_ENRICH) or DEFAULT_ENRICH_PROMPT
    result: dict[str, Any] = {
        "ok": True, "processed": 0, "skipped_cached": 0, "skipped_empty": 0,
        "failed": 0, "cancelled": False, "items": [], "errors": {},
    }
    for row in targets:
        if runner is not None and job_id and runner.is_cancelled(job_id):
            result["cancelled"] = True
            break
        mid = str(row.get("id") or "")
        text = build_enrich_input(row)
        if not text:
            result["skipped_empty"] += 1
            continue
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        cached = read_enrichment(mid, home_dir=home_dir)
        if cached is not None and cached.get("source_text_hash") == digest:
            result["skipped_cached"] += 1
            continue
        prompt = template.replace("{{body}}", text)
        try:
            res = chat_policed(
                [{"role": "user", "content": prompt}],
                task=TASK_ENRICH, temperature=0.2, cache=True, chat_fn=chat_fn,
            )
            parsed = parse_enrich_output(str(res.get("text") or ""))
        except BudgetExceeded as exc:
            result["errors"][mid] = str(exc)
            result["failed"] += 1
            result["budget_exceeded"] = True
            break
        except AIError as exc:
            result["errors"][mid] = str(exc)
            result["failed"] += 1
            result["ai_error"] = True
            break
        except ValueError as exc:
            result["errors"][mid] = str(exc)
            result["failed"] += 1
            continue
        sidecar = {
            "material_id": mid, "source_text_hash": digest,
            "ai_summary": parsed["ai_summary"], "suggested_tags": parsed["suggested_tags"],
            "key_points": parsed["key_points"], "enriched_at": _now_iso(),
        }
        path = enrich_sidecar_path(mid, home_dir=home_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(path, (json.dumps(sidecar, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        result["processed"] += 1
        result["items"].append(mid)
    return result
