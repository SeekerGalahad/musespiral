"""成书编译 job body（01 §3.2/§3.3：预检 → 管线 → 写出 → 落盘 + manifest）。

`compile_book` 是同步的落盘函数（测试直调）；`submit_compile` 把它包成
job `book_compile`。纪律：

- **预检 error → job failed 并给可读清单**（`JobFailure`，`result.errors` 列
  出每个 error 的 code / node_id / message）；warning 只列出、不阻塞。
- 写盘：`compile/<profile>/<slug>-<yyyymmdd>-<sha8>.<ext>` + 同目录
  `manifest.json`（输入 sha、profile、工具版本）——可整目录删除重建。
- 同书并发互斥：同 slug 已有编译 job 在跑 → `CompileBusyError`（表现层 409）。
- 写出器异常（含 `MissingDependencyError`）→ `JobFailure`，不泄栈。
"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ...core.tree.compile_plan import CompileUnit, plan
from ...infra.storage.filesystem import atomic_write_bytes
from ...infra.storage.tree_fs import BookFs
from ...jobs.runner import JobFailure
from ...jobs.store import now_iso
from ..book.store import load_book, split_node_text
from .docx import MissingDependencyError, build_docx
from .epub3 import build_epub
from .pdf import build_pdf
from .pipeline import run
from .preflight import format_errors, preflight, preflight_summary
from .profile import Profile, resolve_profile
from .txt import to_txt

__all__ = [
    "BOOK_COMPILE_KIND",
    "CompileBusyError",
    "CompileError",
    "compile_book",
    "preflight_for_book",
    "submit_compile",
]

BOOK_COMPILE_KIND = "book_compile"
_ACTIVE_LOCK = threading.Lock()
_ACTIVE: set[str] = set()
_WARNING = "warning"


class CompileError(ValueError):
    """编译请求不合法（profile 未知 / 参数形状错；表现层 400）。"""


class CompileBusyError(RuntimeError):
    """同书已有编译 job 在跑（表现层 409）。"""


def _texts_for(root: str | Path, slug: str, units: tuple[CompileUnit, ...]) -> dict[str, str]:
    """各进成书节点的正文（去身份头；文件缺失按空串——预检已报 MISSING_NODE）。"""
    fs = BookFs(root, slug)
    out: dict[str, str] = {}
    for unit in units:
        path = fs.node_path(unit.node_id)
        out[unit.node_id] = (
            split_node_text(path.read_text(encoding="utf-8"))[1] if path.is_file() else ""
        )
    return out


def preflight_for_book(
    root: str | Path, slug: str
) -> tuple[tuple[Any, ...], dict[str, list[dict[str, str]]]]:
    """全书编译预检（GET /api/book 的 `preflight.compile` 数据面；纯读）。"""
    view = load_book(root, slug)
    units = plan(view.doc)
    issues = preflight(view.doc, _texts_for(root, slug, units))
    return issues, preflight_summary(issues)


def _input_sha(units: tuple[CompileUnit, ...], texts: dict[str, str], profile_name: str) -> str:
    h = hashlib.sha256()
    h.update(profile_name.encode("utf-8"))
    for unit in units:
        h.update(unit.node_id.encode("ascii"))
        h.update(hashlib.sha256(texts.get(unit.node_id, "").encode("utf-8")).digest())
    return h.hexdigest()


def _version() -> str:
    try:
        from ... import __version__

        return str(__version__)
    except Exception:  # noqa: BLE001
        return "unknown"


def _render(profile: Profile, manuscript: Any) -> tuple[bytes, str]:
    """按格式写出 → (字节, 扩展名)。PDF 缺 typst 时降级 HTML（ext 随之变化）。"""
    if profile.format == "epub":
        return build_epub(manuscript), "epub"
    if profile.format == "txt":
        return to_txt(manuscript), "txt"
    if profile.format == "docx":
        return build_docx(manuscript), "docx"
    result = build_pdf(manuscript)
    return result.data, result.ext


def compile_book(root: str | Path, slug: str, profile_name: str) -> dict[str, Any]:
    """同步编译并落盘（测试直调 / job body 调用）。返回 job.result 形状的字典。

    抛：BookNotFoundError（书不存在）· CompileError（profile 非法）·
    JobFailure（预检 error / 写出器失败，含可读清单与 MISSING_DEP 引导）。
    """
    try:
        profile = resolve_profile(profile_name)
    except ValueError as exc:
        raise CompileError(str(exc)) from None
    view = load_book(root, slug)
    units = plan(view.doc)
    texts = _texts_for(root, slug, units)
    issues = preflight(view.doc, texts)
    summary = preflight_summary(issues)
    if summary["errors"]:
        raise JobFailure(format_errors(issues), result={"errors": summary["errors"]})
    manuscript = run(
        units,
        texts,
        profile,
        title=str(view.book.get("title") or slug),
        author=str(view.book.get("author") or ""),
        lang=str(view.book.get("lang") or "zh"),
        intro=str(view.book.get("intro") or ""),
        profile_name=profile_name,
    )
    try:
        data, ext = _render(profile, manuscript)
    except MissingDependencyError as exc:
        raise JobFailure(
            str(exc),
            result={"errors": [{"code": "MISSING_DEP", "node_id": "", "message": str(exc)}]},
        ) from None
    out_dir = BookFs(root, slug).dir / "compile" / profile_name
    input_sha = _input_sha(units, texts, profile_name)
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    target = out_dir / f"{slug}-{day}-{input_sha[:8]}.{ext}"
    out_dir.mkdir(parents=True, exist_ok=True)  # atomic_write_bytes 不建父目录
    atomic_write_bytes(target, data)
    fallback = profile.format == "pdf" and ext == "html"
    manifest = {
        "slug": slug,
        "profile": profile_name,
        "format": profile.format,
        "output": target.name,
        "input_sha256": input_sha,
        "built_at": now_iso(),
        "tool": {"musespiral": _version()},
        "units": len(units),
        "bytes": len(data),
        "fallback": "html" if fallback else "",
    }
    atomic_write_bytes(
        out_dir / "manifest.json",
        json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8") + b"\n",
    )
    result: dict[str, Any] = {
        "slug": slug,
        "profile": profile_name,
        "format": profile.format,
        "output": target.name,
        "bytes": len(data),
        "units": len(units),
        "warnings": summary["warnings"],
    }
    if fallback:
        result["fallback"] = "html"
        result["hint"] = (
            '未安装 typst，已输出可打印 HTML：用浏览器打开后「打印 → 存为 PDF」。安装：pip install "musespiral[book]"'
        )
    return result


def submit_compile(runner: Any, root: str | Path, payload: dict[str, Any]) -> dict[str, Any]:
    """提交编译 job（kind=book_compile）→ {job_id}；同书已有编译在跑 → CompileBusyError。

    提交期校验 profile 与书存在——不通过零 job 零落盘。
    """
    slug = str(payload.get("slug") or "").strip()
    profile_name = str(payload.get("profile") or "reader_txt").strip()
    try:
        resolve_profile(profile_name)
    except ValueError as exc:
        raise CompileError(str(exc)) from None
    load_book(root, slug)  # BookNotFoundError 直接上抛（表现层 404）
    with _ACTIVE_LOCK:
        if slug in _ACTIVE:
            raise CompileBusyError("该书已有正在执行的编译任务，请稍后再试")
        _ACTIVE.add(slug)

    def _run(job_id: str) -> dict[str, Any]:
        try:
            return compile_book(root, slug, profile_name)
        finally:
            with _ACTIVE_LOCK:
                _ACTIVE.discard(slug)

    return {
        "job_id": runner.submit(BOOK_COMPILE_KIND, {"slug": slug, "profile": profile_name}, _run)
    }
