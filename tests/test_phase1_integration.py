"""Studio 2.0 Phase 1 · S5 Integrator 单点集成收口的机器门（2026-12-10）。

正典=《musespiral-Studio2.0-Phase1-设置重构与流水线心流-详细设计-2026-12-10》
§6.1 S5 行 / §4.2 Lane 4：路由注册（两条新 GET 必须先于 `/api/pipelines/`
动态前缀分支）、契约锁 86→88、route_manifest / openapi.json 快照同步、
`d1_panels` 枢纽追加 `loadSettingsV2`、`main.ts` 一行分派后的字节门。

与 S1 的分工：`tests/test_pipeline_ux_phase1.py` 只对载荷函数直连调用（其文件头
明文写着路由注册归本单元）；本文件走**真回环服务器**验证注册面与顺序敏感语义，
并锁快照/契约三方一致。零源码字符串锚（test_anchor_budget 新文件门）。

纪律：全部监听 127.0.0.1、MUSESPIRAL_HOME 隔离 tmp、零出网零 LLM。
"""
from __future__ import annotations

import gzip
import http.client
import json
import threading
from pathlib import Path

import pytest

from musespiral import studio

MS = Path(__file__).resolve().parent.parent
DIST_APP_JS = MS / "musespiral" / "studio" / "assets" / "dist" / "app.js"
OPENAPI = MS / "docs" / "openapi.json"


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    return home


@pytest.fixture
def server(tmp_path: Path):
    root = tmp_path / "articles"
    root.mkdir()
    httpd = studio.make_server(root, port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()


def _call(server, path: str) -> tuple[int, bytes]:
    host, port = server.server_address[:2]
    conn = http.client.HTTPConnection(host, port, timeout=20)
    conn.request("GET", path)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    return resp.status, raw


def _json(server, path: str) -> tuple[int, dict]:
    status, raw = _call(server, path)
    return status, json.loads(raw)


# ── ① 注册面：两条 GET 走真 HTTP（S5 核心交付） ────────────────────────────


def test_recipes_route_served_over_http(server) -> None:
    status, data = _json(server, "/api/pipelines/recipes")
    assert status == 200 and data["ok"] is True
    ids = [r["id"] for r in data["recipes"]]
    assert ids == [
        "recipe-video-to-article",
        "recipe-subtitle-to-article",
        "recipe-doc-extract",
        "recipe-video-keyframes",
    ]  # 顺序=配方墙展示序（core/pipeline/recipes.BUILTIN_RECIPES）


def test_recipes_exact_route_beats_dynamic_prefix(server, _isolate_home: Path) -> None:
    """顺序敏感：即使磁盘上真存在 `recipes.json`，精确路由也必须先命中。

    缺陷形态（不注册精确路由时）：`/api/pipelines/recipes` 落进
    `path.startswith("/api/pipelines/")` 分支 → 被当成流水线 id 读文件/回退内置
    配方 → 404 或形状完全不同的详情载荷。本条把「精确路由先于动态段」钉死。
    """
    (_isolate_home / "pipelines").mkdir()
    (_isolate_home / "pipelines" / "recipes.json").write_text(json.dumps({
        "id": "recipes", "name": "撞名定义",
        "nodes": [{"id": "doc", "plugin": "doc-extract"}]}), encoding="utf-8")
    status, data = _json(server, "/api/pipelines/recipes")
    assert status == 200
    assert "recipes" in data and len(data["recipes"]) == 4
    assert data.get("name") != "撞名定义"


def test_preflight_route_served_over_http(server) -> None:
    status, data = _json(server, "/api/pipelines/preflight?id=recipe-doc-extract")
    assert status == 200 and data["ok"] is True
    assert data["pipeline_id"] == "recipe-doc-extract"
    # 单节点纯本地：不受 AI 闸约束；但未绑素材且首节点必填 file/path（OPT-07）→ 阻断
    assert data["can_run"] is False
    assert data["block_reason"] and "勾选至少 1 份文档" in data["block_reason"]
    assert data["input_check"]["total"] == 0  # 无 mids：只做节点链与算力判定
    assert data["nodes_display"][0]["plugin_id"] == "doc-extract"


def test_preflight_route_validation_faces(server) -> None:
    assert _call(server, "/api/pipelines/preflight")[0] == 400  # 缺 id
    assert _call(server, "/api/pipelines/preflight?id=bad%20id")[0] == 400
    assert _call(server, "/api/pipelines/preflight?id=no-such-pl")[0] == 404
    over = ",".join(f"m{i}" for i in range(51))
    status, data = _json(server, f"/api/pipelines/preflight?id=recipe-doc-extract&mids={over}")
    assert status == 400 and "50" in data["error"]


def test_detail_route_still_serves_pipeline_ids(server) -> None:
    """对照面：动态段原语义不被精确路由破坏（内置配方回退仍在）。"""
    status, data = _json(server, "/api/pipelines/recipe-subtitle-to-article")
    assert status == 200 and data["id"] == "recipe-subtitle-to-article"
    assert [n["id"] for n in data["nodes"]] == ["sub", "ks", "aw"]


# ── ② 契约锁与运行时真值（Phase1 时 GET 86→88；补强后 88→89 / 155→157） ────


def test_contract_lock_matches_runtime_surface() -> None:
    from musespiral.studio.routing import _GET_ROUTES, _SSE_GET_ROUTES
    from tests.test_architecture import CONTRACT_GET_EXACT, CONTRACT_POST_EXACT

    actual_get = set(_GET_ROUTES) | set(_SSE_GET_ROUTES)
    assert len(CONTRACT_GET_EXACT) == 104 and len(actual_get) == 104  # v1.4 +1（/api/radar/dates）
    assert actual_get == CONTRACT_GET_EXACT
    assert {"recipes", "preflight"} <= {
        p.rsplit("/", 1)[-1] for p in CONTRACT_GET_EXACT if p.startswith("/api/pipelines/")
    }
    assert len(CONTRACT_POST_EXACT) == 181  # 180；v1.4 +1（/api/sources/favvault/push）


# ── ③ 快照同步：route_manifest 字面量 + openapi.json ───────────────────────


def test_route_manifest_literals_include_phase1_routes() -> None:
    from scripts.route_manifest import _action_routes, _get_routes

    gets = set(_get_routes())
    assert {"/api/pipelines/recipes", "/api/pipelines/preflight"} <= gets
    assert not {"/api/pipelines/recipes", "/api/pipelines/preflight"} & set(_action_routes())


def test_openapi_snapshot_carries_phase1_routes() -> None:
    spec = json.loads(OPENAPI.read_text(encoding="utf-8"))
    recipes = spec["paths"]["/api/pipelines/recipes"]
    preflight = spec["paths"]["/api/pipelines/preflight"]
    assert "get" in recipes and "get" in preflight
    params = preflight["get"]["parameters"]
    assert [(p["name"], p["required"]) for p in params] == [("id", True)]
    n_get = sum(1 for v in spec["paths"].values() if "get" in v)
    assert n_get == 104  # v1.4 +1（/api/radar/dates）


# ── ④ 前端字节门（唯一允许的静态面增量：main.ts 一行分派） ─────────────────


def test_app_js_gzip_within_phase1_dispatch_budget() -> None:
    """设计 §2.3/C2：`main.ts` 一行分派后 app.js gzip 仍 ≤ 11,878 B。

    超限时的既定降级=改走 `backup_badge.ts` 0 B 兜底钩子；本条红了说明该走兜底。
    """
    assert DIST_APP_JS.is_file()
    size = len(gzip.compress(DIST_APP_JS.read_bytes(), 9))
    assert size <= 11_878, f"app.js gzip {size}B 超 Phase1 硬门 11,878B（应改走 0B 兜底）"
