"""拆镜：已定稿章正文 → 叙事分镜表（Tier C C5，job `fiction_storyboard`）。

**零图像费用**：本服务只做纯文本 LLM 拆镜，不触碰任何图像传输层
（验收 #4：图像传输桩调用数为 0）。产物写 `derive/<node_id>/storyboard.json`
（已有表时写新版本 `storyboard.<version>.json`，不覆盖手工修改过的表）。

裁决 ③-1：只吃**定稿章**（locked）；重开即 stale，永不自动重生成——本服务
在开始与落盘前两处校验章仍 locked 且 `source_sha256` 未变。

裁决 ③-2：先出表后花钱——拆镜是纯文本调用；关键帧是计费调用（在
`keyframe_service` 的 dry_run → confirm 闸后）。

`keyframe_prompt` 与 `ref` 由本服务用 `core/fiction/drama_board` 的确定性编译
补齐（**不入 LLM 输出**，03 §1.2）。
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Mapping

import yaml

from ...core.fiction.drama_board import (
    Board,
    BoardCharacter,
    BoardLocation,
    CodexSnapshot,
    board_from_data,
    board_to_data,
    compile_keyframe_prompt,
    pick_reference,
    validate_board,
)
from ...core.fiction.scenes import scene_present
from ...infra.ai import gateway
from ...infra.storage.tree_fs import BookFs
from ...jobs.runner import JobFailure
from ..book.store import BookNotFoundError, load_book, load_node
from . import derive_gate
from .codex_service import load_cards
__all__ = [
    "JOB_KIND",
    "TASK",
    "StoryboardError",
    "build_storyboard_now",
    "load_manifest",
    "load_storyboard",
    "manifest_rel",
    "save_storyboard",
    "storyboard_rel",
    "submit_storyboard",
]

JOB_KIND = "fiction_storyboard"
TASK = "fiction_storyboard"
DERIVE_DIR = "derive"
_RAW_CAP = 20_000
DEFAULT_TEMPERATURE = 0.6
RETRY_TEMPERATURE = 0.3


class StoryboardError(ValueError):
    """拆镜请求不合法（表现层 400）。"""


def storyboard_rel(node_id: str, version: int | None = None) -> str:
    """分镜表相对路径（version=None → 当前版 `storyboard.json`）。"""
    if version is None:
        return f"{DERIVE_DIR}/{node_id}/storyboard.json"
    return f"{DERIVE_DIR}/{node_id}/storyboard.{version}.json"


def manifest_rel(node_id: str) -> str:
    return f"{DERIVE_DIR}/{node_id}/manifest.json"


# ---- 提示词（组装点在 DIALECT_SCAN_FILES；零模型/供应商方言）----


_PROMPT_TEMPLATE = """[任务]
把下面这一章**已定稿**的小说正文拆成叙事镜头表。只输出一个 ```yaml 代码围栏，
围栏内严格遵循[输出格式]，不要输出围栏以外的任何文字。你只负责镜头自由文本
（purpose / shot_size / angle / start / action / end / 神态 / 台词 / 时长估算），
画风与锁定词由系统拼入，不要写进你的输出。

[输出格式]
```yaml
project:
  aspect_ratio: 9:16
shots:
  - id: SHOT-{node_id}-001
    scene: <场景 id，取自[场景围栏]>
    source_span: {{start: <章内字符偏移起>, end: <止>}}
    purpose: <一句话镜头目的>
    shot_size: EWS|WS|FS|MS|MCU|CU|ECU
    angle: eye_level|low_angle|high_angle|dutch
    start: <起点画面事实（不是心理描写）>
    action: <动作画面事实>
    end: <终点画面事实>
    cast:
      - {{id: <在场实体 id>, expression: <神态>, position: 左|中|右, body_facing: <朝向>, head_facing: <转头方向>}}
    dialogue:
      - {{speaker: <实体 id 或 narrator>, text: <正文逐字子串>, mode: on|VO|OS}}
    duration_s: <估算秒数，>0>
    adaptation_added: false
```

[场景围栏]
{scenes}

[在场角色与外貌]
{characters}

[地点与陈设锚点]
{locations}

[节奏档案（可改的项目档案）]
{rhythm}

[本章正文]
{chapter_text}

[硬性规则]
1. 镜头自由文本只写**可见的画面事实**，不写心理词与变化过程；不写反打/轴线/越轴等调度术语。
2. 首帧只画起点，严禁提前画入终点结果。
3. dialogue.text 默认必须是正文逐字子串；改编新增的镜标 adaptation_added: true。
4. cast 只能是[在场角色]里的实体 id；本镜在场哪些人就写哪些人，不要写段落里顺带提到的旁人。
5. 每镜都要有 shot_size / duration_s；近景（MCU/CU/ECU）不要带房间陈设描述。
"""


def _chat(messages: list[dict[str, str]], *, temperature: float, chat_fn: Any) -> dict[str, Any]:
    """唯一 LLM 出口（治理层：预算 → 记账；cache=False 生成类纪律）。"""
    return gateway.chat_policed(
        messages, task=TASK, temperature=temperature, cache=False, chat_fn=chat_fn
    )


def _yaml_block(text: str) -> str:
    """宽容解析：取首个代码围栏体；无围栏时按原文整体尝试。"""
    inside = False
    body: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not inside and stripped.startswith("```"):
            inside = True
            continue
        if inside and stripped.startswith("```"):
            break
        if inside:
            body.append(line)
    return "\n".join(body).strip() if inside else text.strip()


# ---- 输入快照 ----


def _card_appearance(card: Any) -> str:
    field = card.fields.get("appearance") if isinstance(card.fields, Mapping) else None
    value = getattr(field, "value", "")
    return str(value or "")


def _card_gender(card: Any) -> str:
    extra = card.extra if isinstance(card.extra, Mapping) else {}
    return str(extra.get("gender") or "")


def _as_str_tuple(value: Any) -> tuple[str, ...]:
    if isinstance(value, (list, tuple)):
        return tuple(str(v) for v in value)
    if value:
        return (str(value),)
    return ()


def build_board_characters(cards: list[Any]) -> tuple[BoardCharacter, ...]:
    """Codex 角色卡 → 分镜侧角色条目（lock_words / portraits 挂接）。"""
    out: list[BoardCharacter] = []
    for card in cards:
        if getattr(card, "type", "") != "character":
            continue
        portraits = tuple(
            dict(p) for p in getattr(card, "portraits", ()) if isinstance(p, Mapping)
        )
        out.append(
            BoardCharacter(
                id=card.id,
                names=(card.name, *tuple(card.aliases)) if card.name else tuple(card.aliases),
                lock_words=tuple(card.lock_words),
                sheet_refs=portraits,
            )
        )
    return tuple(out)


def build_board_locations(cards: list[Any]) -> tuple[BoardLocation, ...]:
    """Codex 地点卡 → 分镜侧地点条目（anchors / views 挂接）。"""
    out: list[BoardLocation] = []
    for card in cards:
        if getattr(card, "type", "") != "location":
            continue
        extra = card.extra if isinstance(card.extra, Mapping) else {}
        views = tuple(dict(v) for v in (extra.get("views") or ()) if isinstance(v, Mapping))
        out.append(
            BoardLocation(
                id=card.id,
                name=card.name or card.id,
                views=views,
                anchors=_as_str_tuple(extra.get("anchors")),
            )
        )
    return tuple(out)


def _chapter_present(root: str | Any, slug: str, node_id: str) -> frozenset[str]:
    nv = load_node(root, slug, node_id)
    present: set[str] = set()
    for span in nv.scene_map.values():
        present.update(scene_present(span))
    return frozenset(present)


def _scenes_text(nv: Any) -> str:
    rows = []
    for span in nv.scene_map.values():
        attrs = " ".join(f"{k}={v}" for k, v in sorted(span.attrs.items()))
        rows.append(f"- {span.sid}: {attrs or '（无属性）'}")
    return "\n".join(rows) if rows else "（本章无场景围栏）"


def _characters_text(chars: tuple[BoardCharacter, ...], cards: list[Any]) -> str:
    by_id = {c.id: c for c in cards}
    rows = []
    for ch in chars:
        card = by_id.get(ch.id)
        appearance = _card_appearance(card) if card is not None else ""
        rows.append(
            f"- {ch.id}（{('、'.join(ch.names)) or ch.id}）：外貌={appearance or '（无）'}"
            f"；锁定词={('; '.join(ch.lock_words)) or '（无）'}"
        )
    return "\n".join(rows) if rows else "（无角色卡）"


def _locations_text(locs: tuple[BoardLocation, ...]) -> str:
    rows = [
        f"- {loc.id}（{loc.name}）：陈设锚点={('; '.join(loc.anchors)) or '（无）'}"
        for loc in locs
    ]
    return "\n".join(rows) if rows else "（无地点卡）"


def _rhythm_text(board_rhythm: Mapping[str, Any]) -> str:
    if not board_rhythm:
        return "画幅 9:16 竖屏；平均镜长 2.5–3 s；首钩 5 s 内；对白场一句一镜。"
    return "\n".join(f"- {k}: {v}" for k, v in board_rhythm.items())


def _fill_derived(board: Board) -> Board:
    """补齐派生字段：逐镜 `keyframe_prompt` 由确定性编译生成、`ref` 由规则表选取。"""
    from dataclasses import replace

    shots = []
    prev_approved = False
    prev_shot = None
    for shot in board.shots:
        decision = pick_reference(board, shot, prev_shot=prev_shot, prev_approved=prev_approved)
        compile_keyframe_prompt(board, shot)  # 触发调度术语终检 + 确定性编译校核
        shots.append(replace(shot, ref=decision.ref))
        prev_shot = shot
        prev_approved = False  # 新表尚未逐镜确认；预览/确认状态由 keyframe 服务维护
    return replace(board, shots=tuple(shots))


def build_storyboard_now(
    root: str | Any,
    slug: str,
    node_id: str,
    *,
    chat_fn: Any = None,
) -> dict[str, Any]:
    """同步拆镜（测试直调 / job body）。返回 job.result 形状。

    抛：BookNotFoundError · StoryboardError（章未定稿）· JobFailure（两次输出
    都不可解析/校验，result 带原始输出）。
    """
    nv = load_node(root, slug, node_id)  # 先 404
    if nv.meta.kind != "chapter":
        raise StoryboardError("只有章节点可以拆镜")
    if nv.meta.status != "locked":
        raise StoryboardError(f"章状态为 {nv.meta.status}，衍生物只吃定稿章（先定稿）")
    source_sha = nv.sha256
    cards = load_cards(root, slug)
    chars = build_board_characters(cards)
    locs = build_board_locations(cards)
    present = _chapter_present(root, slug, node_id)
    codex = CodexSnapshot(entity_ids=frozenset(c.id for c in cards), present=present)
    rhythm = _rhythm_profile(root, slug)
    messages = [
        {
            "role": "user",
            "content": _PROMPT_TEMPLATE.format(
                node_id=node_id,
                scenes=_scenes_text(nv),
                characters=_characters_text(chars, cards),
                locations=_locations_text(locs),
                rhythm=_rhythm_text(rhythm),
                chapter_text=nv.text,
            ),
        }
    ]
    board: Board | None = None
    raw = ""
    for temperature in (DEFAULT_TEMPERATURE, RETRY_TEMPERATURE):
        out = _chat(messages, temperature=temperature, chat_fn=chat_fn)
        raw = str(out.get("text") or "")
        try:
            data = yaml.safe_load(_yaml_block(raw))
            if not isinstance(data, Mapping):
                raise StoryboardError("输出不是映射")
            candidate = _with_context(board_from_data(data), chars, locs)
            candidate = _apply_project_config(candidate, _storyboard_config(root, slug))
            issues = validate_board(candidate, nv.text, codex)
            errors = [i for i in issues if i.severity == "error"]
            if errors:
                raise StoryboardError("; ".join(i.message for i in errors))
            board = _fill_derived(candidate)
            break
        except StoryboardError:
            continue
    if board is None:
        raise JobFailure(
            "拆镜失败：两次输出都无法通过解析或校验（原始输出已留存供人工取用）",
            result={"slug": slug, "node_id": node_id, "raw_output": raw[:_RAW_CAP]},
        )
    # 落盘前复核：章仍 locked 且 sha 未变（裁决 ③-1）
    fresh = load_node(root, slug, node_id)
    if fresh.meta.status != "locked" or fresh.sha256 != source_sha:
        raise JobFailure(
            "拆镜落盘前发现章已改动或已重开——结果作废（不自动重生成）",
            result={"slug": slug, "node_id": node_id, "stale": True},
        )
    rel, version, stored = _write_storyboard(root, slug, node_id, board, source_sha, rhythm)
    return {
        "slug": slug,
        "node_id": node_id,
        "file": rel,
        "version": version,
        "shots": len(board.shots),
        "candidate": version is not None,
        "body_sha256": source_sha,
        "stale": False,
    }


def _with_context(board: Board, chars: tuple[BoardCharacter, ...], locs: tuple[BoardLocation, ...]) -> Board:
    """把 Codex 侧的锁定词/挂接补进 LLM 只写了自由文本的分镜表。"""
    from dataclasses import replace

    return replace(board, characters=chars, locations=locs)


def _rhythm_profile(root: str | Any, slug: str) -> dict[str, Any]:
    """书级节奏档案（book.yaml::fiction.storyboard_rhythm，缺省空 → 用默认文本）。"""
    return _fiction_config(root, slug).get("storyboard_rhythm") or {}


def _storyboard_config(root: str | Any, slug: str) -> dict[str, Any]:
    """书级分镜项目档案（book.yaml::fiction.storyboard：style_lock/era_anchor/aspect_ratio）。"""
    cfg = _fiction_config(root, slug).get("storyboard") or {}
    return dict(cfg) if isinstance(cfg, Mapping) else {}


def _fiction_config(root: str | Any, slug: str) -> dict[str, Any]:
    import yaml as _yaml

    fs = BookFs(root, slug)
    try:
        book = _yaml.safe_load(fs.read_text("book.yaml"))
    except (FileNotFoundError, _yaml.YAMLError):
        return {}
    fiction = book.get("fiction") if isinstance(book, dict) else None
    return dict(fiction) if isinstance(fiction, Mapping) else {}


def _apply_project_config(board: Board, cfg: Mapping[str, Any]) -> Board:
    """书级 style_lock / era_anchor / aspect_ratio 覆盖空的分镜项目字段。"""
    from dataclasses import replace

    proj = replace(
        board.project,
        style_lock=board.project.style_lock or str(cfg.get("style_lock") or ""),
        era_anchor=board.project.era_anchor or str(cfg.get("era_anchor") or ""),
        aspect_ratio=board.project.aspect_ratio
        if board.project.aspect_ratio
        else str(cfg.get("aspect_ratio") or "9:16"),
    )
    return replace(board, project=proj)


def _write_storyboard(
    root: str | Any,
    slug: str,
    node_id: str,
    board: Board,
    source_sha: str,
    rhythm: Mapping[str, Any],
) -> tuple[str, int | None, dict[str, Any]]:
    """写分镜表 + manifest：无旧表 → storyboard.json；有旧表 → 新版本（不覆盖）。"""
    fs = BookFs(root, slug)
    current = storyboard_rel(node_id)
    data = board_to_data(board)
    for shot in data["shots"]:
        orig = next((s for s in board.shots if s.id == shot["id"]), None)
        if orig is not None:
            shot["keyframe_prompt"] = compile_keyframe_prompt(board, orig)
            shot["media"] = _default_media(orig)
    version: int | None = None
    if fs.exists(current):
        version = 1
        while fs.exists(storyboard_rel(node_id, version)):
            version += 1
        rel = storyboard_rel(node_id, version)
    else:
        rel = current
    fs.write_text_atomic(rel, json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    manifest = {
        "source_sha256": source_sha,
        "source_locked_sha": source_sha,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "rhythm_profile": dict(rhythm),
        "stale": False,
    }
    fs.write_text_atomic(manifest_rel(node_id), json.dumps(manifest, ensure_ascii=False, indent=1) + "\n")
    return rel, version, data


def _default_media(shot: Any) -> dict[str, Any]:
    media = dict(shot.media) if isinstance(shot.media, Mapping) else {}
    media.setdefault("status", "empty")
    media.setdefault("calls", 0)
    media.setdefault("version", 0)
    media.setdefault("keyframe_path", "")
    return media


def load_storyboard(root: str | Any, slug: str, node_id: str) -> dict[str, Any] | None:
    """读当前分镜表（storyboard.json）；缺 → None。"""
    fs = BookFs(root, slug)
    try:
        return json.loads(fs.read_text(storyboard_rel(node_id)))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def save_storyboard(root: str | Any, slug: str, node_id: str, data: Mapping[str, Any]) -> dict[str, Any]:
    """保存手工修改的分镜表（校验零 error 才落盘；正文零触碰）。

    补齐 keyframe_prompt 派生字段后写 `storyboard.json`（当前版）。
    """
    nv = load_node(root, slug, node_id)
    if nv.meta.kind != "chapter":
        raise StoryboardError("只有章节点可以保存分镜表")
    cards = load_cards(root, slug)
    chars = build_board_characters(cards)
    locs = build_board_locations(cards)
    present = _chapter_present(root, slug, node_id)
    codex = CodexSnapshot(entity_ids=frozenset(c.id for c in cards), present=present)
    board = _apply_project_config(
        _with_context(board_from_data(data), chars, locs), _storyboard_config(root, slug)
    )
    issues = validate_board(board, nv.text, codex)
    errors = [i for i in issues if i.severity == "error"]
    if errors:
        raise StoryboardError("分镜表校验未过: " + "; ".join(i.message for i in errors))
    board = _fill_derived(board)
    fs = BookFs(root, slug)
    stored = board_to_data(board)
    for shot in stored["shots"]:
        orig = next((s for s in board.shots if s.id == shot["id"]), None)
        if orig is not None:
            shot["keyframe_prompt"] = compile_keyframe_prompt(board, orig)
            shot["media"] = _default_media(orig)
    fs.write_text_atomic(storyboard_rel(node_id), json.dumps(stored, ensure_ascii=False, indent=1) + "\n")
    manifest = load_manifest(root, slug, node_id) or {}
    manifest.update({"source_sha256": nv.sha256, "stale": False})
    fs.write_text_atomic(manifest_rel(node_id), json.dumps(manifest, ensure_ascii=False, indent=1) + "\n")
    return {
        "ok": True,
        "slug": slug,
        "node_id": node_id,
        "shots": len(board.shots),
        "warnings": [i.message for i in issues if i.severity == "warning"],
    }


def load_manifest(root: str | Any, slug: str, node_id: str) -> dict[str, Any] | None:
    fs = BookFs(root, slug)
    try:
        return json.loads(fs.read_text(manifest_rel(node_id)))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def submit_storyboard(runner: Any, root: str | Any, payload: dict[str, Any]) -> dict[str, Any]:
    """提交拆镜 job（kind=fiction_storyboard）→ {job_id}。

    提交期校验：书 / 章节点存在、节点为章、章已定稿（零 job）；同书已有衍生
    job 在跑 → DeriveBusyError（表现层 409）。
    """
    slug = str(payload.get("slug") or "").strip()
    node_id = str(payload.get("node_id") or "").strip()
    view = load_book(root, slug)  # BookNotFoundError 直接上抛
    from ...core.tree import ops

    meta = ops.find(view.doc, node_id)
    if meta is None:
        raise BookNotFoundError(f"节点不存在: {node_id}")
    if meta.kind != "chapter":
        raise StoryboardError("只有章节点可以拆镜")
    if meta.status != "locked":
        raise StoryboardError(f"章状态为 {meta.status}，衍生物只吃定稿章（先定稿）")
    derive_gate.acquire(slug, JOB_KIND)  # 提交期占用（同书互斥 → 409）

    def _run(job_id: str) -> dict[str, Any]:
        try:
            return build_storyboard_now(root, slug, node_id)
        finally:
            derive_gate.release(slug)

    try:
        job_id = runner.submit(JOB_KIND, {"slug": slug, "node_id": node_id}, _run)
    except BaseException:
        derive_gate.release(slug)
        raise
    return {"job_id": job_id}
