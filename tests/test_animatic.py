"""动态分镜预览（animatic）端点与具名锚（Tier C C5/F3，TierC-03 §2.4，契约 §3.31）。

具名锚（`jobs/store.py::KINDS` 的 `fiction_animatic` 条目）：两条新端点
（`GET /api/book/derive/file` 关键帧字节流、`POST /api/book/storyboard/animatic`
动态分镜预览）在路由/动作注册面，且能力清单同步声明。全部为静态注册面断言——
零出网、零计费、不触发任何 LLM / 图像 / edge-tts 出口。
"""
from __future__ import annotations


def test_animatic_job_kind_registered() -> None:
    """具名锚：job kind `fiction_animatic` 入 KINDS（34→35；其后拆书 35→36，计数随扩键同步）。"""
    from musespiral.jobs.store import KINDS

    assert "fiction_animatic" in KINDS
    assert len(KINDS) == 40  # D1-M1 +voice_distill；P1-2 +material_enrich


def test_derive_file_get_route_registered() -> None:
    """`GET /api/book/derive/file` 入 GET 路由集（77→78）。"""
    from musespiral.studio.routing import _GET_ROUTES

    assert "/api/book/derive/file" in _GET_ROUTES


def test_storyboard_animatic_post_route_registered() -> None:
    """`POST /api/book/storyboard/animatic` 入 derive_actions.ROUTES 并被 actions 合并（142→143）。"""
    from musespiral.studio.actions import _ACTION_ROUTES
    from musespiral.studio.derive_actions import ROUTES

    assert "/api/book/storyboard/animatic" in ROUTES
    assert (
        _ACTION_ROUTES["/api/book/storyboard/animatic"]
        is ROUTES["/api/book/storyboard/animatic"]
    )


def test_capabilities_declare_animatic_surface() -> None:
    """`core/fiction/capabilities.py::CAPABILITIES` 声明两读/写/一 job。"""
    from musespiral.core.fiction.capabilities import CAPABILITIES

    assert "/api/book/derive/file" in CAPABILITIES["routes_get"]
    assert "/api/book/storyboard/animatic" in CAPABILITIES["routes_post"]
    assert "fiction_animatic" in CAPABILITIES["jobs"]
