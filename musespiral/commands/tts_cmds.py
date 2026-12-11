"""TTS 朗读命令（G-T5）。无子命令时仍把文章读成 MP3；import / status 是退路。

  musespiral tts <article> [--voice ...] [--rate ...]
  musespiral tts import <article> --audio <mp3> [--srt <srt>]
  musespiral tts status
"""
from __future__ import annotations

import sys

import click

from ..core.tts.voice import DEFAULT_RATE, DEFAULT_VOICE, VOICE_NAMES, voice_labels


class _TtsGroup(click.Group):
    """第一个词不是子命令时，按原来的 `tts ARTICLE` 处理。"""

    def parse_args(self, ctx, args):  # noqa: ANN001
        if args and args not in (["--help"], ["-h"]):
            if not any(item in self.commands for item in args if not str(item).startswith("-")):
                args = ["speak", *args]
        return super().parse_args(ctx, args)


def _fail(exc: BaseException) -> None:
    click.echo(f"❌ {exc}", err=True)
    sys.exit(1)


@click.group("tts", cls=_TtsGroup, invoke_without_command=True)
@click.pass_context
def tts(ctx: click.Context) -> None:
    """把文章正文朗读成 MP3（<stem>.mp3 落文章目录，零 API key）。"""
    if ctx.invoked_subcommand is not None:
        return
    click.echo(ctx.get_help())
    sys.exit(2)


@tts.command("speak", hidden=True)
@click.argument("article", type=click.Path(exists=True, dir_okay=False))
@click.option("--voice", type=click.Choice(VOICE_NAMES), default=DEFAULT_VOICE, show_default=True,
              help="朗读声音（中文声音白名单，见 musespiral tts --help 下方说明）")
@click.option("--rate", default=DEFAULT_RATE, show_default=True,
              help="语速（如 +10% 加速校对 / -10% 慢速听细节；绝对值 ≤100%）")
def speak(article: str, voice: str, rate: str) -> None:
    """把文章正文朗读成 MP3（<stem>.mp3 落文章目录，零 API key）。"""
    from ..services.tts_service import (
        TTSServiceError,
        TTSSynthesisError,
        TTSUnavailableError,
        synthesize_article,
    )

    try:
        result = synthesize_article(article, voice, rate)
    except (TTSServiceError, TTSUnavailableError, TTSSynthesisError) as err:
        _fail(err)
    click.echo(
        f"✅ 朗读已生成: {result['output']}"
        f"（{result['chars']} 字 / {result['bytes']} 字节 / {result['voice']} {result['rate']}）"
    )


@tts.command("import")
@click.argument("article", type=click.Path(exists=True, dir_okay=False))
@click.option("--audio", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--srt", "srt_path", default=None, type=click.Path(exists=True, dir_okay=False))
def import_audio(article: str, audio: str, srt_path: str | None) -> None:
    """把本地 MP3 挂到文章旁。可选 SRT 一并落盘。不出网。"""
    from ..services.publish.tts_provider_service import import_external_audio
    from ..services.tts_service import TTSServiceError

    try:
        result = import_external_audio(article, audio, srt_path)
    except TTSServiceError as err:
        _fail(err)
    click.echo(f"✅ 已挂接: {result['output']}（{result['bytes']} 字节 / {result['cues']} 条字幕）")


@tts.command("status")
def tts_status() -> None:
    """查看 tts.json 是否存在，以及退路顺序。不发请求。"""
    from ..services.publish.tts_provider_service import config_path, load_tts_config
    from ..services.tts_service import TTSServiceError

    path = config_path()
    try:
        cfg = load_tts_config()
    except TTSServiceError as err:
        _fail(err)
    click.echo(
        f"配置 {path} | 存在 {path.is_file()} | 顺序 {','.join(cfg.fallback_order)}"
    )


tts.epilog = "声音: " + " / ".join(f"{name}（{label}）" for name, label in voice_labels().items())
