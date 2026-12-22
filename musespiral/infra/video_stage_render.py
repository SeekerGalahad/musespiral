"""讲解视频 V2：Playwright 声明式 HTML 动效舞台确定性截帧器（Wave 3 · Phase 3B，L0 Infra）。

架构边界：
  - L0 Infrastructure（rank 0）：绝不 import 上层模块（core/services/studio/commands/browser）；
  - 离线红线：拦截所有 `http://` 与 `https://` 请求，仅放行 `file://` 与 `data:`；
  - 确定性时间采样：每张卡仅加载一次 `file://` 舞台 HTML，通过 `window.__msSetStageTime(t)`
    精确冻结 CSS 动效时间轴并逐帧截取 PNG（原子落盘）；
  - 当 Playwright 或 Chromium 不可用时抛出 `PlaywrightUnavailableError`，供上层无痛降级 Pillow。
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any
from uuid import uuid4


class StageRenderError(RuntimeError):
    """HTML 动效舞台渲染失败。"""


class PlaywrightUnavailableError(StageRenderError):
    """本地 Playwright 或 Chromium 不可用，需回退 Pillow 路径。"""


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{uuid4().hex[:8]}.tmp"
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _offline_route(route: Any) -> None:
    """严禁触网：拦截一切 http(s) 请求，仅放行 file:// 与 data:。"""
    url = str(getattr(route.request, "url", "") or "")
    if url.startswith(("http://", "https://")):
        route.abort()
    else:
        route.continue_()


def _import_sync_playwright() -> Any:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        raise PlaywrightUnavailableError(f"Playwright 未安装: {exc}") from exc
    return sync_playwright


def render_stage_batch(
    tasks: list[dict[str, Any]],
    *,
    size: tuple[int, int],
    cancel_event: threading.Event | None = None,
) -> dict[str, dict[str, Any]]:
    """批量渲染多张 HTML 动效舞台卡片的关键帧 PNG。

    参数 `tasks` 每项包含：
      - `slide_id`: str
      - `html_path`: Path（已落盘的舞台 HTML）
      - `timestamps`: list[float]（待采样时刻秒数，最后一项通常为稳态末帧）
      - `out_paths`: list[Path]（与 timestamps 一一对应的输出 PNG 路径）

    返回 `{slide_id: {"overflow": bool, "frames": [Path, ...]}}`。
    """
    if not tasks:
        return {}
    sync_playwright = _import_sync_playwright()
    w, h = int(size[0]), int(size[1])
    results: dict[str, dict[str, Any]] = {}

    try:
        pw = sync_playwright().start()
    except Exception as exc:
        raise PlaywrightUnavailableError(f"Playwright 启动失败: {exc}") from exc

    try:
        try:
            browser = pw.chromium.launch(headless=True)
        except Exception as exc:
            raise PlaywrightUnavailableError(f"Chromium 不可用: {exc}") from exc

        try:
            context = browser.new_context(viewport={"width": w, "height": h})
            try:
                page = context.new_page()
                page.route("**/*", _offline_route)

                for item in tasks:
                    if cancel_event is not None and cancel_event.is_set():
                        raise StageRenderError("视频渲染已取消")
                    slide_id = str(item["slide_id"])
                    html_path = Path(item["html_path"])
                    timestamps: list[float] = list(item["timestamps"])
                    out_paths: list[Path] = [Path(p) for p in item["out_paths"]]
                    if len(timestamps) != len(out_paths):
                        raise StageRenderError(f"{slide_id}: timestamps 与 out_paths 长度不一致")

                    page.goto(html_path.resolve().as_uri())
                    stage = page.locator(".ms-stage").first
                    written: list[Path] = []
                    for t_sec, out_p in zip(timestamps, out_paths):
                        if cancel_event is not None and cancel_event.is_set():
                            raise StageRenderError("视频渲染已取消")
                        page.evaluate(
                            "(t) => { if (window.__msSetStageTime) window.__msSetStageTime(t); }",
                            float(t_sec),
                        )
                        png_bytes = stage.screenshot(type="png")
                        _atomic_write(out_p, png_bytes)
                        written.append(out_p)

                    overflow = bool(
                        stage.evaluate(
                            """(node) => {
                                const body = node.querySelector('.ms-body');
                                return body ? (body.scrollHeight > body.clientHeight + 2) : false;
                            }"""
                        )
                    )
                    results[slide_id] = {"overflow": overflow, "frames": written}
            finally:
                context.close()
        finally:
            browser.close()
    except PlaywrightUnavailableError:
        raise
    except StageRenderError:
        raise
    except Exception as exc:
        raise StageRenderError(f"HTML 动效舞台截帧失败: {exc}") from exc
    finally:
        pw.stop()

    return results


__all__ = [
    "PlaywrightUnavailableError",
    "StageRenderError",
    "render_stage_batch",
]
