"""台词切分与基线归属（Tier C C5，TierC-03 §4.2 第①②层）。

**三层归属的确定性前两层**：① 切分（识别多形态引号、跨段对白合并）；② 基线
归属（显式言语动词+具名主语 / 隐式代词+性别匹配 / 无线索双人轮替 / 旁白→
叙述者）。第③层（LLM）只吃本模块产出的 `unknown` 与低置信行——调用前把待
处理行数显现在界面上（03 §4.2）；第④层（人工）结果永不被覆盖（服务层）。

**诚实定价**：中文说话人识别语料里约 70% 的台词没有任何显式线索（WP 数据
集《平凡的世界》划分），规则只能覆盖三成左右——第②层的 inferred / alternated
一律标低置信，不冒充确定。

零 I/O、零网络、零三方依赖（域层纪律）。服务层用 `alias_names` 注入实体→
具名清单、`gender_of` 注入性别、`present_by_para` 注入各段在场角色。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping, Sequence

__all__ = [
    "Attribution",
    "ScriptLine",
    "SPECIAL_NARRATOR",
    "attribute_baselines",
    "pending_lines",
    "split_lines",
]

# 引号形态（03 §4.2）：成对的方向性引号 + ASCII 直引号（开闭通用）
_OPEN_QUOTES = "“「『‘"
_CLOSE_QUOTES = "”」』’"
_ASCII_QUOTE = '"'

# 言语动词（03 §4.2 显式层）：长的在前，正则交替按此顺序匹配（贪婪）
_SPEECH_VERBS: tuple[str, ...] = (
    "低声说了一句", "低声说", "低声道", "冷冷地说", "冷冷道", "淡淡地说", "沉声道",
    "轻声说道", "轻声说", "轻声道", "大声说道", "大声道", "大声说", "点头说道",
    "点头道", "摇头道", "笑着说道", "笑着道", "回头说道", "回头道", "开口问道",
    "开口道", "嘟囔", "嘀咕", "吩咐", "喝道", "骂道", "念道", "叹道", "接道",
    "应道", "补充道", "回答道", "说道", "问道", "答道", "喊道", "叫道", "回答",
    "说了一句", "回应", "感叹", "说", "道", "问", "答", "喊", "叫",
)
_VERB_ALT = "|".join(re.escape(v) for v in _SPEECH_VERBS)
# 言语动词前允许的修饰/插入跨度（如「抿了抿唇，低声说」）
_GAP = r"[^，。！？；\n]{0,8}?"

# 代词 → 性别（03 §4.2 隐式层）；称谓一律降级为无线索（避免错误性别猜测）
_PRONOUN_GENDER = {"他": "male", "她": "female", "它": "neutral"}
_PRONOUNS = tuple(_PRONOUN_GENDER)

# 结构行（场景围栏 / 块锚）：`<!-- ms:… -->` 或 `<!-- /ms:… -->` 独占一行
_FENCE_RE = re.compile(r"^<!--\s*/?ms:.*-->\s*$")

SPECIAL_NARRATOR = "narrator"

KIND_NARRATION = "narration"
KIND_DIALOGUE = "dialogue"

SOURCE_EXPLICIT = "explicit"
SOURCE_INFERRED = "inferred"
SOURCE_ALTERNATED = "alternated"
SOURCE_NARRATOR = "narrator"
SOURCE_UNKNOWN = "unknown"
SOURCE_HUMAN = "human"  # 第④层人工指认（重跑永不被覆盖）

HIGH = "high"
LOW = "low"


@dataclass(frozen=True)
class ScriptLine:
    """一行脚本：旁白或一段完整对白（跨段对白已合并，03 §4.2 第①层）。"""

    line_id: str
    kind: str
    text: str
    para: int
    offsets: tuple[int, int]  # 全文字符偏移 [start, end)


@dataclass(frozen=True)
class Attribution:
    """一行脚本的归属（03 §4.2 第②层；speaker 为空表示未定/旁白）。"""

    line_id: str
    speaker: str
    speaker_source: str
    confidence: str


# ---- 第①层：切分 ----


def split_lines(text: str) -> list[ScriptLine]:
    """正文 → 脚本行（旁白 + 对白）。

    引号：`“…”「…」『…』‘…’`（方向性）+ `"…"`（ASCII，开闭通用，按状态机
    推断）。段首有开引号而段尾无闭引号 → 跨段对白合并为一条（03 §4.2）；
    `text` 是正文逐字子串（含引号原字，offsets 一一对应）。

    **结构行（`<!-- ms:… -->` 场景围栏 / 块锚）不进脚本**——它们是结构不是
    散文，且围栏属性值里的 ASCII 双引号（`present="a b"`）会把引号状态机带偏。
    """
    body = text or ""
    lines: list[ScriptLine] = []
    counter = 0
    para = 0
    in_quote = False
    quote_open = ""
    buf_start = 0

    def _flush(kind: str, start: int, end: int, para_index: int) -> None:
        nonlocal counter
        chunk = body[start:end]
        if not chunk.strip():
            return
        counter += 1
        lines.append(
            ScriptLine(
                line_id=f"L{counter:04d}",
                kind=kind,
                text=chunk,
                para=para_index,
                offsets=(start, end),
            )
        )

    pos = 0
    for raw in body.split("\n"):
        line_start = pos
        line_end = pos + len(raw)
        if not in_quote and _FENCE_RE.match(raw.strip()):
            # 结构行：落掉已积累的旁白，跳过该行（偏移继续推进）
            _flush(KIND_NARRATION, buf_start, line_start, para)
            buf_start = line_end + 1
            pos = line_end + 1
            para += 1
            continue
        for i, ch in enumerate(raw):
            gi = line_start + i
            if not in_quote and ch in _OPEN_QUOTES + _ASCII_QUOTE:
                _flush(KIND_NARRATION, buf_start, gi, para)
                in_quote = True
                quote_open = ch
                buf_start = gi
                continue
            if in_quote:
                closes = ch in _CLOSE_QUOTES or (ch == _ASCII_QUOTE and quote_open == _ASCII_QUOTE)
                if closes:
                    _flush(KIND_DIALOGUE, buf_start, gi + 1, para)
                    in_quote = False
                    quote_open = ""
                    buf_start = gi + 1
                continue
        if not in_quote:
            _flush(KIND_NARRATION, buf_start, line_end, para)
            buf_start = line_end + 1
        pos = line_end + 1
        para += 1
    if in_quote:
        _flush(KIND_DIALOGUE, buf_start, len(body), para)
    else:
        _flush(KIND_NARRATION, buf_start, len(body), para)
    return lines


# ---- 第②层：基线归属 ----


def attribute_baselines(
    lines: Sequence[ScriptLine],
    text: str,
    *,
    alias_names: Mapping[str, Sequence[str]] | None = None,
    gender_of: Mapping[str, str] | None = None,
    importance: Mapping[str, int] | None = None,
    present_by_para: Mapping[int, Sequence[str]] | None = None,
    present: Sequence[str] = (),
    window: int = 24,
) -> list[Attribution]:
    """确定性基线归属（零 LLM）→ 归属列表（逐行，保序）。

    - 叙事行 → `narrator`（高置信）
    - 显式：窗口内「具名主语 + 言语动词」贴近引号（前向与后向两种语序）→
      `explicit`（高置信）
    - 隐式：窗口命中代词 → 性别匹配的在场高显著角色 → `inferred`（低置信）
    - 无线索：双人场按对白轮替 → `alternated`（低置信）；其余 → `unknown`
    """
    names = alias_names or {}
    gender = gender_of or {}
    imp = importance or {}
    present_global = tuple(present)
    present_by_para = present_by_para or {}
    out: list[Attribution] = []
    last_speaker = ""  # 同段（大致同场）上一句对白说话人（轮替用）
    for line in lines:
        if line.kind != KIND_DIALOGUE:
            out.append(Attribution(line.line_id, "", SOURCE_NARRATOR, HIGH))
            continue
        here = tuple(present_by_para.get(line.para, present_global))
        start, end = line.offsets
        before = text[max(0, start - window) : start]
        after = text[end : end + window]
        explicit = _explicit_speaker(before, after, names)
        if explicit is not None:
            out.append(Attribution(line.line_id, explicit, SOURCE_EXPLICIT, HIGH))
            last_speaker = explicit
            continue
        inferred = _inferred_speaker(before, after, here, gender, imp)
        if inferred is not None:
            out.append(Attribution(line.line_id, inferred, SOURCE_INFERRED, LOW))
            last_speaker = inferred
            continue
        if len(here) == 2:
            speaker = _alternate(here, last_speaker, imp)
            out.append(Attribution(line.line_id, speaker, SOURCE_ALTERNATED, LOW))
            last_speaker = speaker
            continue
        out.append(Attribution(line.line_id, "", SOURCE_UNKNOWN, LOW))
    return out


def pending_lines(attributions: Sequence[Attribution]) -> list[Attribution]:
    """需要 LLM 第③层的行：`unknown` 或低置信（03 §4.2）。调用前显示行数。"""
    return [
        a
        for a in attributions
        if a.speaker_source == SOURCE_UNKNOWN or a.confidence == LOW
    ]


def _explicit_speaker(before: str, after: str, names: Mapping[str, Sequence[str]]) -> str | None:
    """显式层：两种语序各试一次，命中返实体 id。"""
    for entity, alts in names.items():
        for name in alts:
            if not name:
                continue
            esc = re.escape(name)
            # 前向：`主语 … 言语动词 [： ]` 紧贴台词起点
            fwd = re.search(esc + _GAP + f"(?:{_VERB_ALT})[：:]?\\s*$", before)
            if fwd:
                return entity
            # 后向：台词终点紧接 `主语 … 言语动词`
            bwd = re.search(r"^\s*(?:，|,)?\s*" + esc + r"[^，。！？；\n]{0,6}?(?:%s)" % _VERB_ALT, after)
            if bwd:
                return entity
    return None


def _inferred_speaker(
    before: str,
    after: str,
    present: Sequence[str],
    gender: Mapping[str, str],
    importance: Mapping[str, int],
) -> str | None:
    """隐式层：代词 → 性别匹配的最近高显著在场角色（03 §4.2）。"""
    probe = before[-12:] + after[:8]
    wanted: str | None = None
    for pron, g in _PRONOUN_GENDER.items():
        if pron in probe:
            wanted = g
            break
    if wanted is None:
        return None
    if len(present) == 1:
        return present[0]
    matches = [e for e in present if gender.get(e) == wanted]
    if not matches:
        return None
    matches.sort(key=lambda e: (-importance.get(e, 3), e))
    return matches[0]


def _alternate(present: Sequence[str], last_speaker: str, importance: Mapping[str, int]) -> str:
    """双人场轮替：优先取上一句说话人之外的那位；首句取高显著者。"""
    pair = sorted(present, key=lambda e: (-importance.get(e, 3), e))
    if last_speaker in pair:
        return pair[1 - pair.index(last_speaker)]
    return pair[0]
