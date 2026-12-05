"""编译预检（01 §3.3：编译前必过）。

`preflight(tree, texts) -> tuple[Issue, ...]` = `validate` 的全部 error
+ 三条编译专属 warning：

  EMPTY_CHAPTER    进成书的章正文为空（剥离注释后无字符）
  DUP_TITLE        同名章（按去空白标题分组，≥2 章同名才报）
  ONLY_UNNUMBERED  全书进成书的章无一带编号（序章 / 尾声除外）

有 error → job 直接失败并给出可读清单；warning 只在确认框列出、不阻塞。
`validate` 自身的 warning（空标题等）原样透传。
"""

from __future__ import annotations

from collections import Counter
from typing import Iterable, Mapping

from ...core.tree.compile_plan import plan
from ...core.tree.count import strip_comments
from ...core.tree.model import Issue, TreeDoc
from ...core.tree.validate import validate

__all__ = ["EMPTY_CHAPTER", "DUP_TITLE", "ONLY_UNNUMBERED", "preflight", "preflight_summary"]

EMPTY_CHAPTER = "EMPTY_CHAPTER"
DUP_TITLE = "DUP_TITLE"
ONLY_UNNUMBERED = "ONLY_UNNUMBERED"
WARNING = "warning"


def preflight(tree: TreeDoc, texts: Mapping[str, str]) -> tuple[Issue, ...]:
    """编译预检：validate 全部结果 + 编译专属 warning（texts = 节点 id → 正文）。"""
    issues: list[Issue] = list(validate(tree))
    units = plan(tree)
    chapter_units = [u for u in units if u.kind == "chapter"]
    empty: list[str] = []
    for unit in chapter_units:
        if not strip_comments(texts.get(unit.node_id, "")).strip():
            empty.append(unit.node_id)
    if empty:
        issues.append(
            Issue(
                code=EMPTY_CHAPTER,
                node_id=empty[0],
                message=f"{len(empty)} 个进成书的章正文为空: {'、'.join(empty[:5])}"
                + ("…" if len(empty) > 5 else ""),
                severity=WARNING,
            )
        )
    counts = Counter(u.title.strip() for u in chapter_units)
    dup_titles = sorted(t for t, n in counts.items() if n >= 2 and t)
    for title in dup_titles:
        first = next(u.node_id for u in chapter_units if u.title.strip() == title)
        issues.append(
            Issue(
                code=DUP_TITLE,
                node_id=first,
                message=f"同名章（{counts[title]} 章）: {title}",
                severity=WARNING,
            )
        )
    if chapter_units and all(u.numbering == "unnumbered" for u in chapter_units):
        issues.append(
            Issue(
                code=ONLY_UNNUMBERED,
                node_id=chapter_units[0].node_id,
                message="全书进成书的章都没有编号（只有序章 / 尾声类章）",
                severity=WARNING,
            )
        )
    return tuple(issues)


def preflight_summary(issues: Iterable[Issue]) -> dict[str, list[dict[str, str]]]:
    """Issue 序列 → `{errors: [...], warnings: [...]}`（可读清单；供 job 失败信息与确认框）。"""
    out: dict[str, list[dict[str, str]]] = {"errors": [], "warnings": []}
    for issue in issues:
        row = {"code": issue.code, "node_id": issue.node_id, "message": issue.message}
        out["warnings" if issue.severity == WARNING else "errors"].append(row)
    return out


def format_errors(issues: Iterable[Issue]) -> str:
    """error 清单的可读单行（job.error 上限 200 字符——只列前若干条）。"""
    errors = [i for i in issues if i.severity != WARNING]
    head = f"编译预检未通过（{len(errors)} 项错误）: " + "; ".join(
        f"{i.code}:{i.node_id}" for i in errors[:6]
    )
    return head + ("…" if len(errors) > 6 else "")
