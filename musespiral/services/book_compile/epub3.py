"""EPUB 3 写出器（01 §3.4，纯标准库：zipfile + xml.etree）。

EPUB 3.3 硬规则（调研实测；novelWriter 的写出器把 `compress_type=None` 传
下去会落成 DEFLATED，本实现显式处理）：

1. `mimetype` 必须是 ZIP 首项、内容 `application/epub+zip`、无 BOM 无换行、
   `ZIP_STORED`、ZIP 头不带 extra field。
2. `META-INF/container.xml` → `OEBPS/package.opf`。
3. `package.opf`：metadata（dc:title / dc:creator / dc:language /
   dcterms:modified）、manifest、spine。
4. `nav.xhtml`（epub:type="toc" + 单层 landmarks）与 `toc.ncx`（兼容旧阅读器）。
5. 文件名一律 ASCII 句柄：`ch-000123.xhtml`（规避老阅读器对非 ASCII 文件名
   与 ZIP UTF-8 标志位的问题）。
6. 正文文本经 `xml.sax.saxutils.escape` 转义后嵌入 XHTML——不出现裸 `&`、
   命名实体或未闭合标签。
7. 不嵌入字体；默认 CSS 字体族回退。
8. 确定性：所有 ZipInfo.date_time 归一为固定值，`dcterms:modified` 取固定
   时间戳 → 同样输入两次编译逐字节一致。
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from xml.sax.saxutils import escape

from .pipeline import Manuscript, Section

__all__ = ["MIMETYPE", "ZIP_DATE", "build_epub"]

MIMETYPE = "application/epub+zip"
# 固定时间戳（1980-01-01，ZIP 纪元）：确定性输出的关键
ZIP_DATE = (1980, 1, 1, 0, 0, 0)
_MODIFIED = "1980-01-01T00:00:00Z"

_OPF_DIR = "OEBPS"
_CSS_NAME = "style.css"
_NAV_NAME = "nav.xhtml"
_NCX_NAME = "toc.ncx"
_OPF_NAME = "package.opf"
_CONTAINER = """<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/package.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""

_CSS = (
    'body{font-family:"PingFang SC","Noto Sans CJK SC","Source Han Sans",serif;'
    "line-height:1.8;margin:0 5%}\n"
    "h1,h2{page-break-before:always;break-before:page}\n"
    "p{text-indent:2em;margin:0}\n"
    ".synopsis{text-indent:0;color:#666;border-left:3px solid #ccc;padding-left:.5em}\n"
)


def _doc(title: str, body: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml"'
        ' xmlns:epub="http://www.idpf.org/2007/ops">\n'
        "<head>\n"
        '<meta charset="utf-8"/>\n'
        f"<title>{escape(title)}</title>\n"
        f'<link rel="stylesheet" type="text/css" href="{_CSS_NAME}"/>\n'
        "</head>\n"
        f"<body>\n{body}\n</body>\n</html>\n"
    )


def _section_doc(section: Section) -> str:
    level = 1 if section.unit.level == 1 else 2
    parts: list[str] = []
    if section.heading:
        parts.append(f"<h{level}>{escape(section.heading)}</h{level}>")
    if section.synopsis:
        parts.append(f'<p class="synopsis">{escape(section.synopsis)}</p>')
    for para in section.body.split("\n"):
        if para.strip():
            parts.append(f"<p>{escape(para.strip())}</p>")
    return _doc(section.unit.title, "\n".join(parts))


def _nav_doc(manuscript: Manuscript, hrefs: dict[str, str]) -> str:
    items = [
        f'<li><a href="{hrefs[s.unit.node_id]}">{escape(s.heading or s.unit.title)}</a></li>'
        for s in manuscript.sections
    ]
    body = (
        '<nav epub:type="toc" id="toc">\n<h1>目录</h1>\n<ol>\n'
        + "\n".join(items)
        + "\n</ol>\n</nav>\n"
        '<nav epub:type="landmarks" hidden="hidden">\n<h2>地标</h2>\n<ol>\n'
        '<li><a epub:type="toc" href="nav.xhtml">目录</a></li>\n'
        + (
            '<li><a epub:type="bodymatter" href="'
            + hrefs[manuscript.sections[0].unit.node_id]
            + '">正文</a></li>\n'
            if manuscript.sections
            else ""
        )
        + "</ol>\n</nav>"
    )
    return _doc("目录", body)


def _ncx(manuscript: Manuscript, hrefs: dict[str, str]) -> str:
    points = []
    for i, s in enumerate(manuscript.sections, start=1):
        points.append(
            f'<navPoint id="np{i}" playOrder="{i}">\n'
            f"<navLabel><text>{escape(s.heading or s.unit.title)}</text></navLabel>\n"
            f'<content src="{hrefs[s.unit.node_id]}"/>\n</navPoint>'
        )
    uid = _uid(manuscript)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        f'<head><meta name="dtb:uid" content="{uid}"/></head>\n'
        f"<docTitle><text>{escape(manuscript.title)}</text></docTitle>\n"
        "<navMap>\n" + "\n".join(points) + "\n</navMap>\n</ncx>\n"
    )


def _uid(manuscript: Manuscript) -> str:
    raw = "\0".join(
        [manuscript.title, manuscript.author, manuscript.lang]
        + [s.unit.node_id for s in manuscript.sections]
    )
    return "urn:uuid:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _opf(manuscript: Manuscript, hrefs: dict[str, str]) -> str:
    manifest = [
        f'<item id="css" href="{_CSS_NAME}" media-type="text/css"/>',
        f'<item id="nav" href="{_NAV_NAME}" media-type="application/xhtml+xml" properties="nav"/>',
        f'<item id="ncx" href="{_NCX_NAME}" media-type="application/x-dtbncx+xml"/>',
    ]
    spine = ['<itemref idref="nav" linear="no"/>']
    for i, s in enumerate(manuscript.sections, start=1):
        manifest.append(
            f'<item id="s{i}" href="{hrefs[s.unit.node_id]}" media-type="application/xhtml+xml"/>'
        )
        spine.append(f'<itemref idref="s{i}"/>')
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0"'
        ' unique-identifier="pub-id" xml:lang="' + escape(manuscript.lang or "zh") + '">\n'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'<dc:identifier id="pub-id">{_uid(manuscript)}</dc:identifier>\n'
        f"<dc:title>{escape(manuscript.title)}</dc:title>\n"
        f"<dc:language>{escape(manuscript.lang or 'zh')}</dc:language>\n"
        f"<dc:creator>{escape(manuscript.author)}</dc:creator>\n"
        '<meta property="dcterms:modified">' + _MODIFIED + "</meta>\n"
        "</metadata>\n"
        "<manifest>\n" + "\n".join(manifest) + "\n</manifest>\n"
        '<spine toc="ncx">\n' + "\n".join(spine) + "\n</spine>\n"
        "</package>\n"
    )


def build_epub(manuscript: Manuscript) -> bytes:
    """Manuscript → EPUB 3 字节（纯标准库；确定性）。"""
    hrefs = {s.unit.node_id: _href(s) for s in manuscript.sections}
    files: dict[str, bytes] = {
        "META-INF/container.xml": _CONTAINER.encode("utf-8"),
        f"{_OPF_DIR}/{_OPF_NAME}": _opf(manuscript, hrefs).encode("utf-8"),
        f"{_OPF_DIR}/{_NAV_NAME}": _nav_doc(manuscript, hrefs).encode("utf-8"),
        f"{_OPF_DIR}/{_NCX_NAME}": _ncx(manuscript, hrefs).encode("utf-8"),
        f"{_OPF_DIR}/{_CSS_NAME}": _CSS.encode("utf-8"),
    }
    for s in manuscript.sections:
        files[f"{_OPF_DIR}/{hrefs[s.unit.node_id]}"] = _section_doc(s).encode("utf-8")
    return _zip(files)


def _href(section: Section) -> str:
    """ASCII 句柄文件名：`ch-000123.xhtml`（01 §3.4 #5）。"""
    return f"ch-{section.unit.node_id[1:]}.xhtml"


def _zip(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        info = zipfile.ZipInfo("mimetype", date_time=ZIP_DATE)
        info.compress_type = zipfile.ZIP_STORED
        zf.writestr(info, MIMETYPE.encode("ascii"))
        for name, data in files.items():
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)
    return out.getvalue()
