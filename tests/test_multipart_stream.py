"""multipart 兜底解析专项测试（Wave E 验收修复，2026-12-11）。

设计正典=《musespiral-WaveE-移动端传书与碎片捕获-详细设计-2026-12-10》§二
D-3 括号项：SW 端提取转 raw fetch 是主路径；服务端保留**极简流式 multipart
兜底解析**以兼容原生表单直传（curl -F / 无 SW 冷启动直 POST）。验收口径：

  - 剥外壳后**字节精确**：boundary / part 头 / CRLF 绝不混进书目文件
    （EPUB 混入会 415、TXT 混入会入库脏文件——两条都真测）；
  - 流式：分隔符跨块（含正文内出现「类边界前缀」片段）不误切不漏切；
  - 无 filename 的文本字段 part 流式丢弃；文件名带引号/裸值/中文/目录段；
  - 断流（未闭合即 EOF）→ 400；正文超限 → 413；两条错误路径 .tmp 必清理；
  - `upload_action` 真路由：multipart 直传 200 入架 + 去重 + query name 优先；
  - Content-Type 缺 boundary / 声明 multipart 却发裸字节 → 400 宁拒不脏写。

零出网：只连 127.0.0.1；令牌走环境变量确定性注入（不回显明文）。
"""
from __future__ import annotations

import hashlib
import http.client
import io
import json
import threading
from pathlib import Path

import pytest

from musespiral import studio
from musespiral.infra import capture_auth
from musespiral.services import localbook_service as svc
from musespiral.studio import capture_actions, multipart_stream as ms
from musespiral.studio.security import _HttpError, _StudioContext

TOKEN = "ms_cap_" + "M" * 43
B = "WebKitFormBoundary7MA4YWxk"
SMALL_TXT = "作者：兜底\n\n第一章 甲\n正文一\n\n第二章 乙\n正文二\n\n第三章 丙\n正文三\n"


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    monkeypatch.setenv("MUSESPIRAL_CAPTURE_TOKEN", TOKEN)
    capture_auth.reset_pair_state()
    return home


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / "articles"
    r.mkdir()
    return r


@pytest.fixture
def lan_server(root: Path) -> studio.ThreadingHTTPServer:
    httpd = studio.make_lan_drop_server(_StudioContext(root=root), "127.0.0.1", 0)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        t.join(timeout=2)


def _multipart(
    boundary: str, filename: str, data: bytes, fields: dict[str, str] | None = None
) -> bytes:
    """原生表单形状的 multipart body（文本字段 part 在文件 part 之前）。"""
    out = bytearray()
    for key, val in (fields or {}).items():
        out += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{val}\r\n'
        ).encode("utf-8")
    out += (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf-8")
    out += data + b"\r\n" + f"--{boundary}--\r\n".encode("utf-8")
    return bytes(out)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ── boundary_of：Content-Type 判别 ─────────────────────────────────


def test_boundary_of_discriminates_content_type() -> None:
    assert ms.boundary_of({"Content-Type": "application/octet-stream"}) is None
    assert ms.boundary_of({"Content-Type": "text/plain"}) is None
    assert ms.boundary_of({}) is None  # 无 Content-Type → 原始流主路径
    assert ms.boundary_of({"Content-Type": f"multipart/form-data; boundary={B}"}) == B
    assert ms.boundary_of({'Content-Type': f'multipart/form-data; boundary="{B}"'}) == B


def test_boundary_of_rejects_multipart_without_boundary() -> None:
    with pytest.raises(_HttpError) as err:
        ms.boundary_of({"Content-Type": "multipart/form-data"})
    assert err.value.code == 400


# ── FilePart：剥外壳字节精确 + 文件名形态 ──────────────────────────


@pytest.mark.parametrize(
    "filename",
    ["book.txt", "书 名.txt", "../../etc/passwd.txt"],
)
def test_file_part_extracts_exact_bytes_and_filename(filename: str) -> None:
    data = SMALL_TXT.encode("utf-8")
    body = _multipart(B, filename, data)
    part = ms.FilePart(io.BytesIO(body), B, length=len(body))
    assert part.filename == Path(filename).name
    tmp, sha, size = part.save_to(svc.uploaded_dir(), max_bytes=64 * 1024 * 1024)
    assert tmp.read_bytes() == data  # boundary/头部/CRLF 零混入
    assert sha == _sha(data) and size == len(data)
    tmp.unlink()


def test_file_part_unquoted_filename_and_utf8() -> None:
    body = (
        f"--{B}\r\nContent-Disposition: form-data; name=f; filename=裸值书.txt\r\n\r\n".encode()
        + SMALL_TXT.encode("utf-8") + b"\r\n" + f"--{B}--\r\n".encode()
    )
    part = ms.FilePart(io.BytesIO(body), B, length=len(body))
    assert part.filename == "裸值书.txt"
    tmp, _, _ = part.save_to(svc.uploaded_dir(), max_bytes=1024 * 1024)
    assert tmp.read_bytes() == SMALL_TXT.encode("utf-8")
    tmp.unlink()


def test_file_part_skips_text_fields_and_keeps_file(tmp_path: Path) -> None:
    data = SMALL_TXT.encode("utf-8")
    body = _multipart(B, "field.txt", data, fields={"client": "native", "note": "x" * 10})
    part = ms.FilePart(io.BytesIO(body), B, length=len(body))
    tmp, sha, size = part.save_to(svc.uploaded_dir(), max_bytes=64 * 1024 * 1024)
    assert tmp.read_bytes() == data and sha == _sha(data) and size == len(data)
    tmp.unlink()


def test_file_part_delimiter_straddles_chunks() -> None:
    # 正文含「类边界前缀」片段 + 小分块逼分隔符跨块：不误切不漏切
    data = ("章节体\n" + "正" * 64 + "\n\n").encode("utf-8") * 300
    data += b"\r\n--" + B[: len(B) // 2].encode() + b"tail"
    body = _multipart(B, "跨块.txt", data)
    part = ms.FilePart(io.BytesIO(body), B, length=len(body), chunk_bytes=128)
    tmp, sha, size = part.save_to(svc.uploaded_dir(), max_bytes=64 * 1024 * 1024)
    assert tmp.read_bytes() == data and sha == _sha(data) and size == len(data)
    tmp.unlink()


def test_file_part_no_file_field_400(tmp_path: Path) -> None:
    body = (
        f'--{B}\r\nContent-Disposition: form-data; name="a"\r\n\r\nv\r\n--{B}--\r\n'.encode()
    )
    with pytest.raises(_HttpError) as err:
        ms.FilePart(io.BytesIO(body), B, length=len(body))
    assert err.value.code == 400
    assert not list(svc.uploaded_dir().glob(".tmp-*"))


@pytest.mark.parametrize("cut", [10, len(B) + 20, 200])
def test_file_part_truncated_stream_400_and_cleans_tmp(cut: int) -> None:
    data = SMALL_TXT.encode("utf-8")
    body = _multipart(B, "断流.txt", data)
    with pytest.raises(_HttpError) as err:
        ms.FilePart(io.BytesIO(body[: cut]), B, length=len(body)).save_to(svc.uploaded_dir(), max_bytes=10**9)
    assert err.value.code == 400
    assert not list(svc.uploaded_dir().glob(".tmp-*"))


def test_file_part_oversize_413_and_cleans_tmp() -> None:
    data = SMALL_TXT.encode("utf-8")
    body = _multipart(B, "超限.txt", data)
    part = ms.FilePart(io.BytesIO(body), B, length=len(body))
    with pytest.raises(_HttpError) as err:
        part.save_to(svc.uploaded_dir(), max_bytes=8)
    assert err.value.code == 413
    assert not list(svc.uploaded_dir().glob(".tmp-*"))


# ── upload_action：multipart 直传入架（L4 真路由，不涉 HTTP）────────


def _upload_multipart(root: Path, filename: str, data: bytes, *, name: str = "") -> dict:
    query = {"confirm": ["1"]}
    if name:
        query["name"] = [name]
    body = _multipart(B, filename, data)
    headers = {
        "Content-Type": f"multipart/form-data; boundary={B}",
        "Content-Length": str(len(body)),
    }
    return capture_actions.upload_action(
        _StudioContext(root=root), query, headers, io.BytesIO(body)
    )


def test_upload_action_multipart_registers_txt_exact(root: Path) -> None:
    data = SMALL_TXT.encode("utf-8")
    out = _upload_multipart(root, "窄门兜底书.txt", data)
    assert out["ok"] is True and out["deduplicated"] is False
    assert out["book"]["id"] == _sha(data)[:12] and out["book"]["format"] == "txt"
    landed = svc.uploaded_dir() / f"{out['book']['id']}-窄门兜底书.txt"
    assert landed.read_bytes() == data  # 落盘字节=纯正文（boundary 零混入）
    assert not list(svc.uploaded_dir().glob(".tmp-*"))
    again = _upload_multipart(root, "重传.txt", data)
    assert again["deduplicated"] is True and again["book"]["id"] == out["book"]["id"]


def test_upload_action_multipart_query_name_takes_priority(root: Path) -> None:
    data = SMALL_TXT.encode("utf-8")
    out = _upload_multipart(root, "表单名.txt", data, name="查询名优先.txt")
    assert (svc.uploaded_dir() / f"{out['book']['id']}-查询名优先.txt").is_file()


def test_upload_action_multipart_epub_passes_magic(root: Path) -> None:
    from test_localbook_upload import _three_chapter_epub

    data = _three_chapter_epub()
    out = _upload_multipart(root, "诡秘之主.epub", data)
    assert out["ok"] is True and out["book"]["format"] == "epub"
    assert out["book"]["chapters"] == 3  # 混入 boundary 会 415，走不到这里
    assert "雨是三更时分来的" in svc.book_chapter(out["book"]["id"], 1)["content"]


def test_upload_action_multipart_bad_suffix_400_unwritten(root: Path) -> None:
    out = None
    with pytest.raises(_HttpError) as err:
        out = _upload_multipart(root, "影片.mp4", b"\x00\x01")
    assert err.value.code == 400
    assert out is None
    assert list(svc.uploaded_dir().glob("*")) == []


def test_upload_action_declared_multipart_with_raw_body_400(root: Path) -> None:
    headers = {
        "Content-Type": f"multipart/form-data; boundary={B}",
        "Content-Length": "8",
    }
    with pytest.raises(_HttpError) as err:
        capture_actions.upload_action(
            _StudioContext(root=root), {"confirm": ["1"]}, headers, io.BytesIO(b"raw junk")
        )
    assert err.value.code == 400
    assert list(svc.uploaded_dir().glob("*")) == []


# ── HTTP 端到端（窄门真实服务器，>64 KiB 逼默认分块跨块）────────────


def test_lan_drop_native_form_multipart_e2e(lan_server) -> None:
    _, port = lan_server.server_address[:2]
    data = ("作者：端到端\n\n第一章 甲\n" + "正文" * 32 + "\n\n第二章 乙\n正文二\n").encode("utf-8") * 260
    data += b"\r\n--" + B[:12].encode()  # 类边界前缀混在正文尾部
    body = _multipart(B, "原生表单书.txt", data)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    conn.request(
        "POST", "/api/localbook/upload?confirm=1",
        body=body,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": f"multipart/form-data; boundary={B}",
        },
    )
    resp = conn.getresponse()
    payload = json.loads(resp.read())
    conn.close()
    assert resp.status == 200, payload
    assert payload["ok"] is True and payload["deduplicated"] is False
    assert payload["book"]["id"] == _sha(data)[:12]
    landed = svc.uploaded_dir() / f"{payload['book']['id']}-原生表单书.txt"
    assert landed.read_bytes() == data
    assert not list(svc.uploaded_dir().glob(".tmp-*"))
