"""极简流式 multipart/form-data 兜底解析（Wave E，L4，2026-12-11）。

设计正典=《musespiral-WaveE-移动端传书与碎片捕获-详细设计-2026-12-10》§二
D-3 括号项。`POST /api/localbook/upload` 主路径是 `application/octet-stream`
原始二进制流式落盘（PWA 的 Service Worker 已把 share_target 表单提取成
`File` 转直传，见 assets/sw.js）；本模块是**服务端兜底**——原生表单
`multipart/form-data` 直传（如 curl -F / 无 SW 冷启动直 POST）时剥掉外壳，
只把首个带 `filename` 的 part 的字节流式落盘，绝不让 boundary 混进书目
文件（EPUB 会 415、TXT 会入库脏文件）。

极简裁决（对齐「极简流式兜底」定位，不过度实现）：
  - 只认 `multipart/form-data`；boundary 取自 Content-Type，缺/空/非法 → 400；
  - 逐 64 KiB 块推进，靠「尾部扣留 len(分隔符)-1 字节」跨块搜
    ``\\r\\n--<boundary>``，内存峰值 ≤ 2×分块（与主路径同量级）；
  - 无 ``filename`` 的 part（纯文本字段）流式丢弃不缓冲；首个带 filename
    的 part 即目标（原生文件表单形状），读完它的正文即停在结尾分隔符，
    其后字节不再消费（本站为逐连接短命 HTTP/1.0 面，与「未读 body 即拒」
    同语义，余量随连接关闭丢弃）；
  - part 头区 / 前导区封顶 64 KiB，防无界外壳。
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
from pathlib import Path
from typing import Any, BinaryIO, Callable

from .security import _HttpError

# 分块与外壳护栏（与 capture_actions 的流式主路径同款量级）
CHUNK_BYTES = 64 * 1024
_HEAD_MAX_BYTES = 64 * 1024  # 前导区 + 单个 part 头区上限（真实表头远小于此）
_BOUNDARY_MAX = 200  # RFC 2046 推荐 ≤70；放宽到 200 拒超长 boundary

# Content-Disposition 的 filename 抽取（带引号 / 裸值两形态；不认 filename*，
# 原生表单恒伴随裸 filename 字段——极简裁决）
_FILENAME_RE = re.compile(rb'filename\s*=\s*(?:"([^"]*)"|([^;\r\n]+))')


def boundary_of(headers: Any) -> str | None:
    """Content-Type 为 `multipart/form-data` → 返回 boundary（去引号）。

    其他 Content-Type（含一切非 form-data 的 multipart 子类型）→ None，
    调用方走原始字节流主路径。声明了 form-data 却缺/空 boundary → 400；
    boundary 非 ASCII 或超长 → 400（宁拒不脏写）。
    """
    raw = headers.get("Content-Type") if hasattr(headers, "get") else None
    if not raw or "multipart/form-data" not in str(raw).lower():
        return None
    for seg in str(raw).split(";")[1:]:
        key, _, val = seg.strip().partition("=")
        if key.strip().lower() != "boundary":
            continue
        bnd = val.strip().strip('"')
        if not bnd:
            break
        try:
            bnd.encode("ascii")
        except UnicodeEncodeError:
            raise _HttpError(400, "multipart boundary 非法（非 ASCII）") from None
        if len(bnd) > _BOUNDARY_MAX:
            raise _HttpError(400, "multipart boundary 非法（超长）")
        return bnd
    raise _HttpError(400, "multipart/form-data 缺 boundary（无法兜底解析）")


def _filename_of(head: bytes) -> str:
    """part 头区 → 文件名（去引号 / 去目录段 / UTF-8 宽容解码）。"""
    m = _FILENAME_RE.search(head)
    if m is None:
        return ""
    raw = m.group(1) if m.group(1) is not None else (m.group(2) or b"")
    name = raw.strip().decode("utf-8", "replace")
    return Path(name).name


class FilePart:
    """multipart 首个带 ``filename`` 的 part 的流式句柄。

    构造后 ``rfile`` 读位置停在该 part 正文起点：前导区、此前无 filename 的
    part（含其头部与正文）均已被流式消费丢弃；``filename`` 属性可直接供
    调用方做后缀预检（此时正文一字节未读）。

    ``length`` 为声明的请求体总长（Content-Length）——读取**严格不超过它**：
    socket 流的 ``read(n)`` 会阻塞凑满 n 字节，读过界即与「客户端等响应、
    服务端等字节」互相死锁（与主路径 ``save_upload_stream`` 按 remaining
    封顶同纪律）。
    """

    filename: str

    def __init__(
        self,
        rfile: BinaryIO,
        boundary: str,
        *,
        length: int,
        chunk_bytes: int = CHUNK_BYTES,
    ) -> None:
        bnd = boundary.encode("ascii")
        self._rfile = rfile
        self._chunk = chunk_bytes
        self._remaining = length
        self._dash = b"--" + bnd
        self._part_delim = b"\r\n" + b"--" + bnd
        self._buf = b""
        self._skip_preamble()
        while True:
            if self._buf.startswith(b"--"):
                raise _HttpError(400, "multipart 无文件字段（所有 part 均无 filename）")
            head = self._take_head()
            name = _filename_of(head)
            if name:
                self.filename = name
                return
            self._drain_part(None)  # 文本字段 part：整段流式丢弃

    def save_to(self, dest_dir: Path, *, max_bytes: int) -> tuple[Path, str, int]:
        """本 part 正文流式写入 ``dest_dir`` 下 `.tmp-<pid>-<rand>`。

        同步增量更新 SHA-256，返回 ``(tmp_path, sha256, size)``；语义与
        capture_actions.save_upload_stream 对齐：正文超 ``max_bytes`` → 413、
        流中断（正文未闭合即 EOF）→ 400，任何异常先清 `.tmp` 再抛。
        """
        dest_dir.mkdir(parents=True, exist_ok=True)
        tmp = dest_dir / f".tmp-{os.getpid()}-{secrets.token_hex(8)}"
        digest = hashlib.sha256()
        size = 0

        def _sink(piece: bytes) -> None:
            nonlocal size
            size += len(piece)
            if size > max_bytes:
                raise _HttpError(413, f"multipart 正文超过 {max_bytes} 字节上限")
            fh.write(piece)
            digest.update(piece)

        try:
            with tmp.open("wb") as fh:
                self._drain_part(_sink)
        except BaseException:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
        return tmp, digest.hexdigest(), size

    # ── 内部：三段扫描（前导 → 逐 part 头 → 正文/丢弃）─────────────────

    def _read_chunk(self) -> bytes | None:
        """读一块（EOF / 声明体长耗尽 → None）；不触碰缓冲——各扫描段自管拼接。"""
        if self._remaining <= 0:
            return None
        chunk = self._rfile.read(min(self._chunk, self._remaining))
        if not chunk:
            return None
        self._remaining -= len(chunk)
        return chunk

    def _skip_preamble(self) -> None:
        """消费到首个边界行（`--<boundary>`）之后；前导区封顶 64 KiB。"""
        while True:
            idx = self._buf.find(self._dash)
            if idx != -1:
                self._buf = self._buf[idx + len(self._dash):]
                return
            if len(self._buf) > _HEAD_MAX_BYTES:
                raise _HttpError(400, "multipart 前导区超限（找不到首个边界）")
            chunk = self._read_chunk()
            if chunk is None:
                raise _HttpError(400, "上传中断（multipart 缺首个边界）")
            self._buf += chunk

    def _take_head(self) -> bytes:
        """读当前 part 头区（到首个 `\r\n\r\n` 止）；缓冲推进到正文起点。"""
        while True:
            idx = self._buf.find(b"\r\n\r\n")
            if idx != -1:
                head, self._buf = self._buf[:idx], self._buf[idx + 4:]
                return head
            if len(self._buf) > _HEAD_MAX_BYTES:
                raise _HttpError(400, "multipart 头区超限（找不到头部结束）")
            chunk = self._read_chunk()
            if chunk is None:
                raise _HttpError(400, "上传中断（multipart 头区未闭合）")
            self._buf += chunk

    def _drain_part(self, sink: Callable[[bytes], None] | None) -> None:
        """扫到本 part 正文的结尾分隔符 `\r\n--<boundary>`；有 sink 则写出。

        尾部恒扣留 `len(分隔符)-1` 字节不写出——分隔符可能跨块出现，写出去
        就会把 boundary 混进正文（本模块存在的全部理由）。
        """
        delim = self._part_delim
        hold = len(delim) - 1
        buf, self._buf = self._buf, b""
        while True:
            idx = buf.find(delim)
            if idx != -1:
                if sink is not None and idx:
                    sink(buf[:idx])
                self._buf = buf[idx + len(delim):]
                return
            if len(buf) > hold:
                if sink is not None:
                    sink(buf[:-hold])
                buf = buf[-hold:]
            chunk = self._read_chunk()
            if chunk is None:
                raise _HttpError(400, "上传中断（multipart 正文先于边界结束）")
            buf += chunk


__all__ = ["FilePart", "boundary_of"]
