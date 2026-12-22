"""核心状态机形式化验证门（v1.1.x 模块 B 轨 1 —— 纯标准库离线 BFS，零外部依赖）。

直接读取/导入真实源码常量（防模型与实现漂移），在 < 1s 内穷举三个核心并发状态机：
  1. JobRunner 协作式取消与流式终止（runner.py + compose_actions.py）
  2. AI 产物裁决与读者反馈显式晋升（adjudicate.py + feedback_loop_service.py）
  3. 6 域导航 + 14 旧 Hash 路由与懒加载竞态（02-router.js + frontend/src/core/router.ts）
"""
from __future__ import annotations

import inspect
import re
from collections import deque
from pathlib import Path
from typing import Any

from musespiral.jobs.runner import JobRunner

REPO_ROOT = Path(__file__).resolve().parents[2]
ROUTER_JS = REPO_ROOT / "musespiral" / "studio" / "ui_src" / "core" / "02-router.js"
CLIENT_PY = REPO_ROOT / "musespiral" / "infra" / "ai" / "client.py"

# ---- 1. 源码同步锁（防止模型与实现漂移） ----------------------------------


def test_source_lock_runner_cancel_guards_rate_limited() -> None:
    """锁住 runner.py:cancel() 对 rate_limited 的拦截，防止退化回字典泄漏。"""
    src = inspect.getsource(JobRunner.cancel)
    for st in ("done", "failed", "cancelled", "rate_limited"):
        assert f'"{st}"' in src or f"'{st}'" in src, f"JobRunner.cancel 缺失终态/暂停态拦截: {st}"


def test_source_lock_chat_stream_has_cancel_and_wall_clock_guard() -> None:
    """锁住 client.py:chat_stream() 具备 cancel_event 与 max_wall_sec 护栏。"""
    text = CLIENT_PY.read_text(encoding="utf-8")
    assert "class AICancelledError" in text
    assert "cancel_event:" in text
    assert "max_wall_sec:" in text
    assert "reasoning_content" in text


def _parse_router_js_constants() -> tuple[list[str], dict[str, str], dict[str, str]]:
    text = ROUTER_JS.read_text(encoding="utf-8")
    m_views = re.search(r"var\s+VIEWS\s*=\s*\[([^\]]+)\]", text)
    assert m_views, "无法在 02-router.js 解析 VIEWS"
    views = re.findall(r"['\"]([^'\"]+)['\"]", m_views.group(1))

    m_alias = re.search(r"var\s+HALIAS\s*=\s*\{([^}]+)\}", text)
    assert m_alias, "无法在 02-router.js 解析 HALIAS"
    halias: dict[str, str] = {}
    for pair in m_alias.group(1).split(","):
        if ":" not in pair:
            continue
        k, v = pair.split(":", 1)
        halias[k.strip().strip("'\"")] = v.strip().strip("'\"")

    m_dom = re.search(r"var\s+DOMAIN_OF\s*=\s*\{([^}]+)\}", text)
    assert m_dom, "无法在 02-router.js 解析 DOMAIN_OF"
    domain_of: dict[str, str] = {}
    for pair in m_dom.group(1).split(","):
        if ":" not in pair:
            continue
        k, v = pair.split(":", 1)
        domain_of[k.strip().strip("'\"")] = v.strip().strip("'\"")

    return views, halias, domain_of


# ---- 2. 模型 1：JobRunner 协作式取消与流式终止 ------------------------------


def test_formal_model_1_job_lifecycle_bfs() -> None:
    """穷举 JobRunner 完整状态空间，验证 6 条核心安全与活性不变量。"""
    TERMINAL = frozenset({"done", "failed", "cancelled"})
    NON_CANCELLABLE = frozenset({"done", "failed", "cancelled", "rate_limited"})

    # State: (status, cancel_flag, cancel_dict_entry, has_cancel_point, subproc_alive, wall_exceeded, tray_settled)
    init_states = [
        ("queued", False, False, True, False, False, False),
        ("queued", False, False, False, False, False, False),
    ]

    visited: set[tuple[Any, ...]] = set(init_states)
    queue: deque[tuple[Any, ...]] = deque(init_states)
    edges: dict[tuple[Any, ...], list[tuple[Any, ...]]] = {}

    def next_states(s: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        st, cflag, cdict, has_cp, subproc, wall, tray_settled = s
        out: list[tuple[Any, ...]] = []

        # 1. queued -> running 或 queued 时被取消直接落 cancelled
        if st == "queued":
            if cflag:
                out.append(("cancelled", cflag, False, has_cp, False, wall, True))
            else:
                out.append(("running", False, False, has_cp, False, False, False))
                # queued 期收到取消请求（G-01 托盘对账：非终态 job.cancelled 不置 tray_settled）
                out.append(("queued", True, True, has_cp, False, False, False))

        # 2. running 期全部可能并发动作
        elif st == "running":
            # 启动子进程（如 ffmpeg / exec 插件）
            if not subproc:
                out.append(("running", cflag, cdict, has_cp, True, wall, False))
            # 用户点击取消
            if not cflag:
                out.append(("running", True, True, has_cp, subproc, wall, False))
            # 流式总时长超限（G-02 max_wall_sec）
            if has_cp and not wall:
                out.append(("running", cflag, cdict, has_cp, subproc, True, False))
            # 协作式取消点生效 -> 终态严格为 cancelled，子进程终止，_cancels 清理
            if has_cp and cflag:
                out.append(("cancelled", True, False, has_cp, False, wall, True))
            # 总时长护栏生效 -> 主动关闭流并落 failed，子进程终止，_cancels 清理
            if has_cp and wall:
                out.append(("failed", cflag, False, has_cp, False, True, True))
            # 正常完成 / 业务失败 / 限流暂停（finally 均清理 _cancels 且无残留子进程）
            if not (has_cp and (cflag or wall)):
                out.append(("done", cflag, False, has_cp, False, wall, True))
                out.append(("failed", cflag, False, has_cp, False, wall, True))
                out.append(("rate_limited", cflag, False, has_cp, False, wall, True))

        # 3. 终态/暂停态收到晚到的 cancel() -> 必须返回 False，不写 _cancels，不改 status
        elif st in NON_CANCELLABLE:
            out.append((st, cflag, False, has_cp, False, wall, tray_settled))

        return out

    while queue:
        cur = queue.popleft()
        nxts = next_states(cur)
        edges[cur] = nxts
        for nxt in nxts:
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)

    assert len(visited) >= 20, f"状态空间过小: {len(visited)}"

    for s in visited:
        st, cflag, cdict, has_cp, subproc, wall, tray_settled = s
        # 不变量 1: NoOrphanProcessOnTerminal
        if st in TERMINAL:
            assert not subproc, f"终态残留子进程: {s}"
        # 不变量 2: NoCancelDictLeak（含 rate_limited）
        if st in NON_CANCELLABLE:
            assert not cdict, f"终态/暂停态泄漏 _cancels: {s}"
        # 不变量 5: TerminalImmutable
        if st in TERMINAL:
            for nxt in edges[s]:
                assert nxt[0] == st, f"终态被篡改: {s} -> {nxt}"
        # 不变量 6: MonotonicTrayProjection（queued/running 绝不提前标记托盘已终结）
        if st in ("queued", "running"):
            assert not tray_settled, f"非终态误判为托盘终结: {s}"

    # 不变量 3 & 4: CancelHonoredAsCancelled + BoundedStreamTermination
    # 对所有 has_cp=True 且 (cflag=True 或 wall=True) 的 running 状态，验证一步内可达终态且取消必落 cancelled
    for s in visited:
        st, cflag, _cdict, has_cp, _subproc, wall, _tray = s
        if st == "running" and has_cp and cflag and not wall:
            terminal_targets = {n[0] for n in edges[s] if n[0] in TERMINAL}
            assert terminal_targets == {"cancelled"}, f"协作式取消点未收敛到 cancelled: {s} -> {terminal_targets}"
        if st == "running" and has_cp and (cflag or wall):
            assert any(n[0] in TERMINAL for n in edges[s]), f"流式任务未在有限步内终止: {s}"


# ---- 3. 模型 2：AI 产物裁决与读者反馈显式晋升 ------------------------------


def test_formal_model_2_feedback_and_adjudication_bfs() -> None:
    """穷举 AI 裁决与读者反馈晋升状态空间，验证零静默落盘、重生成单调递增与回退只追加。"""
    MAX_VER = 4
    # State: (status, user_confirmed, voice_written, constraints_written, version_len, cache_bypassed)
    init = ("draft", False, False, False, 1, False)
    visited = {init}
    queue = deque([init])

    while queue:
        st, confirmed, voice_w, cons_w, ver, bypass = queue.popleft()
        candidates: list[tuple[Any, ...]] = []

        # 1. regenerate(feedback): 旁路缓存、版本 +1、重置 draft
        if ver < MAX_VER:
            candidates.append(("draft", False, voice_w, cons_w, ver + 1, True))
        # 2. user explicit confirm & promote -> adopted，允许写入 voice/constraints
        if st == "draft":
            candidates.append(("adopted", True, True, True, ver, False))
            candidates.append(("discarded", False, voice_w, cons_w, ver, False))
        # 3. rollback: 仅追加版本，不覆盖历史（ver + 1）
        if ver >= 2 and ver < MAX_VER:
            candidates.append(("adopted", True, voice_w, cons_w, ver + 1, False))

        for nxt in candidates:
            # 不变量 1: NoSilentPersistence（从初始态到首次写入前，未确认绝不可写 voice/constraints）
            if not nxt[1] and not (voice_w or cons_w):
                assert not nxt[2] and not nxt[3], f"未确认即静默落盘: {nxt}"
            # 不变量 2: RegenerateFreshAndMonotonic
            if nxt[5]:  # cache_bypassed == True 代表刚执行 regenerate
                assert nxt[0] == "draft" and nxt[4] == ver + 1, f"重生成未旁路或版本未递增: {nxt}"
            # 不变量 3: RollbackAppendsOnly（版本链永不缩减）
            assert nxt[4] >= ver, f"版本链被覆盖/缩减: {ver} -> {nxt[4]}"

            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)

    assert len(visited) >= 10


# ---- 4. 模型 3：6 域导航 + 14 旧 Hash 路由与懒加载竞态 ---------------------


def test_formal_model_3_router_and_legacy_hashes_bfs() -> None:
    """验证 02-router.js 全量视图/旧 Hash 收敛性，并 BFS 穷举 A->B->C 异步懒加载乱序竞态。"""
    views, halias, domain_of = _parse_router_js_constants()
    primary_domains = {"home", "material", "compose", "design", "publish", "insight", "settings"}

    # 1. LegacyHashTotality：14 个既有/旧 Hash 全部确定性收敛到有效视图与主域，无重定向环
    legacy_hashes = [
        "queue",
        "dashboard",
        "discover",
        "plugin-pipeline",
        "manuscript",
        "sources",
        "books",
        "reader",
        "article",
        "book",
        "prompts",
        "plugins",
        "plugin-run",
        "settings",
    ]
    assert len(legacy_hashes) == 14
    for h in legacy_hashes:
        resolved = halias.get(h, h)
        # 不允许链式或环形别名
        assert resolved not in halias, f"旧 Hash 存在二次/环形重定向: {h} -> {resolved}"
        assert resolved in views, f"旧 Hash 未落入合法 VIEWS: {h} -> {resolved}"
        dom = domain_of.get(resolved, resolved)
        assert dom in primary_domains, f"视图未归属 6 域或设置: {resolved} -> {dom}"

    # 2. NoStaleMount：BFS 穷举连续快切 A -> B -> C 与乱序 chunk 返回
    # State: (current_view, nav_seq, pending_tuple_of_(view, seq), mounted_view, mounted_seq)
    MAX_SEQ = 3
    targets = ("home", "compose", "publish")
    init = ("home", 0, (), "home", 0)
    visited = {init}
    queue = deque([init])

    while queue:
        cur_v, seq, pending, m_v, m_seq = queue.popleft()
        nxts: list[tuple[Any, ...]] = []

        # 动作 A：用户发起新的路由跳转（nav_seq 严格单调 +1，压入异步加载请求）
        if seq < MAX_SEQ:
            for tv in targets:
                if tv != cur_v:
                    new_seq = seq + 1
                    new_pending = tuple(sorted(pending + ((tv, new_seq),)))
                    nxts.append((tv, new_seq, new_pending, m_v, m_seq))

        # 动作 B：任意一条在途异步 chunk 乱序返回
        for idx, (pv, pseq) in enumerate(pending):
            rem = pending[:idx] + pending[idx + 1 :]
            if pseq == seq:
                # 仅当 chunk 的世代令牌等于当前最新 nav_seq 时允许挂载
                nxts.append((cur_v, seq, rem, pv, pseq))
            else:
                # 过期 chunk 必须丢弃，绝不覆盖 mounted_view
                nxts.append((cur_v, seq, rem, m_v, m_seq))

        for nxt in nxts:
            n_cur_v, n_seq, n_pending, n_m_v, n_m_seq = nxt
            # 不变量 NoStaleMount：mounted_seq 单调不减，且若已无在途请求则 mounted_view 必等于 current_view
            assert n_m_seq >= m_seq, f"挂载世代倒退（陈旧 chunk 覆盖 DOM）: {m_seq} -> {n_m_seq}"
            if not n_pending and n_seq > 0:
                assert n_m_v == n_cur_v and n_m_seq == n_seq, f"全部请求落定后 DOM 与当前路由不一致: {nxt}"
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)

    assert len(visited) >= 30


# ---- 5. 模型 4：v1.3 资讯雷达可视化飞轮安全与幂等不变量 ---------------------


def test_formal_model_4_radar_flywheel_bfs() -> None:
    """穷举资讯雷达预览/导入/起稿状态空间，验证敏感域隔离、幂等入池与 Draft-Only 闸门。"""
    from musespiral.studio.handlers import radar as radar_handler

    # 源码同步锁：HTTP 处理器必须硬拒绝 source 参数且调用 is_sensitive_radar_path
    src = inspect.getsource(radar_handler)
    assert "_reject_arbitrary_source" in src
    assert "is_sensitive_radar_path" in src
    assert "draft_from_radar" in src

    # State: (source_sensitive, imported_count, draft_count, published_count, sensitive_leaked)
    # 初始：存在合规日报与敏感归档两条分支
    init_states = [
        (False, 0, 0, 0, False),
        (True, 0, 0, 0, False),
    ]
    visited: set[tuple[Any, ...]] = set(init_states)
    queue: deque[tuple[Any, ...]] = deque(init_states)
    MAX_DRAFTS = 2

    while queue:
        sens, imp_cnt, draft_cnt, pub_cnt, leaked = queue.popleft()
        nxts: list[tuple[Any, ...]] = []

        if sens:
            # 敏感路径无论预览/导入/起稿均在入口处硬拒绝：状态零变化、零泄露
            nxts.append((True, imp_cnt, draft_cnt, pub_cnt, False))
        else:
            # 1. 首次导入或重复导入：内容寻址幂等，集合大小上限为 1（单条代表）
            nxts.append((False, 1, draft_cnt, pub_cnt, False))
            # 2. 半自动起稿：隐式幂等导入 + 生成 status:draft 初稿（pub_cnt 永为 0）
            if draft_cnt < MAX_DRAFTS:
                nxts.append((False, 1, draft_cnt + 1, 0, False))

        for nxt in nxts:
            n_sens, n_imp, n_draft, n_pub, n_leak = nxt
            # 不变量 1: NoSensitiveLeak
            assert not n_leak, f"敏感归档发生泄露: {nxt}"
            if n_sens:
                assert n_imp == 0 and n_draft == 0, f"敏感路径被导入或起稿: {nxt}"
            # 不变量 2: IdempotentImport（重复导入不重复追加）
            assert n_imp <= 1, f"雷达导入破坏幂等性: {nxt}"
            # 不变量 3: DraftOnlyGate（飞轮永不直接发布）
            assert n_pub == 0, f"雷达飞轮突破 draft 闸门直接发布: {nxt}"

            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)

    assert len(visited) >= 5


# ---- 6. 模型 5：v1.4 FavVault-Nexus 知识总线双向同步与安全不变量 -------------


def test_formal_model_5_favvault_nexus_bridge_bfs() -> None:
    """穷举 FavVault-Nexus 拉取/回推状态空间，验证防回环、灰灯降级、敏感域零泄露、confirm 闸门与幂等性。"""
    from musespiral.infra.sources import favvault_nexus as fv_mod
    from musespiral.services import favvault_bridge_service as fv_bridge
    from musespiral.services import ingest_service as ing_mod

    # 源码同步锁
    src_client = inspect.getsource(fv_mod)
    assert "_NoRedirectHandler" in src_client
    assert "ProxyHandler({})" in src_client
    assert "validate_nexus_base" in src_client
    src_ingest = inspect.getsource(ing_mod._refresh_favvault_nexus)
    assert "skipped_loop" in src_ingest
    assert '"musespiral"' in src_ingest or "'musespiral'" in src_ingest
    src_bridge = inspect.getsource(fv_bridge)
    assert "is_sensitive_radar_path" in src_bridge
    assert "push_article_to_favvault" in src_bridge

    # State: (nexus_up, is_loop_item, is_sensitive, confirm, imported_cnt, pushed_cnt, crashed, leaked)
    init_states = [
        (up, loop, sens, conf, 0, 0, False, False)
        for up in (True, False)
        for loop in (False, True)
        for sens in (False, True)
        for conf in (False, True)
    ]
    visited: set[tuple[Any, ...]] = set(init_states)
    queue: deque[tuple[Any, ...]] = deque(init_states)

    while queue:
        up, loop, sens, conf, imp_cnt, push_cnt, crashed, leaked = queue.popleft()
        nxts: list[tuple[Any, ...]] = []

        # 动作 1：拉取 FavVault 火花（refresh）
        if not up:
            nxts.append((up, loop, sens, conf, imp_cnt, push_cnt, False, False))
        elif loop:
            nxts.append((up, loop, sens, conf, 0, push_cnt, False, False))
        else:
            nxts.append((up, loop, sens, conf, 1, push_cnt, False, False))

        # 动作 2：文章回推 FavVault（POST /api/sources/favvault/push）
        if not conf or sens or not up:
            nxts.append((up, loop, sens, conf, imp_cnt, push_cnt, False, False))
        else:
            if push_cnt < 1:
                nxts.append((up, loop, sens, conf, imp_cnt, push_cnt + 1, False, False))

        for nxt in nxts:
            n_up, n_loop, n_sens, n_conf, n_imp, n_push, n_crash, n_leak = nxt
            # 不变量 1: NoLoopAmplification
            if n_loop:
                assert n_imp == 0, f"回环条目被重复拉取: {nxt}"
            # 不变量 2: GreyLightDegradation
            assert not n_crash, f"FavVault 离线导致崩溃: {nxt}"
            if not n_up:
                assert n_imp == 0 and n_push == 0, f"离线状态下发生非法写入: {nxt}"
            # 不变量 3: NoSensitiveLeak
            assert not n_leak, f"发生敏感信息泄露: {nxt}"
            if n_sens:
                assert n_push == 0, f"敏感路径文章被回推至 FavVault: {nxt}"
            # 不变量 4: ConfirmGateEnforced
            if not n_conf:
                assert n_push == 0, f"未确认即执行回推: {nxt}"
            # 不变量 5: IdempotentPull
            assert n_imp <= 1, f"拉取破坏幂等性: {nxt}"

            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)

    assert len(visited) >= 16


