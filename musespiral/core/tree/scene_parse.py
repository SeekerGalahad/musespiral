"""场景围栏与块锚解析（01 §1.4：Core 只做通用解析，零语义解释）。

全部按行处理（50 万字书稿的单章解析毫秒级；不依赖正则回溯）：

  <!-- ms:scene s03 pov=lin_wan present="lin_wan gu_yan" place=jiangning_inn -->
  ……场景正文……
  <!-- ms:beat b02 -->
  ……该锚绑定的正文块……
  <!-- /ms:scene -->

- 属性原样收进 `SceneSpan.attrs`（含引号的值按引号内字面保留；解析成实体
  id 列表是 `core/fiction/scenes.py` 的事）；
- 未闭合围栏产出 `SCENE_UNCLOSED` error；
- `parse_anchors` / `anchor_spans` 是通用「块 ↔ 契约」绑定原语，任何
  `<!-- ms:<kind> <id> -->` 锚都适用。
"""
from __future__ import annotations

from typing import Mapping

from .model import BlockAnchor, Issue, SceneSpan, Span

__all__ = [
    "anchor_spans",
    "parse_anchors",
    "parse_scenes",
    "strip_for_compile",
]

SCENE_UNCLOSED = "SCENE_UNCLOSED"

_OPEN_PREFIX = "<!-- ms:scene "
_CLOSE_PREFIX = "<!-- /ms:scene -->"
_COMMENT_END = "-->"
_ANCHOR_PREFIX = "<!-- ms:"
_SEVERITY_ERROR = "error"


def parse_scenes(text: str, *, node_id: str = "") -> tuple["SceneSpan | Issue", ...]:
    """识别场景围栏 → (SceneSpan | Issue) 按行序混排。

    围栏形态：`<!-- ms:scene <sid> k=v k="v v" … -->`（首 token 为场景 id，
    其余为属性键值对；值可带双引号，引号内空格保留）。未闭合产出
    SCENE_UNCLOSED。行号 1 基、双闭区间（含开/闭围栏行）。
    """
    out: list["SceneSpan | Issue"] = []
    open_line: int | None = None
    open_sid = ""
    open_attrs: dict[str, str] = {}
    for no, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if open_line is None and stripped.startswith(_OPEN_PREFIX) and stripped.endswith(_COMMENT_END):
            inner = stripped[len(_OPEN_PREFIX) : -len(_COMMENT_END)].strip()
            open_sid, open_attrs = _parse_fence(inner)
            if not open_sid:
                out.append(_unclosed(no, node_id, "场景围栏缺少场景 id"))
                continue
            open_line = no
            continue
        if open_line is not None and stripped == _CLOSE_PREFIX:
            out.append(
                SceneSpan(
                    sid=open_sid,
                    start_line=open_line,
                    end_line=no,
                    attrs=open_attrs,
                )
            )
            open_line = None
            open_sid = ""
            open_attrs = {}
    if open_line is not None:
        out.append(
            _unclosed(open_line, node_id, f"场景围栏未闭合: {open_sid or '(无 id)'}")
        )
    return tuple(out)


def parse_anchors(text: str, kind: str) -> tuple[BlockAnchor, ...]:
    """某种 kind 的块锚清单（`<!-- ms:<kind> <id> -->` 独占一行）。"""
    prefix = f"{_ANCHOR_PREFIX}{kind} "
    out: list[BlockAnchor] = []
    for no, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not (stripped.startswith(prefix) and stripped.endswith(_COMMENT_END)):
            continue
        aid = stripped[len(prefix) : -len(_COMMENT_END)].strip()
        if aid:
            out.append(BlockAnchor(kind=kind, aid=aid, line_no=no))
    return tuple(out)


def anchor_spans(
    text: str,
    scene_map: Mapping[str, SceneSpan],
    kind: str,
) -> dict[str, Span]:
    """每个锚绑定的正文行区间：锚行之后到下一个同 kind 锚之前，且不越过
    所在场景的闭围栏（围栏行本身不算正文；不在任何场景内则到文末）。

    返回 aid → Span（1 基双闭；`start_line > end_line` 表示锚后无正文——
    「有锚无内容」的判定面）。
    """
    anchors = parse_anchors(text, kind)
    total_lines = len(text.splitlines())
    out: dict[str, Span] = {}
    for i, anchor in enumerate(anchors):
        start = anchor.line_no + 1
        end = anchors[i + 1].line_no - 1 if i + 1 < len(anchors) else total_lines
        scene = scene_map.get(_scene_of_line(anchor.line_no, scene_map))
        if scene is not None:
            end = min(end, scene.end_line - 1)  # 闭围栏行不算绑定正文
        out[anchor.aid] = Span(start_line=start, end_line=max(start - 1, end))
    return out


def strip_for_compile(text: str, *, keep_synopsis: bool = False) -> str:
    """剥离围栏、块锚与其余 HTML 注释 → 成书用正文（01 §1.4）。

    行级处理：场景开/闭围栏行、`<!-- ms:… -->` 锚行、单行注释整行删除；
    跨行注释体自 `<!--` 行剥到 `-->` 行。`keep_synopsis=True`（审稿变体）
    保留普通 HTML 注释行（围栏与锚仍剥）——提要/批注随注释保留。
    """
    out: list[str] = []
    inside_comment = False
    for raw in text.splitlines(keepends=True):
        stripped = raw.strip()
        eol = "\n" if raw.endswith("\n") else ""
        if inside_comment:
            if _COMMENT_END in stripped:
                inside_comment = False
            continue
        if stripped.startswith(_OPEN_PREFIX) or stripped == _CLOSE_PREFIX:
            continue
        if stripped.startswith(_ANCHOR_PREFIX) and stripped.endswith(_COMMENT_END):
            continue
        if not keep_synopsis and stripped.startswith("<!--"):
            if _COMMENT_END not in stripped:
                inside_comment = True
            continue
        out.append(raw if raw.endswith("\n") else raw + eol)
    return "".join(out)


def _parse_fence(inner: str) -> tuple[str, dict[str, str]]:
    """围栏内部串 → (sid, attrs)：首 token 为 sid，其余 k=v（值可带双引号）。"""
    tokens = _tokenize(inner)
    if not tokens:
        return "", {}
    sid = tokens[0]
    attrs: dict[str, str] = {}
    for token in tokens[1:]:
        key, sep, value = token.partition("=")
        if not sep:
            continue
        attrs[key] = value
    return sid, attrs


def _tokenize(inner: str) -> list[str]:
    """k=v 切分：双引号包裹的值内空格保留（CSV 引号规则的单值简化）。"""
    tokens: list[str] = []
    buf: list[str] = []
    in_quotes = False
    for ch in inner:
        if ch == '"':
            in_quotes = not in_quotes
            continue
        if ch.isspace() and not in_quotes:
            if buf:
                tokens.append("".join(buf))
                buf = []
            continue
        buf.append(ch)
    if buf:
        tokens.append("".join(buf))
    return tokens


def _scene_of_line(line_no: int, scene_map: Mapping[str, SceneSpan]) -> str:
    for sid, span in scene_map.items():
        if span.start_line <= line_no <= span.end_line:
            return sid
    return ""


def _unclosed(line_no: int, node_id: str, message: str) -> Issue:
    return Issue(
        code=SCENE_UNCLOSED,
        node_id=node_id,
        message=f"第 {line_no} 行: {message}",
        severity=_SEVERITY_ERROR,
    )
