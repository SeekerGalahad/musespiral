"""capture_service 单测（Wave E E-S1，2026-12-10）。

覆盖：灵感落 `type=text` + `meta.sub_type=spark` + `capture_status=inbox`
（**绝不写 type=spark**）、同内容双击 → `duplicate`/`dedup`、链接/视频分类、
URL 出口形状门（回环拒）、媒体 100% 复用 `materials/upload.add_uploaded` 并去重、
`list_recent_mobile` 聚合与「不含正文/绝对路径」、`get_capture_status` **不泄漏明文
Token**。

设计正典=《musespiral-WaveE-移动端传书与碎片捕获-详细设计-2026-12-10》§3.1 L3
与 §二 D-5。零网络：URL 只做形状校验、永不请求。
"""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest

from musespiral.core.capture import model as capture_model
from musespiral.services import capture_service as cap
from musespiral.services import materials_service

SHARE_TEXT = "复制本条信息，打开【小红书】App查看精彩内容！https://www.xiaohongshu.com/explore/abc"


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    monkeypatch.delenv("MUSESPIRAL_CAPTURE_TOKEN", raising=False)
    return home


def _png_bytes(size: tuple[int, int] = (60, 30), color: tuple[int, int, int] = (120, 40, 200)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


def _png_sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ── 灵感 / 剪藏 / 链接 / 视频 ──────────────────────────────────────


def test_capture_spark_is_text_with_spark_sub_type() -> None:
    out = cap.capture_item(
        {"kind": "auto", "text": "手机随手记一条灵感", "tags": ["灵感"], "client": "android_pwa"}
    )
    assert out["status"] == "created" and out["dedup"] is False
    row = out["material"]
    assert row["type"] == "text"  # MATERIAL_TYPES 冻结：绝不写 type=spark
    assert row["payload"]["meta"]["sub_type"] == "spark"
    assert row["payload"]["meta"]["capture_status"] == capture_model.CAPTURE_STATUS_INBOX
    assert materials_service.get_material(row["id"]) is not None  # 真落库


def test_capture_item_is_idempotent(tmp_path: Path) -> None:
    a = cap.capture_item({"text": "同一条灵感"})
    b = cap.capture_item({"text": "同一条灵感"})
    assert b["status"] == "duplicate" and b["dedup"] is True
    assert b["material"]["id"] == a["material"]["id"]


def test_capture_link_and_video_classification() -> None:
    link = cap.capture_item({"text": SHARE_TEXT})
    assert link["material"]["type"] == "link"
    video = cap.capture_item({"text": "看这个", "url": "https://www.bilibili.com/video/BV1xx"})
    assert video["material"]["type"] == "video"
    assert video["material"]["payload"]["url"] == "https://www.bilibili.com/video/BV1xx"


def test_capture_rejects_loopback_and_ip_literal_url() -> None:
    with pytest.raises(capture_model.CaptureError):
        cap.capture_item({"text": "x", "url": "http://127.0.0.1/a", "kind": "link"})
    with pytest.raises(capture_model.CaptureError):
        cap.capture_item({"text": "x", "url": "https://user:pass@example.com/a", "kind": "link"})


def test_capture_rejects_empty_payload() -> None:
    with pytest.raises(capture_model.CaptureError, match="空捕获"):
        cap.capture_item({"text": "", "url": ""})


# ── 媒体：100% 复用 add_uploaded ───────────────────────────────────


def test_capture_media_reuses_upload_and_dedups() -> None:
    png = _png_bytes()
    first = cap.capture_media(png, name="shot.png")
    assert first["status"] == "created" and first["dedup"] is False
    assert first["material"]["type"] == "image"
    # 幂等锚 upload://sha256:<hash> → 同图重传赴既有行
    assert first["material"]["origin"]["uri"] == f"upload://sha256:{_png_sha(png)}"
    second = cap.capture_media(png, name="again.png")
    assert second["dedup"] is True and second["material"]["id"] == first["material"]["id"]


def test_capture_media_rejects_non_bytes() -> None:
    with pytest.raises(ValueError, match="字节"):
        cap.capture_media("not bytes")  # type: ignore[arg-type]


# ── 最近清单 + 捕获状态 ────────────────────────────────────────────


def test_list_recent_mobile_aggregates_books_and_captures(tmp_path: Path) -> None:
    from musespiral.services import localbook_service as svc

    text = "作者：测试君\n\n第一章 甲\n正文一\n\n第二章 乙\n正文二\n\n第三章 丙\n正文三\n"
    data = text.encode("utf-8")
    tmp = tmp_path / ".tmp-book.txt"
    tmp.write_bytes(data)
    book = svc.add_uploaded_book(tmp, "星河彼岸.txt", hashlib.sha256(data).hexdigest())
    cap.capture_item({"text": "灵感一"})
    cap.capture_item({"text": "灵感二"})

    rec = cap.list_recent_mobile(limit=10)
    assert rec["ok"] is True
    assert rec["inbox_unread"] == 2
    assert len(rec["captures"]) == 2
    assert {"sub_type", "title", "type", "fetched_at"} <= set(rec["captures"][0])
    # title 落点=origin.title（冻结 schema）：清单标题必须有值，不再退化为显示 id
    titles = {c["title"] for c in rec["captures"]}
    assert titles == {"灵感一", "灵感二"}
    assert rec["books"][0]["id"] == book["id"]
    assert "path" not in rec["books"][0]  # 不暴露绝对路径


def test_list_recent_mobile_limit_clamped() -> None:
    for i in range(3):
        cap.capture_item({"text": f"灵感 {i}"})
    rec = cap.list_recent_mobile(limit=1)
    assert len(rec["captures"]) == 1 and rec["inbox_unread"] == 3


def test_get_capture_status_never_leaks_plaintext_token(monkeypatch) -> None:
    secret = "ms_cap_" + "z" * 43
    monkeypatch.setenv("MUSESPIRAL_CAPTURE_TOKEN", secret)
    status = cap.get_capture_status()
    assert status["ok"] is True
    assert status["token"]["configured"] is True
    assert status["token"]["hint"].startswith("ms_cap_***")
    assert "allowed_origins" in status
    dumped = json.dumps(status, ensure_ascii=False)
    assert secret not in dumped  # 明文令牌绝不出现
