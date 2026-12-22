# Phase 5C-1 设计文档：Top-3 巨石核心文件模块化拆分（ENG-02）

> **对应台账**：`docs/PROJECT_HEALTH_AND_NEXT_ROADMAP.md` · `ENG-02`（Phase 5C 第一阶段）  
> **基线提交**：`master @ 3a2d9ecbc`（Phase 5B 已本地提交并全绿验收）  
> **核心原则**：**纯结构重构、零行为变更、零契约漂移、100% 向后兼容**（所有既有对外符号与单测 monkeypatch 入口保持原位，所有新增子模块严格 `<= 400` 行）。

## 一、硬性红线与门禁

1. **契约零变动**：`CONTRACT_GET_EXACT=97`、`CONTRACT_POST_EXACT=168`、`KINDS=42`、`TASKS=51`、`MCP_TOOLS=24` 全部不变。
2. **前端包体预算不回退**：`dist/app.js` gzip `<= 11,878 B`、`book_desk` chunk gzip `<= 24,576 B`、`core.js` `90,964 B`（+0）、`core.css` `40,167 B`（+0）。
3. **四层 AST 依赖单向守卫**：所有新建后端子模块均位于 `musespiral/services/`（或 `musespiral/services/fiction/`），遵循既定分层单向依赖，不引入循环初始化问题。
4. **Monkeypatch 兼容原则**：原门面文件（`media_gen_service.py`、`deconstruct_service.py`）保留全局可变状态、锁、常量与测试常 patch 的钩子（如 `_generate_image`、`_edit_image`、`_ADOPT_LOCK`、`_ADOPTED_TREE`、`_ACTIVE`、`localbook_service`、`_now_iso`、`REDUCE_TIMEOUT_SECONDS`），子模块在调用期通过门面模块读取，确保零既有单测被破坏。

## 二、三个切片的拆分蓝图

### Slice 1：`musespiral/services/media_gen_service.py`（1,404 行 → 门面 + 3 子模块）

| 目标文件 | 预估行数 | 职责边界 |
| :--- | :--- | :--- |
| `musespiral/services/media_gen_io.py` | ~260 | 预览目录与过期 GC、SSE 事件发布、修图参数校验/源图读取、sidecar 读写、PNG 文本块注入、健康探针 `verify`/`read_health` |
| `musespiral/services/media_gen_tree.py` | ~330 | 采用树索引持久化、损坏隔离、节点归一化/序列化、缓存加载与落盘、`reset_tree_cache`、`_tree_position`、`_remember_tree_node`、`preview_tree` |
| `musespiral/services/media_gen_adopt.py` | ~340 | `adopt`、` _resolve_collection`、`_adopt_side_effects`、`_adopt_once`、`_bump_prompt_stat`、`_drop_preview_files`、`_edit_history` |
| `musespiral/services/media_gen_service.py` | ~340 | 常量/锁/在途取消表、`_call_with_cancel_handle`、`cancel_inflight`、`preview`（核心生图/修图入口）及全部历史公开/测试符号重导出 |

### Slice 2：`musespiral/services/fiction/deconstruct_service.py`（2,511 行 → 门面 + 6 子模块）

| 目标文件 | 预估行数 | 职责边界 |
| :--- | :--- | :--- |
| `musespiral/services/fiction/deconstruct_io.py` | ~130 | 异常类、目录/路径约定、YAML/JSON 读写、manifest/计数/哈希辅助 |
| `musespiral/services/fiction/deconstruct_source.py` | ~270 | 书源识别 `_source_of`、本地/引擎元数据与抽样估算、章节范围解析 |
| `musespiral/services/fiction/deconstruct_plan.py` | ~310 | 漏斗书源描述、缓存计数、成本预估 `_estimate_cost_plan`、规划入口 `plan` |
| `musespiral/services/fiction/deconstruct_chapters.py` | ~330 | 单章 LLM 节拍抽取、证据跨度、节拍行构造、`_run_chapter`、`summarize` |
| `musespiral/services/fiction/deconstruct_funnel_helpers.py` | ~260 | 漏斗阶段进度/取消/摘要辅助、Arc 卡片格式化、Reduce 提示词构建与表提取 |
| `musespiral/services/fiction/deconstruct_funnel.py` | ~380 | 三阶段漏斗执行（Map / Arc / Reduce 拆分函数）与 `_run_funnel` 总编排 |
| `musespiral/services/fiction/deconstruct_templates.py` | ~300 | 模板保存/加载/丢弃、运行总览 `overview`、运行详情 `run_detail`、索引回写 |
| `musespiral/services/fiction/deconstruct_service.py` | ~290 | 常量/活跃运行表 `_ACTIVE`、`_now_iso`、`run_now`、`submit_run` 及全量符号重导出 |

### Slice 3：`frontend/src/views/book_desk.ts`（2,440 行 → 协调器 + 5 子模块）

| 目标文件 | 预估行数 | 职责边界 |
| :--- | :--- | :--- |
| `frontend/src/views/book_desk_types.ts` | ~190 | 全部导出类型/路由序列化/纯函数（`parseBookRoute`、`statusLabel`、`fmtInt`、`fenceLineWithPov` 等）与 `BookDeskCtx` 上下文契约 |
| `frontend/src/views/book_desk_conflict.ts` | ~160 | 409 磁盘冲突对话框 `openConflictDialog` 与草稿恢复横幅 `offerDraftRestore` |
| `frontend/src/views/book_desk_f2.ts` | ~380 | F2 右栏三页签加载、POV 审计（规则 + LLM）、定稿/重开、提案采纳/丢弃、伏笔与实体卡 CRUD |
| `frontend/src/views/book_desk_beats.ts` | ~390 | F1 场景条/节拍渲染、上下文预览、节拍生成、扩写/取消、候选稿采纳/丢弃、模板选择器 |
| `frontend/src/views/book_desk_sse.ts` | ~140 | `book_desk` 统一 SSE 事件订阅与销毁清理 |
| `frontend/src/views/book_desk.ts` | ~650 | `mountBookDesk` 骨架、状态持有、CM6 编辑器挂载、串行保存管线、目录树操作与子模块装配，保持 100% 导出兼容 |

## 三、验收清单

- Slice 1：`pytest tests/test_media_gen.py tests/test_media_gen_a1.py tests/test_brand_kit.py tests/test_media_prompt_service.py tests/test_media_prompt_http.py tests/test_materials_model.py` 全绿。
- Slice 2：`pytest tests/test_deconstruct_api.py tests/test_mcp_deconstruct.py tests/test_story_bible_api.py tests/test_story_bible_incremental.py tests/test_story_bible_remediation.py tests/test_story_bible_synthesize.py tests/test_wave_b1_backend.py tests/test_localbook_upload.py` 全绿。
- Slice 3：`npx tsc --noEmit` 0 错误、`npx vitest run` 全绿、`npm run build` + `build_ui.py` 成功且 `book_desk` / `dist/app.js` gzip 预算达标。
- 全局门禁：`test_architecture.py`、`test_route_manifest.py`、`test_dialect_gate.py`、`test_anchor_budget.py` 全绿；所有新建文件 `<= 400` 行。
