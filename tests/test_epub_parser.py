"""core/localbook/epub_parser 单测（Wave E E-S0，2026-12-10）。

覆盖：真实（内存构造）EPUB 解析（title/author/spine 序/章标题/实体解码/
`<script>`/`<style>` 剥离）、`to_extracted_text` 章切兼容面、Zip Slip 拒绝
（条目名越层 + manifest href 越界）、Zip Bomb 拒绝（声明尺寸先判 + 读取期
兜底）、结构缺失/坏 XML/非 EPUB 拒绝、file-like 入参、`_looks_like_epub` 魔数。

设计正典=《musespiral-WaveE-移动端传书与碎片捕获-详细设计-2026-12-10》§3.1
L2 与 §3.3 错误码。这些测试纯内存、零磁盘、零网络（L2 纯度本身即被测对象）。
"""
from __future__ import annotations

import io
import zipfile

import pytest

from musespiral.core.localbook.epub_parser import (
    EPUB_MAGIC,
    EpubError,
    _Budget,
    parse_epub_bytes_or_file,
    to_extracted_text,
)

CONTAINER = (
    '<?xml version="1.0"?>\n'
    '<container version="1.0" '
    'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
    '  <rootfiles>\n'
    '    <rootfile full-path="OEBPS/content.opf" '
    'media-type="application/oebps-package+xml"/>\n'
    '  </rootfiles>\n'
    '</container>\n'
)


def _opf(items: list[tuple[str, str, str]]) -> str:
    """items: [(id, href, media_type)] → OPF（spine 序=items 序）。"""
    manifest = "\n".join(
        f'    <item id="{i}" href="{h}" media-type="{m}"/>' for i, h, m in items
    )
    spine = "\n".join(f'    <itemref idref="{i}"/>' for i, _h, _m in items)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package version="2.0" xmlns="http://www.idpf.org/2007/opf" '
        'unique-identifier="bookid">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        "    <dc:title>诡秘之主</dc:title>\n"
        "    <dc:creator>测试作者</dc:creator>\n"
        "  </metadata>\n"
        "  <manifest>\n"
        f"{manifest}\n"
        "  </manifest>\n"
        "  <spine>\n"
        f"{spine}\n"
        "  </spine>\n"
        "</package>\n"
    )


def _chapter_html(title: str, body: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<html xmlns=\"http://www.w3.org/1999/xhtml\"><head>"
        f"<title>{title}</title></head><body><h1>{title}</h1>"
        f"<p>{body}</p></body></html>"
    )


def _build_epub(
    chapters: list[tuple[str, str, str]],
    *,
    opf: str | None = None,
    extra: dict[str, bytes] | None = None,
) -> bytes:
    """chapters: [(id, href, html)] → EPUB bytes。opf 缺省按 chapters 生成。"""
    items = [(i, h, "application/xhtml+xml") for i, h, _ in chapters]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("META-INF/container.xml", CONTAINER)
        zf.writestr("OEBPS/content.opf", opf if opf is not None else _opf(items))
        for _i, href, html in chapters:
            zf.writestr("OEBPS/" + href, html)
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
    return buf.getvalue()


# ── 正常解析 ───────────────────────────────────────────────────────


def test_parse_real_epub_metadata_and_chapters() -> None:
    data = _build_epub([
        ("c1", "ch1.xhtml", _chapter_html("第一章 天穹裂痕", "雨是三更时分来的。")),
        ("c2", "ch2.xhtml", _chapter_html("第二章 观测站", "记录员走进来。")),
    ])
    doc = parse_epub_bytes_or_file(data)
    assert doc["title"] == "诡秘之主"
    assert doc["author"] == "测试作者"
    assert doc["chapter_count"] == 2
    assert [c["n"] for c in doc["chapters"]] == [1, 2]
    assert doc["chapters"][0]["title"] == "第一章 天穹裂痕"
    assert "雨是三更时分来的。" in doc["chapters"][0]["text"]
    assert doc["chars"] == sum(len(c["text"]) for c in doc["chapters"])


def test_parse_strips_script_and_style_and_decodes_entities() -> None:
    html = (
        '<?xml version="1.0" encoding="utf-8"?><html><head><title>章</title>'
        "<style>p{color:red}</style><script>alert(1)</script></head>"
        "<body><h1>章</h1><p>正文 &amp; 更多 &lt;符号&gt;</p></body></html>"
    )
    data = _build_epub([("c1", "ch1.xhtml", html)])
    doc = parse_epub_bytes_or_file(data)
    text = doc["chapters"][0]["text"]
    assert "alert(1)" not in text and "color:red" not in text
    assert "正文 & 更多 <符号>" in text


def test_parse_accepts_open_file_object() -> None:
    data = _build_epub([("c1", "ch1.xhtml", _chapter_html("章", "正文"))])
    with io.BytesIO(data) as fh:  # 调用方负责 open/close（core 零 I/O）
        doc = parse_epub_bytes_or_file(fh)
    assert doc["chapter_count"] == 1


def test_to_extracted_text_keeps_chapter_headings() -> None:
    data = _build_epub([
        ("c1", "ch1.xhtml", _chapter_html("第一章 天穹裂痕", "正文一")),
        ("c2", "ch2.xhtml", _chapter_html("第二章 观测站", "正文二")),
    ])
    text = to_extracted_text(parse_epub_bytes_or_file(data))
    assert text.index("第一章 天穹裂痕") < text.index("第二章 观测站")
    assert "正文一" in text and "正文二" in text


def test_looks_like_epub_magic() -> None:
    assert EPUB_MAGIC == b"PK\x03\x04"
    good = _build_epub([("c1", "ch1.xhtml", _chapter_html("章", "正文"))])
    assert good[:4] == EPUB_MAGIC


# ── Zip Slip 拒绝 ──────────────────────────────────────────────────


def test_reject_zip_slip_entry_name() -> None:
    good = _build_epub([("c1", "ch1.xhtml", _chapter_html("章", "正文"))])
    # 追加一个越层条目名 → 解析期 precheck 即拒
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(good)) as src, zipfile.ZipFile(buf, "w") as dst:
        for info in src.infolist():
            dst.writestr(info, src.read(info.filename))
        dst.writestr("../escape.xhtml", "<html/>")
    with pytest.raises(EpubError, match="Zip Slip"):
        parse_epub_bytes_or_file(buf.getvalue())


def test_reject_zip_slip_manifest_href() -> None:
    opf = _opf([("c1", "../../escape.xhtml", "application/xhtml+xml")])
    data = _build_epub([("c1", "ch1.xhtml", _chapter_html("章", "正文"))], opf=opf)
    with pytest.raises(EpubError, match="Zip Slip"):
        parse_epub_bytes_or_file(data)


def test_reject_absolute_entry_name() -> None:
    good = _build_epub([("c1", "ch1.xhtml", _chapter_html("章", "正文"))])
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(good)) as src, zipfile.ZipFile(buf, "w") as dst:
        for info in src.infolist():
            dst.writestr(info, src.read(info.filename))
        dst.writestr("/etc/passwd", "x")
    with pytest.raises(EpubError, match="Zip Slip"):
        parse_epub_bytes_or_file(buf.getvalue())


# ── Zip Bomb 拒绝 ──────────────────────────────────────────────────


def test_reject_zip_bomb_declared_size() -> None:
    data = _build_epub([("c1", "ch1.xhtml", _chapter_html("章", "x" * 4096))])
    with pytest.raises(EpubError, match="Zip Bomb"):
        parse_epub_bytes_or_file(data, max_uncompressed_bytes=1024)


def test_budget_read_guard_caps_actual_bytes() -> None:
    """读取期兜底：声明尺寸过关后，逐成员读取按剩余额度 +1 截断即拒。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("big.bin", b"A" * 500)
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as zf:
        budget = _Budget(limit=100)  # 不调 precheck，直接进读取路径
        with pytest.raises(EpubError, match="Zip Bomb"):
            budget.read_member(zf, "big.bin")


def test_reject_non_epub_bytes() -> None:
    with pytest.raises(EpubError, match="ZIP 魔数"):
        parse_epub_bytes_or_file(b"not a zip at all")


# ── 结构缺失 / 坏 XML ──────────────────────────────────────────────


def test_reject_missing_container() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
    with pytest.raises(EpubError, match="container.xml"):
        parse_epub_bytes_or_file(buf.getvalue())


def test_reject_bad_container_xml() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("META-INF/container.xml", "<container><unclosed>")
    with pytest.raises(EpubError, match="XML 非法"):
        parse_epub_bytes_or_file(buf.getvalue())


def test_reject_empty_spine() -> None:
    opf = _opf([])  # 无 manifest/spine 项
    data = _build_epub([("c1", "ch1.xhtml", _chapter_html("章", "正文"))], opf=opf)
    with pytest.raises(EpubError, match="未解析出任何正文"):
        parse_epub_bytes_or_file(data)


def test_reject_bad_source_type() -> None:
    with pytest.raises(EpubError, match="bytes 或已打开的二进制流"):
        parse_epub_bytes_or_file(12345)  # type: ignore[arg-type]
