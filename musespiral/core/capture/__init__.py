"""碎片捕获领域层（Wave E E-S0，L2 纯，2026-12-10）。

设计正典=《musespiral-WaveE-移动端传书与碎片捕获-详细设计-2026-12-10》§3.1
L2。`model` 模块是纯函数层——分类（spark/link/clip/video）、分享文案 URL
抽取、视频 URL 规范化与素材组行；零 I/O、零网络、零三方依赖（文件读写与
落库归 services/capture_service.py）。与 core/localbook 同一条纯度纪律。
"""
from __future__ import annotations

from .model import (
    CAPTURE_KINDS,
    CAPTURE_SOURCE_ID,
    CAPTURE_STATUS_INBOX,
    CAPTURE_SUB_TYPE_CLIP,
    CAPTURE_SUB_TYPE_SPARK,
    CaptureError,
    build_capture_material,
    classify_kind,
    extract_first_url,
    is_video_url,
    normalize_capture_payload,
    normalize_video_url,
    video_platform,
    video_uri,
)

__all__ = [
    "CAPTURE_KINDS",
    "CAPTURE_SOURCE_ID",
    "CAPTURE_STATUS_INBOX",
    "CAPTURE_SUB_TYPE_CLIP",
    "CAPTURE_SUB_TYPE_SPARK",
    "CaptureError",
    "build_capture_material",
    "classify_kind",
    "extract_first_url",
    "is_video_url",
    "normalize_capture_payload",
    "normalize_video_url",
    "video_platform",
    "video_uri",
]
