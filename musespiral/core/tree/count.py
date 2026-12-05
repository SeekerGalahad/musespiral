"""字数口径（01 §0.4：纯函数）。

统计范围只管「喂进来的正文」——frontmatter / HTML 注释 / 节拍表的剔除：
HTML 注释由本函数先行剥离（场景围栏与块锚都是注释，随之消失），
frontmatter 由服务层切头后再喂。默认 CJK 字符数（不含空白），可选去标点
口径与英文词数口径。
"""
from __future__ import annotations

import string

__all__ = ["count_chars", "strip_comments"]

MODES: tuple[str, ...] = ("cjk", "cjk_no_punct", "words")

# 中文标点（去标点口径的剔除集；ASCII 标点用 string.punctuation）
_CJK_PUNCT = "，。！？；：、…—·（）《》〈〉「」『』【】〔〕＂＂''“”‘’※"

_PUNCT_SET = frozenset(string.punctuation + _CJK_PUNCT)


def strip_comments(text: str) -> str:
    """剥离 HTML 注释（含跨行注释体与单行多段注释），行级状态机、零正则回溯。

    只删注释字节本身，不补空行——字数口径关心的是字符集合不是版式。
    """
    out: list[str] = []
    inside = False
    for line in text.splitlines(keepends=True):
        if inside:
            end = line.find("-->")
            if end < 0:
                continue
            inside = False
            line = line[end + 3 :]
            if not line.strip():
                continue
        buf = line
        while True:
            start = buf.find("<!--")
            if start < 0:
                break
            end = buf.find("-->", start + 4)
            if end < 0:
                inside = True  # 注释体跨行：吞掉本行剩余部分
                buf = buf[:start]
                break
            buf = buf[:start] + buf[end + 3 :]
        if buf.strip():
            out.append(buf if buf.endswith("\n") else buf + "\n")
    return "".join(out)


def count_chars(text: str, mode: str = "cjk") -> int:
    """按口径计数：`cjk` 非空白字符数（默认）/ `cjk_no_punct` 去标点 /
    `words` 空白切词数（英文书）。未知口径 ValueError。"""
    if mode not in MODES:
        raise ValueError(f"未知字数口径: {mode!r}（可选 {'/'.join(MODES)}）")
    body = strip_comments(text)
    if mode == "words":
        return len(body.split())
    total = 0
    for ch in body:
        if ch.isspace():
            continue
        if mode == "cjk_no_punct" and ch in _PUNCT_SET:
            continue
        total += 1
    return total
