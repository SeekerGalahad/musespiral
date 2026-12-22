"""第一方小说能力包 · 能力清单（总控 D1 / 00 §2.1）。

冻结的 Python 常量，与 `KINDS` / `TASKS` 同一形态：小说能力包
（`core/fiction` + `services/fiction` + 两个 actions 模块 + MCP 工具）向
平台注册的一切，集中在这一个映射里。机器门：清单与实际集合**逐项相等**
（测试 = `tests/test_mcp_fiction.py::test_capabilities_registry_matches_reality`）。

口径说明：`/api/book/info|toc|original|chapter|search` 五条虽带 `/api/book`
前缀，但属书源域（R0/R3 批，先于 Tier C 落地），**不在本包清单内**——
机器门按「Tier C 书稿域的具名集合」对拍，而不是按前缀盲取。
"""
from __future__ import annotations

CAPABILITIES: dict[str, object] = {
    "view": "book",
    "routes_get": [
        # C0（01 §0.5）
        "/api/books",
        "/api/book",
        "/api/book/node",
        "/api/book/snapshots",
        # C2（02 §0.4）
        "/api/book/codex",
        "/api/book/context",
        # C3（01 §四）
        "/api/book/beats",
        # C4（02 §0.4 / 01 §2.5）
        "/api/book/hooks",
        "/api/book/patches",
        "/api/book/pov/audit",
        "/api/book/reopen/impact",
        # C5（03 §0.4）
        "/api/book/derive",
        # F3（04 §十四偏离 #9）
        "/api/book/derive/file",
    ],
    "routes_post": [
        # C0
        "/api/book/create",
        "/api/book/update",
        "/api/book/import",
        "/api/book/node/create",
        "/api/book/node/update",
        "/api/book/node/move",
        "/api/book/node/delete",
        "/api/book/node/save",
        "/api/book/node/apply",
        "/api/book/snapshot/create",
        "/api/book/snapshot/restore",
        # C1
        "/api/book/compile",
        # C3
        "/api/book/beats/save",
        "/api/book/beats/generate",
        "/api/book/expand",
        "/api/book/expand/discard",
        # C2
        "/api/book/codex/save",
        "/api/book/codex/delete",
        # C4（02 §0.4 / 01 §2.5）
        "/api/book/patch/adopt",
        "/api/book/patch/discard",
        "/api/book/hooks/save",
        "/api/book/pov/audit_llm",
        "/api/book/finalize",
        "/api/book/reopen",
        # C5（03 §0.4）
        "/api/book/storyboard/build",
        "/api/book/storyboard/save",
        "/api/book/storyboard/render",
        "/api/book/storyboard/approve",
        # F3（04 §十四偏离 #10）
        "/api/book/storyboard/animatic",
        "/api/book/audiobook/speakers",
        "/api/book/audiobook/script/save",
        "/api/book/audiobook/cast",
        "/api/book/audiobook/render",
    ],
    "jobs": [
        "book_export_txt",   # Wave A（2026-12-07）：网络书整本导出 UTF-8 TXT
        "book_import",       # C0
        "book_compile",      # C1
        "fiction_beats",     # C3
        "fiction_expand",    # C3
        "fiction_extract",   # C4（finalize 第④步入队）
        "fiction_pov_audit", # C4（POV 审计 LLM 二遍）
        "fiction_storyboard",  # C5（拆镜）
        "fiction_keyframe",    # C5（关键帧生成）
        "fiction_speaker",     # C5（台词归属）
        "fiction_audiobook",   # C5（有声书合成）
        "fiction_animatic",    # F3（动态分镜预览）
        "fiction_deconstruct",  # 拆书实验室（2026-12-06，契约 §3.32；路由在 /api/deconstruct，
                                # 不属书稿域路径面，但 kind 前缀 fiction_ 属本包对拍口径）
        "fiction_story_bible",  # SB-M0 百万级长篇逆向设定集（2026-12-12，设计 §5.1）
    ],
    "tasks": [
        "fiction_beats",
        "fiction_expand",
        "fiction_extract",
        "fiction_pov_audit",
        "fiction_storyboard",  # C5（拆镜）
        "fiction_speaker",     # C5（台词归属 LLM 第③层）
        "fiction_deconstruct_map",     # 拆书漏斗第 1 级（2026-12-07）
        "fiction_deconstruct_arc",     # 拆书漏斗第 2 级
        "fiction_deconstruct_reduce",  # 拆书漏斗第 3 级
    ],
    "mcp_tools": [
        "book_list",
        "book_tree",
        "book_read_node",
        "book_context",
        "codex_query",
        "hooks_list",
    ],
    "events": [
        # 00 §3.7；C5 补 keyframe_ready / audiobook_progress（随衍生面落位）
        "book.node_locked",
        "book.node_reopened",
        "fiction.candidate_ready",
        "fiction.patch_applied",
        "fiction.keyframe_ready",       # C5（每镜关键帧落预览区）
        "fiction.audiobook_progress",   # C5（每章合成完成）
    ],
}

__all__ = ["CAPABILITIES"]
