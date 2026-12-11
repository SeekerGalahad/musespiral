"""纯 stdlib EPUB 解析器（Wave E E-S0，L2 纯层，2026-12-10）。

设计正典=《musespiral-WaveE-移动端传书与碎片捕获-详细设计-2026-12-10》§3.1
L2 与 §二 D-4：手机直传 `.epub` 后按 **纯 stdlib** 拆为
`{title, author, chapters:[{n, title, text}]}`，并产出可喂给既有
`book_chapter` / `deconstruct_service.plan(source="local", …)` 的纯文本
（`to_extracted_text`）——现役章切/拆书链零改造复用。

纯度纪律（与 core/localbook 同一条）：本模块只 import 标准库
(`io`/`re`/`zipfile`/`xml.etree.ElementTree`/`html.parser`)，**不触文件系统、
不联网**——`parse_epub_bytes_or_file` 接受 bytes/memoryview 或**已打开的二进制
流对象**（调用方负责 open/close），本模块自己绝不开文件。这样「bytes or file」
的入参形态与「core 零 I/O」两条约束同时成立（zipfile 原生吃 file-like）。

两道安全门（设计 §二 D-4 / §3.3 错误码）：
  - **Zip Slip**：条目名与 manifest href 解析只允许落在归档根内——绝对路径、
    `..` 越层、Windows 盘符、反斜杠一律拒（`EpubError`）；
  - **Zip Bomb**：解压总量硬顶 `MAX_UNCOMPRESSED_BYTES`（128 MiB）——声明
    尺寸之和先判，逐成员读取再按剩余额度 `read(remaining + 1)` 兜底（声明被
    伪造时也不会把内存读爆）。
"""
from __future__ import annotations

import io
import re
import zipfile
from html.parser import HTMLParser
from typing import Any, BinaryIO
from xml.etree import ElementTree as ET

# 解压总量硬顶（设计 §3.1：128 MiB 解压上限，防 Zip Bomb）
MAX_UNCOMPRESSED_BYTES = 128 * 1024 * 1024

# EPUB 归档头魔数（`PK\x03\x04`）——服务层落盘后魔数校验复用
EPUB_MAGIC = b"PK\x03\x04"

# EPUB 固定入口与 OPF 媒体类型
_CONTAINER_PATH = "META-INF/container.xml"

# XML/HTML 命名空间无关匹配：所有元素按 local-name（`{ns}tag` 去前缀）比较，
# 兼容 EPUB2（OPF 1.2）与 EPUB3（OPF 3.x）的两套命名空间。
_WS_RE = re.compile(r"[ \t\r\f\v]+")
_BLANK_LINES_RE = re.compile(r"\n{3,}")


class EpubError(ValueError):
    """EPUB 解析的可读错误（结构缺失/非法/超限——服务层转 400/415）。"""


# ── 安全门：Zip Slip / 解压额度 ─────────────────────────────────────


def _assert_safe_name(name: str) -> str:
    """归档条目名的 Zip Slip 校验：拒绝对/盘符/越层/反斜杠，返回原名。"""
    if not name:
        raise EpubError("EPUB 含空条目名（非法归档）")
    if "\\" in name:
        raise EpubError(f"EPUB 条目名含反斜杠（可疑归档）: {name!r}")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise EpubError(f"EPUB 条目名是绝对路径（Zip Slip）: {name!r}")
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise EpubError(f"EPUB 条目名越层（Zip Slip）: {name!r}")
    return name


def _resolve_relative(base_dir: str, href: str) -> str:
    """把 manifest href 相对 OPF 目录解析为归档内路径，越出归档根即拒。"""
    href = href.split("#", 1)[0].split("?", 1)[0]
    if not href:
        raise EpubError("EPUB manifest 含空 href")
    if href.startswith("/") or re.match(r"^[A-Za-z]:", href):
        raise EpubError(f"EPUB manifest href 是绝对路径（Zip Slip）: {href!r}")
    segments = [s for s in base_dir.split("/") if s] if base_dir else []
    for seg in href.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if not segments:
                raise EpubError(f"EPUB manifest href 越出归档根（Zip Slip）: {href!r}")
            segments.pop()
        else:
            segments.append(seg)
    return "/".join(segments)


def _looks_like_epub(data: bytes) -> bool:
    """首四字节魔数判定（`PK\x03\x04`）；服务层落盘前预检复用。"""
    return bytes(data[:4]) == EPUB_MAGIC


# ── 文本抽取：HTML → 纯文本（剥离 script/style）────────────────────


class _TextExtractor(HTMLParser):
    """XHTML/HTML → 纯文本：剥 `<script>/<style>` 内容、块级元素转换行。

    `<title>` 文本单独抓作章节名（不进正文，避免标题重复）。
    """

    _BLOCK = frozenset({
        "p", "div", "br", "li", "ul", "ol", "tr", "table", "section", "article",
        "header", "footer", "blockquote", "pre", "figure", "figcaption",
        "h1", "h2", "h3", "h4", "h5", "h6", "title", "hr", "dd", "dt",
    })
    _SKIP = frozenset({"script", "style"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0
        self.head_title = ""
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP:
            self._skip_depth += 1
            return
        if tag == "title":
            self._in_title = True
        if tag in self._BLOCK:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP:
            if self._skip_depth:
                self._skip_depth -= 1
            return
        if tag == "title":
            self._in_title = False
        if tag in self._BLOCK:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._in_title:
            if not self.head_title:
                self.head_title = _WS_RE.sub(" ", data).strip()
            return  # `<title>` 只作章节名，不进正文
        self._parts.append(data)

    def text(self) -> str:
        joined = "".join(self._parts)
        lines = [_WS_RE.sub(" ", ln).strip() for ln in joined.split("\n")]
        kept = [ln for ln in lines if ln]
        return _BLANK_LINES_RE.sub("\n\n", "\n".join(kept)).strip()


def _strip_markup(markup: bytes) -> tuple[str, str]:
    """一份 XHTML → `(纯文本, 文档 title)`；坏语法不炸（HTMLParser 容错）。"""
    try:
        raw = markup.decode("utf-8", errors="replace")
    except Exception:  # pragma: no cover - decode 已按 replace 兜底
        raw = markup.decode("utf-8", errors="replace")
    parser = _TextExtractor()
    parser.feed(raw)
    parser.close()
    return parser.text(), parser.head_title


# ── XML 解析小件（命名空间无关，local-name 匹配）──────────────────


def _local(tag: Any) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _find_all(root: ET.Element, name: str) -> list[ET.Element]:
    return [el for el in root.iter() if _local(el.tag) == name]


def _first_text(root: ET.Element, name: str) -> str:
    for el in root.iter():
        if _local(el.tag) == name:
            return "".join(el.itertext()).strip()
    return ""


def _parse_xml(data: bytes, what: str) -> ET.Element:
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise EpubError(f"EPUB {what} XML 非法: {exc}") from None


# ── 归档打开与限读 ─────────────────────────────────────────────────


def _as_binary_stream(source: Any) -> zipfile.ZipFile:
    """bytes-like → BytesIO；file-like → 直接用（zipfile 原生支持）。"""
    if isinstance(source, (bytes, bytearray, memoryview)):
        data = bytes(source)
        if not _looks_like_epub(data):
            raise EpubError("不是合法的 EPUB（缺 ZIP 魔数 PK\\x03\\x04）")
        return zipfile.ZipFile(io.BytesIO(data))
    if hasattr(source, "read"):
        return zipfile.ZipFile(source)
    raise EpubError("parse_epub 只接受 bytes 或已打开的二进制流对象")


class _Budget:
    """解压额度记账：声明尺寸先判（Zip Bomb 早拒）+ 读取期逐字节兜底。"""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.used = 0

    def precheck(self, zf: zipfile.ZipFile) -> None:
        declared = 0
        for info in zf.infolist():
            _assert_safe_name(info.filename)
            declared += max(0, int(info.file_size))
            if declared > self.limit:
                raise EpubError(
                    f"EPUB 解压总量超上限（Zip Bomb 嫌疑）: >{self.limit} bytes"
                )

    def read_member(self, zf: zipfile.ZipFile, name: str) -> bytes:
        remaining = self.limit - self.used
        if remaining <= 0:
            raise EpubError(f"EPUB 解压总量超上限（Zip Bomb 嫌疑）: >{self.limit} bytes")
        try:
            with zf.open(name) as fh:
                data = fh.read(remaining + 1)
        except zipfile.BadZipFile as exc:
            raise EpubError(f"EPUB 条目损坏: {name}: {exc}") from None
        if len(data) > remaining:
            raise EpubError(f"EPUB 解压总量超上限（Zip Bomb 嫌疑）: >{self.limit} bytes")
        self.used += len(data)
        return data


# ── 主入口 ─────────────────────────────────────────────────────────


def parse_epub_bytes_or_file(
    source: bytes | bytearray | memoryview | BinaryIO,
    *,
    max_uncompressed_bytes: int = MAX_UNCOMPRESSED_BYTES,
) -> dict[str, Any]:
    """解析 EPUB → `{title, author, chapters:[{n,title,text}], chapter_count, chars}`。

    落点：`META-INF/container.xml` → `.opf` 的 manifest/spine → 按 spine 序逐
    文档剥 `<script>/<style>` 出正文。任一结构缺失/非法/超限 → `EpubError`。
    """
    if max_uncompressed_bytes <= 0:
        raise EpubError("max_uncompressed_bytes 必须为正整数")
    zf = _as_binary_stream(source)
    try:
        budget = _Budget(max_uncompressed_bytes)
        budget.precheck(zf)

        names = set(zf.namelist())
        if _CONTAINER_PATH not in names:
            raise EpubError("EPUB 缺少 META-INF/container.xml（非合法 EPUB）")
        container = _parse_xml(budget.read_member(zf, _CONTAINER_PATH), "container.xml")

        rootfile = next(
            (el for el in _find_all(container, "rootfile") if el.get("full-path")), None
        )
        if rootfile is None:
            raise EpubError("container.xml 未声明 rootfile（非合法 EPUB）")
        opf_path = _assert_safe_name(rootfile.get("full-path") or "")
        if opf_path not in names:
            raise EpubError(f"OPF 文件不存在于归档内: {opf_path!r}")

        opf = _parse_xml(budget.read_member(zf, opf_path), "OPF")
        title = _first_text(opf, "title")
        author = _first_text(opf, "creator")
        base_dir = opf_path.rsplit("/", 1)[0] if "/" in opf_path else ""

        manifest: dict[str, tuple[str, str]] = {}
        for item in _find_all(opf, "item"):
            item_id = (item.get("id") or "").strip()
            href = (item.get("href") or "").strip()
            media = (item.get("media-type") or "").strip().lower()
            if not item_id or not href:
                continue
            # TOC/封面/图片等非正文项也过 Zip Slip 门（href 越界即整包拒）
            manifest[item_id] = (_resolve_relative(base_dir, href), media)

        chapters: list[dict[str, Any]] = []
        seen: set[str] = set()
        for itemref in _find_all(opf, "itemref"):
            idref = (itemref.get("idref") or "").strip()
            if not idref or idref not in manifest:
                continue
            path, media = manifest[idref]
            if media and not (media.endswith("xml") or media.startswith("text/")):
                continue  # 非文字面（图片/字体）跳过
            if path in seen or path not in names:
                continue
            seen.add(path)
            text, doc_title = _strip_markup(budget.read_member(zf, path))
            if not text:
                continue
            chapters.append(
                {"n": len(chapters) + 1, "title": doc_title, "text": text}
            )

        if not chapters:
            raise EpubError("EPUB 未解析出任何正文（spine 为空或不含可读文档）")

        return {
            "title": title,
            "author": author,
            "chapters": chapters,
            "chapter_count": len(chapters),
            "chars": sum(len(c["text"]) for c in chapters),
        }
    finally:
        zf.close()


def to_extracted_text(doc: dict[str, Any]) -> str:
    """解析结果 → 纯文本（`extracted.txt` 内容），供既有章切/拆书链零改造复用。

    每章：标题行（该章 `<h1>/<title>` 抽出者，且正文未以之起头时补一行防丢失）
    + 正文，章间空行分隔。不编造章节序号——只落 EPUB 自带的可读结构，让
    `core.localbook.chapters` 的既有正则族（第X章/Chapter N…）在原文命中。
    """
    blocks: list[str] = []
    for ch in doc.get("chapters") or []:
        text = str(ch.get("text") or "").strip()
        title = str(ch.get("title") or "").strip()
        if title and not text.startswith(title):
            blocks.append(f"{title}\n{text}" if text else title)
        elif text:
            blocks.append(text)
    return "\n\n".join(blocks).strip()


__all__ = [
    "EPUB_MAGIC",
    "MAX_UNCOMPRESSED_BYTES",
    "EpubError",
    "parse_epub_bytes_or_file",
    "to_extracted_text",
]
