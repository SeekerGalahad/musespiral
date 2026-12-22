"""v1.1 真机 E2E（Mira Round 1）阻断/高/中缺陷回归测试套件（D-02/D-03/D-04/D-05/D-06/D-07）。"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from musespiral.infra import video_encode
from musespiral.services import feedback_loop_service, media_gen_service, style_dna_service
from musespiral.studio import media_actions
from musespiral.studio.ai_payload import compute_usage_summary
from musespiral.studio.security import _StudioContext


def test_d05_distill_actions_ai_template_no_keyerror(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """D-05 回归：distill_actions(use_ai=True) 走真实 DISTILL_PROMPT_TEMPLATE.format 不抛 KeyError。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    captured: list[str] = []

    def fake_chat(messages: list[dict[str, str]], **kwargs: Any) -> str:
        captured.append(messages[0]["content"])
        return (
            '{"writing_constraints":[{"rule_text":"每篇评测必须含实测耗时与 Token 成本对比表",'
            '"category":"emphasize","evidence_quotes":["想要实测耗时"],"confidence":0.92}],'
            '"next_topics":[{"title":"本地大模型推理成本对比","angle":"实测数据","target_audience":"开发者"}]}'
        )

    res = feedback_loop_service.distill_actions(
        raw_text="文章不错，但希望能附上实测耗时和 Token 成本对比表。\n能不能出一期《本地大模型推理成本对比》？",
        use_ai=True,
        chat_fn=fake_chat,
    )
    assert res["ok"] is True
    assert res["mode"] == "ai"
    assert len(captured) == 1
    assert '{"writing_constraints": [...], "next_topics": [...]}' in captured[0]
    assert len(res["writing_constraints"]) == 1
    assert len(res["next_topics"]) == 1


@pytest.mark.skipif(not video_encode.find_binary("ffmpeg"), reason="需要本机 ffmpeg")
def test_d07_fade_transition_frames_not_black(tmp_path: Path):
    """D-07 回归：多卡 fade 转场中段帧亮度正常（绝不被后续 fade=in 压黑为 YAVG=16）。"""
    from PIL import Image

    frames: list[tuple[Path, float]] = []
    # 3 张高亮度浅暖纸色帧（每张 2.0s，总长 6.0s，边界在 2.0s 与 4.0s）
    colors = [(245, 240, 230), (235, 245, 235), (235, 240, 250)]
    for i, rgb in enumerate(colors):
        fp = tmp_path / f"s{i + 1:02d}.png"
        Image.new("RGB", (320, 180), rgb).save(fp)
        frames.append((fp, 2.0))

    audio = tmp_path / "voice.mp3"
    video_encode.generate_silence_mp3(6.0, audio)
    out_mp4 = tmp_path / "out_fade.mp4"

    probe = video_encode.encode_video(
        frames,
        audio,
        out_mp4,
        fps=15,
        transition="fade",
        transition_sec=0.35,
        slide_boundaries_s=[2.0, 4.0],
    )
    assert probe["transition"] == "fade"
    assert abs(probe["video_duration_s"] - probe["audio_duration_s"]) <= 0.2

    # 抽检第 1/2/3 张卡中段（t=1.0s, 3.0s, 5.0s）画面平均亮度，必须远高于黑屏（Y=16）
    ffmpeg = video_encode.find_binary("ffmpeg")
    assert ffmpeg is not None
    for idx, ts in enumerate((1.0, 3.0, 5.0), start=1):
        snap = tmp_path / f"snap_{idx}.png"
        proc = subprocess.run(
            [ffmpeg, "-y", "-ss", str(ts), "-i", str(out_mp4), "-frames:v", "1", str(snap)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0 and snap.is_file(), proc.stderr
        img = Image.open(snap).convert("L")
        mean_luma = sum(img.getdata()) / (img.width * img.height)
        assert mean_luma > 180.0, f"t={ts}s 帧被压黑：mean_luma={mean_luma:.1f}"


def test_d03_d04_book_yaml_bind_and_imagegen_consumes_style_dna(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """D-04 + D-03 回归：书稿绑定读写 book.yaml，且 _action_generate_image 自动消费书稿 Style DNA。"""
    from PIL import Image
    import io

    home = tmp_path / "home"
    root = tmp_path / "ws"
    book_dir = root / "ember-chronicle.book"
    book_dir.mkdir(parents=True, exist_ok=True)
    (book_dir / "book.yaml").write_text(
        yaml.safe_dump({"slug": "ember-chronicle", "title": "余烬编年史"}, allow_unicode=True),
        encoding="utf-8",
    )
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))

    style_dna_service.save_style_dna(
        {
            "id": "dna_e2e_ember",
            "name": "余烬水墨风",
            "scope": "book",
            "brand_kit_id": "default_warm_paper",
            "visual_lock": {
                "style_prompt_prefix": "amber ink wash concept art",
                "negative_prompt": "neon, watermark",
                "seed": 4242,
            },
        },
        home_dir=home,
    )

    bound = style_dna_service.bind_style_dna("dna_e2e_ember", book_dir=book_dir, home_dir=home)
    assert bound["ok"] is True
    assert bound["style_dna_id"] == "dna_e2e_ember"
    saved_yaml = yaml.safe_load((book_dir / "book.yaml").read_text(encoding="utf-8"))
    assert saved_yaml["style_dna_id"] == "dna_e2e_ember"

    resolved = style_dna_service.resolve_style_dna_for_book(book_dir, home_dir=home)
    assert resolved is not None and resolved["id"] == "dna_e2e_ember"

    # 模拟 _generate_image 返回真实 PNG 字节，验证 _action_generate_image 经 book_slug 自动消费 DNA
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (200, 120, 60)).save(buf, format="PNG")
    fake_png = buf.getvalue()
    seen_prompts: list[str] = []

    def fake_gen(**kwargs: Any) -> dict[str, Any]:
        seen_prompts.append(str(kwargs.get("prompt") or ""))
        return {"data": fake_png, "provider": "mock", "model": "mock-img", "size": "768x1024"}

    monkeypatch.setattr(media_gen_service, "_generate_image", fake_gen)
    ctx = _StudioContext(root=root)
    out = media_actions._action_generate_image(
        ctx,
        {"prompt": "主角半身立绘", "size": "768x1024", "book_slug": "ember-chronicle"},
    )
    assert out["ok"] is True
    assert out["style_dna_id"] == "dna_e2e_ember"
    assert out["lock_mode"] == "prompt_fallback"
    assert out["seed"] == 4242
    assert "amber ink wash concept art" in seen_prompts[0]


def test_d02_usage_summary_contract_shape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """D-02 回归：compute_usage_summary 返回结构（totals + by_task 列表）稳定可核对。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    res = compute_usage_summary("today")
    assert res["ok"] is True
    assert isinstance(res["totals"], dict)
    for k in ("calls", "hits", "cache_hit_rate", "tokens_in", "tokens_out"):
        assert k in res["totals"]
    assert isinstance(res["by_task"], list)
