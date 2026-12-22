"""G1 文生图（media_gen 唯一出口 + preview/adopt/verify）+ F1 AI 治理读面测试。

红线对齐（G1 工作流契约，调研 §四/§七 A-1~A-5）：
  - 白名单拒绝（host ∉ 允许集 / 非 https，零网络请求即拒）；
  - preview 零落盘（materials.jsonl 字节断言 + 服务端临时文件存在）；
  - 采纳形状全对（AI-GENERATED / meta.ai_generated / chain generate /
    enabled=true——闭环收口 C1 裁决①：采纳即认可，无 AI 判定时默认启用 /
    AI 虚拟源）+ PNG tEXt 四键（GB 45438-2025）；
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
    # FLUX.2：1:1 升级为 1024x1024（OPT-09）
    ("black-forest-labs/FLUX.2-pro", "1024x1024", "1024x1024"),
    ("black-forest-labs/FLUX.2-flex", "1536x1024", "1024x768"),       # 3:2 → 就近的 4:3
    # Qwen-Image：官方推荐值
    ("Qwen/Qwen-Image", "1024x1024", "1328x1328"),
    ("Qwen/Qwen-Image", "1536x864", "1664x928"),
    ("Qwen/Qwen-Image", "864x1536", "928x1664"),
    ("Qwen/Qwen-Image", "1536x1024", "1584x1056"),
    # Z-Image：1:1 升级为 1024x1024（OPT-09）
    ("Tongyi-MAI/Z-Image-Turbo", "1024x1024", "1024x1024"),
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


def test_opt09_media_actions_ratio_and_aspect_aliases() -> None:
    """OPT-09：media_actions 兼容 ratio / aspect 字段别名，不支持的比例明确 400。"""
    from musespiral.studio import media_actions
    from musespiral.studio.security import _HttpError

    assert media_actions._optional_size({"ratio": "16:9"}) == "1536x864"
    assert media_actions._optional_size({"aspect": "3:4"}) == "768x1024"
    assert media_actions._optional_size({"size": "768x768", "ratio": "16:9"}) == "768x768"
    with pytest.raises(_HttpError) as ei:
        media_actions._optional_size({"aspect": "99:1"})
    assert ei.value.code == 400 and "aspect" in str(ei.value)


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
    """采纳形状全对：四枚举位 + chain generate + enabled=true（裁决①）+ tEXt 四键。"""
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
    assert mat["triage"]["enabled"] is True  # 闭环收口 C1 裁决①：采纳即认可，无 AI 判定 → 启用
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
    rows_after_first = len(_rows_by_id())  # 落地行 + enabled 副作用行（C1 §3.1-4b）
    second = media_gen_service.adopt(p2["preview_id"])
    assert second["dedup"] is True and second["id"] == first["id"]
    assert len({r["id"] for r in _rows_by_id()}) == 1  # 同 id 末次胜出：仍只有一条素材
    assert len(_rows_by_id()) == rows_after_first  # 去重命中零追加（enabled 已真，副作用幂等）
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


@pytest.mark.parametrize("size", ["00x00", "00x768", "1024x00"])
def test_http_generate_zero_side_size_is_400_not_sent(server, monkeypatch, size: str) -> None:
    """验收加固 ⑨（2026-12-02）：文生图的 size 宽或高为 0 → 提交期 400 可读，一次都不出网、
    不留预览——与 edit_image 同口径（形状门只认位数，`00x00` 此前被原样发给服务商）。"""
    calls: list[dict] = []

    def _capture(**kwargs):
        calls.append(kwargs)
        return {"data": _png_bytes(), "format": "png", "provider": "siliconflow",
                "model": "m", "size": kwargs.get("size")}

    monkeypatch.setattr(media_gen_service, "_generate_image", _capture)
    code, _, raw = _request(server, "POST", "/api/action/generate_image",
                            {"confirm": True, "prompt": "x", "size": size})
    payload = json.loads(raw)
    assert code == 400 and payload["ok"] is False, payload
    assert "大于 0" in payload["error"]
    assert calls == [] and not list(media_gen_service.preview_dir().glob("*.json"))


def test_http_adopt_generated_title_limit_is_80(server, monkeypatch) -> None:
    """验收：采纳标题 ≤ 80（设计 §3.1 入参表「既有」——此前只有面板 maxlength 兜底，直连 API
    可落任意长度）。80 字原样落库；超长 → 400 在落素材之前（见形状门参数化用例）。"""
    monkeypatch.setattr(media_gen_service, "_generate_image", _fake_generate(_png_bytes()))
    title = "标" * 80
    pre = json.loads(_request(server, "POST", "/api/action/generate_image",
                              {"confirm": True, "prompt": "标题上限"})[2])
    code, _, raw = _request(server, "POST", "/api/action/adopt_generated",
                            {"confirm": True, "preview_id": pre["preview_id"], "title": "  " + title + "\n"})
    assert code == 200, raw
    out = json.loads(raw)
    assert out["material"]["origin"]["title"] == title  # 两端空白不计入、不保留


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


def test_http_prompt_from_preview_after_adopt_uses_material_meta(server, monkeypatch) -> None:
    """验收（2026-12-02）：采纳即删旁车——采纳之后的「存为新提示词」（前端设计 §四）带
    `material_id` 时按采纳产物的 meta 回填；不带则仍 400「预览不存在」。重复点击按
    `source.ref=preview_id` 认同一条记录（existing），不建第二条。"""
    _write_media_profile(name="fluxbox")
    _, pre, _ = _post_generate(server, monkeypatch, _png_bytes(color=(3, 2, 1)), prompt="雨后石阶",
                               profile="fluxbox")
    pid = pre["preview_id"]
    code, _, raw = _request(server, "POST", "/api/action/adopt_generated",
                            {"confirm": True, "preview_id": pid})
    assert code == 200, raw
    mid = json.loads(raw)["id"]
    code, _, raw = _request(server, "POST", "/api/action/prompt_from_preview",
                            {"confirm": True, "preview_id": pid})
    assert code == 400 and "预览不存在" in json.loads(raw)["error"]  # 不带 material_id：旧行为不变
    code, _, raw = _request(server, "POST", "/api/action/prompt_from_preview",
                            {"confirm": True, "preview_id": pid, "material_id": mid})
    assert code == 200, raw
    created = json.loads(raw)
    assert created["ok"] is True and "existing" not in created, created
    code, _, raw = _request(server, "GET", f"/api/prompt?id={created['id']}")
    record = json.loads(raw)["record"]
    assert record["source"] == {"origin": "history", "ref": pid}
    assert record["versions"][0]["body"] == "雨后石阶" and record["params"]["profile"] == "fluxbox"
    # 同一张图再点一次：回已有那条，不重复建
    code, _, raw = _request(server, "POST", "/api/action/prompt_from_preview",
                            {"confirm": True, "preview_id": pid, "material_id": mid})
    again = json.loads(raw)
    assert code == 200 and again["existing"] is True and again["id"] == created["id"], again
    # 形状门：material_id 非字符串 / 非 12 hex → 400；素材不存在 → 400 可读
    code, _, raw = _request(server, "POST", "/api/action/prompt_from_preview",
                            {"confirm": True, "preview_id": pid, "material_id": 7})
    assert code == 400 and "material_id 必须是字符串" in json.loads(raw)["error"]
    code, _, raw = _request(server, "POST", "/api/action/prompt_from_preview",
                            {"confirm": True, "preview_id": pid, "material_id": "abc"})
    assert code == 400 and "12 位 hex" in json.loads(raw)["error"]
    code, _, raw = _request(server, "POST", "/api/action/prompt_from_preview",
                            {"confirm": True, "preview_id": pid, "material_id": "a" * 12})
    assert code == 400 and "素材不存在" in json.loads(raw)["error"]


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
    from musespiral.jobs.store import JobStore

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
    rows = JobStore().list(limit=None)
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

    # 落库形状：materials.jsonl 行与采纳响应同 id 同形（HTTP 面真落库证）。同 id 末次
    # 胜出取最后一行——那是 enabled 副作用行（C1 §3.1-4b：落地行 enabled=false 后紧跟置真）
    rows = [json.loads(x) for x in _materials_path().read_text(encoding="utf-8").splitlines() if x.strip()]
    same_id = [r for r in rows if r["id"] == adopted["id"]]
    assert same_id[0]["triage"]["enabled"] is False  # 落地形状（裁决 4 的原始落地态）
    row = same_id[-1]
    assert {r["id"] for r in rows} == {adopted["id"]}  # 只有一条素材
    assert row["type"] == "image" and row["license"] == "AI-GENERATED"
    assert row["origin"]["source_id"] == "ai_gen"
    assert row["origin"]["uri"].startswith("generate://sha256:")
    assert row["provenance"]["chain"] == [{"from_id": "ai", "op": "generate"}]
    assert row["triage"]["enabled"] is True  # 闭环收口 C1 裁决①：采纳即认可，无 AI 判定 → 启用
    assert adopted["material"]["triage"]["enabled"] is True  # 响应里的 material 反映副作用后的行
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
    # 素材 1 条（落地行 + enabled 副作用行同 id，C1 §3.1-4b）；回放的副作用幂等零追加
    assert len({r["id"] for r in _rows_by_id()}) == 1 and len(_rows_by_id()) == 2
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
    # 素材 1 条；副作用阶段在 _ADOPT_LOCK 内，三次回放的 enabled 幂等写零追加
    # （恒为落地行 + enabled 副作用行两行同 id，C1 §3.1-4b）
    rows = _rows_by_id()
    assert len({r["id"] for r in rows}) == 1 and len(rows) == 2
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


# ── 闭环收口 C1 §3.1：采纳参数化（集合/标签/enabled + 副作用 warnings + 回放）──
#
# 副作用阶段在落素材之后、全部幂等、任一失败不回滚素材只进 warnings：tags 全量
# 替换写 triage.tags；enabled 默认置真（裁决①：仅 triage.confidence 为空即无 AI
# 判定时；入参显式 False 不置真）；collection_id 并入既有集合 / collection_name
# 按名复用、不存在才新建。回放命中（同 preview_id）同样执行副作用。


def _adopt_unique(i: int, **side) -> dict:
    """第 i 张互不相同的预览（色值与提示词都不同，不会撞内容寻址去重）→ 采纳。"""
    _write_media_profile()
    pre = media_gen_service.preview(
        f"采纳参数化 {i}", opener=_ok_opener(_png_bytes(color=(i, 1, 1)))
    )
    return media_gen_service.adopt(pre["preview_id"], **side)


def _rows_by_id() -> list[dict]:
    text = _materials_path().read_text(encoding="utf-8")
    return [json.loads(x) for x in text.splitlines() if x.strip()]


def test_adopt_side_effect_defaults_enabled_true_without_confidence() -> None:
    """不给副作用参数：collection=null、tags=[]、warnings=[]；enabled 默认置真（无 AI 判定）。"""
    from musespiral.services import materials_service as ms

    out = _adopt_unique(1)
    assert out["ok"] is True and out["dedup"] is False
    assert out["collection"] is None and out["tags"] == [] and out["warnings"] == []
    assert out["material"]["triage"]["enabled"] is True  # 采纳即「创作者认可」（裁决①）
    assert out["material"]["triage"]["confidence"] is None
    assert ms.get_material(out["id"])["triage"]["enabled"] is True  # 盘上真值（同 id 末次胜出）


def test_adopt_with_tags_and_existing_collection_is_union() -> None:
    """tags 规范化写入；collection_id 并入既有集合是并集——不动其它成员。"""
    from musespiral.services import collections_service as coll_svc

    other = _adopt_unique(2)["id"]
    cid = coll_svc.create_collection("封面备选", "jade")["id"]
    coll_svc.append_members(cid, [other])
    out = _adopt_unique(3, collection_id=cid, tags=["封面", "AI 生成", "封面"])
    assert out["tags"] == ["封面", "ai-生成"]  # 规范化（小写/空白转连字符）+ 去重保序
    assert out["material"]["triage"]["tags"] == ["封面", "ai-生成"]  # material 反映副作用后的行
    assert out["collection"] == {"id": cid, "name": "封面备选"} and out["warnings"] == []
    assert coll_svc.get_collection(cid)["member_ids"] == [other, out["id"]]


def test_adopt_with_collection_name_creates_then_reuses_by_name() -> None:
    """collection_name：集合不存在→新建（可配色）后并入；再次给同名→复用不重复建。"""
    from musespiral.services import collections_service as coll_svc

    first = _adopt_unique(4, collection_name="头图库", collection_color="amber")
    created = coll_svc.get_collection(first["collection"]["id"])
    assert created["color"] == "amber" and created["member_ids"] == [first["id"]]
    assert first["collection"] == {"id": created["id"], "name": "头图库"}
    second = _adopt_unique(5, collection_name="头图库")  # 不给色 → 复用既有同名集合
    assert second["collection"] == first["collection"]
    assert coll_svc.get_collection(created["id"])["member_ids"] == [first["id"], second["id"]]
    assert [c["name"] for c in coll_svc.list_collections()] == ["头图库"]  # 没有重复建
    # 新建缺省色与前端「+集合」对话框同款（indigo）
    plain = _adopt_unique(6, collection_name="缺省色")
    assert coll_svc.get_collection(plain["collection"]["id"])["color"] == "indigo"


def test_adopt_replay_hit_still_joins_collection_and_tags() -> None:
    """回放命中（同 preview_id 第二次采纳）仍按**本次**入参执行副作用。

    缺陷现场（§2.2-3）：_ADOPTED 缓存键只有 preview_id，回放直接回首次结果——
    第二次点采纳带的集合/标签会被静默忽略，素材永远不入集合。
    """
    from musespiral.services import collections_service as coll_svc

    _write_media_profile()
    pre = media_gen_service.preview("回放带参", opener=_ok_opener(_png_bytes(color=(7, 1, 1))))
    first = media_gen_service.adopt(pre["preview_id"])
    assert first["collection"] is None and first["tags"] == []
    cid = coll_svc.create_collection("回放集", "slate")["id"]
    again = media_gen_service.adopt(pre["preview_id"], collection_id=cid, tags=["回放标签"])
    assert again["replayed"] is True and again["dedup"] is True and again["id"] == first["id"]
    assert again["collection"] == {"id": cid, "name": "回放集"}
    assert again["tags"] == ["回放标签"] and again["material"]["triage"]["tags"] == ["回放标签"]
    assert coll_svc.get_collection(cid)["member_ids"] == [first["id"]]
    assert len({r["id"] for r in _rows_by_id()}) == 1  # 仍只有一条素材
    # 反向：首次带集合、回放不带 → 本次回放如实回 collection=null（盘上成员关系不撤）
    pre2 = media_gen_service.preview("回放不带参", opener=_ok_opener(_png_bytes(color=(8, 1, 1))))
    cid2 = coll_svc.create_collection("回放集二", "slate")["id"]
    media_gen_service.adopt(pre2["preview_id"], collection_id=cid2)
    bare = media_gen_service.adopt(pre2["preview_id"])
    assert bare["replayed"] is True and bare["collection"] is None
    assert coll_svc.get_collection(cid2)["member_ids"] == [bare["id"]]


def test_adopt_side_effect_failure_goes_to_warnings_material_still_lands() -> None:
    """副作用任一失败不回滚素材：ok 仍真、素材在库，失败如实进 warnings。"""
    from musespiral.services import materials_service as ms

    # ① 集合不存在 → 并入失败进 warnings；标签副作用不受牵连照常写入
    out = _adopt_unique(9, collection_id="nope00000000", tags=["仍会写入"])
    assert out["ok"] is True and out["collection"] is None
    assert len(out["warnings"]) == 1 and "集合不存在" in out["warnings"][0]
    assert out["tags"] == ["仍会写入"]
    assert ms.get_material(out["id"])["triage"]["tags"] == ["仍会写入"]  # 素材真落库
    # ② triage 写盘整体失败 → tags 与 enabled 各进一条 warning，素材仍成功（保持落地时的关闭态）
    _write_media_profile()
    pre = media_gen_service.preview("盘写失败", opener=_ok_opener(_png_bytes(color=(10, 1, 1))))

    def _boom(*_a, **_k):
        raise OSError("disk full")

    original = ms.update_triage
    ms.update_triage = _boom
    try:
        out = media_gen_service.adopt(pre["preview_id"], tags=["x"])
    finally:
        ms.update_triage = original
    assert out["ok"] is True and out["id"] and out["tags"] == []
    assert len(out["warnings"]) == 2  # 标签 + 启用各一条
    assert all("失败" in w for w in out["warnings"])
    assert out["material"]["triage"]["enabled"] is False  # 没写成功，如实回落地形状
    assert ms.get_material(out["id"]) is not None  # 素材本身仍是成功的


def test_adopt_enabled_policy_low_confidence_stays_disabled() -> None:
    """enabled 默认策略（裁决①）：有 AI 判定（confidence 非空）→ 保持关闭；显式 False → 不置真。"""
    from musespiral.services import materials_service as ms

    _write_media_profile()
    png = _png_bytes(color=(11, 1, 1))

    def _same_image_adopt() -> dict:
        pre = media_gen_service.preview("同图", opener=_ok_opener(png))
        return media_gen_service.adopt(pre["preview_id"])

    first = _same_image_adopt()
    assert first["material"]["triage"]["enabled"] is True
    # 给这条素材补一个低置信判定（confidence 不走 triage 窄门，按追加行写入）
    row = dict(ms.get_material(first["id"]))
    row["triage"] = {**row["triage"], "confidence": 0.3, "enabled": False}
    ms._append(row)
    dedup = _same_image_adopt()
    assert dedup["dedup"] is True and dedup["id"] == first["id"]
    assert dedup["material"]["triage"]["confidence"] == 0.3
    assert dedup["material"]["triage"]["enabled"] is False  # 低置信 → 不置真
    assert dedup["warnings"] == []
    # 显式 enabled=False：无 AI 判定也不置真
    explicit = _adopt_unique(12, enabled=False)
    assert explicit["material"]["triage"]["enabled"] is False and explicit["warnings"] == []


# ── 评审修正：回放路径的副作用以盘上当前行为基准，默认 enabled 不在回放重复应用 ──
#
# 缺陷现场：回放把首次采纳的缓存落地行当基准——默认 enabled=True 每次回放都强行
# 写回，覆盖用户此后的手动关闭；素材后来获得低置信判定仍被置真（违反裁决①）；
# 不发生写入时响应的 material/tags 是过期缓存行，与盘上不一致。


def _replay_setup(i: int, **side) -> tuple[str, str]:
    """一张新预览 + 首次采纳 → (preview_id, mid)。"""
    _write_media_profile()
    pre = media_gen_service.preview(f"回放基准 {i}", opener=_ok_opener(_png_bytes(color=(i, 1, 1))))
    return pre["preview_id"], media_gen_service.adopt(pre["preview_id"], **side)["id"]


def test_adopt_replay_does_not_override_manual_disable_but_honors_explicit_enable() -> None:
    """回放是「再采纳一次」（幂等）：默认置真只在首次采纳生效，不覆盖此后的手动关闭；显式 enabled=True 仍写。"""
    from musespiral.services import materials_service as ms

    pre, mid = _replay_setup(13)
    assert ms.get_material(mid)["triage"]["enabled"] is True
    ms.update_triage(mid, {"enabled": False})  # 用户此后手动关闭
    again = media_gen_service.adopt(pre)  # 不带参回放：不得改回去
    assert again["replayed"] is True and again["warnings"] == []
    assert ms.get_material(mid)["triage"]["enabled"] is False
    assert again["material"]["triage"]["enabled"] is False  # 响应如实反映盘上，不是缓存落地行
    explicit = media_gen_service.adopt(pre, enabled=True)  # 显式意图被尊重
    assert explicit["material"]["triage"]["enabled"] is True
    assert ms.get_material(mid)["triage"]["enabled"] is True


def test_adopt_replay_respects_low_confidence_judged_after_first_adopt() -> None:
    """素材在首次采纳后获得低置信判定 → 回放不置真（裁决①）：判定基准是盘上当前行，不是缓存行。"""
    from musespiral.services import materials_service as ms

    pre, mid = _replay_setup(14)
    row = dict(ms.get_material(mid))
    row["triage"] = {**row["triage"], "confidence": 0.3, "enabled": False}
    ms._append(row)  # confidence 不走 triage 窄门，按追加行写入
    again = media_gen_service.adopt(pre)
    on_disk = ms.get_material(mid)["triage"]
    assert on_disk["enabled"] is False and on_disk["confidence"] == 0.3
    assert again["material"]["triage"] == on_disk and again["warnings"] == []


def test_adopt_replay_response_matches_disk_when_nothing_written() -> None:
    """回放不发生写入时，响应的 material/tags 与盘上一致（不是首次采纳时的缓存行）。"""
    from musespiral.services import materials_service as ms

    pre, mid = _replay_setup(15, tags=["首次标签"])
    bare = media_gen_service.adopt(pre)  # 不带 tags：不写，但如实回盘上现状
    assert bare["tags"] == ["首次标签"] == ms.get_material(mid)["triage"]["tags"]
    assert bare["material"] == ms.get_material(mid)
    kept = media_gen_service.adopt(pre, enabled=False)  # 显式 False 不写 False：盘上仍是首次置的真
    assert kept["material"]["triage"]["enabled"] is True
    assert kept["material"] == ms.get_material(mid)


def test_adopt_replay_after_material_deleted_reports_in_warnings() -> None:
    """首次采纳后素材被删 → 回放不崩：带参副作用如实进 warnings（素材已不在盘上）。"""
    from musespiral.services import materials_service as ms

    pre, mid = _replay_setup(16)
    ms.delete_material(mid)  # 墓碑：get_material 从此回 None
    again = media_gen_service.adopt(pre, tags=["x"])
    assert again["replayed"] is True and again["id"] == mid
    assert len(again["warnings"]) == 1 and "不存在或已删" in again["warnings"][0]
    assert again["tags"] == [] and again["material"]["id"] == mid  # 回缓存落地行，不抛错


@pytest.mark.parametrize(
    "body, hint",
    [
        ({"collection_id": 123}, "collection_id"),
        ({"collection_id": "abc", "collection_name": "新集"}, "互斥"),
        ({"collection_name": "n" * 25}, "collection_name"),
        ({"collection_name": 7}, "collection_name"),
        ({"collection_name": "新集", "collection_color": "pink"}, "collection_color"),
        ({"collection_color": "jade"}, "collection_color"),  # 色只在新建集合时可用
        ({"tags": "封面"}, "tags"),
        ({"tags": ["a", 1]}, "tags"),
        ({"tags": [f"t{i}" for i in range(13)]}, "tags"),
        ({"tags": ["x" * 25]}, "tags"),
        ({"enabled": "yes"}, "enabled"),
        ({"title": "标" * 81}, "title"),  # ≤ 80（设计 §3.1 入参表；此前只有前端 maxlength 兜底）
    ],
)
def test_http_adopt_generated_side_effect_params_shape_400(server, monkeypatch, body, hint) -> None:
    """副作用参数形状错 → 400 可读（动作层形状校验，§3.1-1）；素材零落库。"""
    monkeypatch.setattr(media_gen_service, "_generate_image", _fake_generate(_png_bytes()))
    pre = json.loads(_request(server, "POST", "/api/action/generate_image",
                              {"confirm": True, "prompt": "形状门"})[2])
    code, _, raw = _request(server, "POST", "/api/action/adopt_generated",
                            {"confirm": True, "preview_id": pre["preview_id"], **body})
    assert code == 400, raw
    assert hint in json.loads(raw)["error"]
    assert not _materials_path().exists()  # 400 在落素材之前


def test_http_adopt_generated_blank_side_effect_params_mean_absent(server, monkeypatch) -> None:
    """空串/纯空白视同未给（与 params.negative_prompt 同约定）：不 400、不建集合。"""
    monkeypatch.setattr(media_gen_service, "_generate_image", _fake_generate(_png_bytes()))
    pre = json.loads(_request(server, "POST", "/api/action/generate_image",
                              {"confirm": True, "prompt": "空白参数"})[2])
    code, _, raw = _request(server, "POST", "/api/action/adopt_generated", {
        "confirm": True, "preview_id": pre["preview_id"],
        "collection_id": "", "collection_name": "  ", "tags": [],
    })
    assert code == 200, raw
    out = json.loads(raw)
    assert out["ok"] is True and out["collection"] is None and out["tags"] == []


def test_http_adopt_generated_full_side_effects_and_value_error_is_400(server, monkeypatch) -> None:
    """HTTP 面：带集合/标签采纳 → 出参 collection/tags/warnings；**素材侧**（add_material 的
    immutable 冲突）漏出的裸 ValueError → 动作层显式映射 400 不 500（§10.2）。"""
    monkeypatch.setattr(media_gen_service, "_generate_image", _fake_generate(_png_bytes()))
    pre = json.loads(_request(server, "POST", "/api/action/generate_image",
                              {"confirm": True, "prompt": "全参采纳"})[2])
    code, _, raw = _request(server, "POST", "/api/action/adopt_generated", {
        "confirm": True, "preview_id": pre["preview_id"], "title": "头图",
        "collection_name": "HTTP 集", "collection_color": "jade", "tags": ["HTTP"],
    })
    assert code == 200, raw
    out = json.loads(raw)
    assert out["ok"] is True and out["material"]["origin"]["title"] == "头图"
    assert out["collection"]["name"] == "HTTP 集" and out["tags"] == ["http"]
    assert out["warnings"] == []
    # 服务层漏出的裸 ValueError（如 add_material 的 immutable 冲突）→ 显式映射 400，不漏成 500
    from musespiral.services import materials_service as ms

    def _conflict(*_a, **_k):
        raise ValueError("素材 id 已存在且内容不同（immutable 红线）")

    monkeypatch.setattr(ms, "add_material", _conflict)
    pre2 = json.loads(_request(server, "POST", "/api/action/generate_image",
                               {"confirm": True, "prompt": "冲突路径"})[2])
    code, _, raw = _request(server, "POST", "/api/action/adopt_generated",
                            {"confirm": True, "preview_id": pre2["preview_id"]})
    assert code == 400 and "immutable" in json.loads(raw)["error"]


# ── 闭环收口 C2 §7.1/§7.2：指令修图传输（infra/media_gen.edit_image）──────────
#
# 契约来源=硅基流动官方 OpenAPI（2026-12-01 实读 docs.siliconflow.com 的
# images-generations OpenAPI）两个 schema：
#   FLUX.1-Kontext（max/pro）：required [model, prompt]；属性 model / prompt /
#     input_image（"data:image/png;base64, XXX"）/ seed / aspect_ratio（21:9~9:21）/
#     output_format / prompt_upsampling / safety_tolerance；
#   FLUX.1-Kontext-dev：required [model, prompt, **image**]；属性 model / prompt /
#     seed / prompt_enhancement / image——**没有 aspect_ratio**。
# 逐键核对请求体：只出现官方 schema 里有的键；传输层全程 FakeOpener（零真网）。

KONTEXT_PRO = "black-forest-labs/FLUX.1-Kontext-pro"
KONTEXT_MAX = "black-forest-labs/FLUX.1-Kontext-max"
KONTEXT_DEV = "black-forest-labs/FLUX.1-Kontext-dev"
_PNG_DATA_URL_PREFIX = "data:image/png;base64,"
# 官方 FLUX.1-Kontext schema 的属性全集（请求体只许取自这里）
_KONTEXT_SCHEMA_KEYS = {
    "model", "prompt", "input_image", "seed", "aspect_ratio",
    "output_format", "prompt_upsampling", "safety_tolerance",
}
_KONTEXT_DEV_SCHEMA_KEYS = {"model", "prompt", "image", "seed", "prompt_enhancement"}


def test_edit_image_kontext_pro_request_body_matches_official_schema() -> None:
    """默认模型 Kontext-pro（裁决④）：required 两键 + input_image（base64 data URL），
    其余键未给不出现——没有 image_size/size/n/response_format 这些文生图或 OpenAI 键。"""
    _write_media_profile(model=KONTEXT_PRO)
    png = _png_bytes(color=(3, 4, 5))
    op = _sf_ok_opener(png)
    result = media_gen.edit_image(prompt=" 把背景换成暖色调 ", image=png, opener=op)
    (post, get) = op.calls
    assert post["url"] == "https://api.siliconflow.cn/v1/images/generations"
    assert post["method"] == "POST" and get["method"] == "GET"  # images[].url → 立即下载
    assert post["timeout"] == media_gen.TIMEOUT_SECONDS  # 超时沿用模块的 180s
    assert post["headers"]["authorization"] == f"Bearer {CANARY}"
    assert post["headers"]["content-type"] == "application/json"
    body = json.loads(post["body"])
    assert set(body) == {"model", "prompt", "input_image"}
    assert set(body) <= _KONTEXT_SCHEMA_KEYS  # 逐键对照官方 schema
    assert body["model"] == KONTEXT_PRO
    assert body["prompt"] == "把背景换成暖色调"  # strip 归一
    assert body["input_image"].startswith(_PNG_DATA_URL_PREFIX)
    assert base64.b64decode(body["input_image"][len(_PNG_DATA_URL_PREFIX):]) == png
    assert result == {
        "data": png, "format": "png", "provider": "siliconflow",
        "model": KONTEXT_PRO, "aspect_ratio": None,  # 未给比例 → 保持原图比例
    }


def test_edit_image_kontext_max_sends_aspect_ratio_and_seed() -> None:
    """档案模型是 Kontext-max（短名归一）：aspect_ratio 直传 + seed；键仍全在官方 schema 内。"""
    _write_media_profile(model="FLUX.1-Kontext-max")
    png = _png_bytes()
    op = _sf_ok_opener(png)
    result = media_gen.edit_image(
        prompt="去掉左下角文字", image=png, aspect_ratio="16:9", seed=42, opener=op,
    )
    body = json.loads(op.calls[0]["body"])
    assert set(body) == {"model", "prompt", "input_image", "aspect_ratio", "seed"}
    assert set(body) <= _KONTEXT_SCHEMA_KEYS
    assert body["model"] == KONTEXT_MAX
    assert body["aspect_ratio"] == "16:9" and body["seed"] == 42
    assert result["model"] == KONTEXT_MAX and result["aspect_ratio"] == "16:9"


def test_edit_image_kontext_dev_uses_image_field_per_official_required() -> None:
    """Kontext-dev schema：required [model, prompt, image]——图片字段名是 `image`；
    该 schema 没有 aspect_ratio，给了也不发（出参 aspect_ratio=None，成图保持原图比例）。"""
    _write_media_profile(model=KONTEXT_DEV)
    png = _png_bytes()
    op = _sf_ok_opener(png)
    result = media_gen.edit_image(prompt="换成水彩风", image=png, aspect_ratio="3:4", opener=op)
    body = json.loads(op.calls[0]["body"])
    assert set(body) == {"model", "prompt", "image"}
    assert set(body) <= _KONTEXT_DEV_SCHEMA_KEYS
    for key in ("model", "prompt", "image"):  # 官方 required 三键齐全
        assert key in body, key
    assert body["model"] == KONTEXT_DEV and body["image"].startswith(_PNG_DATA_URL_PREFIX)
    assert "aspect_ratio" not in body and "input_image" not in body
    assert result["model"] == KONTEXT_DEV and result["aspect_ratio"] is None


def test_edit_image_defaults_to_kontext_pro_unless_profile_is_kontext() -> None:
    """裁决④：档案模型不是 Kontext 族（如文生图的 FLUX.1-schnell）→ 用档案的 key/
    base_url，模型落到 Kontext-pro；档案是 Kontext 族则照用（max/dev 经档案可选）。"""
    _write_media_profile(model="FLUX.1-schnell")
    png = _png_bytes()
    op = _sf_ok_opener(png)
    result = media_gen.edit_image(prompt="x", image=png, opener=op)
    assert json.loads(op.calls[0]["body"])["model"] == KONTEXT_PRO
    assert result["model"] == KONTEXT_PRO
    assert result["provider"] == "siliconflow"  # 档案（key/端点）仍是用户配的那个


def test_edit_image_rejects_non_siliconflow_transport() -> None:
    """OpenAI 形状档案（DashScope compatible-mode）不支持指令修图：可读拒、零网络请求。"""
    _write_openai_profile()
    op = FakeOpener()
    with pytest.raises(MediaGenError, match="该档案不支持指令修图"):
        media_gen.edit_image(prompt="x", image=_png_bytes(), opener=op)
    assert not op.calls


def test_edit_image_input_size_gate_is_4mib_before_network() -> None:
    """体积门：输入图 ≤ 4 MiB（§7.2 首批限制）；超限在出网之前拒，恰 4 MiB 放行。"""
    _write_media_profile(model=KONTEXT_PRO)
    assert media_gen.EDIT_INPUT_MAX_BYTES == 4 * 1024 * 1024
    op = FakeOpener()
    with pytest.raises(MediaGenError, match="4MiB"):
        media_gen.edit_image(prompt="x", image=b"\x00" * (4 * 1024 * 1024 + 1), opener=op)
    assert not op.calls
    result = media_gen.edit_image(
        prompt="x", image=b"\x00" * (4 * 1024 * 1024), opener=_sf_ok_opener(_png_bytes()),
    )
    assert result["format"] == "png"


@pytest.mark.parametrize("given, sent", [
    ("1:1", "1:1"), ("16:9", "16:9"), ("3:4", "3:4"), ("9:21", "9:21"),  # 官方比例直传
    ("235:100", "21:9"),  # 公众号封面 2.35:1 → 就最近的官方比例
    ("7:5", "4:3"),
    ("10:9", "1:1"),
])
def test_edit_image_aspect_ratio_snaps_to_official_set(given: str, sent: str) -> None:
    """官方只写「21:9 ~ 9:21」：表内比例直传，表外按长宽比就近折算（§7.2）。"""
    _write_media_profile(model=KONTEXT_PRO)
    op = _sf_ok_opener(_png_bytes())
    result = media_gen.edit_image(prompt="x", image=_png_bytes(), aspect_ratio=given, opener=op)
    assert json.loads(op.calls[0]["body"])["aspect_ratio"] == sent
    assert result["aspect_ratio"] == sent


@pytest.mark.parametrize("given", ["abc", "1:0", "0:1", "00:1", "16", "1:1:1", ""])
def test_edit_image_rejects_malformed_aspect_ratio(given: str) -> None:
    _write_media_profile(model=KONTEXT_PRO)
    op = FakeOpener()
    with pytest.raises(MediaGenError, match="aspect_ratio"):
        media_gen.edit_image(prompt="x", image=_png_bytes(), aspect_ratio=given, opener=op)
    assert not op.calls


def test_edit_image_data_url_mime_follows_image_format() -> None:
    """data URL 的 MIME 按 image_format 取 image/png|jpeg|webp；gif 不在支持集 → 可读拒。"""
    _write_media_profile(model=KONTEXT_PRO)
    jpeg_buf = io.BytesIO()
    Image.new("RGB", (6, 6), (9, 9, 9)).save(jpeg_buf, "JPEG")
    jpeg = jpeg_buf.getvalue()
    op = _sf_ok_opener(jpeg)
    media_gen.edit_image(prompt="x", image=jpeg, image_format="jpeg", opener=op)
    assert json.loads(op.calls[0]["body"])["input_image"].startswith("data:image/jpeg;base64,")
    op2 = FakeOpener()
    with pytest.raises(MediaGenError, match="png/jpeg/webp"):
        media_gen.edit_image(prompt="x", image=_png_bytes(), image_format="gif", opener=op2)
    assert not op2.calls


def test_edit_image_errors_are_readable_and_canary_never_leaks() -> None:
    """canary 加一条（修图传输）：key 只进 Authorization 头；上游 500 / 下载到非图字节 /
    响应缺 b64 与 url 的错误文本与请求面全零命中。"""
    _write_media_profile(model=KONTEXT_PRO)
    png = _png_bytes()
    leaks: list[str] = []
    calls: list[dict] = []
    # 上游 500：文本含状态码与错误体摘要
    op500 = FakeOpener()
    op500.route("images/generations", lambda req: (500, b'{"message":"upstream boom"}'))
    with pytest.raises(MediaGenError, match="500") as exc:
        media_gen.edit_image(prompt="x", image=png, opener=op500)
    leaks.append(str(exc.value)); calls.extend(op500.calls)
    # URL 形态但下载到非图字节 → 魔数复核拒
    opbad = FakeOpener()
    opbad.route("images/generations", lambda req: (200, _sf_url_response()))
    opbad.route("sf-cdn.example.com/out/1.png", lambda req: (200, b"not-an-image"))
    with pytest.raises(MediaGenError, match="不是受支持的图片格式") as exc2:
        media_gen.edit_image(prompt="x", image=png, opener=opbad)
    leaks.append(str(exc2.value)); calls.extend(opbad.calls)
    # 响应缺 b64_json/url
    opempty = FakeOpener()
    opempty.route("images/generations", lambda req: (200, b'{"images":[{}]}'))
    with pytest.raises(MediaGenError, match="双形态") as exc3:
        media_gen.edit_image(prompt="x", image=png, opener=opempty)
    leaks.append(str(exc3.value)); calls.extend(opempty.calls)
    # 形状门：空 prompt / 空图
    with pytest.raises(MediaGenError, match="prompt"):
        media_gen.edit_image(prompt="  ", image=png, opener=FakeOpener())
    with pytest.raises(MediaGenError, match="输入图"):
        media_gen.edit_image(prompt="x", image=b"", opener=FakeOpener())
    assert all(CANARY not in text for text in leaks)
    posts = [c for c in calls if c["method"] == "POST"]  # GET 是 images[].url 的下载兜底（无 body）
    assert len(posts) == 3
    assert all(CANARY not in c["url"] and CANARY not in c["body"].decode("utf-8") for c in posts)
    assert all(c["headers"].get("authorization") == f"Bearer {CANARY}" for c in posts)


def test_edit_image_still_goes_through_whitelist_gate() -> None:
    """唯一出口纪律：白名单外主机 / 非 https 在出网前拒（与 generate_image 同一道门）。"""
    _write_media_profile(base_url="https://api.deepseek.com/v1", name="bad", model=KONTEXT_PRO)
    with pytest.raises(MediaGenError, match="白名单"):
        media_gen.edit_image(prompt="x", image=_png_bytes(), opener=FakeOpener())
    _write_media_profile(base_url="http://api.siliconflow.cn/v1", model=KONTEXT_PRO)
    with pytest.raises(MediaGenError, match="https"):
        media_gen.edit_image(prompt="x", image=_png_bytes(), opener=FakeOpener())


# ── 闭环收口 C2 §7.3/§7.4/§9.1/§9.2：预览版本树与采纳血缘（服务层）──────────
#
# 旁车新键给了才写（纯生成的旁车七个新键一个不出现——老旁车零变化）；root_preview_id
# 从父旁车继承、继承不到自己作根；父是已采纳素材时按 mid 读原图作输入。采纳时
# provenance.chain 仍一段（op=edit / from_id=父素材|"ai"），多步修图史记
# payload.meta.edit_chain（上限 8，超出头 3 尾 3 + 省略项）。服务层接缝一律替身。

TREE_SIDECAR_KEYS = (
    "op", "parent_preview_id", "parent_material_id", "source_kind",
    "root_preview_id", "edit_instruction", "aspect_ratio",
)
EDIT_META_KEYS = ("edit_instruction", "edit_chain", "aspect_ratio", "source_kind", "parent_material_id")


def _fake_edit(png: bytes, *, aspect_ratio=None, model: str = KONTEXT_PRO):
    """服务层接缝替身（media_gen_service._edit_image）：记录入参、回 edit_image 同形结果。"""
    seen: dict = {}

    def _fake(**kwargs):
        seen.update(kwargs)
        return {"data": png, "format": "png", "provider": "siliconflow",
                "model": model, "aspect_ratio": aspect_ratio}

    return _fake, seen


def _use_fake_edit(monkeypatch, color=(9, 9, 9), **result_kwargs):
    fake, seen = _fake_edit(_png_bytes(color=color), **result_kwargs)
    monkeypatch.setattr(media_gen_service, "_edit_image", fake)
    return seen


def _gen(prompt_text: str, color=(1, 2, 3)) -> dict:
    """一张纯生成的预览（FLUX.1-schnell 档案 + b64 替身）。"""
    _write_media_profile()
    return media_gen_service.preview(prompt_text, opener=_ok_opener(_png_bytes(color=color)))


def _tree_fixture(monkeypatch) -> dict:
    """gen → e1（自 gen 修）→ e2（自 e1 修）三节点；返回三个 preview 结果。

    进程内回放缓存（_adopted / _ADOPTED_TREE）是模块级的、跨用例存活——素材内容寻址
    让不同用例的同图采纳命中同一 mid，这里先清空，等价于「每个用例一个新进程」。
    """
    _use_fake_edit(monkeypatch)
    media_gen_service._adopted.clear()
    media_gen_service._ADOPTED_TREE.clear()
    gen = _gen("黄昏神社少女")
    e1 = media_gen_service.preview("把背景换成暖色调", op="edit", parent_preview_id=gen["preview_id"])
    e2 = media_gen_service.preview("去掉左下角文字", op="edit", parent_preview_id=e1["preview_id"])
    return {"gen": gen, "e1": e1, "e2": e2}


def test_preview_edit_from_preview_writes_tree_keys_only_when_editing(monkeypatch) -> None:
    """§7.3/§9.1：修图旁车写 op / parent_preview_id / root_preview_id / source_kind /
    edit_instruction / aspect_ratio；纯生成旁车**恒写** op=generate（§9.1，验收修正 2026-12-02），
    其余六个新键一个不出现。"""
    gen = _gen("黄昏神社少女")

    def _no_generate(**kwargs):  # 修图路径绝不能落到文生图出口
        raise AssertionError("edit 路径调用了 generate_image")

    monkeypatch.setattr(media_gen_service, "_generate_image", _no_generate)
    seen = _use_fake_edit(monkeypatch, aspect_ratio="16:9")
    edit = media_gen_service.preview(
        " 把背景换成暖色调极简桌面 ", op="edit", parent_preview_id=gen["preview_id"],
        aspect_ratio="16:9", seed=7,
    )
    # 输入图=父预览的原图字节（不是缩略图）；指令即 prompt；比例/seed/档案透传
    assert seen["image"] == (media_gen_service.preview_dir() / f"{gen['preview_id']}.png").read_bytes()
    assert seen["image_format"] == "png"
    assert seen["prompt"] == "把背景换成暖色调极简桌面" and seen["seed"] == 7
    assert seen["aspect_ratio"] == "16:9" and seen["profile"] is None
    sidecar = _sidecar_of(edit)
    assert sidecar["op"] == "edit"
    assert sidecar["parent_preview_id"] == gen["preview_id"]
    assert sidecar["root_preview_id"] == gen["preview_id"]  # 父自己就是根
    assert sidecar["source_kind"] == "preview"
    assert sidecar["edit_instruction"] == "把背景换成暖色调极简桌面"
    assert sidecar["aspect_ratio"] == "16:9"
    assert sidecar["prompt"] == "把背景换成暖色调极简桌面"  # tEXt / 采纳标题用的 prompt 即指令
    assert sidecar["width"] == 10 and sidecar["height"] == 8 and sidecar["size"] == "10x8"
    assert "parent_material_id" not in sidecar
    assert CANARY not in json.dumps(sidecar)  # 旁车零密钥
    # 出参带树位置（前端据此查树 / 聚合）
    assert edit["op"] == "edit" and edit["root_preview_id"] == gen["preview_id"]
    assert edit["parent_preview_id"] == gen["preview_id"] and edit["aspect_ratio"] == "16:9"
    assert edit["preview_id"] != gen["preview_id"]
    assert edit["url"].startswith("/api/media/preview?id=")
    # 纯生成那条：老面零变化（键缺席，不是空值）；出参也不带树键
    plain = _sidecar_of(gen)
    assert plain["op"] == "generate"  # 恒写：旁车自描述，读侧对老旁车（缺键）仍视作 generate
    for key in TREE_SIDECAR_KEYS[1:]:
        assert key not in plain, key
    for key in ("op", "root_preview_id", "parent_preview_id", "parent_material_id", "aspect_ratio"):
        assert key not in gen, key


def test_preview_edit_inherits_root_and_falls_back_to_self(monkeypatch) -> None:
    """root_preview_id：一次「生成→多次修」的树根——父链上继承得到就继承，继承不到自己作根。"""
    seen = _use_fake_edit(monkeypatch)
    gen = _gen("黄昏神社少女")
    e1 = media_gen_service.preview("第一步", op="edit", parent_preview_id=gen["preview_id"])
    e2 = media_gen_service.preview("第二步", op="edit", parent_preview_id=e1["preview_id"])
    assert _sidecar_of(e1)["root_preview_id"] == gen["preview_id"]
    assert _sidecar_of(e2)["root_preview_id"] == gen["preview_id"]  # 跨两级继承同一个根
    # 父是被采纳过的素材：旁车已随采纳删除、素材 meta 不带会话根 → 继承不到，自己作根
    adopted = media_gen_service.adopt(gen["preview_id"])
    e3 = media_gen_service.preview("从素材再修", op="edit", parent_material_id=adopted["id"])
    sc3 = _sidecar_of(e3)
    assert sc3["root_preview_id"] == e3["preview_id"] and sc3["source_kind"] == "material"
    assert sc3["parent_material_id"] == adopted["id"] and "parent_preview_id" not in sc3
    # 父预览的旁车不在但原图还在（孤儿图像）→ 同样自己作根，原图照读
    orphan = "deadbeefdeadbeef"
    (media_gen_service.preview_dir() / f"{orphan}.png").write_bytes(_png_bytes(color=(7, 7, 7)))
    e4 = media_gen_service.preview("孤儿父", op="edit", parent_preview_id=orphan)
    assert _sidecar_of(e4)["root_preview_id"] == e4["preview_id"]
    assert seen["image"] == _png_bytes(color=(7, 7, 7))


def test_preview_edit_from_material_reads_original_file(monkeypatch) -> None:
    """§7.3：父是素材 → 按 mid 用 read_material_file(mid, "full") 读原图作输入（采纳后带 tEXt 的 PNG）。"""
    from musespiral import config

    seen = _use_fake_edit(monkeypatch)
    gen = _gen("赛博朋克城市夜景")
    adopted = media_gen_service.adopt(gen["preview_id"])
    stored = config.home_dir() / adopted["material"]["payload"]["local_path"]
    thumb = stored.parent / f"{adopted['id']}.thumb.webp"
    assert thumb.is_file()  # 缩略图确实存在——证明确实取的是原图而不是它
    media_gen_service.preview("去掉左下角文字", op="edit", parent_material_id=adopted["id"])
    assert seen["image"] == stored.read_bytes() and seen["image"] != thumb.read_bytes()
    assert seen["image_format"] == "png"


def test_preview_edit_validates_op_and_parents(monkeypatch) -> None:
    """op ∈ {generate, edit}；edit 必须恰有一个父（预览 16hex / 素材 12hex，互斥）；父不可读 → 可读拒。"""
    seen = _use_fake_edit(monkeypatch)
    svc_err = media_gen_service.MediaGenServiceError
    with pytest.raises(svc_err, match="op 只支持"):
        media_gen_service.preview("x", op="inpaint")
    with pytest.raises(svc_err, match="parent_preview_id 或 parent_material_id"):
        media_gen_service.preview("x", op="edit")
    with pytest.raises(svc_err, match="互斥"):
        media_gen_service.preview("x", op="edit", parent_preview_id="a" * 16, parent_material_id="b" * 12)
    with pytest.raises(svc_err, match="op 必须是 edit"):
        media_gen_service.preview("x", parent_preview_id="a" * 16)  # 给了父却不说 edit
    with pytest.raises(svc_err, match="parent_preview_id 必须"):
        media_gen_service.preview("x", op="edit", parent_preview_id="../escape")
    with pytest.raises(svc_err, match="parent_material_id 必须"):
        media_gen_service.preview("x", op="edit", parent_material_id="b" * 13)
    with pytest.raises(svc_err, match="预览不存在"):
        media_gen_service.preview("x", op="edit", parent_preview_id="0123456789abcdef")
    with pytest.raises(svc_err, match="素材不存在"):
        media_gen_service.preview("x", op="edit", parent_material_id="0123456789ab")
    assert not seen  # 形状/存在性门都在出网之前


def test_preview_edit_propagates_media_gen_error_without_writing(monkeypatch) -> None:
    """传输层 MediaGenError 原样上抛（Studio 降级面 {ok:false}），失败不留半张预览。"""
    def _boom(**kwargs):
        raise MediaGenError("该档案不支持指令修图")

    monkeypatch.setattr(media_gen_service, "_edit_image", _boom)
    gen = _gen("黄昏神社少女")
    with pytest.raises(MediaGenError, match="不支持指令修图"):
        media_gen_service.preview("y", op="edit", parent_preview_id=gen["preview_id"])
    names = sorted(p.name for p in media_gen_service.preview_dir().iterdir())
    assert names == [f"{gen['preview_id']}.json", f"{gen['preview_id']}.png"]


def test_sidecar_prompt_keys_extended_and_session_ids_stay_out_of_meta() -> None:
    """§9.1 + DEF-02 + v1.1 Wave 3：SIDECAR_PROMPT_KEYS 含 12 键（含 style_dna_id / lock_mode）；
    root_preview_id / parent_preview_id 是会话便利，不进素材 meta。"""
    assert media_gen_service.SIDECAR_PROMPT_KEYS == (
        "profile", "prompt_id", "prompt_version", "values",
        "edit_instruction", "aspect_ratio", "source_kind", "parent_material_id",
        "brand_kit_id", "style_ref_material_id",
        "style_dna_id", "lock_mode",
    )
    assert "root_preview_id" not in media_gen_service.SIDECAR_PROMPT_KEYS
    assert "parent_preview_id" not in media_gen_service.SIDECAR_PROMPT_KEYS
    # 只取存在且形状对的（非空字符串）；缺的键不出现、绝不补空值
    extras = media_gen_service._sidecar_extras({
        "edit_instruction": "", "aspect_ratio": "3:4", "source_kind": 7, "parent_material_id": "a" * 12,
    })
    assert extras == {"aspect_ratio": "3:4", "parent_material_id": "a" * 12}


def test_preview_tree_aggregates_by_root_with_adopted_node_as_material(monkeypatch) -> None:
    """§7.3：tree?id=<任一节点> 按根聚合；已采纳节点旁车已删，以 adopted=true + material_id
    呈现（字段读素材 meta 反推）；未采纳节点 adopted=false、带父指针；节点按生成先后。"""
    ids = _tree_fixture(monkeypatch)
    adopted = media_gen_service.adopt(ids["gen"]["preview_id"], title="黄昏")
    gen_pid, e1_pid, e2_pid = (ids[k]["preview_id"] for k in ("gen", "e1", "e2"))
    out = media_gen_service.preview_tree(e2_pid)  # 从叶子查
    assert out["ok"] is True and out["root"] == gen_pid
    assert [n["preview_id"] for n in out["nodes"]] == [gen_pid, e1_pid, e2_pid]  # 时间序
    by_id = {n["preview_id"]: n for n in out["nodes"]}
    root_node = by_id[gen_pid]
    assert root_node["adopted"] is True and root_node["material_id"] == adopted["id"]
    assert root_node["op"] == "generate" and root_node["edit_instruction"] == ""
    meta = adopted["material"]["payload"]["meta"]
    assert (root_node["w"], root_node["h"], root_node["bytes"]) == (meta["width"], meta["height"], meta["bytes"])
    assert root_node["created_at"] == meta["generated_at"]
    assert "parent_preview_id" not in root_node and "parent_material_id" not in root_node
    e1_node = by_id[e1_pid]
    assert e1_node["adopted"] is False and "material_id" not in e1_node
    assert e1_node["op"] == "edit" and e1_node["edit_instruction"] == "把背景换成暖色调"
    assert e1_node["parent_preview_id"] == gen_pid
    assert (e1_node["w"], e1_node["h"]) == (10, 8)
    image = media_gen_service.preview_dir() / f"{e1_pid}.png"
    assert e1_node["bytes"] == image.stat().st_size  # 产物取证：字节数=盘上真值
    assert e1_node["created_at"] == _sidecar_of(ids["e1"])["generated_at"]
    assert by_id[e2_pid]["parent_preview_id"] == e1_pid
    # 从根查、从中间节点查 → 同一棵树
    assert media_gen_service.preview_tree(gen_pid) == out
    assert media_gen_service.preview_tree(e1_pid) == out


def test_preview_tree_reverse_lookup_by_material_id(monkeypatch) -> None:
    """§7.3「给定 mid 的反查」：tree?id=<已采纳素材 id> → 该素材所在的那棵树；
    非采纳素材 / 重启后查不到 → 空树（root=None），不是错误。"""
    ids = _tree_fixture(monkeypatch)
    adopted = media_gen_service.adopt(ids["gen"]["preview_id"])
    out = media_gen_service.preview_tree(adopted["id"])
    assert out["root"] == ids["gen"]["preview_id"]
    assert {n["preview_id"] for n in out["nodes"]} == {ids[k]["preview_id"] for k in ("gen", "e1", "e2")}
    assert media_gen_service.preview_tree("abcdefabcdef") == {"ok": True, "root": None, "nodes": []}
    # 以素材为父再修的节点：自己作根（继承不到），以素材 id 反查能找到它
    e3 = media_gen_service.preview("从素材再修", op="edit", parent_material_id=adopted["id"])
    media_gen_service._adopted.clear()
    media_gen_service._ADOPTED_TREE.clear()  # 模拟重启：采纳对应关系丢了，只剩盘上旁车
    lost = media_gen_service.preview_tree(adopted["id"])
    assert lost == {"ok": True, "root": e3["preview_id"], "nodes": [{
        "preview_id": e3["preview_id"], "op": "edit", "edit_instruction": "从素材再修",
        "w": 10, "h": 8, "bytes": (media_gen_service.preview_dir() / f"{e3['preview_id']}.png").stat().st_size,
        "created_at": _sidecar_of(e3)["generated_at"], "adopted": False,
        "parent_material_id": adopted["id"],
    }]}


def test_preview_tree_after_process_restart_loses_adopted_markers(monkeypatch) -> None:
    """已采纳节点的 preview→material 对应只活在进程内（§2.2-2 采纳即删旁车）：重启后
    已采纳节点从树里消失、未过期节点照常——「版本树是会话便利不是资产」的如实降级。"""
    ids = _tree_fixture(monkeypatch)
    media_gen_service.adopt(ids["gen"]["preview_id"])
    assert len(media_gen_service.preview_tree(ids["e2"]["preview_id"])["nodes"]) == 3
    media_gen_service._adopted.clear()
    media_gen_service._ADOPTED_TREE.clear()
    out = media_gen_service.preview_tree(ids["e2"]["preview_id"])
    assert out["root"] == ids["gen"]["preview_id"]  # 根仍能从子节点的父指针反查到
    assert {n["preview_id"] for n in out["nodes"]} == {ids["e1"]["preview_id"], ids["e2"]["preview_id"]}


def test_preview_tree_drops_nodes_after_gc(monkeypatch) -> None:
    """裁决⑤：版本树随预览 24h GC 消失——过期节点先被排除（只汇总未过期节点），
    下一次生成顺带 GC 后文件不在、节点消失。"""
    ids = _tree_fixture(monkeypatch)
    gen_pid, e1_pid = ids["gen"]["preview_id"], ids["e1"]["preview_id"]
    stale = [media_gen_service.preview_dir() / f"{e1_pid}{suffix}" for suffix in (".png", ".json")]
    stamp = time.time() - 25 * 3600
    for path in stale:
        os.utime(path, (stamp, stamp))
    live = media_gen_service.preview_tree(gen_pid)
    assert {n["preview_id"] for n in live["nodes"]} == {gen_pid, ids["e2"]["preview_id"]}
    _gen("新一张", color=(5, 5, 5))  # 触发顺带 GC
    assert all(not path.exists() for path in stale)
    after = media_gen_service.preview_tree(gen_pid)
    assert {n["preview_id"] for n in after["nodes"]} == {gen_pid, ids["e2"]["preview_id"]}


def test_preview_tree_shape_gate() -> None:
    for bad in ("../x", "abc", "A" * 16, 7, None):
        with pytest.raises(media_gen_service.MediaGenServiceError, match="id 必须是"):
            media_gen_service.preview_tree(bad)
    unknown = media_gen_service.preview_tree("0123456789abcdef")
    assert unknown == {"ok": True, "root": "0123456789abcdef", "nodes": []}


def test_adopt_edit_writes_lineage_chain_and_meta(monkeypatch) -> None:
    """§7.4/§9.2：修图采纳——provenance.chain 仍一段 {from_id: 父素材|"ai", op:"edit"}；
    meta 增 edit_instruction / edit_chain / aspect_ratio / source_kind；会话 id 不进 meta；
    纯生成采纳零回归（链 generate、五个修图键都不出现）。"""
    _use_fake_edit(monkeypatch, aspect_ratio="16:9")
    gen = _gen("黄昏神社少女")
    e1 = media_gen_service.preview(
        "把背景换成暖色调", op="edit", parent_preview_id=gen["preview_id"], aspect_ratio="16:9",
    )
    mat = media_gen_service.adopt(e1["preview_id"])["material"]
    assert mat["provenance"] == {"chain": [{"from_id": "ai", "op": "edit"}], "derived_from": []}
    assert material_model.validate_material(mat) == []  # C1 的 edit 单链豁免放行
    meta = mat["payload"]["meta"]
    assert meta["edit_instruction"] == "把背景换成暖色调"
    assert meta["aspect_ratio"] == "16:9" and meta["source_kind"] == "preview"
    assert meta["edit_chain"] == [
        {"op": "generate", "prompt": "黄昏神社少女"},
        {"op": "edit", "instruction": "把背景换成暖色调"},
    ]
    for key in ("parent_material_id", "root_preview_id", "parent_preview_id"):
        assert key not in meta, key
    for key in ("ai_generated", "prompt", "provider", "model", "generated_at", "sha256"):
        assert key in meta, key  # 既有九键照旧
    plain = media_gen_service.adopt(gen["preview_id"])["material"]
    assert plain["provenance"] == {"chain": [{"from_id": "ai", "op": "generate"}], "derived_from": []}
    for key in EDIT_META_KEYS:
        assert key not in plain["payload"]["meta"], key


def test_adopt_edit_from_material_points_chain_to_parent_material(monkeypatch) -> None:
    """父是已采纳素材：from_id=父素材 id；meta.parent_material_id / source_kind=material；
    edit_chain 接在父素材的链之后（父链含省略项时照接）。"""
    _use_fake_edit(monkeypatch)
    gen = _gen("黄昏神社少女")
    e1 = media_gen_service.preview("第一步", op="edit", parent_preview_id=gen["preview_id"])
    first = media_gen_service.adopt(e1["preview_id"])["material"]
    e2 = media_gen_service.preview("第二步", op="edit", parent_material_id=first["id"])
    second = media_gen_service.adopt(e2["preview_id"])["material"]
    assert second["provenance"] == {"chain": [{"from_id": first["id"], "op": "edit"}], "derived_from": []}
    meta = second["payload"]["meta"]
    assert meta["parent_material_id"] == first["id"] and meta["source_kind"] == "material"
    assert meta["edit_chain"] == [
        {"op": "generate", "prompt": "黄昏神社少女"},
        {"op": "edit", "instruction": "第一步"},
        {"op": "edit", "instruction": "第二步"},
    ]
    # 父是普通上传素材（非 AI 生成、无 edit_chain）：史从第一次修图起，不杜撰生成步
    from musespiral.infra import media_store
    from musespiral.services import materials_service as ms

    mid = "0123456789ab"
    media_store.store_original(mid, "png", _png_bytes(color=(4, 4, 4)))
    ms.add_material(material_model.make_material(
        mtype="image", source_id="upload", uri="upload://x", material_id=mid,
        payload={"local_path": media_store.local_rel_path(mid, "png"), "meta": {}},
        fetched_at="2026-12-01T00:00:00",
    ))
    e3 = media_gen_service.preview("裁成竖版", op="edit", parent_material_id=mid)
    third = media_gen_service.adopt(e3["preview_id"])["material"]
    assert third["provenance"]["chain"] == [{"from_id": mid, "op": "edit"}]
    assert third["payload"]["meta"]["edit_chain"] == [{"op": "edit", "instruction": "裁成竖版"}]


def test_adopt_edit_chain_truncates_beyond_eight_steps(monkeypatch) -> None:
    """§7.4：edit_chain 上限 8 段——generate + 10 次 edit = 11 步，采纳末节点保头 3 + 尾 3 +
    省略项；以它为素材再修 3 步再采纳，省略段数累计（5+3）。"""
    _use_fake_edit(monkeypatch)
    node = _gen("根图")
    for i in range(10):
        node = media_gen_service.preview(f"第 {i} 步", op="edit", parent_preview_id=node["preview_id"])
    last = media_gen_service.adopt(node["preview_id"])["material"]
    chain = last["payload"]["meta"]["edit_chain"]
    assert len(chain) == 7
    assert chain[:3] == [
        {"op": "generate", "prompt": "根图"},
        {"op": "edit", "instruction": "第 0 步"},
        {"op": "edit", "instruction": "第 1 步"},
    ]
    assert chain[3] == {"op": "…", "note": "中间 5 步略"}
    assert chain[-3:] == [{"op": "edit", "instruction": f"第 {i} 步"} for i in (7, 8, 9)]
    # 以截断后的素材为父再修三步（10 自素材、11/12 自上一预览）→ 11 步再截：省略 5 + 这次略去的 3
    e10 = media_gen_service.preview("第 10 步", op="edit", parent_material_id=last["id"])
    e11 = media_gen_service.preview("第 11 步", op="edit", parent_preview_id=e10["preview_id"])
    e12 = media_gen_service.preview("第 12 步", op="edit", parent_preview_id=e11["preview_id"])
    longer = media_gen_service.adopt(e12["preview_id"])["material"]["payload"]["meta"]["edit_chain"]
    assert len(longer) == 7 and longer[3] == {"op": "…", "note": "中间 8 步略"}
    assert longer[-3:] == [{"op": "edit", "instruction": f"第 {i} 步"} for i in (10, 11, 12)]


# ── 闭环收口 C2 §10.1：两个新路由（HTTP 面；服务层接缝替身零真网）──────────
#
#   POST /api/action/edit_image {confirm, prompt, base, prompt_id?, values?, size?,
#        aspect_ratio?, seed?, profile?}   base=父节点 id（16 hex 预览 / 12 hex 素材）
#   GET  /api/media/preview/tree?id=<preview_id|material_id>
# 错误面照既有三档：形状/入参错 400；业务可降级（未配置/档案拒修图/网络错）200 {ok:false}。


def test_edit_image_and_tree_routes_registered() -> None:
    """契约面：edit_image 在动作表、preview/tree 在 GET 表，各归各表（增删即红）。"""
    from musespiral.studio.actions import _ACTION_ROUTES
    from musespiral.studio.routing import _GET_ROUTES

    assert "/api/action/edit_image" in _ACTION_ROUTES
    assert "/api/action/edit_image" not in _GET_ROUTES
    assert "/api/media/preview/tree" in _GET_ROUTES
    assert "/api/media/preview/tree" not in _ACTION_ROUTES
    assert "/api/media/preview" in _GET_ROUTES  # 既有预览字节流面并存（精确匹配不互相遮蔽）


def _post_edit(server, monkeypatch, png: bytes, **body):
    """打一发 edit_image 并返回 (code, payload, 服务层看到的 edit_image kwargs)。"""
    seen: dict = {}

    def _fake(**kwargs):
        seen.update(kwargs)
        return {"data": png, "format": "png", "provider": "siliconflow",
                "model": KONTEXT_PRO, "aspect_ratio": kwargs.get("aspect_ratio")}

    monkeypatch.setattr(media_gen_service, "_edit_image", _fake)
    code, _, raw = _request(server, "POST", "/api/action/edit_image", {"confirm": True, **body})
    return code, json.loads(raw), seen


def _http_gen(server, monkeypatch, prompt_text: str = "黄昏神社") -> dict:
    monkeypatch.setattr(media_gen_service, "_generate_image", _fake_generate(_png_bytes(color=(1, 2, 3))))
    _write_media_profile()
    code, _, raw = _request(server, "POST", "/api/action/generate_image",
                            {"confirm": True, "prompt": prompt_text})
    assert code == 200, raw
    return json.loads(raw)


def test_http_edit_image_full_flow_with_tree_query(server, monkeypatch) -> None:
    """生成 → 以预览为父修图 → 树查询按根聚合；缺 confirm 走全局闸门 400。"""
    gen = _http_gen(server, monkeypatch)
    code, _, raw = _request(server, "POST", "/api/action/edit_image",
                            {"prompt": "把背景换成暖色调", "base": gen["preview_id"]})
    assert code == 400 and "confirm" in json.loads(raw)["error"]
    code, out, seen = _post_edit(
        server, monkeypatch, _png_bytes(color=(9, 9, 9)),
        prompt="把背景换成暖色调", base=gen["preview_id"], aspect_ratio="3:4", seed=3,
    )
    assert code == 200 and out["ok"] is True, out
    assert out["op"] == "edit" and out["root_preview_id"] == gen["preview_id"]
    assert out["parent_preview_id"] == gen["preview_id"] and out["aspect_ratio"] == "3:4"
    assert seen["prompt"] == "把背景换成暖色调" and seen["aspect_ratio"] == "3:4" and seen["seed"] == 3
    assert seen["image"] == _png_bytes(color=(1, 2, 3))  # 输入=父预览原图
    assert "rendered" not in out and "prompt_version" not in out  # 无记录渲染面
    code, ctype, raw = _request(server, "GET", f"/api/media/preview/tree?id={out['preview_id']}")
    assert code == 200 and ctype.startswith("application/json")
    tree = json.loads(raw)
    assert tree["ok"] is True and tree["root"] == gen["preview_id"]
    assert [n["preview_id"] for n in tree["nodes"]] == [gen["preview_id"], out["preview_id"]]
    assert [n["adopted"] for n in tree["nodes"]] == [False, False]
    # 采纳父节点后再查：已采纳节点以 material_id 呈现
    adopted = json.loads(_request(server, "POST", "/api/action/adopt_generated",
                                  {"confirm": True, "preview_id": gen["preview_id"]})[2])
    tree = json.loads(_request(server, "GET", f"/api/media/preview/tree?id={adopted['id']}")[2])
    assert tree["root"] == gen["preview_id"]
    assert tree["nodes"][0]["adopted"] is True and tree["nodes"][0]["material_id"] == adopted["id"]
    # GET 面的 400：缺 id / 形状非法
    assert _request(server, "GET", "/api/media/preview/tree")[0] == 400
    assert _request(server, "GET", "/api/media/preview/tree?id=../x")[0] == 400
    # POST 只接 POST（GET 该路径 → 405）、tree 只接 GET（POST → 405）
    assert _request(server, "GET", "/api/action/edit_image")[0] == 405
    assert _request(server, "POST", "/api/media/preview/tree", {"confirm": True})[0] == 405


def test_http_edit_image_from_material_base_and_size_derives_ratio(server, monkeypatch) -> None:
    """base 可以是已采纳素材 id（按 mid 读原图）；给了 size 没给 aspect_ratio → 由像素串约分
    出比例（1536x864 → 16:9）；两者都不给 → None（保持原图比例）。"""
    gen = _http_gen(server, monkeypatch)
    adopted = json.loads(_request(server, "POST", "/api/action/adopt_generated",
                                  {"confirm": True, "preview_id": gen["preview_id"]})[2])
    code, out, seen = _post_edit(server, monkeypatch, _png_bytes(), prompt="x",
                                 base=adopted["id"], size="1536x864")
    assert code == 200 and out["ok"] is True
    assert seen["aspect_ratio"] == "16:9" and seen["image_format"] == "png"
    assert out["parent_material_id"] == adopted["id"] and out["root_preview_id"] == out["preview_id"]
    sidecar = _sidecar_of(out)
    assert sidecar["source_kind"] == "material" and sidecar["aspect_ratio"] == "16:9"
    # 被采纳过的预览不能再作 base（采纳即删预览，§2.2-2）→ 400 可读；改用另一张未采纳的
    code, gone, _ = _post_edit(server, monkeypatch, _png_bytes(), prompt="y", base=gen["preview_id"])
    assert code == 400 and "预览不存在" in gone["error"]
    other = _http_gen(server, monkeypatch, "另一张图")
    code, out2, seen2 = _post_edit(server, monkeypatch, _png_bytes(), prompt="y", base=other["preview_id"])
    assert code == 200 and seen2["aspect_ratio"] is None
    assert "aspect_ratio" not in _sidecar_of(out2)  # 没发出去的比例不写旁车


def test_http_edit_image_prompt_id_and_values_are_provenance_only(server, monkeypatch) -> None:
    """prompt_id/values 只作溯源写旁车（指令是 prompt，不做服务端渲染、不要求记录存在）。"""
    gen = _http_gen(server, monkeypatch)
    code, out, seen = _post_edit(server, monkeypatch, _png_bytes(), prompt="去掉文字",
                                 base=gen["preview_id"], prompt_id="whatever-record", values={"主题": "山影"})
    assert code == 200 and seen["prompt"] == "去掉文字"
    sidecar = _sidecar_of(out)
    assert sidecar["prompt_id"] == "whatever-record" and sidecar["values"] == {"主题": "山影"}
    assert sidecar["edit_instruction"] == "去掉文字"


@pytest.mark.parametrize("body, hint", [
    ({"base": "a" * 16}, "prompt"),
    ({"prompt": "   ", "base": "a" * 16}, "prompt"),
    ({"prompt": "x"}, "base"),
    ({"prompt": "x", "base": "../x"}, "base"),
    ({"prompt": "x", "base": 7}, "base"),
    ({"prompt": "x", "base": "a" * 16, "aspect_ratio": "wide"}, "aspect_ratio"),
    ({"prompt": "x", "base": "a" * 16, "aspect_ratio": "16:9:1"}, "aspect_ratio"),
    ({"prompt": "x", "base": "a" * 16, "seed": "7"}, "seed"),
    ({"prompt": "x", "base": "a" * 16, "size": "big"}, "size"),
    ({"prompt": "x", "base": "a" * 16, "values": ["a"]}, "values"),
    ({"prompt": "x", "base": "a" * 16, "prompt_id": 7}, "prompt_id"),
    ({"prompt": "x", "base": "a" * 16, "profile": "nope"}, "档案不存在"),
])
def test_http_edit_image_shape_errors_are_400(server, monkeypatch, body, hint) -> None:
    """形状/入参错 → 400 可读；一次都没出网、不留半张预览。"""
    code, payload, seen = _post_edit(server, monkeypatch, _png_bytes(), **body)
    assert code == 400, payload
    assert payload["ok"] is False and hint in payload["error"]
    assert not seen
    assert not media_gen_service.preview_dir().exists()


def test_http_edit_image_error_surface(server, monkeypatch) -> None:
    """父预览不存在 → 400（形参失效）；传输层 MediaGenError → 200 {ok:false} 降级面。"""
    gen = _http_gen(server, monkeypatch)
    code, out, seen = _post_edit(server, monkeypatch, _png_bytes(), prompt="x", base="0123456789abcdef")
    assert code == 400 and "预览不存在" in out["error"] and not seen
    code, out, seen = _post_edit(server, monkeypatch, _png_bytes(), prompt="x", base="b" * 12)
    assert code == 400 and "素材不存在" in out["error"] and not seen

    def _boom(**kwargs):
        raise MediaGenError("该档案不支持指令修图")

    monkeypatch.setattr(media_gen_service, "_edit_image", _boom)
    code, _, raw = _request(server, "POST", "/api/action/edit_image",
                            {"confirm": True, "prompt": "x", "base": gen["preview_id"]})
    assert code == 200
    payload = json.loads(raw)
    assert payload["ok"] is False and "不支持指令修图" in payload["error"]


# ── 评审修正（2026-12-01 独立评审）：采纳失败不留树孤儿 / 已采纳祖先的修图史不丢 ──
#
# ① adopt() 先记树位置再落库：落库失败（add_material 抛错）或旁车孤立（图缺失）时，
#    _ADOPTED_TREE 会留下没有 _adopted 对应的孤儿条目，此后这棵树的 preview_tree 恒抛
#    AttributeError → HTTP 500。修法：树位置只在落库成功后才登记；读侧快照只取有采纳
#    对应的条目（任何原因造成的孤儿都跳过）。
# ② 祖先预览先被采纳（旁车随采纳删除）后，后代再采纳时 edit_chain 从断点起算、丢掉全部
#    祖先步。修法：父旁车读不到时走进程内回放缓存 _adopted 找到已采纳预览对应的素材链。


def _failing_add_material(*_a, **_k):
    raise ValueError("素材 id 已存在且内容不同（immutable 红线）")


def test_adopt_failure_leaves_no_orphan_tree_entry_and_tree_still_answers(monkeypatch) -> None:
    """评审修正①：落库阶段失败的采纳不留树位置孤儿；此后查这棵树（含按失败节点 id 查）照常回答。"""
    from musespiral.services import materials_service as ms

    ids = _tree_fixture(monkeypatch)
    gen_pid, e1_pid, e2_pid = (ids[k]["preview_id"] for k in ("gen", "e1", "e2"))
    real_add_material = ms.add_material
    monkeypatch.setattr(ms, "add_material", _failing_add_material)
    with pytest.raises(ValueError, match="immutable"):
        media_gen_service.adopt(e1_pid)
    # 不变量：树位置登记表的每个键都有采纳对应（孤儿=键在 _ADOPTED_TREE、不在 _adopted）
    assert e1_pid not in media_gen_service._ADOPTED_TREE
    assert set(media_gen_service._ADOPTED_TREE) <= set(media_gen_service._adopted)
    # 失败的采纳按既有 finally 语义已删预览文件；树照常回答，不崩
    assert not (media_gen_service.preview_dir() / f"{e1_pid}.json").exists()
    out = media_gen_service.preview_tree(gen_pid)
    assert out["root"] == gen_pid
    assert {n["preview_id"] for n in out["nodes"]} == {gen_pid, e2_pid}
    # 按失败节点的 id 查：它还有存活子节点 e2（旁车里 parent_preview_id 指向它）→ 经子节点的
    # 父指针反查到同一棵树；失败节点自身不在树里
    assert media_gen_service.preview_tree(e1_pid) == out
    assert e1_pid not in {n["preview_id"] for n in out["nodes"]}
    # 落库恢复后同一预览的文件已不在（失败时已删）→ 可读拒，仍不留孤儿
    monkeypatch.setattr(ms, "add_material", real_add_material)
    with pytest.raises(media_gen_service.MediaGenServiceError, match="预览不存在"):
        media_gen_service.adopt(e1_pid)
    assert e1_pid not in media_gen_service._ADOPTED_TREE


def test_adopt_orphan_sidecar_raises_and_tree_still_answers(monkeypatch) -> None:
    """评审修正①（第二条触发路径）：旁车在、图缺失 → adopt 抛「预览图缺失」，不留树孤儿。"""
    ids = _tree_fixture(monkeypatch)
    gen_pid, e1_pid, e2_pid = (ids[k]["preview_id"] for k in ("gen", "e1", "e2"))
    (media_gen_service.preview_dir() / f"{e1_pid}.png").unlink()
    with pytest.raises(media_gen_service.MediaGenServiceError, match="预览图缺失"):
        media_gen_service.adopt(e1_pid)
    assert e1_pid not in media_gen_service._ADOPTED_TREE
    assert set(media_gen_service._ADOPTED_TREE) <= set(media_gen_service._adopted)
    out = media_gen_service.preview_tree(gen_pid)
    assert {n["preview_id"] for n in out["nodes"]} == {gen_pid, e2_pid}  # 孤立旁车（无图）也不进树


def test_preview_tree_skips_tree_entry_that_lost_its_adoption_record(monkeypatch) -> None:
    """读侧兜底：登记表若出现无 material_id 且无 _adopted 对应的孤儿条目，查树跳过它，
    不抛 AttributeError；其余节点照常（A1.3 起有 material_id 的持久化条目跨重启仍可呈现）。"""
    ids = _tree_fixture(monkeypatch)
    gen_pid, e1_pid, e2_pid = (ids[k]["preview_id"] for k in ("gen", "e1", "e2"))
    media_gen_service.adopt(ids["gen"]["preview_id"])
    assert len(media_gen_service.preview_tree(e2_pid)["nodes"]) == 3  # 对照：对应还在时三节点齐
    saved = media_gen_service._adopted.pop(gen_pid)  # 人为移除内存采纳记录
    saved_mid = media_gen_service._ADOPTED_TREE[gen_pid].get("material_id", "")
    media_gen_service._ADOPTED_TREE[gen_pid]["material_id"] = ""  # 人为制造无素材指针的孤儿
    try:
        assert gen_pid in media_gen_service._ADOPTED_TREE and gen_pid not in media_gen_service._adopted
        out = media_gen_service.preview_tree(e2_pid)
        assert out["root"] == gen_pid
        assert {n["preview_id"] for n in out["nodes"]} == {e1_pid, e2_pid}
        assert media_gen_service.preview_tree(gen_pid)["nodes"] == out["nodes"]
        assert media_gen_service.preview_tree(ids["gen"]["preview_id"]) == out
    finally:
        media_gen_service._ADOPTED_TREE[gen_pid]["material_id"] = saved_mid
        media_gen_service._adopted[gen_pid] = saved


def test_http_tree_answers_200_after_failed_adopt(server, monkeypatch) -> None:
    """评审修正①的 HTTP 面：采纳 400 之后 GET /api/media/preview/tree 必须 200（评审复现里是 500）。"""
    from musespiral.services import materials_service as ms

    gen = _http_gen(server, monkeypatch)
    code, e1, _ = _post_edit(server, monkeypatch, _png_bytes(color=(9, 9, 9)),
                             prompt="把背景换成暖色调", base=gen["preview_id"])
    assert code == 200
    monkeypatch.setattr(ms, "add_material", _failing_add_material)
    code, _, raw = _request(server, "POST", "/api/action/adopt_generated",
                            {"confirm": True, "preview_id": e1["preview_id"]})
    assert code == 400 and "immutable" in json.loads(raw)["error"]  # 服务层裸 ValueError 显式映射 400
    for ref in (gen["preview_id"], e1["preview_id"]):
        code, ctype, raw = _request(server, "GET", f"/api/media/preview/tree?id={ref}")
        assert code == 200 and ctype.startswith("application/json"), raw
        tree = json.loads(raw)
        assert tree["ok"] is True
    assert [n["preview_id"] for n in tree["nodes"]] == []  # 按已消失的子节点 id 查：空树不是 500
    tree = json.loads(_request(server, "GET", f"/api/media/preview/tree?id={gen['preview_id']}")[2])
    assert [n["preview_id"] for n in tree["nodes"]] == [gen["preview_id"]]


def test_adopt_edit_chain_survives_adopted_ancestor_preview(monkeypatch) -> None:
    """评审修正②：祖先预览先被采纳（旁车随采纳删除）后，后代再采纳时 edit_chain 仍接上全部
    祖先步——父旁车读不到时走进程内回放缓存找到已采纳预览对应的素材链（连 generate 根都不丢）。"""
    _use_fake_edit(monkeypatch)
    media_gen_service._adopted.clear()
    media_gen_service._ADOPTED_TREE.clear()
    gen = _gen("黄昏神社少女")
    e1 = media_gen_service.preview("第一步", op="edit", parent_preview_id=gen["preview_id"])
    e2 = media_gen_service.preview("第二步", op="edit", parent_preview_id=e1["preview_id"])
    e3 = media_gen_service.preview("第三步", op="edit", parent_preview_id=e2["preview_id"])
    media_gen_service.adopt(e2["preview_id"])  # 先采纳中间节点：旁车随采纳删除
    assert not (media_gen_service.preview_dir() / f"{e2['preview_id']}.json").exists()
    e3_mat = media_gen_service.adopt(e3["preview_id"])["material"]
    assert e3_mat["payload"]["meta"]["edit_chain"] == [
        {"op": "generate", "prompt": "黄昏神社少女"},
        {"op": "edit", "instruction": "第一步"},
        {"op": "edit", "instruction": "第二步"},
        {"op": "edit", "instruction": "第三步"},
    ]
    # 血统链仍照 §7.4：父在旁车里是预览 → from_id=虚拟标记 "ai"、单段 edit；会话 id 不进 meta
    assert e3_mat["provenance"] == {"chain": [{"from_id": "ai", "op": "edit"}], "derived_from": []}
    assert "parent_material_id" not in e3_mat["payload"]["meta"]
    # 最常见的形态：生成 → 修图 → 先采纳原图 → 再采纳修图
    gen2 = _gen("赛博朋克城市夜景", color=(2, 3, 4))
    f1 = media_gen_service.preview("去掉左下角文字", op="edit", parent_preview_id=gen2["preview_id"])
    media_gen_service.adopt(gen2["preview_id"])
    f1_mat = media_gen_service.adopt(f1["preview_id"])["material"]
    assert f1_mat["payload"]["meta"]["edit_chain"] == [
        {"op": "generate", "prompt": "赛博朋克城市夜景"},
        {"op": "edit", "instruction": "去掉左下角文字"},
    ]
    # 祖先既不在盘上、也不在进程内缓存（被 GC 且从未采纳）→ 史断在那里，不杜撰
    g1 = media_gen_service.preview("孤儿链", op="edit", parent_preview_id=e1["preview_id"])
    for suffix in (".json", ".png"):
        (media_gen_service.preview_dir() / f"{e1['preview_id']}{suffix}").unlink()
    g1_mat = media_gen_service.adopt(g1["preview_id"])["material"]
    assert g1_mat["payload"]["meta"]["edit_chain"] == [{"op": "edit", "instruction": "孤儿链"}]


def test_adopt_edit_chain_bridges_adopted_ancestor_in_mid_chain(monkeypatch) -> None:
    """评审修正②的深层形态：断点在链的中段（祖先 e1 已采纳，e2/e3 仍在盘上）→ 末节点的史仍完整；
    经已采纳祖先接上的链含省略项时，再追加再截的省略段数照常累计。"""
    _use_fake_edit(monkeypatch)
    media_gen_service._adopted.clear()
    media_gen_service._ADOPTED_TREE.clear()
    gen = _gen("根图")
    gen_step = {"op": "generate", "prompt": "根图"}

    def edit(text: str, parent: dict) -> dict:
        return media_gen_service.preview(text, op="edit", parent_preview_id=parent["preview_id"])

    def step(i: int) -> dict:
        return {"op": "edit", "instruction": f"第 {i} 步"}

    e1 = edit("第一步", gen)
    e2 = edit("第二步", e1)
    e3 = edit("第三步", e2)
    media_gen_service.adopt(e1["preview_id"])  # 中段祖先先采纳
    chain = media_gen_service.adopt(e3["preview_id"])["material"]["payload"]["meta"]["edit_chain"]
    assert chain == [gen_step, {"op": "edit", "instruction": "第一步"},
                     {"op": "edit", "instruction": "第二步"}, {"op": "edit", "instruction": "第三步"}]
    # 长链：gen + 10 步先采纳末节点（截成 头3+省略(5)+尾3），它的一条后代 e10 在采纳前就已修出；
    # 再修两步后采纳 e12 → 省略 5 + 这次略去的 3
    gen2 = _gen("长链根", color=(6, 6, 6))
    node = gen2
    for i in range(10):
        node = edit(f"第 {i} 步", node)
    e10 = edit("第 10 步", node)  # 仍在盘上的后代（父 node 尚未采纳）
    adopted = media_gen_service.adopt(node["preview_id"])["material"]
    assert adopted["payload"]["meta"]["edit_chain"][3] == {"op": "…", "note": "中间 5 步略"}
    e11 = edit("第 11 步", e10)
    e12 = edit("第 12 步", e11)
    chain = media_gen_service.adopt(e12["preview_id"])["material"]["payload"]["meta"]["edit_chain"]
    assert chain[:3] == [{"op": "generate", "prompt": "长链根"}, step(0), step(1)]
    assert chain[3] == {"op": "…", "note": "中间 8 步略"}
    assert chain[-3:] == [step(10), step(11), step(12)]


# ── 闭环收口 C3：C2 评审记录在案的后端加固项（与 article_apply 无关，同属后端）──────────
#
# a  edit_image 的 size=00x00：形状门放行，_ratio_from_size 取 gcd(0,0)=0 再整除 → 500；应 400。
# b  preview_tree 在锁外快照 _live_sidecars() 之后才 _image.stat()：并发采纳/删除时
#    FileNotFoundError → 500；读面须兜底（已采纳按已采纳呈现 / 否则跳过）。
# c  进程内记下的已采纳节点不过 TTL：违背裁决⑤「版本树随预览 24h GC 消失」。
# d  服务层与传输层的接缝没有合测：preview(op=edit) 走到真实 edit_image（FakeOpener）。
# e  Kontext 族档案拿去文生图：官方 schema 没有 image_size，注定被拒的请求不该发出去。
# f  带 values 的修图预览给提示词记 stats.previewed/adopted：§7.3 规定只作溯源。
# 全程零真网：FakeOpener 注入或服务层接缝替身；preview() 的每一处直调都显式带 opener=。


@pytest.mark.parametrize("size", ["00x00", "00x768", "1024x00"])
def test_http_edit_image_zero_side_size_is_400_not_500(server, monkeypatch, size: str) -> None:
    """加固 a：宽或高为 0 的 size 在提交期 400 可读（不出网、不留预览）——00x00 此前是
    ZeroDivisionError → 500；00x768 会约分成无意义的 0:1。"""
    gen = _http_gen(server, monkeypatch)
    code, payload, seen = _post_edit(server, monkeypatch, _png_bytes(), prompt="x",
                                     base=gen["preview_id"], size=size)
    assert code == 400 and payload["ok"] is False, payload
    assert "size" in payload["error"]
    assert not seen  # 形状门在服务层之前：一次都没到 edit_image
    # 给了 aspect_ratio 时 size 不参与约分，同一 size 照常放行（画幅以 aspect_ratio 为准）
    code, out, seen = _post_edit(server, monkeypatch, _png_bytes(), prompt="x",
                                 base=gen["preview_id"], size=size, aspect_ratio="16:9")
    assert code == 200 and out["ok"] is True and seen["aspect_ratio"] == "16:9"


def test_preview_tree_survives_node_deleted_after_snapshot(monkeypatch) -> None:
    """加固 b：快照之后节点文件被删（未采纳）→ 该节点跳过，其余照常，不 500。"""
    ids = _tree_fixture(monkeypatch)
    gen_pid, e1_pid, e2_pid = (ids[k]["preview_id"] for k in ("gen", "e1", "e2"))
    real_live = media_gen_service._live_sidecars

    def _snapshot_then_vanish():
        live = real_live()
        (media_gen_service.preview_dir() / f"{e1_pid}.png").unlink()  # 快照后图被删
        return live

    monkeypatch.setattr(media_gen_service, "_live_sidecars", _snapshot_then_vanish)
    out = media_gen_service.preview_tree(gen_pid)
    assert out["ok"] is True and out["root"] == gen_pid
    assert {n["preview_id"] for n in out["nodes"]} == {gen_pid, e2_pid}  # e1 跳过
    assert all(n["adopted"] is False for n in out["nodes"])


def test_preview_tree_presents_node_adopted_after_snapshot(monkeypatch) -> None:
    """加固 b：快照之后节点被并发采纳（旁车+图随采纳删除、树位置在锁外登记）→ 该节点按
    adopted=true + material_id 呈现，不 500、不丢节点。"""
    ids = _tree_fixture(monkeypatch)
    gen_pid, e1_pid, e2_pid = (ids[k]["preview_id"] for k in ("gen", "e1", "e2"))
    real_live = media_gen_service._live_sidecars
    adopted: dict = {}

    def _snapshot_then_adopt():
        live = real_live()
        adopted.update(media_gen_service.adopt(e1_pid))  # 并发采纳：删文件 + 登记树位置
        return live

    monkeypatch.setattr(media_gen_service, "_live_sidecars", _snapshot_then_adopt)
    out = media_gen_service.preview_tree(e2_pid)
    assert out["ok"] is True and out["root"] == gen_pid
    assert [n["preview_id"] for n in out["nodes"]] == [gen_pid, e1_pid, e2_pid]
    e1_node = out["nodes"][1]
    assert e1_node["adopted"] is True and e1_node["material_id"] == adopted["id"]
    assert e1_node["op"] == "edit" and e1_node["edit_instruction"] == "把背景换成暖色调"
    assert e1_node["parent_preview_id"] == gen_pid
    assert out["nodes"][2]["adopted"] is False


def test_preview_tree_drops_adopted_nodes_after_ttl(monkeypatch) -> None:
    """加固 c（A1.3 解耦 TTL）：未采纳预览按 24h TTL 过期，已采纳节点按 ADOPTED_TREE_TTL_DAYS（30 天）过滤。"""
    ids = _tree_fixture(monkeypatch)
    gen_pid, e1_pid, e2_pid = (ids[k]["preview_id"] for k in ("gen", "e1", "e2"))
    adopted = media_gen_service.adopt(ids["gen"]["preview_id"])
    assert len(media_gen_service.preview_tree(e2_pid)["nodes"]) == 3  # TTL 内：已采纳根照常在树里
    stamp = time.time() - 25 * 3600
    for path in media_gen_service.preview_dir().iterdir():  # 盘上未采纳节点全部过期
        os.utime(path, (stamp, stamp))
    expired_adopted = time.time() - (media_gen_service.ADOPTED_TREE_TTL_DAYS * 86400 + 60)
    media_gen_service._ADOPTED_TREE[gen_pid]["mtime"] = expired_adopted  # 已采纳节点的记时超出 30 天 TTL
    assert media_gen_service.preview_tree(gen_pid) == {"ok": True, "root": gen_pid, "nodes": []}
    assert media_gen_service.preview_tree(e2_pid)["nodes"] == []
    assert media_gen_service.preview_tree(adopted["id"]) == {"ok": True, "root": None, "nodes": []}
    assert gen_pid in media_gen_service._ADOPTED_TREE  # 只过滤读面，登记表不动（回放语义不变）
    assert media_gen_service.adopt(gen_pid)["replayed"] is True


def test_preview_edit_goes_through_real_edit_image_seam(monkeypatch) -> None:
    """加固 d：不替身 _edit_image——preview(op=edit) 一路走到真实 media_gen.edit_image（FakeOpener）。
    覆盖接缝两处：_read_edit_source 给的 image_format 必须是 sniff_format 的 ext（父预览是 jpeg
    → data URL 是 image/jpeg，键名取自 _EDIT_DATA_URL_TYPES）；传输层 result[aspect_ratio] 要
    回到出参与旁车。"""
    monkeypatch.setattr(media_gen_service, "_edit_image", media_gen.edit_image)  # 显式钉真实传输函数
    media_gen_service._adopted.clear()
    media_gen_service._ADOPTED_TREE.clear()
    jpeg_buf = io.BytesIO()
    Image.new("RGB", (12, 9), (8, 8, 8)).save(jpeg_buf, "JPEG")
    jpeg = jpeg_buf.getvalue()
    from musespiral.infra import media_store

    assert media_store.sniff_format(jpeg[:64]) == "jpeg"  # 夹具自证：父预览确实是 jpeg 魔数
    _write_media_profile()  # schnell 档案出图；b64 响应携带 jpeg 字节 → 预览落 <id>.jpeg
    gen = media_gen_service.preview("黄昏神社少女", opener=_ok_opener(jpeg))
    assert (media_gen_service.preview_dir() / f"{gen['preview_id']}.jpeg").is_file()
    _write_media_profile(model=KONTEXT_PRO)  # 换成 Kontext 档案再修图
    op = _sf_ok_opener(_png_bytes(color=(9, 9, 9)))
    out = media_gen_service.preview(
        "把背景换成暖色调", op="edit", parent_preview_id=gen["preview_id"],
        aspect_ratio="16:9", opener=op,
    )
    (post, get) = op.calls
    assert post["url"] == "https://api.siliconflow.cn/v1/images/generations" and get["method"] == "GET"
    body = json.loads(post["body"])
    prefix = "data:image/jpeg;base64,"
    assert body["input_image"].startswith(prefix)  # MIME 键来自 sniff_format 的 ext
    assert base64.b64decode(body["input_image"][len(prefix):]) == jpeg  # 输入=父预览原图字节
    assert body["model"] == KONTEXT_PRO and body["aspect_ratio"] == "16:9"
    assert set(body) <= _KONTEXT_SCHEMA_KEYS
    assert out["aspect_ratio"] == "16:9" and out["op"] == "edit"  # result[aspect_ratio] 回到出参
    assert _sidecar_of(out)["aspect_ratio"] == "16:9"
    assert out["format"] == "png" and (out["width"], out["height"]) == (10, 8)


@pytest.mark.parametrize("model", [KONTEXT_PRO, "FLUX.1-Kontext-max", KONTEXT_DEV])
def test_generate_image_refuses_kontext_profile_before_network(model: str) -> None:
    """加固 e：档案模型是 Kontext 族（修图模型）→ 文生图在出网前可读拒（官方 schema 没有
    image_size，此前把通用像素串发出去、注定被拒）；零网络请求。"""
    _write_media_profile(model=model)
    op = FakeOpener()
    with pytest.raises(MediaGenError) as exc:
        media_gen.generate_image(prompt="x", opener=op)
    assert "修图模型" in str(exc.value) and "文生图请换档案" in str(exc.value)
    assert not op.calls


def test_http_generate_with_kontext_profile_degrades_readably(server, monkeypatch) -> None:
    """加固 e 的 HTTP 面：Kontext 档案文生图 → 200 {ok:false} 可读（既有降级面），不是 500。
    这条经 HTTP 面直调真实 generate_image、无法注入 opener——传输底座换成绊线：守门若回归，
    请求在 _http_json 处被拦下，绝不真的出网。"""
    def _no_network(*_a, **_k):
        raise AssertionError("测试禁止真实出网：Kontext 守门应在 _http_json 之前拒")

    monkeypatch.setattr(media_gen, "_http_json", _no_network)
    _write_media_profile(model=KONTEXT_PRO)
    code, _, raw = _request(server, "POST", "/api/action/generate_image", {"confirm": True, "prompt": "x"})
    assert code == 200
    payload = json.loads(raw)
    assert payload["ok"] is False and "文生图请换档案" in payload["error"]
    assert CANARY not in raw.decode("utf-8")


def test_edit_preview_and_adopt_never_bump_prompt_stats(monkeypatch) -> None:
    """加固 f（§7.3）：带 prompt_id/values 的修图预览，溯源四键照写旁车与素材 meta，但
    stats.previewed / stats.adopted 都不计——prompt_id/values 在修图里只作溯源。"""
    _use_fake_edit(monkeypatch)
    pid = _preview_prompt_record()["id"]
    gen = _gen("黄昏神社少女")
    e1 = media_gen_service.preview(
        "把背景换成暖色调", op="edit", parent_preview_id=gen["preview_id"],
        prompt_id=pid, prompt_version=1, values={"主题": "山影"},
    )
    assert _prompt_stats(pid)["previewed"] == 0  # 此前 +1
    sidecar = _sidecar_of(e1)
    assert sidecar["prompt_id"] == pid and sidecar["values"] == {"主题": "山影"}  # 溯源照写
    adopted = media_gen_service.adopt(e1["preview_id"])["material"]["payload"]["meta"]
    assert adopted["prompt_id"] == pid and adopted["values"] == {"主题": "山影"}
    assert _prompt_stats(pid)["adopted"] == 0 and not _prompt_stats(pid)["last_used_at"]  # 此前 +1
    # 对照：同一记录走文生图仍照常计数（修图不 bump，不等于全不 bump）
    media_gen_service.preview(
        "渲染后", prompt_id=pid, prompt_version=1, values={"主题": "山影"}, opener=_ok_opener(_png_bytes()),
    )
    assert _prompt_stats(pid)["previewed"] == 1


def test_adopted_node_locked_applies_preview_ttl(monkeypatch) -> None:
    """验收加固 ⑩（A1.3 对齐 30d TTL）：`_adopted_node_locked` 取树位置时套用与 preview_tree 的
    remembered 相同的 ADOPTED_TREE_TTL_DAYS（30 天）TTL。"""
    ids = _tree_fixture(monkeypatch)
    gen_pid = ids["gen"]["preview_id"]
    media_gen_service.adopt(gen_pid)
    node = media_gen_service._adopted_node_locked(gen_pid)
    assert node is not None and node["adopted"] is True and node["op"] == "generate"
    media_gen_service._ADOPTED_TREE[gen_pid]["mtime"] = (
        time.time() - media_gen_service.ADOPTED_TREE_TTL_DAYS * 86400 - 1
    )  # 采纳前旁车的 mtime 早于 30d TTL 窗口
    assert media_gen_service._adopted_node_locked(gen_pid) is None

