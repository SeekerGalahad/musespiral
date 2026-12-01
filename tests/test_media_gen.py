"""G1 文生图（media_gen 唯一出口 + preview/adopt/verify）+ F1 AI 治理读面测试。

红线对齐（G1 工作流契约，调研 §四/§七 A-1~A-5）：
  - 白名单拒绝（host ∉ 允许集 / 非 https，零网络请求即拒）；
  - preview 零落盘（materials.jsonl 字节断言 + 服务端临时文件存在）；
  - 采纳形状全对（AI-GENERATED / meta.ai_generated / chain generate /
    enabled=false / AI 虚拟源）+ PNG tEXt 四键（GB 45438-2025）；
  - 密钥 canary 零回显（错误文本/CLI 输出/落库行/预览 sidecar 全零命中）；
  - 双形态（b64_json 优先 + URL 下载兜底）；
  - seed+params 透传（model/prompt/response_format 安全键强制）；Studio 动作层
    params 白名单只认 negative_prompt（P-2 2026-11-29，未知键/超长/非字符串 400）；
  - GET /api/ai/usage 与 CLI `musespiral ai usage` 同数（summarize 单一权威）；
  - 全程 mock 网络（FakeOpener 注入 / 服务层接缝 monkeypatch）——零真实请求。
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import io
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

import pytest
from click.testing import CliRunner
from PIL import Image

from musespiral import studio
from musespiral.commands.ai_cmds import ai
from musespiral.commands.media_cmds import media
from musespiral.core.materials import model as material_model
from musespiral.infra import media_gen
from musespiral.infra.ai import usage as usage_mod
from musespiral.infra.media_gen import ALLOWED_HOSTS, MediaGenError
from musespiral.services import media_gen_service

CANARY = "sk-CANARY-a1b2c3d4e5f6g7h8"


# ── 隔离与替身 ──────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """状态目录指向 tmp_path，绝不读写 ~/.musespiral。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "musespiral-home"))


def _png_bytes(color=(200, 30, 40), size=(10, 8)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


class _Resp:
    """替身 HTTPResponse：.status/.read()，上下文管理器形态。"""

    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_Resp":
        return self

    def __exit__(self, *args: object) -> bool:
        return False


class FakeOpener:
    """替身 urllib.request：按 URL 前缀路由；全程记录请求（测试断言面）。"""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.routes: list[tuple[str, object]] = []  # (url 片段, handler(req)→(status, body))

    def route(self, fragment: str, handler) -> None:
        self.routes.append((fragment, handler))

    def urlopen(self, req, timeout: int = 0):
        self.calls.append(
            {
                "method": req.method,
                "url": req.full_url,
                "body": req.data,
                "headers": {k.lower(): v for k, v in req.header_items()},
                "timeout": timeout,
            }
        )
        for fragment, handler in self.routes:
            if fragment in req.full_url:
                status, body = handler(req)
                return _Resp(status, body)
        raise AssertionError(f"测试替身未覆盖该 URL（未发生真实网络）: {req.full_url}")


def _write_media_profile(
    *, base_url: str = "https://api.siliconflow.cn/v1",
    api_key: str = CANARY, model: str = "FLUX.1-schnell", name: str = "siliconflow",
) -> None:
    """写一份 media 域档案（独立命名空间 media_profiles/media_default——
    评审修正 2026-11-17：不进 chat TASKS/routing；canary key 供零回显断言）。"""
    from musespiral import config

    home = config.home_dir()
    home.mkdir(parents=True, exist_ok=True)
    (home / "ai.json").write_text(
        json.dumps(
            {
                "media_default": name,
                "media_profiles": {
                    name: {"base_url": base_url, "api_key": api_key, "model": model}
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def _b64_response(png: bytes, model: str = "FLUX.1-schnell") -> bytes:
    return json.dumps(
        {"data": [{"b64_json": base64.b64encode(png).decode("ascii")}], "model": model}
    ).encode("utf-8")


def _ok_opener(png: bytes) -> FakeOpener:
    op = FakeOpener()
    op.route("api.siliconflow.cn/v1/images/generations", lambda req: (200, _b64_response(png)))
    return op


# 硅基流动真实响应形状（官方 OpenAPI：images[].url，恒不返回 b64；URL 一小时有效）
def _sf_url_response(url: str = "https://sf-cdn.example.com/out/1.png") -> bytes:
    return json.dumps({"images": [{"url": url}], "seed": 7, "timings": {"inference": 1.2}}).encode()


def _sf_ok_opener(png: bytes) -> FakeOpener:
    """硅基流动端点：POST 回 images[].url，随后 GET 该 URL 下载成图。"""
    op = FakeOpener()
    op.route("api.siliconflow.cn/v1/images/generations", lambda req: (200, _sf_url_response()))
    op.route("sf-cdn.example.com/out/1.png", lambda req: (200, png))
    return op


DASHSCOPE = "https://dashscope.aliyuncs.com/compatible-mode/v1"


def _write_openai_profile(**overrides) -> None:
    """OpenAI 兼容端点（DashScope compatible-mode）：走 OpenAI 形状的那条传输。"""
    kwargs = {"base_url": DASHSCOPE, "name": "dashscope"}
    kwargs.update(overrides)
    _write_media_profile(**kwargs)


# ── 白名单（提交期零网络即拒）──────────────────────────────


def test_whitelist_rejects_foreign_host() -> None:
    """media 档案手滑填 chat 域端点（deepseek）→ 白名单拒（零网络）。"""
    _write_media_profile(base_url="https://api.deepseek.com/v1", name="chatmix")
    with pytest.raises(MediaGenError, match="白名单"):
        media_gen.generate_image(prompt="一只橘猫", opener=FakeOpener())


def test_whitelist_rejects_http_scheme() -> None:
    """非 https 端点 → 拒（零出网纪律：明文出网被禁）。"""
    _write_media_profile(base_url="http://api.siliconflow.cn/v1")
    with pytest.raises(MediaGenError, match="https"):
        media_gen.generate_image(prompt="一只橘猫", opener=FakeOpener())


def test_whitelist_hosts_are_provider_domains() -> None:
    """白名单=预设表派生（SiliconFlow 先行 + DashScope 档案位，单一事实源）。"""
    assert ALLOWED_HOSTS == frozenset(
        {"api.siliconflow.cn", "api.siliconflow.com", "dashscope.aliyuncs.com"}
    )
    assert media_gen.PROVIDERS["siliconflow"] == "https://api.siliconflow.cn/v1"
    # 国际站（2026-12-01）：两站 key 不通用，国际站 key 打 .cn 一律 401
    assert media_gen.PROVIDERS["siliconflow-intl"] == "https://api.siliconflow.com/v1"
    assert "dashscope" in media_gen.PROVIDERS  # 档案位（调研 §五 裁决 2）


def test_unconfigured_readable_error() -> None:
    """未配置 → 可读引导（指向 musespiral media config）。"""
    with pytest.raises(MediaGenError, match="musespiral media config"):
        media_gen.generate_image(prompt="一只橘猫", opener=FakeOpener())


# ── 双形态 + 参数透传（A-1/A-3）───────────────────────────


def test_openai_transport_b64_json_primary_form() -> None:
    """OpenAI 形状（DashScope compatible-mode）：显式请求 b64_json，响应 b64_json 直接解码。"""
    _write_openai_profile(model="wanx-v1")
    png = _png_bytes()
    op = FakeOpener()
    op.route("dashscope.aliyuncs.com/compatible-mode/v1/images/generations", lambda req: (200, _b64_response(png)))
    result = media_gen.generate_image(prompt=" 一只橘猫 ", opener=op)
    assert result["format"] == "png"
    assert result["data"] == png
    assert result["provider"] == "dashscope"
    assert result["model"] == "wanx-v1"
    assert result["size"] == "1024x1024"  # OpenAI 传输原样发出
    (call,) = op.calls
    assert call["url"] == DASHSCOPE + "/images/generations"
    body = json.loads(call["body"])
    assert body["response_format"] == "b64_json"  # A-1 显式请求
    assert body["n"] == 1
    assert body["prompt"] == "一只橘猫"  # strip 归一
    assert body["size"] == "1024x1024"
    assert "seed" not in body  # 未给不携带


def test_siliconflow_request_shape() -> None:
    """硅基流动形状（2026-12-01 按官方 OpenAPI 核实）：image_size、无 n/response_format、
    model 归一为完整 ID、响应 images[].url 下载成图。

    此前照搬 OpenAI 形状——FLUX.1 因缺 image_size 直接 400；image_size 有默认值的
    模型则先扣费生成、再在解析 data[] 时失败。
    """
    _write_media_profile()  # 旧默认写法 FLUX.1-schnell：验证别名归一
    png = _png_bytes()
    op = _sf_ok_opener(png)
    result = media_gen.generate_image(prompt=" 一只橘猫 ", opener=op)
    assert result["data"] == png and result["format"] == "png"
    assert result["provider"] == "siliconflow"
    assert result["model"] == "black-forest-labs/FLUX.1-schnell"
    assert result["size"] == "1024x1024"
    (post, get) = op.calls
    assert post["url"] == "https://api.siliconflow.cn/v1/images/generations"
    assert get["method"] == "GET"  # images[].url → 立即下载（URL 一小时有效）
    body = json.loads(post["body"])
    assert body == {
        "model": "black-forest-labs/FLUX.1-schnell",
        "prompt": "一只橘猫",
        "image_size": "1024x1024",
    }


def test_siliconflow_international_endpoint_same_dialect() -> None:
    """国际站预设：同一套方言，只是主机不同；白名单放行、传输判定为硅基流动。"""
    _write_media_profile(base_url=media_gen.PROVIDERS["siliconflow-intl"], name="siliconflow-intl",
                         model="Qwen/Qwen-Image")
    png = _png_bytes()
    op = FakeOpener()
    op.route("api.siliconflow.com/v1/images/generations", lambda req: (200, _sf_url_response()))
    op.route("sf-cdn.example.com/out/1.png", lambda req: (200, png))
    result = media_gen.generate_image(prompt="x", size="1024x1024", opener=op)
    assert result["data"] == png and result["provider"] == "siliconflow-intl"
    (post,) = [c for c in op.calls if c["method"] == "POST"]
    assert post["url"] == "https://api.siliconflow.com/v1/images/generations"
    assert json.loads(post["body"]) == {"model": "Qwen/Qwen-Image", "prompt": "x", "image_size": "1328x1328"}


@pytest.mark.parametrize("model, requested, expected", [
    # FLUX.1-schnell：枚举值（官方 OpenAPI）。上层通用像素串全部不在表里
    ("black-forest-labs/FLUX.1-schnell", "1024x1024", "1024x1024"),
    ("black-forest-labs/FLUX.1-schnell", "1536x864", "1024x576"),     # 16:9
    ("black-forest-labs/FLUX.1-schnell", "864x1536", "576x1024"),     # 9:16
    ("black-forest-labs/FLUX.1-schnell", "1536x1024", "768x512"),     # 3:2
    ("black-forest-labs/FLUX.1-schnell", "896x1152", "768x1024"),     # ≈3:4 就近折算
    # FLUX.1-dev：上限 2,359,296 像素，通用像素串在预算内
    ("black-forest-labs/FLUX.1-dev", "1536x864", "1536x864"),
    ("black-forest-labs/FLUX.1-dev", "864x1536", "864x1536"),
    # FLUX.2：1:1 只有 512x512
    ("black-forest-labs/FLUX.2-pro", "1024x1024", "512x512"),
    ("black-forest-labs/FLUX.2-flex", "1536x1024", "1024x768"),       # 3:2 → 就近的 4:3
    # Qwen-Image：官方推荐值
    ("Qwen/Qwen-Image", "1024x1024", "1328x1328"),
    ("Qwen/Qwen-Image", "1536x864", "1664x928"),
    ("Qwen/Qwen-Image", "864x1536", "928x1664"),
    ("Qwen/Qwen-Image", "1536x1024", "1584x1056"),
    # Z-Image：官方推荐值
    ("Tongyi-MAI/Z-Image-Turbo", "1536x864", "1024x576"),
    ("Tongyi-MAI/Z-Image-Turbo", "896x1152", "768x1024"),
    # 表外模型：像素串原样透传，不替它猜
    ("Kwai-Kolors/Kolors", "1536x864", "1536x864"),
    # 非法尺寸：回该家族的 1:1
    ("black-forest-labs/FLUX.1-schnell", "abc", "1024x1024"),
    ("Qwen/Qwen-Image", "0x0", "1328x1328"),
])
def test_siliconflow_size_vocabulary(model: str, requested: str, expected: str) -> None:
    """通用像素串 → 该模型家族受支持的 image_size（按长宽比就近）。

    这是「先扣费后失败」之外的第二个真实故障：上层 RATIO_SIZES 的 1536x864 等值
    不在任何家族的列表里，FLUX.1-schnell 是枚举 → 直接 400。
    """
    _write_media_profile(model=model)
    op = _sf_ok_opener(_png_bytes())
    result = media_gen.generate_image(prompt="x", size=requested, opener=op)
    body = json.loads(op.calls[0]["body"])
    assert body["image_size"] == expected, body
    assert "size" not in body
    assert result["size"] == expected  # 旁车据此记实际发出的尺寸


def test_siliconflow_flux_1_1_pro_uses_width_height() -> None:
    """FLUX-1.1-pro 家族不用 image_size，是整数 width / height（32 的倍数，256–1440）。"""
    _write_media_profile(model="black-forest-labs/FLUX-1.1-pro")
    op = _sf_ok_opener(_png_bytes())
    media_gen.generate_image(prompt="x", size="1024x576", opener=op)
    body = json.loads(op.calls[0]["body"])
    assert (body["width"], body["height"]) == (1024, 576)
    assert "image_size" not in body
    # 超出 1440 的边被夹回，且仍是 32 的倍数
    media_gen.generate_image(prompt="x", size="1600x900", opener=op)
    body = json.loads(op.calls[2]["body"])  # calls = POST, GET(下载), POST, GET
    assert (body["width"], body["height"]) == (1440, 896)
    assert body["width"] % 32 == 0 and body["height"] % 32 == 0


@pytest.mark.parametrize("raw, canonical", [
    ("FLUX.1-schnell", "black-forest-labs/FLUX.1-schnell"),          # CLI 旧默认值
    ("flux.1-schnell", "black-forest-labs/FLUX.1-schnell"),
    ("black-forest-labs/FLUX.1-schnell", "black-forest-labs/FLUX.1-schnell"),
    ("black-forest-labs/flux.1-dev", "black-forest-labs/FLUX.1-dev"),  # 大小写归一
    ("Qwen-Image", "Qwen/Qwen-Image"),
    ("Qwen/Qwen-Image", "Qwen/Qwen-Image"),
    ("Z-Image-Turbo", "Tongyi-MAI/Z-Image-Turbo"),
    ("Tongyi-MAI/Z-Image-Turbo", "Tongyi-MAI/Z-Image-Turbo"),
    ("Kwai-Kolors/Kolors", "Kwai-Kolors/Kolors"),                     # 表外原样
    ("some-vendor/Qwen-Image-Edit", "some-vendor/Qwen-Image-Edit"),   # 最后一段是前缀而非整词，不归一
])
def test_siliconflow_model_alias_normalized(raw: str, canonical: str) -> None:
    """档案里的模型名 → 完整 ID（整串与最后一段各匹配一次；表外只 strip）。"""
    assert media_gen.siliconflow_model(raw) == canonical
    _write_media_profile(model=raw)
    op = _sf_ok_opener(_png_bytes())
    result = media_gen.generate_image(prompt="x", opener=op)
    assert json.loads(op.calls[0]["body"])["model"] == canonical
    assert result["model"] == canonical


def test_transport_for() -> None:
    """base_url → 传输方言：只有硅基流动预设走硅基流动形状，其余（含自定义）走 OpenAI。"""
    assert media_gen.transport_for("https://api.siliconflow.cn/v1") == "siliconflow"
    assert media_gen.transport_for("https://api.siliconflow.cn/v1/") == "siliconflow"
    assert media_gen.transport_for("https://api.siliconflow.com/v1") == "siliconflow"  # 国际站同一方言
    assert media_gen.transport_for("https://api.siliconflow.com/v1/") == "siliconflow"
    assert media_gen.transport_for("https://api.siliconflow.com.evil.cn/v1") == "openai"  # 主机精确
    assert media_gen.transport_for(media_gen.PROVIDERS["dashscope"]) == "openai"
    assert media_gen.transport_for("") == "openai"


def test_generation_timeout_outlasts_gateway_504() -> None:
    """客户端超时必须晚于硅基流动网关自己的 504（实测 ~121s，2026-12-01）：
    早一步就会把服务端的「Model service timeout」换成含糊的 TimeoutError。"""
    assert media_gen.TIMEOUT_SECONDS >= 150
    op = _sf_ok_opener(_png_bytes())
    _write_media_profile()
    media_gen.generate_image(prompt="x", opener=op)
    assert op.calls[0]["timeout"] == media_gen.TIMEOUT_SECONDS  # 真实走的就是这个值


@pytest.mark.parametrize("shape", ["siliconflow", "openai"])
def test_url_fallback_download(shape: str) -> None:
    """URL 形态 → 下载兜底：SSRF 门放行的 https CDN 可下；两种响应形状都认。"""
    if shape == "siliconflow":
        _write_media_profile()
        response = _sf_url_response("https://cdn.example.com/files/x.png")
        route = "api.siliconflow.cn/v1/images/generations"
    else:
        _write_openai_profile()
        response = json.dumps({"data": [{"url": "https://cdn.example.com/files/x.png"}]}).encode()
        route = "dashscope.aliyuncs.com/compatible-mode/v1/images/generations"
    png = _png_bytes(color=(1, 2, 3))
    op = FakeOpener()
    op.route(route, lambda req: (200, response))
    op.route("cdn.example.com/files/x.png", lambda req: (200, png))
    result = media_gen.generate_image(prompt="夜景", opener=op)
    assert result["data"] == png and result["format"] == "png"
    assert [c["method"] for c in op.calls] == ["POST", "GET"]  # 先生成后下载


def test_url_fallback_rejects_private_target() -> None:
    """下载兜底过 SSRF 门：内网/回环 URL 拒（fetcher.assert_public_url 同道门）。"""
    _write_media_profile()
    op = FakeOpener()
    op.route(
        "images/generations",
        lambda req: (200, _sf_url_response("https://127.0.0.1:8443/evil.png")),
    )
    with pytest.raises(MediaGenError, match="SSRF"):
        media_gen.generate_image(prompt="夜景", opener=op)


def test_seed_and_params_passthrough() -> None:
    """seed 可选 + params 透传（A-3）；安全键 model/prompt/response_format 强制。

    本联断言的是 infra 层（media_gen.generate_image）的透传与安全键强制——
    P-2（2026-11-29）的 negative_prompt 白名单在 studio 动作层（HTTP 面），
    不改变 infra 的透传能力（W2 才按方言决定是否发送负向）。
    """
    _write_media_profile()
    op = FakeOpener()
    op.route("images/generations", lambda req: (200, _b64_response(_png_bytes())))
    media_gen.generate_image(
        prompt="橘猫", size="768x768", seed=42,
        params={"guidance": 3.5, "negative_prompt": "模糊", "model": "evil", "response_format": "url"},
        opener=op,
    )
    body = json.loads(op.calls[0]["body"])
    assert body["seed"] == 42
    assert body["guidance"] == 3.5  # 未列入 OpenAI 专有键的，照透传
    assert body["negative_prompt"] == "模糊"
    assert body["image_size"] == "1024x1024"  # 768x768（1:1）折到 FLUX.1-schnell 的 1:1 档
    assert body["model"] == "black-forest-labs/FLUX.1-schnell"  # 透传不覆盖安全键
    # OpenAI 专有键在硅基流动是未知字段：不带入
    assert not {"size", "response_format", "n"} & set(body)


def test_api_key_only_in_authorization_header() -> None:
    """api_key 只进 Authorization 头：不出现在 URL/请求体。"""
    _write_media_profile()
    op = _ok_opener(_png_bytes())
    media_gen.generate_image(prompt="x", opener=op)
    (call,) = op.calls
    assert call["headers"]["authorization"] == f"Bearer {CANARY}"
    assert CANARY not in call["url"]
    assert CANARY not in call["body"].decode("utf-8")


def test_both_forms_missing_rejected() -> None:
    """响应既无 b64_json 也无 url → 可读拒绝。"""
    _write_media_profile()
    op = FakeOpener()
    op.route("images/generations", lambda req: (200, b'{"data":[{}]}'))
    with pytest.raises(MediaGenError, match="双形态"):
        media_gen.generate_image(prompt="x", opener=op)


def test_non_image_payload_rejected() -> None:
    """返回非图片字节（文本伪图）→ 魔数复核拒。"""
    _write_media_profile()
    op = FakeOpener()
    op.route(
        "images/generations",
        lambda req: (200, _b64_response(b"<svg onload=alert(1)>not-an-image")),
    )
    with pytest.raises(MediaGenError, match="不是受支持的图片格式"):
        media_gen.generate_image(prompt="x", opener=op)


# ── preview 零落盘 / adopt 落库形状 + tEXt ─────────────────


def _materials_path() -> Path:
    from musespiral import config

    return config.home_dir() / "materials" / "materials.jsonl"


def test_preview_zero_material_writes() -> None:
    """红线：preview 后 materials.jsonl 字节不变 + 服务端临时文件存在。"""
    _write_media_profile()
    before = _materials_path().read_bytes() if _materials_path().exists() else None
    result = media_gen_service.preview("极简主义封面，留白", size="1024x1024", opener=_ok_opener(_png_bytes()))
    assert result["preview_id"] and len(result["preview_id"]) == 16
    assert result["url"] == f"/api/media/preview?id={result['preview_id']}"
    assert result["width"] == 10 and result["height"] == 8 and result["format"] == "png"
    after = _materials_path().read_bytes() if _materials_path().exists() else None
    assert after == before  # 零落 materials（红线）
    directory = media_gen_service.preview_dir()
    assert (directory / f"{result['preview_id']}.png").is_file()  # A-2 临时文件
    sidecar = json.loads((directory / f"{result['preview_id']}.json").read_text(encoding="utf-8"))
    assert sidecar["prompt"] == "极简主义封面，留白"
    assert sidecar["model"] == "black-forest-labs/FLUX.1-schnell"  # 归一为完整 ID
    assert CANARY not in json.dumps(sidecar)  # sidecar 零密钥


def test_adopt_full_shape_with_text_chunk() -> None:
    """采纳形状全对：四枚举位 + chain generate + enabled=false + tEXt 四键。"""
    _write_media_profile()
    png = _png_bytes()
    pre = media_gen_service.preview("赛博朋克城市夜景", opener=_ok_opener(png))
    result = media_gen_service.adopt(pre["preview_id"], title="城市之夜")
    mat = result["material"]
    assert result["ok"] is True and result["dedup"] is False
    assert mat["type"] == "image"
    assert mat["license"] == "AI-GENERATED"  # 裁决 1：第四枚举
    assert mat["origin"]["source_id"] == "ai_gen"
    assert mat["origin"]["uri"].startswith("generate://sha256:")
    assert mat["provenance"] == {"chain": [{"from_id": "ai", "op": "generate"}], "derived_from": []}
    assert mat["triage"]["enabled"] is False  # 裁决 4：默认不进发现页
    meta = mat["payload"]["meta"]
    assert meta["ai_generated"] is True
    assert meta["prompt"] == "赛博朋克城市夜景"
    assert meta["provider"] == "siliconflow" and meta["model"] == "black-forest-labs/FLUX.1-schnell"
    assert meta["generated_at"] and meta["sha256"] and meta["format"] == "PNG"
    # tEXt 四键（GB 45438-2025 隐式标识，A-5）
    from musespiral import config

    stored = config.home_dir() / mat["payload"]["local_path"]
    assert stored.is_file() and stored.suffix == ".png"
    with Image.open(stored) as img:
        assert img.size == (10, 8)
        for key in ("prompt", "provider", "model", "generated_at"):
            assert img.info.get(key), f"tEXt 缺键: {key}"
        assert img.info["provider"] == "siliconflow"
    # 缩略 + 搬正（预览临时文件随采纳消失）
    assert (stored.parent / f"{mat['id']}.thumb.webp").is_file()
    assert not (media_gen_service.preview_dir() / f"{pre['preview_id']}.png").exists()
    assert not (media_gen_service.preview_dir() / f"{pre['preview_id']}.json").exists()
    assert mat["id"] in _materials_path().read_text(encoding="utf-8")


def test_adopt_transcodes_non_png_to_png_with_text() -> None:
    """非 PNG 生成物统一转码 PNG——每张采纳图都带 tEXt（合规不因上游格式缺席）。"""
    _write_media_profile(model="Qwen-Image")
    jpeg_buf = io.BytesIO()
    Image.new("RGB", (6, 6), (9, 9, 9)).save(jpeg_buf, "JPEG")
    op = FakeOpener()
    op.route(
        "images/generations",
        lambda req: (
            200,
            json.dumps({"data": [{"b64_json": base64.b64encode(jpeg_buf.getvalue()).decode()}]}).encode(),
        ),
    )
    pre = media_gen_service.preview("jpeg 模型输出", opener=op)
    assert pre["format"] == "jpeg"
    result = media_gen_service.adopt(pre["preview_id"])
    mat = result["material"]
    assert mat["payload"]["local_path"].endswith(".png")
    from musespiral import config

    with Image.open(config.home_dir() / mat["payload"]["local_path"]) as img:
        assert img.format == "PNG" and img.info.get("prompt") == "jpeg 模型输出"


def test_adopt_dedup_same_bytes() -> None:
    """同图两次独立预览 → 同 sha256 幂等锚：第二次 dedup=true 零追加。"""
    _write_media_profile()
    png = _png_bytes()
    p1 = media_gen_service.preview("同图", opener=_ok_opener(png))
    p2 = media_gen_service.preview("同图", opener=_ok_opener(png))
    r1 = media_gen_service.adopt(p1["preview_id"])
    rows_after_first = len(_materials_path().read_text(encoding="utf-8").splitlines())
    r2 = media_gen_service.adopt(p2["preview_id"])
    rows_after_second = len(_materials_path().read_text(encoding="utf-8").splitlines())
    assert r1["id"] == r2["id"]
    assert r1["dedup"] is False and r2["dedup"] is True
    assert rows_after_second == rows_after_first  # 幂等零追加


def test_adopt_dedup_ignores_generated_at_and_keeps_first_file() -> None:
    """幂等指纹不计 generated_at；去重命中不覆盖既有文件。

    缺陷现场：指纹=带 tEXt 的整份字节，而 generated_at 是秒级时间键——两次预览
    跨过秒边界时同一张图成了两个素材，不跨秒才命中（test_adopt_dedup_same_bytes
    等三处随时钟偶发）。另外命中时原样重写文件，会让磁盘字节与既有行的
    meta.sha256 对不上。
    """
    from musespiral import config

    _write_media_profile()
    png = _png_bytes()
    p1 = media_gen_service.preview("同图", opener=_ok_opener(png))
    p2 = media_gen_service.preview("同图", opener=_ok_opener(png))
    sidecar = media_gen_service.preview_dir() / f"{p2['preview_id']}.json"
    data = json.loads(sidecar.read_text(encoding="utf-8"))
    data["generated_at"] = "2099-12-31T23:59:59"  # 第二次预览落在「另一秒」
    sidecar.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    first = media_gen_service.adopt(p1["preview_id"])
    row = first["material"]
    stored = config.home_dir() / row["payload"]["local_path"]
    on_disk = stored.read_bytes()
    assert row["payload"]["meta"]["sha256"] == hashlib.sha256(on_disk).hexdigest()
    second = media_gen_service.adopt(p2["preview_id"])
    assert second["dedup"] is True and second["id"] == first["id"]
    assert len(_materials_path().read_text(encoding="utf-8").splitlines()) == 1
    assert stored.read_bytes() == on_disk  # 既有文件没被第二次采纳覆盖
    assert row["payload"]["meta"]["sha256"] == hashlib.sha256(stored.read_bytes()).hexdigest()


def test_adopt_missing_preview_rejected() -> None:
    """过期/不存在预览 → 可读 400 语义错误。"""
    with pytest.raises(media_gen_service.MediaGenServiceError, match="预览不存在"):
        media_gen_service.adopt("0123456789abcdef")
    with pytest.raises(media_gen_service.MediaGenServiceError, match="形状非法"):
        media_gen_service.adopt("../escape")


def test_preview_gc_stale_files() -> None:
    """陈旧预览（>24h）由下一次 preview 顺带 GC（拒绝即消失的落地形态）。"""
    import os
    import time as _time

    _write_media_profile()
    old = media_gen_service.preview_dir()
    old.mkdir(parents=True, exist_ok=True)
    stale = old / "deadbeefdeadbeef.png"
    stale.write_bytes(_png_bytes())
    stale_sidecar = old / "deadbeefdeadbeef.json"
    stale_sidecar.write_text("{}", encoding="utf-8")
    stamp = _time.time() - 25 * 3600
    os.utime(stale, (stamp, stamp))
    os.utime(stale_sidecar, (stamp, stamp))
    media_gen_service.preview("新一张", opener=_ok_opener(_png_bytes()))
    assert not stale.exists() and not stale_sidecar.exists()


# ── verify 三态（A-4）──────────────────────────────────────


def test_verify_unconfigured_third_state() -> None:
    """未配置是第三态（不是故障）。"""
    result = media_gen_service.verify(opener=FakeOpener())
    assert result["health"]["status"] == "unconfigured"
    assert media_gen_service.read_health()["status"] == "unconfigured"  # 回写


def test_verify_ok_and_down() -> None:
    """/models 探测：200 → ok；500 → down（返回值不抛错）。"""
    _write_media_profile()
    op = FakeOpener()
    op.route("api.siliconflow.cn/v1/models", lambda req: (200, b'{"data":[]}'))
    health = media_gen_service.verify(opener=op)["health"]
    assert health["status"] == "ok" and health["profile"] == "siliconflow"
    op_down = FakeOpener()
    op_down.route("api.siliconflow.cn/v1/models", lambda req: (401, b'{"error":"bad key"}'))
    down = media_gen_service.verify(opener=op_down)["health"]
    assert down["status"] == "down" and "401" in down["detail"]


def test_verify_whitelist_violation_is_down_not_crash() -> None:
    """白名单外档案探活 → down 带理由（零网络请求）。"""
    _write_media_profile(base_url="https://api.deepseek.com/v1", name="chatmix")
    health = media_gen_service.verify(opener=FakeOpener())["health"]
    assert health["status"] == "down" and "白名单" in health["detail"]


# ── W2 旁车扩展 / 素材 meta 四键 / 统计计数（2026-11-30）────────


def _sidecar_of(preview: dict) -> dict:
    """读一份预览的 sidecar（旁车断言面）。"""
    path = media_gen_service.preview_dir() / f"{preview['preview_id']}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _preview_prompt_record(**overrides) -> dict:
    """直接在 media_prompts.d 落一条记录（W2 统计/回填的夹具；不走 HTTP 面）。"""
    from musespiral.services import media_prompt_service as prompts

    payload = {
        "title": "文章头图",
        "body": "一张关于{{主题}}的插画",
        "params": {"size": "16:9", "profile": "siliconflow"},
        "slots": {"主题": {"label": "文章主题"}},
    }
    payload.update(overrides)
    return prompts.save_prompt(**payload)


def _prompt_stats(pid: str) -> dict:
    from musespiral.services import media_prompt_service as prompts

    return prompts.get_prompt(pid)["record"]["stats"]


def test_preview_sidecar_extras_written_only_when_given() -> None:
    """W2 §4.5：旁车新增四键——**给了才写**；不给时旁车与旧版逐键相同。"""
    _write_media_profile()
    old = media_gen_service.preview("老路径没有记录", opener=_ok_opener(_png_bytes()))
    old_sidecar = _sidecar_of(old)
    for key in ("profile", "prompt_id", "prompt_version", "values"):
        assert key not in old_sidecar, key  # 老面零变化（键缺席，不是空值）

    new = media_gen_service.preview(
        "渲染后的正文", size="1536x864", profile="siliconflow",
        prompt_id="article-hero", prompt_version=3, values={"主题": "山影"},
        opener=_ok_opener(_png_bytes()),
    )
    sidecar = _sidecar_of(new)
    assert sidecar["profile"] == "siliconflow"
    assert sidecar["prompt_id"] == "article-hero"
    assert sidecar["prompt_version"] == 3
    assert sidecar["values"] == {"主题": "山影"}
    # 旁车记**实际发给接口**的尺寸：1536x864（16:9）折到 FLUX.1-schnell 的 16:9 档
    assert sidecar["prompt"] == "渲染后的正文" and sidecar["size"] == "1024x576"


def test_adopt_copies_sidecar_extras_into_material_meta() -> None:
    """W2 §4.5：旁车四键写进 `payload.meta` 同名四键（带 prompt_id 才有的投影）。"""
    _write_media_profile()
    pre = media_gen_service.preview(
        "渲染后的正文", profile="siliconflow", prompt_id="article-hero",
        prompt_version=2, values={"主题": "山影", "风格": "扁平插画"},
        opener=_ok_opener(_png_bytes()),
    )
    mat = media_gen_service.adopt(pre["preview_id"])["material"]
    meta = mat["payload"]["meta"]
    assert meta["prompt_id"] == "article-hero"
    assert meta["prompt_version"] == 2
    assert meta["profile"] == "siliconflow"
    assert meta["values"] == {"主题": "山影", "风格": "扁平插画"}
    # 既有九键照旧（不是替换成四键）
    for key in ("ai_generated", "prompt", "provider", "model", "generated_at", "sha256"):
        assert key in meta, key


def test_adopt_old_sidecar_meta_has_no_prompt_keys() -> None:
    """零回归：老旁车采纳后 meta **不出现**四键（不补空值——「没有」≠「空的」）。"""
    _write_media_profile()
    pre = media_gen_service.preview("一只橘猫", opener=_ok_opener(_png_bytes()))
    meta = media_gen_service.adopt(pre["preview_id"])["material"]["payload"]["meta"]
    for key in ("profile", "prompt_id", "prompt_version", "values"):
        assert key not in meta, key


def test_preview_and_adopt_bump_prompt_stats() -> None:
    """W2 §7.1：带 prompt_id 的预览与采纳各给记录 +1；不带的不计任何记录。"""
    _write_media_profile()
    pid = _preview_prompt_record()["id"]
    op = _ok_opener(_png_bytes())
    # 不带 prompt_id 的生成：不挂任何记录
    media_gen_service.preview("素材库手写", opener=op)
    assert _prompt_stats(pid)["previewed"] == 0
    # 带 prompt_id 的两次预览 → previewed=2
    first = media_gen_service.preview(
        "渲染后", prompt_id=pid, prompt_version=1, values={"主题": "a"}, opener=op,
    )
    media_gen_service.preview(
        "渲染后", prompt_id=pid, prompt_version=1, values={"主题": "b"}, opener=op,
    )
    assert _prompt_stats(pid)["previewed"] == 2
    assert _prompt_stats(pid)["adopted"] == 0
    # 首次采纳 +1（真落库）
    first_adopt = media_gen_service.adopt(first["preview_id"])
    assert first_adopt["dedup"] is False
    assert _prompt_stats(pid)["adopted"] == 1
    assert _prompt_stats(pid)["last_used_at"]
    # 同图第二次（去重命中，素材零追加）同样 +1——用户点了「存为素材」就是一次采纳
    second_preview = media_gen_service.preview(
        "渲染后", prompt_id=pid, prompt_version=1, values={"主题": "a"}, opener=op,
    )
    rows_before = len(_materials_path().read_text(encoding="utf-8").splitlines())
    dedup = media_gen_service.adopt(second_preview["preview_id"])
    assert dedup["dedup"] is True and dedup["id"] == first_adopt["id"]
    assert len(_materials_path().read_text(encoding="utf-8").splitlines()) == rows_before
    assert _prompt_stats(pid)["adopted"] == 2  # 去重也计，且只计一次
    # 不带 prompt_id 的老旁车（素材库手写生成）采纳不动任何记录
    plain = media_gen_service.preview("素材库手写", opener=op)
    media_gen_service.adopt(plain["preview_id"])
    assert _prompt_stats(pid)["adopted"] == 2


def test_stats_bump_never_blocks_generation() -> None:
    """统计失败不阻断生成/采纳：prompt_id 指向不存在的记录时照常出图落库。"""
    _write_media_profile()
    pre = media_gen_service.preview(
        "渲染后", prompt_id="never-existed", prompt_version=1,
        values={"主题": "a"}, opener=_ok_opener(_png_bytes()),
    )
    assert pre["preview_id"]  # 生成成功（计数被吞）
    adopted = media_gen_service.adopt(pre["preview_id"])
    assert adopted["ok"] is True
    assert adopted["material"]["payload"]["meta"]["prompt_id"] == "never-existed"


def test_read_preview_sidecar_shapes() -> None:
    """回填面读旁车：形状错 / 不存在 / 坏 JSON 都是可读 ServiceError。"""
    with pytest.raises(media_gen_service.MediaGenServiceError, match="形状非法"):
        media_gen_service.read_preview_sidecar("../x")
    with pytest.raises(media_gen_service.MediaGenServiceError, match="预览不存在"):
        media_gen_service.read_preview_sidecar("aaaabbbbccccdddd")
    directory = media_gen_service.preview_dir()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "0123456789abcdef.json").write_text("{bad", encoding="utf-8")
    with pytest.raises(media_gen_service.MediaGenServiceError, match="元数据损坏"):
        media_gen_service.read_preview_sidecar("0123456789abcdef")


# ── model 值域（license 第四值 + generate 链豁免）──────────


def test_license_enum_and_generate_chain_validation() -> None:
    assert "AI-GENERATED" in material_model.LICENSES
    assert "generate" in material_model.PROVENANCE_OPS
    row = material_model.make_material(
        mtype="image", source_id="ai_gen", uri="generate://sha256:x",
        license="AI-GENERATED",
        provenance={"chain": [{"from_id": "ai", "op": "generate"}], "derived_from": []},
        fetched_at="2026-11-17T00:00:00",
    )
    assert material_model.validate_material(row) == []
    bad = dict(row)
    bad["license"] = "GENERATIVE"  # 枚举外
    assert material_model.validate_material(bad)
    worse = material_model.make_material(
        mtype="image", source_id="s", uri="https://x", fetched_at="2026-11-17T00:00:00",
        provenance={"chain": [{"from_id": "s", "op": "summarize"}], "derived_from": []},
    )
    errors = material_model.validate_material(worse)
    assert any("provenance 必须为空" in e for e in errors)  # 非 generate 链照旧拒绝


# ── Studio HTTP 面（端到端；服务层接缝 monkeypatch 零真网）──


@pytest.fixture
def studio_root(tmp_path: Path) -> Path:
    root = tmp_path / "articles"
    root.mkdir()
    fixtures = Path(__file__).resolve().parent / "fixtures"
    shutil.copy(fixtures / "sample_article.md", root / "sample_article.md")
    return root


@pytest.fixture
def server(studio_root: Path) -> studio.ThreadingHTTPServer:
    httpd = studio.make_server(studio_root, port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def _request(server: studio.ThreadingHTTPServer, method: str, path: str, body=None):
    host, port = server.server_address[:2]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers, payload = {}, None
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp.status, resp.getheader("Content-Type", ""), data


def _fake_generate(png: bytes):
    """服务层接缝替身：返回 media_gen.generate_image 同形结果（零真网）。"""
    return lambda **kwargs: {"data": png, "format": "png", "provider": "siliconflow", "model": "black-forest-labs/FLUX.1-schnell"}


def test_http_generate_preview_and_adopt_flow(server, monkeypatch) -> None:
    """generate_image（confirm 门+400 面）→ GET preview 字节流 → adopt 落库。"""
    png = _png_bytes()
    monkeypatch.setattr(media_gen_service, "_generate_image", _fake_generate(png))
    # 缺 confirm → 400（全局闸门）
    code, _, raw = _request(server, "POST", "/api/action/generate_image", {"prompt": "x"})
    assert code == 400
    # 缺 prompt → 400
    code, _, raw = _request(server, "POST", "/api/action/generate_image", {"confirm": True})
    assert code == 400
    # 正常预览
    code, _, raw = _request(server, "POST", "/api/action/generate_image",
                            {"confirm": True, "prompt": "青黛山影", "size": "768x768", "seed": 7})
    assert code == 200
    pre = json.loads(raw)
    assert pre["ok"] is True and pre["url"].startswith("/api/media/preview?id=")
    # 预览字节流（Content-Type 按魔数）
    code, ctype, body = _request(server, "GET", pre["url"])
    assert code == 200 and ctype == "image/png" and body == png
    # 采纳 → 落库；预览 404（搬正后消失）
    code, _, raw = _request(server, "POST", "/api/action/adopt_generated",
                            {"confirm": True, "preview_id": pre["preview_id"]})
    assert code == 200
    adopted = json.loads(raw)
    assert adopted["ok"] is True and adopted["material"]["license"] == "AI-GENERATED"
    code, _, _ = _request(server, "GET", pre["url"])
    assert code == 404
    # 形状非法 preview_id → 400
    code, _, _ = _request(server, "POST", "/api/action/adopt_generated",
                          {"confirm": True, "preview_id": "../etc"})
    assert code == 400


def test_http_generate_degrades_on_media_error(server, monkeypatch) -> None:
    """MediaGenError → 200 {ok:false} 降级面（同 refine AIError 面，脱敏）。"""

    def _boom(**kwargs):
        raise MediaGenError("媒体生成未配置。请先运行: musespiral media config --api-key <KEY>")

    monkeypatch.setattr(media_gen_service, "_generate_image", _boom)
    code, _, raw = _request(server, "POST", "/api/action/generate_image",
                            {"confirm": True, "prompt": "x"})
    assert code == 200
    payload = json.loads(raw)
    assert payload["ok"] is False and "media config" in payload["error"]


# ── 档案选择（D3 2026-11-29：模型由档案决定，前端不再发 params.model）──


def test_generate_image_profile_selects_model() -> None:
    """正例：profile 显式指定档案 → 该档案的 model 与 base_url 生效（坏按钮的根因修法）。"""
    _write_media_profile(name="fluxbox", model="FLUX.1-schnell")
    from musespiral.infra.ai.profiles import save_media_profile

    save_media_profile(
        "qwenbox", "https://api.siliconflow.cn/v1", CANARY, "Qwen-Image", set_default=False
    )
    op = FakeOpener()
    op.route("images/generations", lambda req: (200, _b64_response(_png_bytes())))
    # 不指定 → media_default（fluxbox）；指定 qwenbox → 换档案模型
    assert media_gen.generate_image(prompt="x", opener=op)["provider"] == "fluxbox"
    result = media_gen.generate_image(prompt="x", profile="qwenbox", opener=_ok_opener(_png_bytes()))
    assert result["provider"] == "qwenbox" and result["model"] == "Qwen/Qwen-Image"


def test_generate_image_unknown_profile_readable_error() -> None:
    """负例：档案不存在 → MediaGenError 可读中文（列出可用档案）。"""
    _write_media_profile(name="fluxbox")
    with pytest.raises(MediaGenError, match="media 档案不存在: nope"):
        media_gen.generate_image(prompt="x", profile="nope", opener=FakeOpener())


def test_http_generate_profile_passthrough(server, monkeypatch) -> None:
    """正例：generate_image 动作的 profile 透传到 media_gen_service.preview。"""
    _write_media_profile(name="fluxbox", model="FLUX.1-schnell")
    seen: dict = {}

    def _fake(**kwargs):
        seen.update(kwargs)
        return {"data": _png_bytes(), "format": "png", "provider": "fluxbox", "model": "black-forest-labs/FLUX.1-schnell"}

    monkeypatch.setattr(media_gen_service, "_generate_image", _fake)
    code, _, raw = _request(server, "POST", "/api/action/generate_image",
                            {"confirm": True, "prompt": "青黛山影", "profile": "fluxbox"})
    assert code == 200
    payload = json.loads(raw)
    assert payload["ok"] is True and payload["provider"] == "fluxbox"
    assert seen["profile"] == "fluxbox"  # 透传到服务层
    # 不给 profile → None（回退 media_default，media_gen 同口径）
    code, _, raw = _request(server, "POST", "/api/action/generate_image",
                            {"confirm": True, "prompt": "青黛山影"})
    assert code == 200 and seen["profile"] is None


def test_http_generate_unknown_profile_400(server) -> None:
    """负例：非法档案名 → 400 可读中文（形参错误，不是 200 {ok:false} 业务降级）。"""
    _write_media_profile(name="fluxbox")
    code, _, raw = _request(server, "POST", "/api/action/generate_image",
                            {"confirm": True, "prompt": "x", "profile": "nope"})
    assert code == 400
    payload = json.loads(raw)
    assert payload["ok"] is False
    assert "媒体档案不存在: nope" in payload["error"] and "fluxbox" in payload["error"]


def test_http_generate_unconfigured_profile_400(server) -> None:
    """负例：档案存在但缺 model → 400 可读（指向 musespiral media config）。"""
    from musespiral import config

    home = config.home_dir()
    home.mkdir(parents=True, exist_ok=True)
    (home / "ai.json").write_text(
        json.dumps({
            "media_default": "half",
            "media_profiles": {"half": {"base_url": "https://api.siliconflow.cn/v1", "api_key": CANARY, "model": ""}},
        }),
        encoding="utf-8",
    )
    code, _, raw = _request(server, "POST", "/api/action/generate_image",
                            {"confirm": True, "prompt": "x", "profile": "half"})
    assert code == 400
    payload = json.loads(raw)
    assert "未配置" in payload["error"] and "media config" in payload["error"]


def test_http_generate_profile_type_400(server) -> None:
    """负例：profile 非字符串 → 400 可读（形状门先于生成）。"""
    code, _, raw = _request(server, "POST", "/api/action/generate_image",
                            {"confirm": True, "prompt": "x", "profile": 7})
    assert code == 400
    assert "profile 必须是媒体档案名" in json.loads(raw)["error"]
    # 空串 = 缺省（回退 media_default），不是非法形状
    code, _, _ = _request(server, "POST", "/api/action/generate_image",
                          {"confirm": True, "prompt": "x", "profile": "  "})
    assert code == 200  # 未配置档案 → 降级面（MediaGenError → {ok:false}）


# ── W2 从库里的提示词生成（HTTP 面；§6.2 / §7.1 / §7.3）──────────


def _post_generate(server, monkeypatch, png: bytes, **body):
    """打一发 generate_image 并返回 (code, payload, 服务层看到的 kwargs)。"""
    seen: dict = {}

    def _fake(**kwargs):
        seen.update(kwargs)
        return {"data": png, "format": "png", "provider": "siliconflow", "model": "black-forest-labs/FLUX.1-schnell"}

    monkeypatch.setattr(media_gen_service, "_generate_image", _fake)
    code, _, raw = _request(server, "POST", "/api/action/generate_image", {"confirm": True, **body})
    return code, json.loads(raw), seen


def test_http_generate_with_prompt_id_renders_on_server(server, monkeypatch) -> None:
    """正例：给 prompt_id + values → 服务端渲染（前端不拼），出参带 rendered/版本。"""
    _write_media_profile()
    pid = _preview_prompt_record(
        body="一张关于{{主题}}的{{风格}}插画", params={"size": "16:9", "profile": "siliconflow"},
        slots={"主题": {"label": "文章主题"}, "风格": {"label": "风格", "choices": ["扁平插画"]}},
    )["id"]
    code, payload, seen = _post_generate(
        server, monkeypatch, _png_bytes(), prompt_id=pid,
        values={"主题": "山影", "风格": "扁平插画"},
    )
    assert code == 200 and payload["ok"] is True
    assert seen["prompt"] == "一张关于山影的扁平插画插画"  # 服务端渲染（唯一事实源）
    assert seen["size"] == "1536x864"  # 记录的 16:9 换算成像素
    assert seen["profile"] == "siliconflow"
    # prompt_id / 版本 / 填值不到 out 网络那一层（那是 preview 的参数），落旁车取证
    sidecar = _sidecar_of(payload)
    assert sidecar["prompt_id"] == pid and sidecar["prompt_version"] == 1
    assert sidecar["values"] == {"主题": "山影", "风格": "扁平插画"}
    assert payload["rendered"] == "一张关于山影的扁平插画插画"
    assert payload["prompt_version"] == 1


def test_http_generate_with_prompt_id_missing_values_is_400(server, monkeypatch) -> None:
    """§6.2：缺值即 400，文案「缺少变量：主题、风格」（不是 200 {ok:false}）。"""
    _write_media_profile()
    pid = _preview_prompt_record(
        body="一张关于{{主题}}的{{风格}}插画",
        slots={"主题": {"label": "文章主题"}, "风格": {"label": "风格"}},
    )["id"]
    code, payload, seen = _post_generate(server, monkeypatch, _png_bytes(), prompt_id=pid)
    assert code == 400
    assert payload["ok"] is False
    assert "缺少变量：主题、风格" in payload["error"]
    assert not seen  # 生成一次都没发出（缺值在调用前就拦下）


def test_http_generate_request_overrides_record_params(server, monkeypatch) -> None:
    """§6.2：请求的 size / profile 覆盖记录里的（记录是默认值不是硬约束）。"""
    _write_media_profile(name="fluxbox", model="FLUX.1-schnell")
    from musespiral.infra.ai.profiles import save_media_profile

    save_media_profile(
        "qwenbox", "https://api.siliconflow.cn/v1", CANARY, "Qwen-Image", set_default=False
    )
    pid = _preview_prompt_record(params={"size": "1:1", "profile": "fluxbox"}, body="无变量的正文")["id"]
    code, payload, seen = _post_generate(
        server, monkeypatch, _png_bytes(), prompt_id=pid, size="512x768", profile="qwenbox",
    )
    assert code == 200
    assert seen["size"] == "512x768" and seen["profile"] == "qwenbox"
    assert payload["prompt_version"] == 1


def test_http_generate_negative_dropped_for_flux_dialect(server, monkeypatch) -> None:
    """§4.3 场景 6：FLUX 系不支持负向 → 负向**不随请求发出**，但生成照常成功。"""
    _write_media_profile(name="fluxbox", model="FLUX.1-schnell")
    pid = _preview_prompt_record(
        body="无变量的正文", params={"profile": "fluxbox"}, negative="水印, 模糊",
    )["id"]
    code, payload, seen = _post_generate(server, monkeypatch, _png_bytes(), prompt_id=pid)
    assert code == 200 and payload["ok"] is True
    assert seen["params"] is None, seen["params"]  # 不发负向
    assert seen["prompt"] == "无变量的正文"


def test_http_generate_negative_request_override_respects_dialect(server, monkeypatch) -> None:
    """请求给的 negative_prompt 同样过方言表（覆盖的是内容，不是判定）。"""
    _write_media_profile(name="fluxbox", model="FLUX.1-schnell")
    pid = _preview_prompt_record(body="无变量的正文", params={"profile": "fluxbox"})["id"]
    code, _, seen = _post_generate(
        server, monkeypatch, _png_bytes(), prompt_id=pid, params={"negative_prompt": "水印"},
    )
    assert code == 200 and seen["params"] is None


def test_http_generate_prompt_id_shape_and_values_type(server, monkeypatch) -> None:
    """形状错：prompt_id 非字符串 / values 非对象 → 400；不存在的记录 → 400 可读。"""
    for body, fragment in (
        ({"prompt_id": 7}, "prompt_id 必须是字符串"),
        ({"prompt_id": "article-hero", "values": ["主题"]}, "values 必须是对象"),
    ):
        code, _, raw = _request(
            server, "POST", "/api/action/generate_image", {"confirm": True, **body}
        )
        assert code == 400 and fragment in json.loads(raw)["error"], body
    code, _, raw = _request(server, "POST", "/api/action/generate_image",
                            {"confirm": True, "prompt_id": "never-existed", "values": {}})
    assert code == 400 and "不存在" in json.loads(raw)["error"]


def test_http_generate_without_prompt_id_is_unchanged(server, monkeypatch) -> None:
    """零回归：不给 prompt_id 的老调用方行为不变（prompt 必填、出参无 rendered）。"""
    code, payload, seen = _post_generate(server, monkeypatch, _png_bytes(), prompt="青黛山影")
    assert code == 200 and seen["prompt"] == "青黛山影"
    # 老路径旁车不出现四键（`preview` 的 prompt_id/values 两个参数都没传）
    sidecar = _sidecar_of(payload)
    for key in ("profile", "prompt_id", "prompt_version", "values"):
        assert key not in sidecar, key
    assert "rendered" not in payload and "prompt_version" not in payload
    code, _, raw = _request(server, "POST", "/api/action/generate_image", {"confirm": True})
    assert code == 400 and "prompt" in json.loads(raw)["error"]


def test_http_generate_prompt_id_wins_over_prompt(server, monkeypatch) -> None:
    """同时给 prompt 与 prompt_id：以记录为准（否则前端拼完就发等于绕过服务端渲染）。"""
    _write_media_profile()
    pid = _preview_prompt_record(body="记录里的正文")["id"]
    code, payload, seen = _post_generate(
        server, monkeypatch, _png_bytes(), prompt_id=pid, prompt="前端自己拼的",
    )
    assert code == 200 and seen["prompt"] == "记录里的正文"
    assert payload["rendered"] == "记录里的正文"


def test_http_prompt_from_preview_creates_record(server, monkeypatch) -> None:
    """§7.3 场景 4：素材库手写生成 → 「存为提示词」→ 库里出现来源 history 的记录。"""
    _write_media_profile()
    _, pre, _ = _post_generate(server, monkeypatch, _png_bytes(), prompt="霓虹城市夜景")
    code, _, raw = _request(server, "POST", "/api/action/prompt_from_preview",
                            {"confirm": True, "preview_id": pre["preview_id"], "title": "夜景"})
    assert code == 200
    created = json.loads(raw)
    assert created["ok"] is True and created["version"] == 1
    code, _, raw = _request(server, "GET", f"/api/prompt?id={created['id']}")
    record = json.loads(raw)["record"]
    assert record["source"]["origin"] == "history"
    assert record["source"]["ref"] == pre["preview_id"]
    assert record["versions"][0]["body"] == "霓虹城市夜景"
    assert record["title"] == "夜景"


def test_http_prompt_from_preview_errors(server) -> None:
    """缺 confirm → 400（全局闸门）；preview_id 形状错/过期 → 400 可读。"""
    assert _request(server, "POST", "/api/action/prompt_from_preview",
                    {"preview_id": "aaaabbbbccccdddd"})[0] == 400
    code, _, raw = _request(server, "POST", "/api/action/prompt_from_preview",
                            {"confirm": True, "preview_id": "../x"})
    assert code == 400 and "16 位 hex" in json.loads(raw)["error"]
    code, _, raw = _request(server, "POST", "/api/action/prompt_from_preview",
                            {"confirm": True, "preview_id": "aaaabbbbccccdddd"})
    assert code == 400 and "预览不存在" in json.loads(raw)["error"]
    code, _, raw = _request(server, "POST", "/api/action/prompt_from_preview",
                            {"confirm": True, "preview_id": "aaaabbbbccccdddd", "title": 7})
    assert code == 400 and "title 必须是字符串" in json.loads(raw)["error"]


# ── 透传参数白名单（P-2 2026-11-29，设计 §6.2：只认 negative_prompt）──


def test_http_params_unknown_key_400(server) -> None:
    """负例：未知键 → 400 可读中文（旧面 size/seed/n/guidance 静默放行）。"""
    code, _, raw = _request(server, "POST", "/api/action/generate_image",
                            {"confirm": True, "prompt": "x", "params": {"guidance": 3.5}})
    assert code == 400
    payload = json.loads(raw)
    assert payload["ok"] is False
    assert "不接受键 guidance" in payload["error"] and "negative_prompt" in payload["error"]
    # 已知的越权键点名（size/seed/model 必须走顶层字段或媒体档案）
    code, _, raw = _request(server, "POST", "/api/action/generate_image",
                            {"confirm": True, "prompt": "x", "params": {"size": "512x512", "seed": 1}})
    assert code == 400
    assert "seed" in json.loads(raw)["error"] and "size" in json.loads(raw)["error"]


def test_http_params_too_long_400(server) -> None:
    """负例：negative_prompt 超 2000 字符 → 400 并报实际长度与上限。"""
    from musespiral.studio.media_actions import NEGATIVE_PROMPT_MAX_CHARS

    assert NEGATIVE_PROMPT_MAX_CHARS == 2000  # 设计 §6.2 上限
    code, _, raw = _request(server, "POST", "/api/action/generate_image",
                            {"confirm": True, "prompt": "x", "params": {"negative_prompt": "模" * 2001}})
    assert code == 400
    error = json.loads(raw)["error"]
    assert "过长" in error and "2001" in error and "2000" in error
    # 边界：恰 2000 字符放行（生成未配置 → 200 {ok:false} 降级面，不是 400）
    code, _, _ = _request(server, "POST", "/api/action/generate_image",
                          {"confirm": True, "prompt": "x", "params": {"negative_prompt": "模" * 2000}})
    assert code == 200


def test_http_params_non_string_negative_400(server) -> None:
    """负例：negative_prompt 非字符串 → 400 可读。"""
    for bad in (123, ["模糊"], {"text": "模糊"}, True):
        code, _, raw = _request(server, "POST", "/api/action/generate_image",
                                {"confirm": True, "prompt": "x", "params": {"negative_prompt": bad}})
        assert code == 400, f"negative_prompt={bad!r} 应 400"
        assert "negative_prompt 必须是字符串" in json.loads(raw)["error"]


def test_http_params_non_object_400(server) -> None:
    """负例：params 非对象 → 400 可读（旧文案同语义，措辞随白名单收紧）。"""
    for bad in ("negative_prompt=模糊", ["模糊"], 5):
        code, _, raw = _request(server, "POST", "/api/action/generate_image",
                                {"confirm": True, "prompt": "x", "params": bad})
        assert code == 400, f"params={bad!r} 应 400"
        assert "params 必须是对象" in json.loads(raw)["error"]


def test_http_params_negative_prompt_passthrough(server, monkeypatch) -> None:
    """正例：只给 negative_prompt → 透传到服务层（strip 归一），空串等同未给。"""
    seen: list = []

    def _fake(**kwargs):
        seen.append(kwargs.get("params"))
        return {"data": _png_bytes(), "format": "png", "provider": "siliconflow", "model": "black-forest-labs/FLUX.1-schnell"}

    monkeypatch.setattr(media_gen_service, "_generate_image", _fake)
    code, _, _ = _request(server, "POST", "/api/action/generate_image",
                          {"confirm": True, "prompt": "x", "params": {"negative_prompt": "  模糊  "}})
    assert code == 200
    assert seen[-1] == {"negative_prompt": "模糊"}  # strip 归一后透传
    # 空串 = 未给（不发空字段）
    code, _, _ = _request(server, "POST", "/api/action/generate_image",
                          {"confirm": True, "prompt": "x", "params": {"negative_prompt": "   "}})
    assert code == 200 and seen[-1] is None
    # 缺 params → None
    code, _, _ = _request(server, "POST", "/api/action/generate_image",
                          {"confirm": True, "prompt": "x"})
    assert code == 200 and seen[-1] is None


def test_http_media_verify_endpoint(server, monkeypatch) -> None:
    """/api/action/media_verify：三态回写（mock 探活）。"""
    _write_media_profile()
    op = FakeOpener()
    op.route("api.siliconflow.cn/v1/models", lambda req: (200, b"{}"))
    monkeypatch.setattr(media_gen_service, "_verify_connection",
                        lambda **kwargs: media_gen.verify_connection(opener=op))
    code, _, raw = _request(server, "POST", "/api/action/media_verify", {"confirm": True})
    assert code == 200
    payload = json.loads(raw)
    assert payload["ok"] is True and payload["health"]["status"] == "ok"
    assert payload["last"]["status"] == "ok"  # 回写快照随响应


def test_http_ai_usage_endpoint_matches_cli(server) -> None:
    """F1：GET /api/ai/usage 与 CLI `musespiral ai usage` 同数（summarize 单一权威）。"""
    from datetime import date

    today = date.today().isoformat()  # 端点与 CLI 都按真实今天开窗，同数才成立
    rows = [
        dict(ts=f"{today}T09:00:00", task="refine", profile="cloud", cache_hit=False, chars_in=900, chars_out=120),
        dict(ts=f"{today}T09:05:00", task="refine", profile="cloud", cache_hit=True, chars_in=900, chars_out=120),
        dict(ts=f"{today}T10:00:00", task="tag_suggest", profile="local", cache_hit=False, chars_in=400, chars_out=60),
        dict(ts="2020-01-01T00:00:00", task="refine", profile="cloud", cache_hit=False, chars_in=1, chars_out=1),  # 窗口外
    ]
    for r in rows:
        usage_mod.append(**r)
    expected = usage_mod.summarize(days=7, today=today)
    # 端点（days 缺省 7）
    code, _, raw = _request(server, "GET", "/api/ai/usage")
    assert code == 200
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["rows"] == expected["rows"] and payload["totals"] == expected["totals"]
    # 窗口与聚合口径：命中不出账、任务×档案分行
    assert payload["totals"] == {"calls": 2, "hits": 1, "chars_in": 1300, "chars_out": 180}
    assert {(r["task"], r["profile"]) for r in payload["rows"]} == {("refine", "cloud"), ("tag_suggest", "local")}
    # CLI 同数（musespiral ai usage 同一 summarize）
    result = CliRunner().invoke(ai, ["usage", "--days", "7"], catch_exceptions=False)
    assert result.exit_code == 0
    assert "调用 2" in result.output and "命中 1" in result.output and "out 180" in result.output
    # days 越界 → 400（与 CLI IntRange 同限）
    code, _, _ = _request(server, "GET", "/api/ai/usage?days=0")
    assert code == 400
    code, _, _ = _request(server, "GET", "/api/ai/usage?days=abc")
    assert code == 400


def test_http_ai_budget_endpoint(server) -> None:
    """F1：GET /api/ai/budget 三层预算读（全局两键+per_task；缺省兜底）。"""
    from musespiral.infra.ai import budget as budget_mod

    code, _, raw = _request(server, "GET", "/api/ai/budget")
    assert code == 200
    payload = json.loads(raw)
    assert payload == {
        "ok": True,
        "budget": {
            "daily_calls": budget_mod.DEFAULT_DAILY_CALLS,
            "daily_out_chars": budget_mod.DEFAULT_DAILY_OUT_CHARS,
            "per_task": {},
        },
    }
    budget_mod.save({"daily_calls": 88, "per_task": {"compose": {"daily_calls": 9}}})
    _, _, raw = _request(server, "GET", "/api/ai/budget")
    payload = json.loads(raw)
    assert payload["budget"]["daily_calls"] == 88
    assert payload["budget"]["per_task"]["compose"] == {"daily_calls": 9}


# ── CLI（media config/list/verify；canary 零回显）──────────


def test_cli_media_config_routes_and_masks_key() -> None:
    runner = CliRunner()
    result = runner.invoke(
        media, ["config", "--api-key", CANARY, "--model", "FLUX.1-schnell"],
        catch_exceptions=False,
    )
    assert result.exit_code == 0
    assert CANARY not in result.output  # CLI 回显零密钥
    from musespiral import config
    from musespiral.infra.ai.profiles import load_media_config, media_configured

    assert media_configured() is True
    cfg = load_media_config()
    assert cfg["base_url"] == "https://api.siliconflow.cn/v1"
    assert cfg["model"] == "FLUX.1-schnell"
    assert cfg["api_key"] == CANARY  # 存储面（ai.json）持有是设计内
    assert not Path(result.output and config.home_dir() / "media_health.json").exists()


def test_cli_media_config_isolated_from_chat_namespace() -> None:
    """评审修正核心断言：media config 落 media_profiles 独立命名空间——
    chat 域 default/profiles/routing 零动，image_generate 不进 TASKS。"""
    from musespiral.infra.ai import profiles as profiles_mod

    profiles_mod.save_ai_profile("cloud", "https://chat.example/v1", "chat-key", "chat-model")
    runner = CliRunner()
    result = runner.invoke(
        media, ["config", "--api-key", CANARY], catch_exceptions=False
    )
    assert result.exit_code == 0
    # chat 域原样（default 仍指向 cloud，未被 media config 劫持）
    assert profiles_mod.load_ai_config() == {
        "base_url": "https://chat.example/v1", "api_key": "chat-key", "model": "chat-model"
    }
    # media 域独立生效
    # CLI 默认值须是带厂商前缀的完整 ID（旧默认 FLUX.1-schnell 会被接口判模型不存在）
    assert profiles_mod.load_media_config()["model"] == "black-forest-labs/FLUX.1-schnell"
    # TASKS 无 media 键（ai check 不会用 chat 端点探测图像任务）
    assert "image_generate" not in profiles_mod.TASKS
    # 反向：chat 写回也不擦 media 域（双命名空间互不擦写）
    profiles_mod.set_route("title", "cloud")
    assert profiles_mod.load_media_config()["api_key"] == CANARY


def test_cli_media_list_masks_key() -> None:
    _write_media_profile()
    result = CliRunner().invoke(media, ["list"], catch_exceptions=False)
    assert result.exit_code == 0
    assert CANARY not in result.output
    assert "siliconflow" in result.output
    assert "…" in result.output or "..." in result.output  # key 掩码形态


def test_cli_media_verify_exit_code(monkeypatch) -> None:
    _write_media_profile()
    op = FakeOpener()
    op.route("api.siliconflow.cn/v1/models", lambda req: (200, b"{}"))
    real = media_gen.verify_connection  # 先存原函数再替换，防自递归
    monkeypatch.setattr(media_gen, "verify_connection", lambda **kwargs: real(opener=op))
    result = CliRunner().invoke(media, ["verify"], catch_exceptions=False)
    assert result.exit_code == 0 and "ok" in result.output


def test_canary_never_leaks_through_errors_or_disk() -> None:
    """canary 红线终检：失败错误文本/回写文件/降级响应全零命中。"""
    _write_media_profile()
    leaks: list[str] = []
    # 网络失败（500）→ 错误文本零 canary
    op = FakeOpener()
    op.route("images/generations", lambda req: (500, b'{"error":"upstream boom"}'))
    with pytest.raises(MediaGenError) as exc:
        media_gen.generate_image(prompt="x", opener=op)
    leaks.append(str(exc.value))
    # 白名单拒错误
    _write_media_profile(base_url="https://api.deepseek.com/v1", name="bad")
    with pytest.raises(MediaGenError) as exc2:
        media_gen.generate_image(prompt="x", opener=FakeOpener())
    leaks.append(str(exc2.value))
    # 磁盘面：预览 sidecar / 素材库行 / 健康快照
    _write_media_profile()
    pre = media_gen_service.preview("终检", opener=_ok_opener(_png_bytes()))
    media_gen_service.adopt(pre["preview_id"])
    from musespiral import config

    for p in config.home_dir().rglob("*"):
        if p.is_file() and p.name != "ai.json":  # ai.json 是存储面（设计内持有）
            leaks.append(p.read_text(encoding="utf-8", errors="ignore"))
    assert all(CANARY not in text for text in leaks)


# ── E1 pipeline 触发端点（POST /api/action/pipeline）────────


def test_http_pipeline_endpoint_shape_gate(server) -> None:
    """形状面：缺 confirm → 400（全局闸门）；article 缺失/不存在 → 400/404；
    skip 非字符串数组 → 400。"""
    code, _, _ = _request(server, "POST", "/api/action/pipeline", {"article": "sample_article.md"})
    assert code == 400  # 缺 confirm
    code, _, _ = _request(server, "POST", "/api/action/pipeline", {"confirm": True})
    assert code == 400  # 缺 article
    code, _, _ = _request(server, "POST", "/api/action/pipeline", {"confirm": True, "article": "nope.md"})
    assert code == 404  # 文件不存在
    code, _, _ = _request(
        server, "POST", "/api/action/pipeline",
        {"confirm": True, "article": "sample_article.md", "skip": "title"},
    )
    assert code == 400  # skip 必须是数组


def test_http_pipeline_endpoint_degrades_without_service(server) -> None:
    """pipeline_service 未落地（并行产出）→ 200 {ok:false} 可读降级，不 4xx/5xx。"""
    try:
        import musespiral.services.pipeline_service  # noqa: F401
    except ImportError:
        pass
    else:
        pytest.skip("pipeline_service 已落地——降级分支由集成轮真链路测试覆盖")
    code, _, raw = _request(
        server, "POST", "/api/action/pipeline",
        {"confirm": True, "article": "sample_article.md"},
    )
    assert code == 200
    payload = json.loads(raw)
    assert payload["ok"] is False and "pipeline_service" in payload["error"]


def test_http_pipeline_endpoint_submits_job(server, studio_root, monkeypatch) -> None:
    """接缝全链：伪 pipeline_service 注入 → 端点经 runner.submit 建
    kind=pipeline job 并回 job_id（agent/topic_radar submit 先例同形）。"""
    import sys
    import types

    from musespiral import services as services_pkg
    from musespiral.jobs.store import jobs_path

    calls: dict = {}

    def _submit_to_runner(runner, article, *, root=None, skip=None):
        calls["article"], calls["root"], calls["skip"] = article, root, skip
        return runner.submit(
            "pipeline",
            {"article": article, "skip": skip or []},
            lambda job_id: {"steps": [{"step": "check", "status": "ok"}]},
        )

    fake = types.ModuleType("musespiral.services.pipeline_service")
    fake.submit_to_runner = _submit_to_runner
    # 双保险注入：sys.modules 命中 + 父包属性命中（from-import 两解析路径）
    monkeypatch.setitem(sys.modules, "musespiral.services.pipeline_service", fake)
    monkeypatch.setattr(services_pkg, "pipeline_service", fake, raising=False)
    code, _, raw = _request(
        server, "POST", "/api/action/pipeline",
        {"confirm": True, "article": "sample_article.md", "skip": ["cover"]},
    )
    assert code == 200
    payload = json.loads(raw)
    assert payload["ok"] is True and payload["job_id"]
    assert calls["article"] == "sample_article.md"
    assert calls["skip"] == ["cover"]
    assert calls["root"] == studio_root.resolve()  # ctx.root 透传给服务层
    # job 落盘形状：kind=pipeline（KINDS 14→15 的消费证）
    rows = [json.loads(line) for line in jobs_path().read_text(encoding="utf-8").splitlines()]
    row = next(r for r in rows if r["id"] == payload["job_id"])
    assert row["kind"] == "pipeline"


# ── 集成轮 Studio 冒烟（make_server 夹具 + mock；2026-11-18 组合批收口）──


def test_smoke_generate_adopt_lands_full_material_shape(server, monkeypatch) -> None:
    """冒烟①：HTTP 面生成→采纳——materials.jsonl 落库形状全对（裁决 1/4）。

    服务层形状已有 test_adopt_full_shape_with_text_chunk 锚定；本用例证
    「经 /api/action/* 端点走完整链路后落库行同形」——HTTP 壳不丢字段、
    素材文件真落盘且带 tEXt 四键、GET /api/materials 读面可见。
    """
    from musespiral import config

    png = _png_bytes()
    monkeypatch.setattr(media_gen_service, "_generate_image", _fake_generate(png))
    code, _, raw = _request(server, "POST", "/api/action/generate_image",
                            {"confirm": True, "prompt": "青黛山影", "size": "768x768"})
    assert code == 200
    pre = json.loads(raw)
    assert pre["ok"] is True and pre["provider"] == "siliconflow"

    code, _, raw = _request(server, "POST", "/api/action/adopt_generated",
                            {"confirm": True, "preview_id": pre["preview_id"], "title": "山影题字"})
    assert code == 200
    adopted = json.loads(raw)
    assert adopted["ok"] is True and adopted["dedup"] is False

    # 落库形状：materials.jsonl 行与采纳响应同 id 同形（HTTP 面真落库证）
    rows = [json.loads(x) for x in _materials_path().read_text(encoding="utf-8").splitlines() if x.strip()]
    row = next(r for r in rows if r["id"] == adopted["id"])
    assert row["type"] == "image" and row["license"] == "AI-GENERATED"
    assert row["origin"]["source_id"] == "ai_gen"
    assert row["origin"]["uri"].startswith("generate://sha256:")
    assert row["provenance"]["chain"] == [{"from_id": "ai", "op": "generate"}]
    assert row["triage"]["enabled"] is False  # 裁决 4：默认不进发现页推荐
    meta = row["payload"]["meta"]
    assert meta["ai_generated"] is True and meta["prompt"] == "青黛山影"
    assert meta["provider"] == "siliconflow" and meta["model"] == "black-forest-labs/FLUX.1-schnell"

    # 素材文件真落盘：内容寻址 + PNG tEXt 四键（GB 45438-2025）
    stored = config.home_dir() / row["payload"]["local_path"]
    assert stored.is_file() and stored.suffix == ".png"
    with Image.open(stored) as img:
        for key in ("prompt", "provider", "model", "generated_at"):
            assert img.info.get(key), f"tEXt 缺键: {key}"

    # 读面可见：GET /api/materials 能查到该行（发现页收编的读侧证）
    code, _, raw = _request(server, "GET", "/api/materials?limit=200")
    assert code == 200
    listing = json.loads(raw)
    items = listing.get("items") or listing.get("materials") or []
    assert any(m.get("id") == adopted["id"] for m in items)


class _FakeChatResp:
    status_code = 200
    text = ""

    def __init__(self, content: str) -> None:
        self._content = content

    def json(self) -> dict:
        return {"choices": [{"message": {"content": self._content}}]}


def _setup_pipeline_ai(monkeypatch: pytest.MonkeyPatch) -> None:
    """假 AI 档案 + 按 prompt 关键词分发回包（test_pipeline_service 同款接缝）。"""
    from musespiral.infra.ai import client as ai_mod

    home = Path(os.environ["MUSESPIRAL_HOME"])
    home.mkdir(parents=True, exist_ok=True)
    (home / "ai.json").write_text(
        json.dumps({
            "default": "fake",
            "profiles": {"fake": {"base_url": "http://fake.local/v1", "api_key": "k", "model": "m"}},
            "routing": {},
        }),
        encoding="utf-8",
    )

    def fake_post(url, headers=None, json=None, timeout=None):
        prompt = " ".join(str(m.get("content", "")) for m in (json or {}).get("messages", []))
        if "备选标题" in prompt:  # title 步（core/quality/title._PROMPT）
            content = '["标题候选甲", "标题候选乙", "标题候选丙"]'
        elif "小红书" in prompt:
            content = "缓存优化真的别乱来 ✅\n\n先压测再优化。\n\n话题：#缓存 #性能"
        elif "视频号" in prompt:
            content = ("【开场钩子】缓存优化三步走。\n【要点1】先压测。\n"
                       "【要点2】过期时间是关键。\n【收尾引导】关注我。\n"
                       "封面标题：缓存三步走\n描述：缓存优化实录 #缓存")
        elif "抖音" in prompt:
            content = ("【开场钩子】缓存优化。\n【要点1】先压测。\n【收尾引导】关注。\n"
                       "封面标题：缓存三步走\n描述：缓存 #缓存")
        else:  # zhihu
            content = "缓存优化实录的知乎版正文，讲清三步走的方法论与实践。"
        return _FakeChatResp(content)

    monkeypatch.setattr(
        ai_mod, "_post_chat_stream",
        lambda u, h, b, to: ai_mod.adapt_mock(fake_post, u, h, b, to),
    )


def _write_golden_article(root: Path) -> str:
    """夹具文章（test_pipeline_service._write_article 同形状：check 0 FAIL 可通）。"""
    Image.new("RGB", (900, 383), "white").save(root / "cover.png")  # check 前置：封面存在
    (root / "article.md").write_text(
        "---\n"
        "title: 旧标题\n"
        "cover: cover.png\n"
        "digest: 这是摘要。\n"
        "tags: [性能, 缓存]\n"
        "---\n\n"
        "# 缓存优化实录\n\n"
        "缓存是提升系统性能的第一道防线。\n\n"
        "## 先压测再优化\n\n不做压测就上缓存，容易优化没人用的路径。\n\n"
        "## 过期时间是关键\n\nTTL 从 5 分钟调到 30 分钟后命中率翻倍。\n",
        encoding="utf-8",
    )
    return "article.md"


def test_smoke_pipeline_fixture_article_runs_through(server, studio_root, monkeypatch) -> None:
    """冒烟②：E1 触发端点 → 真 pipeline_service → job 后台执行 → done。

    全链走 make_server 真服务（非伪模块注入）：POST /api/action/pipeline
    → 共享 runner 后台线程 → GET /api/jobs/<id> 轮询（与前端 waitForJob
    同面）→ done 后 result.steps 五步全 ok、九件产物逐一存在、title 步
    经 mock AI 写回首条候选。
    """
    import frontmatter
    from musespiral.studio.actions import _reset_runner

    _reset_runner()  # 共享 runner 干净起止：mock 线程池不外泄到其它用例
    try:
        _setup_pipeline_ai(monkeypatch)
        # 无浏览器环境 → cover title-card 走 Pillow 兜底（test_cover 同款）
        monkeypatch.setitem(sys.modules, "playwright", None)
        monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
        article = _write_golden_article(studio_root)

        code, _, raw = _request(server, "POST", "/api/action/pipeline",
                                {"confirm": True, "article": article})
        assert code == 200
        job_id = json.loads(raw)["job_id"]
        assert job_id

        deadline = time.time() + 30.0
        job = None
        while time.time() < deadline:
            code, _, raw = _request(server, "GET", f"/api/jobs/{job_id}")
            assert code == 200
            job = json.loads(raw)
            if job.get("status") in ("done", "failed"):
                break
            time.sleep(0.05)
        assert job is not None and job["status"] == "done", f"job 未跑通: {job}"
        assert job["kind"] == "pipeline"

        result = job["result"]
        assert [s["step"] for s in result["steps"]] == [
            "check", "title", "cover", "adapt", "pack",
        ]
        assert all(s["status"] == "ok" for s in result["steps"])
        assert result["steps_done"] == 5 and "failed_step" not in result
        assert len(result["artifacts"]) == 9  # cover 1 + 变体 4 + 物料包 4
        for rel in result["artifacts"]:
            assert (studio_root / rel).exists(), f"产物缺失: {rel}"

        # title 步经 mock AI 写回首条候选（旧版入版本池）
        fm = frontmatter.load(studio_root / article)
        assert fm.metadata["title"] == "标题候选甲"
        assert list(studio_root.glob("article.md.bak.*")), "写回应入版本池"
    finally:
        _reset_runner()


def test_negative_is_sent_when_a_dialect_supports_it(server, monkeypatch) -> None:
    """方言判定是表驱动的：临时补一个「支持负向」的方言 → 负向真的随请求发出。

    v1 的两条方言（FLUX / Qwen-Image）都是不支持/未核实，所以「发」这条路走不到；
    本用例证明它不是在代码里被硬删掉的——将来核实某个方言支持负向时，只改表
    就生效（§4.3「两者分开，只改表不改调用方」）。
    """
    from musespiral.core.prompts import dialects as dialects_mod

    _write_media_profile(name="fluxbox", model="FLUX.1-schnell")
    monkeypatch.setattr(
        dialects_mod, "DIALECTS",
        (dialects_mod.Dialect(
            key="flux", label="FLUX 系", model_prefix="flux",
            negative=dialects_mod.SUPPORTED, hint="",
        ),) + dialects_mod.DIALECTS[1:],
    )
    pid = _preview_prompt_record(body="无变量的正文", params={"profile": "fluxbox"}, negative="水印")["id"]
    code, _, seen = _post_generate(server, monkeypatch, _png_bytes(), prompt_id=pid)
    assert code == 200
    assert seen["params"] == {"negative_prompt": "水印"}  # 支持 → 随请求发出


def test_sidecar_values_rejects_non_text_entries() -> None:
    """回填/采纳侧读旁车 `values`：非字符串键值一律丢掉（脏旁车不让 meta 变形）。"""
    _write_media_profile()
    directory = media_gen_service.preview_dir()
    directory.mkdir(parents=True, exist_ok=True)
    preview_id = "9999888877776666"
    (directory / f"{preview_id}.json").write_text(
        json.dumps({
            "prompt": "渲染后", "provider": "p", "model": "m", "generated_at": "t",
            "profile": "", "prompt_id": "article-hero", "prompt_version": "3",
            "values": {"正常": "文本", "空值": "", "数字": 5},
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    (directory / f"{preview_id}.png").write_bytes(_png_bytes())
    meta = media_gen_service.adopt(preview_id)["material"]["payload"]["meta"]
    assert meta["values"] == {"正常": "文本"}  # 空串与数字都丢掉（只留非空文本）
    assert "profile" not in meta  # 空 profile 不落进 meta
    assert "prompt_version" not in meta  # 字符串 "3" 不是整数版本号
    assert meta["prompt_id"] == "article-hero"


def test_http_scenario3_full_chain_preview_adopt_stats(server, monkeypatch) -> None:
    """设计 §10.2 场景 3 的计数段：选记录 → 填值 → 预览 → 存为素材 → 预览/采纳各 +1。

    走真实 HTTP + 真落库（服务层只在唯一出网口打替身），断言三件事：
    ①素材 `meta.prompt_id` 正确；②记录 stats 两个计数各 +1；③body 里的
    `{{主题}}` 不漏进发给模型的文本。
    """
    from musespiral.services import media_prompt_service as prompts

    _write_media_profile()
    pid = prompts.save_prompt(
        title="场景三", body="一张关于{{主题}}的插画",
        params={"size": "1:1", "profile": "siliconflow"},
        slots={"主题": {"label": "文章主题"}},
    )["id"]

    def _fake(**kwargs):
        return {"data": _png_bytes(), "format": "png", "provider": "siliconflow",
                "model": "black-forest-labs/FLUX.1-schnell"}

    monkeypatch.setattr(media_gen_service, "_generate_image", _fake)
    code, _, raw = _request(server, "POST", "/api/action/generate_image", {
        "confirm": True, "prompt_id": pid, "values": {"主题": "青黛山影"},
    })
    assert code == 200
    pre = json.loads(raw)
    assert pre["ok"] is True and "{{" not in pre["rendered"]
    assert pre["rendered"] == "一张关于青黛山影的插画"
    stats = prompts.get_prompt(pid)["record"]["stats"]
    assert stats["previewed"] == 1 and stats["adopted"] == 0

    code, _, raw = _request(server, "POST", "/api/action/adopt_generated",
                            {"confirm": True, "preview_id": pre["preview_id"]})
    assert code == 200
    mat = json.loads(raw)["material"]
    assert mat["payload"]["meta"]["prompt_id"] == pid
    assert mat["payload"]["meta"]["prompt_version"] == 1
    assert mat["payload"]["meta"]["values"] == {"主题": "青黛山影"}
    stats = prompts.get_prompt(pid)["record"]["stats"]
    assert stats["previewed"] == 1 and stats["adopted"] == 1
    # §4.4 按版本拆行：同一次预览/采纳记在所用版本上
    assert stats["versions"] == {"1": {"previewed": 1, "adopted": 1}}


# ── 评审修正（2026-11-30）：采纳幂等与并发 / 手写档案回填 / 出参 size ──────────


def test_adopt_same_preview_twice_replays_without_double_count() -> None:
    """同一预览连点两次「存为素材」：第二次回放首次结果——素材 1 行、adopted 只 +1。

    缺陷现场：两次请求都走到了计数那一行（素材因内容寻址只落 1 行，adopted 却是
    2，采纳率 200%）。
    """
    _write_media_profile()
    pid = _preview_prompt_record()["id"]
    pre = media_gen_service.preview(
        "渲染后", prompt_id=pid, prompt_version=1, values={"主题": "山影"},
        opener=_ok_opener(_png_bytes(size=(64, 64))),
    )
    first = media_gen_service.adopt(pre["preview_id"])
    again = media_gen_service.adopt(pre["preview_id"])
    assert first["dedup"] is False and "replayed" not in first
    assert again["ok"] is True and again["id"] == first["id"]
    assert again["dedup"] is True and again["replayed"] is True
    assert len(_materials_path().read_text(encoding="utf-8").splitlines()) == 1
    stats = _prompt_stats(pid)
    assert stats["previewed"] == 1 and stats["adopted"] == 1
    assert stats["versions"] == {"1": {"previewed": 1, "adopted": 1}}
    # 不同预览、同一张图（内容寻址去重）仍各计一次——那是用户真的点了两次
    other = media_gen_service.preview(
        "渲染后", prompt_id=pid, prompt_version=1, values={"主题": "山影"},
        opener=_ok_opener(_png_bytes(size=(64, 64))),
    )
    assert media_gen_service.adopt(other["preview_id"])["dedup"] is True
    assert _prompt_stats(pid)["adopted"] == 2


def test_adopt_concurrent_same_preview_is_safe() -> None:
    """4 个线程同时采纳同一预览：零异常、素材 1 行、adopted=1（临界区 + 回放）。"""
    _write_media_profile()
    pid = _preview_prompt_record()["id"]
    pre = media_gen_service.preview(
        "渲染后", prompt_id=pid, prompt_version=1, values={"主题": "山影"},
        opener=_ok_opener(_png_bytes(size=(256, 256))),
    )
    results: list[dict] = []
    errors: list[BaseException] = []

    def _run() -> None:
        try:
            results.append(media_gen_service.adopt(pre["preview_id"]))
        except Exception as exc:  # noqa: BLE001 - 任何异常都算失败，收集后统一断言
            errors.append(exc)

    threads = [threading.Thread(target=_run) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not errors, errors
    assert len(results) == 4 and len({r["id"] for r in results}) == 1
    assert sum(1 for r in results if not r.get("replayed")) == 1
    assert len(_materials_path().read_text(encoding="utf-8").splitlines()) == 1
    assert _prompt_stats(pid)["adopted"] == 1


def test_store_original_concurrent_writers_do_not_share_tmp() -> None:
    """同一目标并发落盘：各用各的临时名，不再互相抢 `.tmp`（<10ms 双击 500 的根因）。"""
    from musespiral.infra import media_store

    data = _png_bytes(size=(32, 32))
    errors: list[BaseException] = []

    def _run() -> None:
        for _ in range(20):
            try:
                media_store.store_original("race-probe", "png", data)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

    threads = [threading.Thread(target=_run) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not errors, errors
    leftovers = [p.name for p in media_store.files_dir().iterdir() if p.name.endswith(".tmp")]
    assert leftovers == []
    assert (media_store.files_dir() / "race-probe.png").read_bytes() == data


def test_preview_handwritten_with_profile_keeps_profile_for_backfill() -> None:
    """手写生成显式选了非默认档案 → 旁车/素材 meta 带 profile，回填记录带得上档案。"""
    from musespiral.infra.ai.profiles import save_media_profile
    from musespiral.services import media_prompt_service as prompts

    _write_media_profile(name="flux-box")
    save_media_profile(
        "qwen-box", "https://api.siliconflow.cn/v1", CANARY, "Qwen-Image", set_default=False
    )
    pre = media_gen_service.preview("雨夜霓虹", profile="qwen-box", opener=_ok_opener(_png_bytes()))
    assert _sidecar_of(pre)["profile"] == "qwen-box"
    back = prompts.prompt_from_preview(preview_id=pre["preview_id"])
    record = prompts.get_prompt(back["id"])["record"]
    # 回填取旁车里实际发出的尺寸：Qwen-Image 的 1:1 档是 1328x1328
    assert record["params"] == {"size": "1328x1328", "profile": "qwen-box"}
    plan = prompts.generation_plan(back["id"])
    assert plan.profile == "qwen-box"  # 之后点「使用」落在出原图的那个档案上
    meta = media_gen_service.adopt(pre["preview_id"])["material"]["payload"]["meta"]
    assert meta["profile"] == "qwen-box"
    assert "prompt_id" not in meta  # 手写路径仍不挂记录
    # 不选档案的手写生成：旁车照旧没有 profile 键（不补空值）
    plain = media_gen_service.preview("不选档案", opener=_ok_opener(_png_bytes()))
    assert "profile" not in _sidecar_of(plain)


def test_preview_result_carries_effective_size() -> None:
    """出参带生效画幅（使用面板图下标注；此前只有旁车里有，前端恒显示空）。"""
    _write_media_profile()
    pre = media_gen_service.preview("x", size="1536x1024", opener=_ok_opener(_png_bytes()))
    assert pre["size"] == "768x512"  # 1536x1024（3:2）→ FLUX.1-schnell 的 3:2 档
    assert _sidecar_of(pre)["size"] == pre["size"]


def test_http_generate_overlong_values_is_400(server, monkeypatch) -> None:
    """填值超长 → 400 可读（上限在 core/prompts/model；渲染文本不能任意长出网）。"""
    from musespiral.services import media_prompt_service as prompts

    _write_media_profile()
    pid = prompts.save_prompt(
        title="上限", body="一张关于{{主题}}的插画", slots={"主题": {"label": "文章主题"}},
    )["id"]
    sent: list[dict] = []

    def _fake(**kwargs):
        sent.append(kwargs)
        return {"data": _png_bytes(), "format": "png", "provider": "siliconflow",
                "model": "black-forest-labs/FLUX.1-schnell"}

    monkeypatch.setattr(media_gen_service, "_generate_image", _fake)
    code, _, raw = _request(server, "POST", "/api/action/generate_image", {
        "confirm": True, "prompt_id": pid, "values": {"主题": "长" * 2001},
    })
    assert code == 400 and "过长" in json.loads(raw)["error"]
    assert sent == []  # 没出网
