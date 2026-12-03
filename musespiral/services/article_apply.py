"""应用 AI 改写/修复稿到原文正文（闭环收口 C3，2026-12-01；正典=《musespiral-闭环收口-
功能与后端设计-2026-12-01》§6.1/§9.4）。

两种产物都是「frontmatter 沿袭原文 + 整篇正文」的预览件：`<stem>.annotated.md`
（job annotate_rewrite，按批注改写）与 `<stem>.quality_fix.md`（job quality_loop，按
FAIL 项修复）。本模块只算**新正文**——落盘（备份 + frontmatter 保真 + 原子写）由
表现层走 studio.annotations._save_body：服务层不 import studio（架构门规则 1），
切头取正文用 annotate_service 的同刀法副本（quality_loop 同判例）。

  - scope=all：整篇换成产物正文（annotated / quality_fix 都支持）。
  - scope=selection：**仅 quality_fix**（裁决②：它按条修复、局部替换；annotated 是整篇
    改写，取不到「对应片段」，只支持整篇）。选段须在原文正文里恰好一处命中（0 / 多处 →
    ValueError）；对应片段不猜、不做相似度匹配——difflib 按行把原文正文与产物正文精确
    对齐，与选段所在行相交的改动块（替换 / 删除）整块换成产物里的对应行，落在选段行
    两端的纯插入块一并带上；选段所在行没有相交的改动块 → ValueError（无可应用改动）。
  - 产物正文首尾的换行：两种产物都经 frontmatter.dumps 落盘——模板在 `---` 与正文之间恒放
    一个空行、整篇再 .strip()，所以产物正文至少以一个空行开头、**没有尾换行**（质量环的正文
    还先 .strip() 过，恰一个；批注改写稿未带围栏时首部空行原样保留，可以不止一个）。那是落盘
    形态不是改动：对齐 / 整篇替换之前先把产物首尾的换行序列换成原文正文的
    （`_match_original_edges`），否则原文与产物对不上的一端会多出假改动块（如原文末段
    `…。\n` ≠ 产物 `…。`、或原文正文紧接 frontmatter 而产物多出首行空行）。

  验收加固（2026-12-02）：
  - 换行风格：原文 CRLF、产物 LF（产物经 frontmatter.dumps 落盘、与原文换行无关）时逐行 diff
    全不相同——选段应用退化成整篇替换，多行选段（浏览器 textarea 的选区文本恒为 LF）还会
    「找不到」。定位 / 对齐一律在 LF 归一化后的文本上做，写回时新行用原文的换行风格
    （`_eol_of`：CRLF 占多数即 CRLF），选段应用里未改动的行保留原字节。
  - 过期修复稿（仅 scope=selection）：原文 mtime 晚于产物（修复稿生成后原文又被改过）→
    ValueError 提示重新运行质量环——否则会把用户后来的手工编辑替换成基于旧稿的修复文本。
  - `applied` 恒为改动的块数（整篇应用 = 全文改动块数，设计 §6.1 原写 `"all"`）；产物与
    正文一致（0 块）→ ValueError，不写盘、不入版本池。
"""
from __future__ import annotations

import bisect
import difflib
import hashlib
import re
from pathlib import Path
from typing import Any

from .annotate_service import _read_article_text, _split_head_body

# source → 产物后缀（与 annotate_service / quality_loop.FIX_SUFFIX 同一命名约定）
SOURCE_SUFFIXES: dict[str, str] = {"annotated": ".annotated.md", "quality_fix": ".quality_fix.md"}
HUNK_SOURCES: tuple[str, ...] = ("annotated", "quality_fix", "editorial")
SCOPES: tuple[str, ...] = ("all", "selection", "hunks")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
# 裁决②的接口契约文案（动作层提交期同一句）
SELECTION_ONLY_HINT = (
    "source=annotated（按批注改写稿）是整篇改写，只支持整篇应用（scope=all）；"
    "按选段应用（scope=selection）仅支持 source=quality_fix"
)


class ConflictError(ValueError):
    """乐观锁 base_sha256 不匹配（表现层映射为 HTTP 409 Conflict）。"""


def body_sha256(body: str) -> str:
    """计算正文 LF 归一化后的 SHA-256 十六进制摘要（前后端共享乐观锁口径）。"""
    return hashlib.sha256(body.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def product_path(article_path: str | Path, source: str) -> Path:
    """产物路径：<stem><后缀>（与原文同目录）。"""
    suffix = SOURCE_SUFFIXES.get(source)
    if suffix is None:
        raise ValueError(f"source 必须是 {'/'.join(SOURCE_SUFFIXES)} 之一: {source!r}")
    path = Path(article_path)
    return path.with_name(path.stem + suffix)


def new_body(
    article_path: str | Path,
    *,
    source: str,
    scope: str = "all",
    selected: str | None = None,
    hunks: list[dict[str, Any]] | None = None,
    base_sha256: str | None = None,
) -> tuple[str, int]:
    """→ (新正文, 改动的块数)：all = 全文改动块数；selection = 命中的改动块数；hunks = 应用块数。

    ValueError = scope/selection/hunks 搭配或结构不合法、选段找不到 / 不唯一 / 无可应用改动、
    修复稿已过期（仅 selection；表现层转 400）；ConflictError = base_sha256 不匹配（表现层转 409）；
    产物缺失 → FileNotFoundError（表现层转 404）。写回保持原文的换行风格（CRLF / LF）。
    """
    if scope not in SCOPES:
        raise ValueError(f"scope 必须是 {'|'.join(SCOPES)} 之一: {scope!r}")
    article_path = Path(article_path)
    if scope == "hunks":
        if source not in HUNK_SOURCES:
            raise ValueError(f"scope=hunks 时 source 必须是 {'/'.join(HUNK_SOURCES)} 之一: {source!r}")
        _, body = _split_head_body(_read_article_text(article_path))
        return apply_hunks(body, hunks=hunks, base_sha256=base_sha256)
    if source not in SOURCE_SUFFIXES:
        raise ValueError(f"source 必须是 {'/'.join(SOURCE_SUFFIXES)} 之一: {source!r}")
    if scope == "selection" and source != "quality_fix":
        raise ValueError(SELECTION_ONLY_HINT)
    _, body = _split_head_body(_read_article_text(article_path))
    product = product_path(article_path, source)
    _, fixed = _split_head_body(_read_article_text(product))
    if scope == "selection":
        _assert_product_fresh(article_path, product)
    eol = _eol_of(body)
    plain, fixed_plain = body.replace("\r\n", "\n"), fixed.replace("\r\n", "\n")
    fixed_plain = _match_original_edges(plain, fixed_plain)
    if scope == "all":
        changed = _changed_blocks(plain.splitlines(keepends=True), fixed_plain.splitlines(keepends=True))
        if not changed:
            raise ValueError("没有可应用的改动：产物与当前正文一致")
        return _with_eol(fixed_plain, eol), changed
    return _splice(plain, fixed_plain, (selected or "").replace("\r\n", "\n"), body, eol)


def apply_hunks(
    raw_body: str,
    *,
    hunks: list[dict[str, Any]] | None,
    base_sha256: str | None,
) -> tuple[str, int]:
    """按 0-based 半开区间 [old_start, old_end) 逐块替换正文，带 base_sha256 乐观锁。

    不要求磁盘上存在旁车 .annotated.md / .quality_fix.md（兼容 editorial 直传）。
    """
    if not isinstance(base_sha256, str) or not _SHA256_RE.match(base_sha256.strip()):
        raise ValueError("scope=hunks 时缺少合法的 base_sha256（64 位十六进制 SHA-256）")
    expected_sha = body_sha256(raw_body)
    if base_sha256.strip().lower() != expected_sha:
        raise ConflictError("正文已被修改，请刷新 Diff 后再应用")
    if not isinstance(hunks, list) or not hunks:
        raise ValueError("scope=hunks 时 hunks 必须是非空数组")
    eol = _eol_of(raw_body)
    raw_lines = raw_body.splitlines(keepends=True)
    n_lines = len(raw_lines)
    had_trailing_nl = raw_body.endswith(("\n", "\r\n"))

    parsed: list[tuple[int, int, list[str]]] = []
    prev_start = -1
    prev_end = -1
    for idx, item in enumerate(hunks):
        if not isinstance(item, dict):
            raise ValueError(f"hunks[{idx}] 必须是对象")
        os_ = item.get("old_start")
        oe_ = item.get("old_end")
        nl_ = item.get("new_lines")
        if (
            not isinstance(os_, int)
            or isinstance(os_, bool)
            or not isinstance(oe_, int)
            or isinstance(oe_, bool)
        ):
            raise ValueError(f"hunks[{idx}] 的 old_start/old_end 必须是整数")
        if os_ < 0 or oe_ < os_ or oe_ > n_lines:
            raise ValueError(
                f"hunks[{idx}] 行区间 [{os_}, {oe_}) 越界（当前正文共 {n_lines} 行）"
            )
        if not isinstance(nl_, list) or not all(isinstance(s, str) for s in nl_):
            raise ValueError(f"hunks[{idx}] 的 new_lines 必须是字符串数组")
        if idx > 0 and (os_ <= prev_start or os_ < prev_end):
            raise ValueError(
                f"hunks 必须按 old_start 严格递增且互不重叠：第 {idx} 块 [{os_}, {oe_}) 与前块 [{prev_start}, {prev_end}) 冲突"
            )
        prev_start, prev_end = os_, oe_
        parsed.append((os_, oe_, nl_))

    out: list[str] = []
    cursor = 0
    for os_, oe_, new_lines in parsed:
        if os_ > cursor:
            out.extend(raw_lines[cursor:os_])
        if new_lines and out and not out[-1].endswith(("\n", "\r\n")):
            out[-1] = out[-1] + eol
        at_doc_end = oe_ == n_lines
        for li, line in enumerate(new_lines):
            norm = line.replace("\r\n", "\n")
            if norm.endswith("\n"):
                out.append(_with_eol(norm, eol))
            else:
                is_last = at_doc_end and li == len(new_lines) - 1
                if is_last and not had_trailing_nl:
                    out.append(norm)
                else:
                    out.append(norm + eol)
        cursor = oe_
    if cursor < n_lines:
        out.extend(raw_lines[cursor:])
    merged = "".join(out)
    if merged == raw_body:
        raise ValueError("没有可应用的改动：应用所选块后正文无变化")
    return merged, len(parsed)


def _eol_of(body: str) -> str:
    """原文正文的换行风格：CRLF 行不少于纯 LF 行即 CRLF，否则 LF（混合文件取多数）。"""
    crlf = body.count("\r\n")
    return "\r\n" if crlf and crlf >= body.count("\n") - crlf else "\n"


def _with_eol(text: str, eol: str) -> str:
    """LF 归一化后的文本 → 原文换行风格（LF 原样；CRLF 把每个行尾换成 `\\r\\n`）。"""
    return text.replace("\n", eol) if eol == "\r\n" else text


def _assert_product_fresh(article_path: Path, product: Path) -> None:
    """选段应用的前提：修复稿不早于原文。原文在修复稿生成之后又被改过（mtime 更晚）时，
    按行对齐的是**旧原文**——应用会把用户此后的手工编辑换成基于旧稿的修复文本。"""
    if article_path.stat().st_mtime > product.stat().st_mtime:
        raise ValueError(
            "原文在修复稿生成之后被改动过，按选段应用会覆盖其后的手工编辑；请重新运行质量环后再应用"
        )


def _changed_blocks(old_lines: list[str], new_lines: list[str]) -> int:
    """整篇对齐后的改动块数（与选段应用同一套 difflib 行对齐、同一种计数）。"""
    opcodes = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False).get_opcodes()
    return sum(1 for op in opcodes if op[0] != "equal")


def _match_original_edges(body: str, fixed: str) -> str:
    """产物正文首尾的换行序列换成原文正文的（文件首空行 / 文件尾换行）。

    quality_loop._ai_fix 与 annotate_service 都把 AI 正文经 frontmatter.dumps 落盘：dumps 的
    模板在 `---` 与正文之间恒放一个空行、整篇再 .strip()——产物正文至少以一个空行开头
    （质量环的正文先 .strip() 过，恰一个；批注改写稿未带围栏时原样落盘，首部空行可以不止
    一个）、**没有尾换行**。那是落盘形态不是改动，而原文正文两端未必如此。不抹平的话按行
    对齐会多出假改动块：
      - 尾：原文末段带尾换行时 `…。\\n` ≠ 产物 `…。`，末段被当成改动块——选中未改动的末段也会
        「应用」（只掉了尾换行、白入一次版本池），末段与上一行相邻（列表、无空行）时还会
        把相邻行的改动一并带上；整篇应用把原文的尾换行丢掉；
      - 首：原文正文紧接 frontmatter（无空行）时，产物多出的首行空行同理波及首段；整篇
        应用平白多出首行空行。
    产物正文去掉首尾换行后的内容原样保留，首尾各接上原文正文的换行序列；没有内容的
    产物（空 / 只有换行）原样返回，不凭空造出换行。
    """
    core = fixed.strip("\r\n")
    if not core:
        return fixed
    head = body[: len(body) - len(body.lstrip("\r\n"))]
    return head + core + body[len(body.rstrip("\r\n")) :]


def _line_offsets(lines: list[str]) -> list[int]:
    """各行起始偏移（末尾附全文长度）：偏移 → 行号用 bisect。"""
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    return offsets


def _touches(op: tuple[str, int, int, int, int], first: int, last: int) -> bool:
    """改动块是否落在选段行区间 [first, last) 上：替换 / 删除看区间相交；纯插入是
    零宽点（i1 == i2），落在区间两端或之间才算。"""
    _tag, i1, i2, _j1, _j2 = op
    return (i1 < last and i2 > first) if i1 != i2 else (first <= i1 <= last)


def _splice(body: str, fixed: str, selected: str, raw_body: str, eol: str) -> tuple[str, int]:
    """选段应用 → (新正文, 命中的改动块数)。`body` / `fixed` / `selected` 都是 LF 归一化后的
    文本（定位与对齐不看换行风格）；写回时未改动的行取 `raw_body` 的原字节、换进来的行用
    原文风格 `eol`——CRLF 原文不会因为应用一段 LF 修复稿而变成混合换行。

    先在原文正文里定位 `selected`（恰好一处），再按行对齐原文与修复稿：改动块与选段
    所在行区间相交即命中（_touches）。首个到末个命中块之间的原文整段换成修复稿的
    对应行——选段两端落在改动块内部时因此向外取整到块边界（按段替换，不产生半句拼接）。
    """
    if not selected:
        raise ValueError("scope=selection 时缺少必填字段 selected（选中的原文片段）")
    start = body.find(selected)
    if start < 0:
        raise ValueError("选段在正文中找不到（原文可能已被改动，请在当前正文重新选中）")
    if body.find(selected, start + 1) >= 0:
        raise ValueError("选段在正文中不唯一，请扩大选段范围后再应用")
    old_lines, new_lines = body.splitlines(keepends=True), fixed.splitlines(keepends=True)
    raw_lines = raw_body.splitlines(keepends=True)  # 与 old_lines 同行数（归一化不改行结构）
    offsets = _line_offsets(old_lines)
    # 选段覆盖的行区间 [first, last)：首字符所在行 / 末字符所在行的下一行
    first = bisect.bisect_right(offsets, start) - 1
    last = bisect.bisect_right(offsets, start + len(selected) - 1)
    opcodes = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False).get_opcodes()
    hits = [op for op in opcodes if op[0] != "equal" and _touches(op, first, last)]
    if not hits:
        raise ValueError("选段在修复稿里没有对应改动（该处未被修改），无需应用")
    lo, hi = hits[0], hits[-1]
    spliced = (
        raw_lines[: lo[1]]
        + [_with_eol(line, eol) for line in new_lines[lo[3] : hi[4]]]
        + raw_lines[hi[2] :]
    )
    return "".join(spliced), len(hits)


__all__ = [
    "ConflictError",
    "HUNK_SOURCES",
    "SCOPES",
    "SELECTION_ONLY_HINT",
    "SOURCE_SUFFIXES",
    "apply_hunks",
    "body_sha256",
    "new_body",
    "product_path",
]
