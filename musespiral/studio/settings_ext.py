"""设置面 2.0 扩展（Studio 2.0 Phase 1 正典 §2.3/§2.4）——读面增量 + 三个原子写动作。

拆分缘由：`settings.py` 承载第十八期 F46/F47 的既有两域读写（239 行），本批增量
就地追加会突破单文件行数门，故同级拆出本模块（正典 §4.1 L4 行）。

本模块只做 Studio 2.0 的增量面：
  - 读面：`ai.routing_groups`（四场景分组）、chat 档案的 `is_local` 标注、
    顶层 `tts` / `embedding` / `mcp_snippet`；
  - 写面：`set_routes_batch` / `save_media_profile` / `set_media_default`
    （复用 `POST /api/settings/ai` 的 action 判别与全局 confirm 闸门，零新增 POST）。

纪律：
  - **零出网**：`embedding` 段只读 `infra/embedding` 的静态常量与环境覆写，
    绝不调用 `embed_available` / `embed_diagnose`——那两个会同步探测本机端口，
    打开设置页不该触发任何网络请求；
  - **key write-only**：media 档案空 `api_key` = 保留旧值，响应只回 `has_key`
    布尔，全程零明文（与 chat 域 `_save_profile` 同口径）。
"""
from __future__ import annotations

from typing import Any

from ..core.ai.routing_groups import group_tasks_for_ui
from ..infra.ai import profiles as ai_profiles
from ..infra.ai.profiles import ROUTES_BATCH_MAX
from .security import _HttpError, _http_400_on

# 档案名上限（与 chat 域 settings._PROFILE_NAME_MAX 同值；JSON 键防误贴长串）
_PROFILE_NAME_MAX = 64

_MCP_SNIPPET: dict[str, Any] = {
    "command": "musespiral",
    "args_readonly": ["mcp", "serve", "--read-only"],
    "args_candidates": ["mcp", "serve", "--allow-candidates"],
}


def _need_str(data: dict[str, Any], key: str) -> str:
    """动作必填字符串字段（缺失/非字符串/空白 → 400）。"""
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _HttpError(400, f"缺少必填字段 {key}（非空字符串）")
    return value.strip()


# ---- 读面增量 ----


def routing_groups_payload(state: dict[str, Any]) -> list[dict[str, Any]]:
    """`ai.routing_groups`：四场景分组（并集恒等于 TASKS，见 core/ai 单测）。"""
    return group_tasks_for_ui(
        state.get("tasks") or [],
        state.get("routing") or {},
        state.get("default"),
    )


def settings_extra_payload() -> dict[str, Any]:
    """顶层三个只读增量段（tts / embedding / mcp_snippet）——纯静态配置读。"""
    from ..core.tts import VOICES  # 函数体内导入：domain 层按需拉入
    from ..infra import embedding

    return {
        "tts": {
            "engine": "edge_tts",
            "voices_count": len(VOICES),
            "local_endpoint": None,
        },
        # 只读 host/model 与环境覆写（_host/_model 是 env 覆写的单一事实源）；
        # install_hint 是常量引导文案——**不做任何探测**（§2.3 明确要求）
        "embedding": {
            "host": embedding._host(),
            "model": embedding._model(),
            "install_hint": embedding.INSTALL_HINT,
        },
        "mcp_snippet": dict(_MCP_SNIPPET),
    }


# ---- 写面增量（三个原子动作）----


def handle_ai_ext_action(data: dict[str, Any], action: str | None) -> dict[str, Any] | None:
    """扩展动作分派；非本模块动作返回 None（调用方继续既有判别链）。"""
    if action == "set_routes_batch":
        return _set_routes_batch(data)
    if action == "save_media_profile":
        return _save_media_profile(data)
    if action == "set_media_default":
        return _set_media_default(data)
    return None


def _set_routes_batch(data: dict[str, Any]) -> dict[str, Any]:
    """批量改任务路由：全量校验（infra 层单点）→ 单次原子落盘，失败零变更。"""
    routes = data.get("routes")
    if not isinstance(routes, dict):
        raise _HttpError(400, "routes 必须是非空对象 {task: profile}")
    if not routes:
        raise _HttpError(400, "routes 不能为空（批量路由至少 1 项）")
    if len(routes) > ROUTES_BATCH_MAX:
        raise _HttpError(
            400, f"routes 超过上限 {ROUTES_BATCH_MAX} 项（实为 {len(routes)}）"
        )
    with _http_400_on(ai_profiles.AIError):
        merged = ai_profiles.set_routes_batch(routes)
    return {"ok": True, "routing": merged, "updated": len(routes)}


def _save_media_profile(data: dict[str, Any]) -> dict[str, Any]:
    """写 media 档案（独立 media_profiles 命名空间，绝不混入 chat TASKS）。

    `api_key` 为空串/缺省 = 保留既有密钥（write-only）；响应只回 has_key 布尔。
    """
    name = _need_str(data, "name")
    if len(name) > _PROFILE_NAME_MAX:
        raise _HttpError(400, f"档案名过长（≤{_PROFILE_NAME_MAX} 字符）")
    base_url = _need_str(data, "base_url")
    model = _need_str(data, "model")
    api_key_raw = data.get("api_key")
    if api_key_raw is not None and not isinstance(api_key_raw, str):
        raise _HttpError(400, "api_key 必须是字符串（空串=保留旧值）")
    set_default_raw = data.get("set_default", False)
    if not isinstance(set_default_raw, bool):
        raise _HttpError(400, "set_default 必须是布尔（缺省 false）")
    existing = ai_profiles.load_media_profile(name)
    api_key = api_key_raw if api_key_raw else str(existing.get("api_key") or "")
    ai_profiles.save_media_profile(
        name, base_url, api_key, model, set_default=set_default_raw
    )
    return {"ok": True, "name": name, "has_key": bool(api_key)}


def _set_media_default(data: dict[str, Any]) -> dict[str, Any]:
    """切换生效 media 档案（不存在 → 400 可读列出可用档案）。"""
    name = _need_str(data, "name")
    with _http_400_on(ai_profiles.AIError):
        ai_profiles.set_media_default(name)
    return {"ok": True, "default": name}
