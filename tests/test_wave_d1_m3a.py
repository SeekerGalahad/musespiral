"""D1-M3a：edge 失败后退到本机 HTTP，或用本地 MP3 挂接。零真实出网。"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from click.testing import CliRunner

from musespiral.cli import cli
from musespiral.core.tts.provider import parse_srt_cues, validate_tts_config
from musespiral.services.publish import tts_provider_service as provider
from musespiral.services.publish.tts_service import (
    TTSRateLimitError,
    TTSServiceError,
    TTSSynthesisError,
    synthesize_article,
)
from musespiral.services.tts_service import TTSRateLimitError as RateLimit

MP3 = b"\xff\xfb\x90\x00" + b"\x11" * 32
SRT = "1\n00:00:01,000 --> 00:00:02,500\n你好\n\n2\n00:00:03,000 --> 00:00:04,000\n世界\n"


class _Handler(BaseHTTPRequestHandler):
    payload = MP3
    redirect = ""
    seen: dict = {}

    def do_POST(self) -> None:  # noqa: N802
        raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        type(self).seen = json.loads(raw.decode("utf-8"))
        if type(self).redirect:
            self.send_response(302)
            self.send_header("Location", type(self).redirect)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "audio/mpeg")
        self.end_headers()
        self.wfile.write(type(self).payload)

    def log_message(self, fmt: str, *args) -> None:
        return


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("MUSESPIRAL_HOME", str(folder))
    return folder


@pytest.fixture
def article(tmp_path: Path) -> Path:
    path = tmp_path / "post.md"
    path.write_text("---\ntitle: 标题\n---\n\n第一段正文。\n\n```python\nprint('不应被朗读')\n```\n", encoding="utf-8")
    return path


def _server() -> tuple[ThreadingHTTPServer, str]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    return httpd, f"http://127.0.0.1:{port}/v1/audio/speech"


def _write_cfg(home: Path, url: str, order: list[str] | None = None) -> None:
    (home / "tts.json").write_text(json.dumps({
        "backend": "edge",
        "fallback_order": order or ["edge", "local_http"],
        "local_http": {"base_url": url, "model": "kokoro", "voice": "zf_xiaobei", "timeout_s": 5},
    }), encoding="utf-8")


def test_loopback_url_rejects_other_hosts() -> None:
    for url in ("http://localhost:8880/v1", "http://169.254.169.254/", "https://127.0.0.1/v1", "http://user:pw@127.0.0.1/v1"):
        with pytest.raises(ValueError):
            validate_tts_config({"backend": "local_http", "fallback_order": ["local_http"], "local_http": {"base_url": url}})


def test_parse_srt_and_reject_bad_timeline() -> None:
    cues = parse_srt_cues(SRT)
    assert cues[0]["text"] == "你好" and cues[1]["index"] == 2
    with pytest.raises(ValueError):
        parse_srt_cues("1\nnot a time\n你好\n")


def test_missing_file_does_not_call_local(monkeypatch: pytest.MonkeyPatch, home: Path, article: Path) -> None:
    monkeypatch.setattr(
        "musespiral.services.publish.tts_service.synthesize",
        lambda *args, **kwargs: (_ for _ in ()).throw(TTSSynthesisError("语音合成失败")),
    )
    monkeypatch.setattr(provider, "synthesize_local_http", lambda *args, **kwargs: pytest.fail("不应连本地"))
    with pytest.raises(TTSSynthesisError, match="语音合成失败"):
        synthesize_article(article)


def test_rate_limit_falls_back_to_local_mp3(monkeypatch: pytest.MonkeyPatch, home: Path, article: Path) -> None:
    httpd, url = _server()
    try:
        _Handler.redirect = ""
        _Handler.payload = MP3
        _write_cfg(home, url)
        before = article.read_bytes()
        monkeypatch.setattr(provider, "synthesize", lambda *args, **kwargs: (_ for _ in ()).throw(RateLimit("被限流")))
        result = provider.synthesize_with_fallback(article)
        assert result["backend"] == "local_http" and result["degraded"] is True
        assert (article.with_suffix(".mp3")).read_bytes() == MP3
        assert article.read_bytes() == before
        assert "不应被朗读" not in _Handler.seen["input"]
        assert "第一段正文" in _Handler.seen["input"]
    finally:
        httpd.shutdown()


def test_redirect_off_loopback_is_refused(monkeypatch: pytest.MonkeyPatch, home: Path, article: Path) -> None:
    httpd, url = _server()
    try:
        _Handler.redirect = "http://169.254.169.254/latest"
        _write_cfg(home, url)
        monkeypatch.setattr(provider, "synthesize", lambda *args, **kwargs: (_ for _ in ()).throw(TTSRateLimitError("被限流")))
        with pytest.raises(TTSSynthesisError, match="127.0.0.1"):
            provider.synthesize_with_fallback(article)
        assert not article.with_suffix(".mp3").exists()
    finally:
        httpd.shutdown()
        _Handler.redirect = ""


def test_external_audio_does_not_open_socket(monkeypatch: pytest.MonkeyPatch, home: Path, article: Path) -> None:
    _write_cfg(home, "http://127.0.0.1:9/v1", ["edge", "external_audio"])
    monkeypatch.setattr(provider, "synthesize", lambda *args, **kwargs: (_ for _ in ()).throw(TTSSynthesisError("edge 失败")))
    monkeypatch.setattr(provider, "synthesize_local_http", lambda *args, **kwargs: pytest.fail("不应连本地"))
    with pytest.raises(TTSSynthesisError, match="tts import"):
        provider.synthesize_with_fallback(article)


def test_import_plays_through_existing_file_route(tmp_path: Path, article: Path) -> None:
    audio = tmp_path / "in.mp3"
    audio.write_bytes(MP3)
    srt = tmp_path / "in.srt"
    srt.write_text(SRT, encoding="utf-8")
    result = provider.import_external_audio(article, audio, srt)
    assert result["cues"] == 2
    assert article.with_suffix(".srt").read_text(encoding="utf-8") == SRT
    from musespiral.studio.actions import _reset_runner
    from musespiral import studio

    _reset_runner()
    httpd = studio.make_server(article.parent, port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        import http.client
        host, port = httpd.server_address[:2]
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", "/api/tts/file?id=post.mp3")
        resp = conn.getresponse()
        body = resp.read()
        assert resp.status == 200 and body == MP3
        conn.close()
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)
        _reset_runner()


def test_bad_srt_keeps_existing_mp3(tmp_path: Path, article: Path) -> None:
    marker = article.with_suffix(".mp3")
    marker.write_bytes(MP3)
    audio = tmp_path / "other.mp3"
    audio.write_bytes(b"\xff\xfb" + b"\x22" * 16)
    srt = tmp_path / "bad.srt"
    srt.write_text("nope", encoding="utf-8")
    with pytest.raises(TTSServiceError):
        provider.import_external_audio(article, audio, srt)
    assert marker.read_bytes() == MP3


def test_cli_voice_before_article_and_import(monkeypatch: pytest.MonkeyPatch, home: Path, article: Path, tmp_path: Path) -> None:
    import edge_tts

    class _Fake:
        def __init__(self, text: str, voice: str, *, rate: str = "+0%", **kwargs) -> None:
            self.voice = voice

        def save_sync(self, audio_fname, metadata_fname=None) -> None:  # noqa: ANN001
            Path(audio_fname).write_bytes(MP3)

    monkeypatch.setattr(edge_tts, "Communicate", _Fake)
    spoken = CliRunner().invoke(cli, ["tts", "--voice", "zh-CN-XiaoxiaoNeural", str(article)])
    assert spoken.exit_code == 0, spoken.output
    audio = tmp_path / "clip.mp3"
    audio.write_bytes(MP3)
    imported = CliRunner().invoke(cli, ["tts", "import", str(article), "--audio", str(audio)])
    assert imported.exit_code == 0, imported.output
    status = CliRunner().invoke(cli, ["tts", "status"])
    assert status.exit_code == 0 and "存在 False" in status.output


def test_loopback_url_rejects_empty_userinfo_bad_port_and_control_chars() -> None:
    from musespiral.infra.tts_local import LocalTTSError, synthesize_local_http

    bad_urls = (
        "http://@127.0.0.1/v1",
        "http://:@127.0.0.1/v1",
        "http://127.0.0.1:abc/v1",
        "http://127.0.0.1:99999/v1",
        "http://127.0.0.1:0/v1",
        "http://127.0.0.1:8880/v1\r\nX: 1",
        "http://127.0.0.1:8880/v1 bad",
    )
    for url in bad_urls:
        with pytest.raises(ValueError):
            validate_tts_config({"backend": "local_http", "fallback_order": ["local_http"], "local_http": {"base_url": url}})
        with pytest.raises(LocalTTSError):
            synthesize_local_http("你好", url, "kokoro", "zf_xiaobei", 5)


def test_local_http_bypasses_system_proxy(monkeypatch: pytest.MonkeyPatch, home: Path, article: Path) -> None:
    httpd, url = _server()
    try:
        _Handler.redirect = ""
        _Handler.payload = MP3
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
        monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
        _write_cfg(home, url)
        monkeypatch.setattr(provider, "synthesize", lambda *args, **kwargs: (_ for _ in ()).throw(RateLimit("被限流")))
        result = provider.synthesize_with_fallback(article)
        assert result["backend"] == "local_http" and result["degraded"] is True
    finally:
        httpd.shutdown()


def test_cfg_backend_takes_priority_over_fallback_order(monkeypatch: pytest.MonkeyPatch, home: Path, article: Path) -> None:
    httpd, url = _server()
    try:
        _Handler.redirect = ""
        _Handler.payload = MP3
        (home / "tts.json").write_text(json.dumps({
            "backend": "local_http",
            "fallback_order": ["edge", "local_http"],
            "local_http": {"base_url": url, "model": "kokoro", "voice": "zf_xiaobei", "timeout_s": 5},
        }), encoding="utf-8")
        monkeypatch.setattr(provider, "synthesize", lambda *args, **kwargs: pytest.fail("不应先走 edge"))
        result = provider.synthesize_with_fallback(article)
        assert result["backend"] == "local_http" and result["degraded"] is False
    finally:
        httpd.shutdown()


def test_bom_srt_parses_and_invalid_utf8_srt_raises_service_error(tmp_path: Path, article: Path) -> None:
    cues = parse_srt_cues("\ufeff" + SRT)
    assert len(cues) == 2 and cues[0]["index"] == 1
    audio = tmp_path / "in.mp3"
    audio.write_bytes(MP3)
    bad_srt = tmp_path / "gbk.srt"
    bad_srt.write_bytes(b"\xff\xfe\x80\x81")
    with pytest.raises(TTSServiceError, match="UTF-8"):
        provider.import_external_audio(article, audio, bad_srt)


def test_import_rejects_oversized_audio(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, article: Path) -> None:
    audio = tmp_path / "big.mp3"
    audio.write_bytes(MP3)
    monkeypatch.setattr(provider, "_MAX_AUDIO_BYTES", 8)
    with pytest.raises(TTSServiceError, match="20MiB"):
        provider.import_external_audio(article, audio)
