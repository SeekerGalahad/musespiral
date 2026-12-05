"""POV 防火墙 · 确定性审计（Tier C 02 §五：零 LLM 第一遍）。

按「规则可判 / 必须 LLM」分工（违规码四组：A 内心与感知、B 知识、C 镜头与
人称、D 对话归属）。第一遍规则判 **A1–A5、B1–B3、C1**；A5 是粗筛（命中项
标 `needs_llm` 供 LLM 二遍确认）；A6 / B4 / C2 / D 只属 LLM 二遍。

- **B1–B3 的覆盖面取决于账本**：没登记的事实不判——不把「未定义」当
  「不知道」（02 §5.2）。
- 输出与编审批注同构（`core/quality/editorial.py::EditorialAnnotation` 的
  键形状，`role="pov_auditor"`、`source="deterministic"`），04 的批注 gutter
  可零改动渲染。审计只产批注，**不改稿**。
- 三道闸的指令闸文案由 `pov_instruction(pov)` 提供（02 §5.3）；装配期视角
  裁剪的判定面 `visibility_filter` 按 02 实施回写 #2 落在
  `context_layers.py`，此处转出口（签名与语义不变）。
- 场景未设 POV → `MISSING_POV`（warning，界面须显示「未设防」，不做知识
  过滤）；`pov` 指向非 character 卡或 `pov_ok` 未开 → `SCENE_BAD_POV`
  （error）。

纯函数，零 I/O、零 LLM。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from ..entities.knowledge import KnowledgeView, UNDEFINED
from .context_layers import DROP, KEEP, KEEP_WITH_BAN, visibility_filter

__all__ = [
    "MISSING_POV",
    "SCENE_BAD_POV",
    "A1",
    "A2",
    "A3",
    "A4",
    "A5",
    "B1",
    "B2",
    "B3",
    "C1",
    "CURSOR",
    "Cursor",
    "Annotation",
    "deterministic_audit",
    "pov_instruction",
    "pov_ok_of",
    "visibility_filter",
    "KEEP",
    "KEEP_WITH_BAN",
    "DROP",
]

# 场景级 POV 校验码（02 §5.1）
MISSING_POV = "MISSING_POV"      # warning：没有视角的场景不做知识过滤
SCENE_BAD_POV = "SCENE_BAD_POV"  # error：pov 不是可持视角的角色卡

# 确定性违规码（02 §5.2；A6/B4/C2/D 属 LLM 二遍，不在本模块判定）
A1 = "A1"  # 内心越界（显式主语）：思维/情绪谓词 + 非 POV 显式角色名
A2 = "A2"  # 感知越界（较轻）：感知动词 + 非 POV 主语
A3 = "A3"  # 多重内心：同场 ≥2 个角色的内心归属
A4 = "A4"  # 人称漂移：叙述（引号外）混入「我 / 你」
A5 = "A5"  # 立场副词：替非 POV 角色惊讶（规则粗筛 → LLM 确认）
B1 = "B1"  # 知识越界：习得游标晚于当前场景，或态为 unknown
B2 = "B2"  # 错信念被写对
B3 = "B3"  # 未披露之名
C1 = "C1"  # 镜头越界粗筛：不在场角色的独处行为被详写
CURSOR = "CURSOR"  # LLM 二遍保留码位（本模块不判）

Cursor = tuple[int, int]

# ---- 确定性信号词表（中文；判定按「信号 + 归属」同句/同行共现）----

_THINK_PREDICATES: tuple[str, ...] = (
    "觉得", "心想", "暗想", "心道", "暗道", "心中一凛", "心里一沉",
    "意识到", "明白", "感到", "知道", "琢磨", "寻思",
)
_PERCEPTION_VERBS: tuple[str, ...] = ("看见", "看到", "听见", "听到", "闻到", "瞧见")
_STANCE_ADVERBS: tuple[str, ...] = ("竟然", "居然", "偏偏", "幸好")
_SOLITARY_MARKERS: tuple[str, ...] = ("独自", "一个人", "私下", "暗自")
# 名字/术语披露类事实的谓词（B3 的账本形状约定）
_NAME_PREDICATES: tuple[str, ...] = ("name", "known_as", "title", "term")

# 引号对话（A4 不扫引号内；对话内文字也不作为内心归属的信号面）
_QUOTES: tuple[tuple[str, str], ...] = (("「", "」"), ("“", "”"), ("『", "』"), ('"', '"'))


@dataclass(frozen=True)
class Annotation:
    """一条审计批注（EditorialAnnotation 同构键的冻结形态）。"""

    code: str
    severity: str  # error | warning
    line: int  # 1 基（含 line_offset 折算后的节点内行号）
    snippet: str
    comment: str
    role: str = "pov_auditor"
    source: str = "deterministic"
    anchor_confidence: str = "exact"
    needs_llm: bool = False
    holder: str = ""  # B 组涉事持有人（无则空）

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "severity": self.severity,
            "line": self.line,
            "snippet": self.snippet,
            "comment": self.comment,
            "role": self.role,
            "source": self.source,
            "anchor_confidence": self.anchor_confidence,
            "needs_llm": self.needs_llm,
            "holder": self.holder,
        }


def pov_instruction(pov: str | None) -> str:
    """三道闸的指令闸固定句（02 §5.3.2；扩写提示词固定附一句）。"""
    who = pov or "当前视角"
    return f"只写 {who} 能感知、能知晓的内容；其他角色的内心不可直接叙述。"


def pov_ok_of(card_extra: Mapping[str, object], card_type: str) -> bool:
    """卡片可否持视角（02 §1.1 `pov_ok`：仅 character 且旗标开启）。

    `pov_ok` 是小说域旗标，按 C2 实施回写 #3 经 `EntityCard.extra` 承载
    （Core 不解释含义）；typed 读取在本模块。"""
    if card_type != "character":
        return False
    return bool(card_extra.get("pov_ok", False))


def _strip_dialogue(line: str) -> str:
    """剥引号对话：A4 与内心归属只看叙述（引号内不算）。"""
    out = line
    for open_mark, close_mark in _QUOTES:
        while True:
            head, sep, _rest = out.partition(open_mark)
            if not sep:
                break
            _body, sep2, tail = _rest.partition(close_mark)
            if not sep2:
                out = head
                break
            out = head + "□" + tail
    return out


def _sentences(text: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    for ch in text:
        buf.append(ch)
        if ch in "。！？；\n":
            part = "".join(buf).strip()
            if part:
                parts.append(part)
            buf = []
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def deterministic_audit(
    scene_text: str,
    *,
    pov: str | None,
    present: Sequence[str],
    names: Mapping[str, Sequence[str]],  # entity_id → [name, *aliases]
    cursor: Cursor,
    view: KnowledgeView | None = None,
    acquired: Mapping[str, Mapping[str, Cursor]] | None = None,
    line_offset: int = 0,
) -> list[Annotation]:
    """一个场景的确定性审计（A1–A5 / B1–B3 / C1 规则判；零 LLM）。

    `names` 给出实体 id → 显示名与别名（用于显式主语识别）；`view` 是截至
    当前游标折叠的知识视图，`acquired[fact_id][holder]` 给出各持有人的习得
    游标（B 组依赖；任一未给则 B 组整体跳过——判据缺一半就不判）。
    `pov is None` → 规则审计整体跳过（没有视角就无从越界；场景级
    MISSING_POV 由服务层产出）。
    """
    out: list[Annotation] = []
    if pov is None:
        return out
    non_pov_ids = [eid for eid in names if eid != pov]
    seen_inner_subjects: set[str] = set()
    lines = scene_text.split("\n")
    for offset, raw_line in enumerate(lines):
        line_no = line_offset + offset + 1  # 1 基节点内行号
        narration = _strip_dialogue(raw_line)
        if not narration.strip():
            continue
        for sentence in _sentences(narration):
            # A1 / A2：显式非 POV 主语 + 思维 / 感知谓词（紧邻共现）
            for eid in non_pov_ids:
                hit = _subject_signal(sentence, names.get(eid) or ())
                if hit is None:
                    continue
                nick, verbs = hit
                if verbs == "think":
                    out.append(
                        Annotation(
                            code=A1,
                            severity="error",
                            line=line_no,
                            snippet=raw_line.strip()[:80],
                            comment=f"内心越界：非视角角色「{nick}」的内心被直接叙述",
                            holder=nick,
                        )
                    )
                    seen_inner_subjects.add(eid)
                else:
                    out.append(
                        Annotation(
                            code=A2,
                            severity="warning",
                            line=line_no,
                            snippet=raw_line.strip()[:80],
                            comment=f"感知越界：非视角角色「{nick}」的感知被直接叙述（较轻）",
                            holder=nick,
                        )
                    )
            # A5：立场副词粗筛——同句出现非 POV 角色名 → 需 LLM 确认替谁惊讶
            for adv in _STANCE_ADVERBS:
                if adv not in sentence:
                    continue
                stance_name = next(
                    (
                        nick
                        for eid in non_pov_ids
                        for nick in (names.get(eid) or ())
                        if nick and nick in sentence
                    ),
                    "",
                )
                if stance_name:
                    out.append(
                        Annotation(
                            code=A5,
                            severity="warning",
                            line=line_no,
                            snippet=raw_line.strip()[:80],
                            comment=f"立场副词粗筛：「{adv}」与非视角角色「{stance_name}」同句，需确认替谁惊讶",
                            holder=stance_name,
                            needs_llm=True,
                        )
                    )
            # C1 粗筛：不在场角色的「独处」信号
            for eid in non_pov_ids:
                if eid in present:
                    continue
                nick = next((n for n in (names.get(eid) or ()) if n and n in sentence), "")
                if nick and any(mark in sentence for mark in _SOLITARY_MARKERS):
                    out.append(
                        Annotation(
                            code=C1,
                            severity="warning",
                            line=line_no,
                            snippet=raw_line.strip()[:80],
                            comment=f"镜头越界粗筛：不在场角色「{nick}」的独处行为被叙述，需确认",
                            holder=nick,
                            needs_llm=True,
                        )
                    )
        # A4：叙述里混入「我 / 你」（引号外；第一人称叙述的误报由批注文案说明）
        if "我" in narration or "你" in narration:
            out.append(
                Annotation(
                    code=A4,
                    severity="warning",
                    line=line_no,
                    snippet=raw_line.strip()[:80],
                    comment="人称漂移：第三人称限制视角的叙述里出现「我/你」（引号内已排除；第一人称叙述误报可豁免）",
                )
            )
    # A3：同一场景出现 ≥2 个不同角色的内心归属
    if len(seen_inner_subjects) >= 2:
        who = "、".join(sorted((names.get(eid) or (eid,))[0] for eid in seen_inner_subjects))
        out.append(
            Annotation(
                code=A3,
                severity="error",
                line=line_offset + 1,
                snippet="",
                comment=f"多重内心：同一场里出现多个角色的内心归属（{who}）——一场戏只能由视角角色拥有",
            )
        )
    # B 组：依赖账本（view / acquired 未给则整组跳过——没登记的事实不判）
    if view is not None and acquired is not None:
        out.extend(
            _knowledge_audit(
                scene_text, pov=pov, cursor=cursor, view=view, acquired=acquired, line_offset=line_offset
            )
        )
    return out


def _subject_signal(sentence: str, display: Sequence[str]) -> tuple[str, str] | None:
    """显式主语信号：该实体的任一显示名后紧邻思维谓词（"think"）或感知动词
    （"perceive"）。匹配不到返回 None。"""
    for nick in display:
        if not nick or nick not in sentence:
            continue
        rest = sentence.partition(nick)[2]
        if not rest:
            continue
        near = rest[:8]
        if any(pred in near for pred in _THINK_PREDICATES):
            return nick, "think"
        if any(verb in rest[: len(verb)] for verb in _PERCEPTION_VERBS):
            return nick, "perceive"
    return None


def _knowledge_audit(
    scene_text: str,
    *,
    pov: str,
    cursor: Cursor,
    view: KnowledgeView,
    acquired: Mapping[str, Mapping[str, Cursor]],
    line_offset: int,
) -> list[Annotation]:
    """B1 / B2 / B3：以账本为唯一数据面的知识越界判定。

    「账本未记录的事实不产生 B1–B3」：事实不在视图、持有人态为
    UNDEFINED（未定义 ≠ 不知道）或无习得游标 → 跳过。事实取值
    （fact.value，≥2 字）在场景文本中出现即视为「被说出/被利用」的
    确定性信号。
    """
    out: list[Annotation] = []
    lines = scene_text.split("\n")
    for fact_id, fact in sorted(view.facts.items()):
        value = (fact.value or "").strip()
        if len(value) < 2:
            continue
        hits = [(i + 1, ln) for i, ln in enumerate(lines) if value in ln]
        if not hits:
            continue
        records = acquired.get(fact_id, {})
        states = {
            holder: state
            for (fid, holder), state in view.states.items()
            if fid == fact_id and holder
        }
        holders = set(records) | set(states)
        if not holders:
            continue  # 账本对该事实无任何持有人的认知记录 → 不判（未记录 ≠ 不知道）
        for holder in sorted(holders):
            state = states.get(holder, UNDEFINED)
            at = records.get(holder)
            line_no, line = hits[0]
            if at is not None and at > cursor:
                # 习得游标晚于当前场景（B1；名字/术语类谓词 → B3 未披露之名）
                is_name = fact.predicate in _NAME_PREDICATES
                out.append(
                    Annotation(
                        code=B3 if is_name else B1,
                        severity="error",
                        line=line_offset + line_no,
                        snippet=line.strip()[:80],
                        comment=(
                            f"{'未披露之名' if is_name else '知识越界'}："
                            f"「{holder}」要到 {_fmt(at)} 才获知『{fact_id}』，"
                            f"本场景（{_fmt(cursor)}）已在表现"
                        ),
                        holder=holder,
                    )
                )
            elif state == "unknown":
                out.append(
                    Annotation(
                        code=B1,
                        severity="error",
                        line=line_offset + line_no,
                        snippet=line.strip()[:80],
                        comment=f"知识越界：「{holder}」对『{fact_id}』的账本态为 unknown，不得表现知情",
                        holder=holder,
                    )
                )
            elif state == "false_belief" and holder == pov:
                out.append(
                    Annotation(
                        code=B2,
                        severity="error",
                        line=line_offset + line_no,
                        snippet=line.strip()[:80],
                        comment=f"错信念被写对：「{holder}」此时应保持写错『{fact_id}』（账本态 false_belief）",
                        holder=holder,
                    )
                )
            # 其余（known / suspected / 已过游标的 undefined）不判
    return out


def _fmt(cursor: Cursor) -> str:
    return f"第 {cursor[0] + 1} 章第 {cursor[1] + 1} 场"
