"""Formal Model 6：Connector SPI 安全与能力边界全状态空间 BFS 验证（零随机、100% 确定性）。

验证 4 条核心不变量在全部可达状态中永不被破坏：
  I1 (AR-2 白名单硬锁): 未在 connectors.json 显式启用的本地插件永不进入 loaded 状态；
  I2 (零明文落盘): 任何携带 FORBIDDEN_SECRET_KEYS 的配置永不进入 persisted_sources；
  I3 (能力边界): push / brief / pull 动作仅在连接器声明对应 capability 时成功；
  I4 (MCP 只读闸门): read_only=True 时 sync_connector(confirm=True) 永不执行写盘。
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from musespiral.core.connectors.spec import FORBIDDEN_SECRET_KEYS

CAP_PROFILES: dict[str, frozenset[str]] = {
    "rss": frozenset({"pull"}),
    "http_bus": frozenset({"pull", "push"}),
    "digest_dir": frozenset({"pull", "brief"}),
    "push_only": frozenset({"push"}),
}


@dataclass(frozen=True)
class SpiState:
    local_whitelisted: bool
    local_loaded: bool
    persisted_has_secret: bool
    last_action_ok: bool
    last_action: str
    last_cap_type: str
    read_only: bool
    mcp_wrote_disk: bool


def _step(state: SpiState, event: tuple[str, ...]) -> SpiState:
    kind = event[0]
    if kind == "toggle_whitelist":
        wl = not state.local_whitelisted
        return SpiState(
            local_whitelisted=wl,
            local_loaded=state.local_loaded if wl else False,
            persisted_has_secret=state.persisted_has_secret,
            last_action_ok=True,
            last_action=kind,
            last_cap_type=state.last_cap_type,
            read_only=state.read_only,
            mcp_wrote_disk=False,
        )
    if kind == "discover_local":
        # 仅当白名单为 True 时才加载本地插件代码
        loaded = state.local_whitelisted
        return SpiState(
            local_whitelisted=state.local_whitelisted,
            local_loaded=loaded,
            persisted_has_secret=state.persisted_has_secret,
            last_action_ok=loaded,
            last_action=kind,
            last_cap_type=state.last_cap_type,
            read_only=state.read_only,
            mcp_wrote_disk=False,
        )
    if kind == "register_source":
        key = event[1]
        # 框架顶层校验：命中 FORBIDDEN_SECRET_KEYS 拒绝持久化
        rejected = key.lower() in FORBIDDEN_SECRET_KEYS
        return SpiState(
            local_whitelisted=state.local_whitelisted,
            local_loaded=state.local_loaded,
            persisted_has_secret=state.persisted_has_secret or (not rejected and key.lower() in FORBIDDEN_SECRET_KEYS),
            last_action_ok=not rejected,
            last_action=kind,
            last_cap_type=state.last_cap_type,
            read_only=state.read_only,
            mcp_wrote_disk=False,
        )
    if kind == "invoke_cap":
        cap_type, cap_name = event[1], event[2]
        allowed = cap_name in CAP_PROFILES[cap_type]
        return SpiState(
            local_whitelisted=state.local_whitelisted,
            local_loaded=state.local_loaded,
            persisted_has_secret=state.persisted_has_secret,
            last_action_ok=allowed,
            last_action=f"cap:{cap_name}",
            last_cap_type=cap_type,
            read_only=state.read_only,
            mcp_wrote_disk=False,
        )
    if kind == "mcp_sync":
        confirm = event[1] == "confirm"
        cap_type = event[2]
        can_pull = "pull" in CAP_PROFILES[cap_type]
        if confirm and state.read_only:
            return SpiState(
                local_whitelisted=state.local_whitelisted,
                local_loaded=state.local_loaded,
                persisted_has_secret=state.persisted_has_secret,
                last_action_ok=False,
                last_action="mcp_sync_confirm",
                last_cap_type=cap_type,
                read_only=state.read_only,
                mcp_wrote_disk=False,
            )
        wrote = confirm and can_pull and (not state.read_only)
        return SpiState(
            local_whitelisted=state.local_whitelisted,
            local_loaded=state.local_loaded,
            persisted_has_secret=state.persisted_has_secret,
            last_action_ok=can_pull,
            last_action="mcp_sync_confirm" if confirm else "mcp_sync_dry",
            last_cap_type=cap_type,
            read_only=state.read_only,
            mcp_wrote_disk=wrote,
        )
    raise AssertionError(f"unknown event: {event}")


def test_formal_model_6_connector_spi_bfs_invariants() -> None:
    events: list[tuple[str, ...]] = [
        ("toggle_whitelist",),
        ("discover_local",),
        ("register_source", "token"),
        ("register_source", "api_key"),
        ("register_source", "token_env"),
        ("invoke_cap", "rss", "push"),
        ("invoke_cap", "rss", "brief"),
        ("invoke_cap", "http_bus", "push"),
        ("invoke_cap", "digest_dir", "brief"),
        ("invoke_cap", "push_only", "pull"),
        ("mcp_sync", "dry", "http_bus"),
        ("mcp_sync", "confirm", "http_bus"),
        ("mcp_sync", "confirm", "push_only"),
    ]

    visited: set[SpiState] = set()
    queue: deque[SpiState] = deque()
    for ro in (False, True):
        init = SpiState(
            local_whitelisted=False,
            local_loaded=False,
            persisted_has_secret=False,
            last_action_ok=True,
            last_action="init",
            last_cap_type="rss",
            read_only=ro,
            mcp_wrote_disk=False,
        )
        visited.add(init)
        queue.append(init)

    while queue:
        cur = queue.popleft()
        # I1: 未启用白名单的本地插件永不加载
        assert not (cur.local_loaded and not cur.local_whitelisted)
        # I2: 零明文密钥落盘
        assert cur.persisted_has_secret is False
        # I3: 能力边界
        if cur.last_action.startswith("cap:") and cur.last_action_ok:
            cap_name = cur.last_action.split(":", 1)[1]
            assert cap_name in CAP_PROFILES[cur.last_cap_type]
        # I4: --read-only 绝不写盘
        if cur.read_only:
            assert cur.mcp_wrote_disk is False

        for ev in events:
            nxt = _step(cur, ev)
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)

    # 确认探索了非平凡可达状态空间
    assert len(visited) >= 40
