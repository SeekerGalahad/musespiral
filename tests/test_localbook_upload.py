"""localbook_service 托管上传 + 整书聚合包单测（Wave E E-S1，2026-12-10）。

覆盖（服务层，真实回环无关）：
  - `add_uploaded_book`：托管落盘 `uploaded/<sha[:12]>-<stem>.<ext>`、内容指纹
    **同书重传 deduplicated=true**（tmp 清理 + 书架零追加）、后缀门、二进制伪装门；
  - EPUB 透明读：`.epub` 入架产 `<id>/extracted.txt`，`book_chapter` 与
    `deconstruct_service.plan(source="local")` **现役链零改造直接可用**；
  - `.md` 托管直读；引用型 `add_book` 的 `.epub` 分支；
  - `create_book_bundle`：同步零 LLM、单条 `sub_type="book_bundle"`、幂等。

设计正典=《musespiral-WaveE-移动端传书与碎片捕获-详细设计-2026-12-10》§3.1 L3
与 §二 D-4。零网络：这些用例不触及任何 HTTP 面。
"""
from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path

import pytest

from musespiral.core.materials import model as material_model
from musespiral.services import localbook_service as svc
from musespiral.services import materials_service

BOOK_TEXT = (
    "作者：测试君\n"
    "\n"
    "第一章 天穹裂痕\n"
    "雨是三更时分来的。先是远处有闷雷走动，像有什么东西在天穹上探路。\n"
    "\n"
    "第二章 观测站\n"
    "记录员走进来，手里拿着一份读数表。\n"
    "\n"
    "第三章 第三象限\n"
    "裂痕又扩大了，这一次是第三象限。\n"
)


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    return home


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_tmp(tmp_path: Path, name: str, data: bytes) -> Path:
    """模拟 E-S2 已流式落盘的临时文件（与 uploaded/ 同文件系统）。"""
    path = tmp_path / f".tmp-{name}"
    path.write_bytes(data)
    return path


# ── EPUB 构造（纯内存，与 test_epub_parser 同形态的最小事例）────────────

_CONTAINER = (
    '<?xml version="1.0"?>\n'
    '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
    "  <rootfiles>\n"
    '    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>\n'
    "  </rootfiles>\n"
    "</container>\n"
)


def _chapter_html(title: str, body: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml"><head>'
        f"<title>{title}</title></head><body><h1>{title}</h1><p>{body}</p></body></html>"
    )


def _build_epub(chapters: list[tuple[str, str]]) -> bytes:
    """chapters: [(title, body)] → EPUB bytes（spine 序=入参序）。"""
    manifest = "\n".join(
        f'    <item id="c{i}" href="ch{i}.xhtml" media-type="application/xhtml+xml"/>'
        for i in range(1, len(chapters) + 1)
    )
    spine = "\n".join(f'    <itemref idref="c{i}"/>' for i in range(1, len(chapters) + 1))
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package version="2.0" xmlns="http://www.idpf.org/2007/opf" unique-identifier="bookid">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        "    <dc:title>诡秘之主</dc:title>\n"
        "    <dc:creator>爱潜水的乌贼</dc:creator>\n"
        "  </metadata>\n"
        "  <manifest>\n" + manifest + "\n  </manifest>\n"
        "  <spine>\n" + spine + "\n  </spine>\n"
        "</package>\n"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("META-INF/container.xml", _CONTAINER)
        zf.writestr("OEBPS/content.opf", opf)
        for i, (title, body) in enumerate(chapters, 1):
            zf.writestr(f"OEBPS/ch{i}.xhtml", _chapter_html(title, body))
    return buf.getvalue()


def _three_chapter_epub() -> bytes:
    return _build_epub([
        ("第一章 天穹裂痕", "雨是三更时分来的。"),
        ("第二章 观测站", "记录员走进来，手里拿着一份读数表。"),
        ("第三章 第三象限", "裂痕又扩大了，这一次是第三象限。"),
    ])


# ── 托管上传：落盘 + 内容指纹去重 ─────────────────────────────────


def test_upload_txt_registers_and_dedups(tmp_path: Path) -> None:
    data = BOOK_TEXT.encode("utf-8")
    sha = _sha(data)
    tmp1 = _write_tmp(tmp_path, "a.txt", data)
    first = svc.add_uploaded_book(tmp1, "星河彼岸.txt", sha)
    assert first["deduplicated"] is False
    assert first["id"] == sha[:12]
    assert first["format"] == "txt" and first["chapters"] == 3
    assert first["author"] == "测试君"
    assert not tmp1.exists()  # 临时文件已原子转正
    landed = svc.uploaded_dir() / f"{first['id']}-星河彼岸.txt"
    assert landed.is_file()
    # 同内容重传（换个名字）→ deduplicated=true、书架零追加、tmp 清理
    tmp2 = _write_tmp(tmp_path, "b.txt", data)
    second = svc.add_uploaded_book(tmp2, "副本.txt", sha)
    assert second["deduplicated"] is True and second["id"] == first["id"]
    assert not tmp2.exists()
    assert len(svc.list_books()["books"]) == 1


def test_upload_computes_sha_when_absent(tmp_path: Path) -> None:
    data = BOOK_TEXT.encode("utf-8")
    tmp = _write_tmp(tmp_path, "c.txt", data)
    meta = svc.add_uploaded_book(tmp, "无指纹.txt", "")  # 非法/空指纹 → 现算
    assert meta["id"] == _sha(data)[:12] and meta["content_sha256"] == _sha(data)


def test_upload_md_reads_transparently(tmp_path: Path) -> None:
    data = BOOK_TEXT.encode("utf-8")
    tmp = _write_tmp(tmp_path, "d.md", data)
    meta = svc.add_uploaded_book(tmp, "笔记.md", _sha(data))
    assert meta["format"] == "md" and meta["chapters"] == 3
    chapter = svc.book_chapter(meta["id"], 1)
    assert "雨是三更时分来的" in chapter["content"]


def test_upload_rejects_bad_suffix_and_fake_epub(tmp_path: Path) -> None:
    with pytest.raises(svc.LocalBookFormatError, match="只支持"):
        svc.add_uploaded_book(_write_tmp(tmp_path, "m.mp4", b"\x00\x01"), "影片.mp4", "")
    with pytest.raises(svc.LocalBookFormatError, match="ZIP 魔数"):
        svc.add_uploaded_book(_write_tmp(tmp_path, "f.epub", b"not a zip"), "假.epub", "")
    # 挂了 ZIP 魔数但结构不全 → 解析拒绝（且已落盘文件被清理）
    with pytest.raises(svc.LocalBookFormatError):
        svc.add_uploaded_book(_write_tmp(tmp_path, "g.epub", b"PK\x03\x04garbage"), "坏.epub", "")
    assert list(svc.uploaded_dir().glob("*.epub")) == []


def test_upload_rejects_binary_masquerade(tmp_path: Path) -> None:
    with pytest.raises(svc.LocalBookFormatError, match="二进制伪装"):
        svc.add_uploaded_book(
            _write_tmp(tmp_path, "bin.txt", b"\x00" * 4096), "伪装.txt", ""
        )


def test_upload_missing_tmp_rejected(tmp_path: Path) -> None:
    with pytest.raises(svc.LocalBookError, match="临时文件不存在"):
        svc.add_uploaded_book(tmp_path / "nope.txt", "x.txt", "")


# ── EPUB 透明读：book_chapter 与 deconstruct_service 零改造可用 ──────


def test_upload_epub_transparent_read_and_deconstruct(tmp_path: Path) -> None:
    data = _three_chapter_epub()
    meta = svc.add_uploaded_book(_write_tmp(tmp_path, "e.epub", data), "诡秘之主.epub", _sha(data))
    assert meta["format"] == "epub" and meta["chapters"] == 3
    assert meta["title"] == "诡秘之主" and meta["author"] == "爱潜水的乌贼"
    # 读路径指向抽取产物，而非 EPUB 二进制
    assert str(meta["path"]).endswith(svc.EXTRACTED_FILE)
    assert (svc.localbooks_root() / meta["id"] / svc.EXTRACTED_FILE).is_file()
    # book_chapter 现役链直接可用
    chapter = svc.book_chapter(meta["id"], 1)
    assert "雨是三更时分来的" in chapter["content"]
    toc = svc.book_toc(meta["id"])
    assert toc["total"] == 3
    # deconstruct_service.plan(source="local", book_id=...) 零改造可用
    from musespiral.services.fiction import deconstruct_service as dec

    root = tmp_path / "articles"
    root.mkdir()
    plan = dec.plan(root, {"source": "local", "book_id": meta["id"]})
    assert plan["ok"] is True and plan["chapters"] >= 1
    assert plan["structure"] == "chapters"


def test_upload_epub_dedups_by_content(tmp_path: Path) -> None:
    data = _three_chapter_epub()
    sha = _sha(data)
    first = svc.add_uploaded_book(_write_tmp(tmp_path, "x.epub", data), "书.epub", sha)
    second = svc.add_uploaded_book(_write_tmp(tmp_path, "y.epub", data), "重名.epub", sha)
    assert second["deduplicated"] is True and second["id"] == first["id"]
    assert len(list(svc.uploaded_dir().glob("*.epub"))) == 1


def test_add_book_epub_reference(tmp_path: Path) -> None:
    """引用型 add_book 的 `.epub` 分支：抽成 extracted.txt 后 meta.path 指向它。"""
    path = tmp_path / "ref.epub"
    path.write_bytes(_three_chapter_epub())
    meta = svc.add_book(str(path))
    assert meta["format"] == "epub" and meta["chapters"] == 3
    assert str(meta["path"]).endswith(svc.EXTRACTED_FILE) and path.is_file()
    assert "三更时分" in svc.book_chapter(meta["id"], 1)["content"]


# ── 整书聚合包（create_book_bundle）─────────────────────────────────


def test_create_book_bundle_idempotent(tmp_path: Path) -> None:
    data = BOOK_TEXT.encode("utf-8")
    meta = svc.add_uploaded_book(_write_tmp(tmp_path, "b.txt", data), "星河彼岸.txt", _sha(data))
    first = svc.create_book_bundle(meta["id"])
    assert first["created"] is True and first["dedup"] is False
    row = materials_service.get_material(first["material_id"])
    assert row is not None
    assert row["type"] == "text"
    assert row["payload"]["meta"]["sub_type"] == "book_bundle"
    assert row["payload"]["meta"]["is_book_root"] is True
    assert material_model.validate_material(row) == []
    # 幂等：重跑命中既有行，零追加
    second = svc.create_book_bundle(meta["id"])
    assert second["dedup"] is True and second["material_id"] == first["material_id"]


def test_create_book_bundle_unknown_book(tmp_path: Path) -> None:
    with pytest.raises(svc.LocalBookError):
        svc.create_book_bundle("abcdef123456")


# ── OPT-01：pyproject.toml 打包清单回归门禁 ──────────────────────────


def test_pyproject_package_data_includes_mobile_html() -> None:
    """OPT-01：pyproject.toml package-data 必须包含 studio/mobile.html 且文件存在。"""
    import ast
    import re

    repo_root = Path(__file__).resolve().parent.parent
    pyproject_text = (repo_root / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(
        r"\[tool\.setuptools\.package-data\][^\[]*?musespiral\s*=\s*(\[[^\]]*\])",
        pyproject_text,
        re.DOTALL,
    )
    assert m is not None, "pyproject.toml 缺少 [tool.setuptools.package-data].musespiral"
    pkg_data = ast.literal_eval(m.group(1))
    assert "studio/mobile.html" in pkg_data
    assert (repo_root / "musespiral" / "studio" / "mobile.html").is_file()


# ── OPT-11：POST /api/localbook/upload 文件名多通道兼容 ──────────────


def test_upload_action_accepts_name_filename_and_x_filename_header(tmp_path: Path) -> None:
    """OPT-11：upload 端点兼容 name=、filename= 查询参数与 X-Filename 请求头。"""
    from urllib.parse import quote

    from musespiral.studio import capture_actions
    from musespiral.studio.security import _StudioContext

    ctx = _StudioContext(root=tmp_path)

    # 1) filename= 查询参数
    data1 = (BOOK_TEXT + "\n附加一\n").encode("utf-8")
    res1 = capture_actions.upload_action(
        ctx,
        {"confirm": ["1"], "filename": ["通道一.txt"]},
        {"Content-Length": str(len(data1))},
        io.BytesIO(data1),
    )
    assert res1["ok"] is True and res1["book"]["title"] == "通道一"

    # 2) X-Filename 请求头（支持 URL 编码的中文名）
    data2 = (BOOK_TEXT + "\n附加二\n").encode("utf-8")
    res2 = capture_actions.upload_action(
        ctx,
        {"confirm": ["1"]},
        {"Content-Length": str(len(data2)), "X-Filename": quote("通道二.txt")},
        io.BytesIO(data2),
    )
    assert res2["ok"] is True and res2["book"]["title"] == "通道二"

    # 3) preflight 允许 X-Filename
    hdrs = dict(capture_actions.preflight_headers({}))
    assert "X-Filename" in hdrs["Access-Control-Allow-Headers"]
