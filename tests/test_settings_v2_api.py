"""Studio 2.0 Phase 1 · S2 后端设置 2.0 读/写扩展的验收门（正典 §2.3/§2.4/§6.1 S2）。

沿 test_settings_api.py 惯例（真实回环服务器 + http.client，MUSESPIRAL_HOME 与
tmp_path 全隔离，零网络），覆盖本切片的三条可验证目标：

  1. 四场景分组：并集恒等于 45 个 TASKS，四组互不相交；新增未列举任务键
     落入兜底组（扩 TASKS 不漏配）；预设方案只产出合法路由（非法/缺档案 400 语义）。
  2. `set_routes_batch`：缺 `confirm:true` 或含 1 个非法键 → 整批 400 且
     ai.json **字节零变更**；全过才单次原子落盘（tmp 文件不残留）；
     空串 value 清除覆盖（回退 default）。
  3. `save_media_profile`：空 key 保留旧值；响应与 GET 全程零明文回显；
     media 域独立命名空间不混入 chat 档案。

另含读面增量形状（is_local / 顶层 tts / embedding / mcp_snippet）与
「embedding 段零网络探测」的负向断言（探测接口一旦被调用即红）。
"""
from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest

from musespiral import studio
from musespiral.core.ai.routing_groups import (
    FALLBACK_GROUP_ID,
    PRESETS,
    ROUTING_GROUPS,
    build_preset_routes,
    group_tasks_for_ui,
)
from musespiral.infra.ai import profiles as ai_profiles

FAKE_KEY = "sk-v2-CANARY-0123456789"


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch) -> Path:
    """状态目录指向 tmp_path（绝不读写 ~/.musespiral）。"""
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    return home


@pytest.fixture
def studio_root(tmp_path: Path) -> Path:
    root = tmp_path / "articles"
    root.mkdir()
    return root


@pytest.fixture
def server(studio_root: Path) -> studio.ThreadingHTTPServer:
    httpd = studio.make_server(studio_root, port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def _request(server, method: str, path: str, body: dict | None = None):
    host, port = server.server_address[:2]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers: dict[str, str] = {}
    payload = None
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp.status, json.loads(data) if data else None


def _ai_json(home: Path) -> bytes:
    return (home / "ai.json").read_bytes()


def _seed_profiles(*, media: bool = False) -> None:
    """两个 chat 档案（一云一本机）；media 档案可选（含哨兵 key）。"""
    ai_profiles.save_ai_profile("cloud", "https://api.example.com/v1", FAKE_KEY, "m-cloud")
    ai_profiles.save_ai_profile("local", "http://127.0.0.1:11434/v1", "", "m-local")
    if media:
        ai_profiles.save_media_profile(
            "imgbox", "https://img.example.com/v1", FAKE_KEY, "m-img"
        )


# ── 1. 四场景分组：并集恒等于 TASKS ────────────────────────


def test_group_table_covers_every_task_disjointly() -> None:
    """47 个 TASKS 被 4 组恰好一次覆盖（表与 TASKS 同批漂移即红；P2 后 47）。"""
    flat = [t for group in ROUTING_GROUPS for t in group["tasks"]]
    assert len(flat) == len(set(flat)), "分组表存在重复任务键"
    assert set(flat) == set(ai_profiles.TASKS)
    assert len(ai_profiles.TASKS) == 52  # 46；P2 +evidence_extract（bulk_extract 组）
    assert [g["id"] for g in ROUTING_GROUPS] == [
        "writing_core", "bulk_extract", "fast_assist", "analysis_reduce",
    ]
    by_id = {g["id"]: g["tasks"] for g in ROUTING_GROUPS}
    assert "material_enrich" in by_id["bulk_extract"]  # P1-2：预加工归大批量提取组
    assert "evidence_extract" in by_id["bulk_extract"]  # P2：证据抽取归大批量提取组


def test_group_tasks_for_ui_partitions_all_tasks() -> None:
    """group_tasks_for_ui 的分组并集恒等于传入任务表（不重不漏）。"""
    groups = group_tasks_for_ui(ai_profiles.TASKS, {}, "cloud")
    tasks = [t for g in groups for t in g["tasks"]]
    assert len(tasks) == len(set(tasks)) and set(tasks) == set(ai_profiles.TASKS)
    assert [g["id"] for g in groups] == [g["id"] for g in ROUTING_GROUPS]
    # 每组的 current_profile 落在已给出的档案上，混合态在单档案时恒 False
    assert {g["current_profile"] for g in groups} == {"cloud"}
    assert not any(g["mixed"] for g in groups)


def test_unknown_future_task_falls_into_fallback_group() -> None:
    """未来新增未列举的任务键自动落兜底组——扩 TASKS 不必改分组表。"""
    groups = group_tasks_for_ui([*ai_profiles.TASKS, "future_task_xyz"], {}, "cloud")
    by_id = {g["id"]: g for g in groups}
    assert "future_task_xyz" in by_id[FALLBACK_GROUP_ID]["tasks"]
    flat = [t for g in groups for t in g["tasks"]]
    assert set(flat) == {*ai_profiles.TASKS, "future_task_xyz"}


def test_group_mixed_flag_tracks_distinct_effective_profiles() -> None:
    """组内生效档案不止一个 → mixed=True；current_profile 取众数（同票取先出现）。"""
    routing = {"compose": "local", "title": "local"}
    groups = {g["id"]: g for g in group_tasks_for_ui(ai_profiles.TASKS, routing, "cloud")}
    # writing_core（11 键）：仅 compose 覆盖为 local → 众数仍是 cloud，但已混合
    assert groups["writing_core"]["current_profile"] == "cloud"
    assert groups["writing_core"]["mixed"] is True
    # fast_assist（14 键）：仅 title 覆盖为 local → 同样混合且众数 cloud
    assert groups["fast_assist"]["current_profile"] == "cloud"
    assert groups["fast_assist"]["mixed"] is True
    # 全组覆盖为 local 时众数翻转、混合消失
    all_local = {t: "local" for t in ROUTING_GROUPS[2]["tasks"]}
    groups2 = {g["id"]: g for g in group_tasks_for_ui(ai_profiles.TASKS, all_local, "cloud")}
    assert groups2["fast_assist"]["current_profile"] == "local"
    assert groups2["fast_assist"]["mixed"] is False


def test_preset_routes_split_by_compute_side() -> None:
    """预设 local_hybrid：提取/辅助侧走本机档案、主笔/汇总侧走云端档案。"""
    profiles = {
        "cloud": {"is_local": False},
        "local": {"is_local": True},
    }
    routes = build_preset_routes("local_hybrid", ai_profiles.TASKS, profiles, "cloud")
    assert set(routes) == set(ai_profiles.TASKS)
    assert routes["digest"] == "local" and routes["title"] == "local"
    assert routes["compose"] == "cloud" and routes["book_digest"] == "cloud"


def test_preset_rejects_missing_side_and_unknown_id() -> None:
    """缺本机（或云端）档案时预设必须报错，绝不静默退化成全走默认档案。"""
    with pytest.raises(ValueError):
        build_preset_routes("local_hybrid", ai_profiles.TASKS, {"cloud": {}}, "cloud")
    with pytest.raises(ValueError):
        build_preset_routes("local_hybrid", ai_profiles.TASKS, {"local": {"is_local": True}}, "local")
    with pytest.raises(ValueError):
        build_preset_routes("no-such-preset", ai_profiles.TASKS, {}, None)
    assert {p["id"] for p in PRESETS} == {"local_hybrid", "cloud_quality"}


# ── 2. set_routes_batch：整批成败 + 字节零变更 ─────────────


def test_routes_batch_requires_confirm_and_changes_nothing(server, _isolate_home) -> None:
    """缺 confirm:true → 400 且 ai.json 字节零变更（人审闸门先于任何校验）。"""
    _seed_profiles()
    before = _ai_json(_isolate_home)
    code, d = _request(server, "POST", "/api/settings/ai",
                       {"action": "set_routes_batch", "routes": {"compose": "cloud"}})
    assert code == 400 and d["ok"] is False
    assert _ai_json(_isolate_home) == before


def test_routes_batch_one_illegal_key_rejects_whole_batch(server, _isolate_home) -> None:
    """1 个非法键（未知任务 / 未知档案 / 非字符串）→ 整批 400，合法项也不落盘。"""
    _seed_profiles()
    before = _ai_json(_isolate_home)
    bad_batches = [
        {"compose": "cloud", "not_a_task": "cloud"},     # key 不在 TASKS
        {"compose": "cloud", "digest": "ghost"},          # 档案不存在
        {"compose": "cloud", "digest": 3},                # value 非字符串
    ]
    for routes in bad_batches:
        code, d = _request(server, "POST", "/api/settings/ai",
                           {"confirm": True, "action": "set_routes_batch", "routes": routes})
        assert code == 400, routes
        assert d["ok"] is False
        assert _ai_json(_isolate_home) == before, routes


def test_routes_batch_rejects_bad_shapes(server, _isolate_home) -> None:
    """routes 非对象 / 空对象 / 超 100 项 → 400 且零变更。"""
    _seed_profiles()
    before = _ai_json(_isolate_home)
    too_many = {f"task_{i}": "cloud" for i in range(ai_profiles.ROUTES_BATCH_MAX + 1)}
    for routes in ("nope", [], {}, too_many):
        code, _ = _request(server, "POST", "/api/settings/ai",
                           {"confirm": True, "action": "set_routes_batch", "routes": routes})
        assert code == 400, routes
        assert _ai_json(_isolate_home) == before


def test_routes_batch_happy_path_single_atomic_write(server, _isolate_home) -> None:
    """全过 → 200 返回完整 routing 与 updated 数；落盘后无 tmp 残留。"""
    _seed_profiles()
    routes = {"compose": "local", "digest": "local", "book_digest": "cloud"}
    code, d = _request(server, "POST", "/api/settings/ai",
                       {"confirm": True, "action": "set_routes_batch", "routes": routes})
    assert code == 200 and d["ok"] is True
    assert d["updated"] == 3
    assert d["routing"] == routes
    saved = json.loads(_ai_json(_isolate_home))
    assert saved["routing"] == routes
    assert [p.name for p in _isolate_home.iterdir() if p.name.startswith("ai.json.")] == []


def test_routes_batch_empty_value_clears_override(server, _isolate_home) -> None:
    """空串 value = 清除该任务覆盖（回退 default），既有未触碰路由原样保留。"""
    _seed_profiles()
    ai_profiles.set_route("digest", "local")
    code, d = _request(server, "POST", "/api/settings/ai", {
        "confirm": True, "action": "set_routes_batch",
        "routes": {"digest": "", "compose": "cloud"},
    })
    assert code == 200
    assert d["routing"] == {"compose": "cloud"}
    assert "digest" not in json.loads(_ai_json(_isolate_home))["routing"]


def test_ai_json_written_atomically(tmp_path, monkeypatch) -> None:
    """infra 写入走 atomic_write_bytes：失败时清理 tmp 且不留半写产物。"""
    home = tmp_path / "home"
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    ai_profiles.save_ai_profile("a", "https://a/v1", "", "m")
    calls: list[str] = []
    real_write = __import__(
        "musespiral.infra.storage.filesystem", fromlist=["atomic_write_bytes"]
    ).atomic_write_bytes

    def _spy(path, data):
        calls.append(str(path))
        return real_write(path, data)

    monkeypatch.setattr("musespiral.infra.ai.profiles.atomic_write_bytes", _spy)
    ai_profiles.set_routes_batch({"compose": "a"})
    assert calls and calls[0].endswith("ai.json")
    assert not list(home.glob("ai.json.tmp"))


# ── 3. save_media_profile：空 key 保留 + 零明文回显 ─────────


def test_save_media_profile_keeps_key_when_blank(server, _isolate_home) -> None:
    """空/缺 api_key = 保留旧密钥（write-only）；响应只回 has_key 布尔。"""
    code, d = _request(server, "POST", "/api/settings/ai", {
        "confirm": True, "action": "save_media_profile", "name": "imgbox",
        "base_url": "https://img.example.com/v1", "model": "m-img", "api_key": FAKE_KEY,
    })
    assert code == 200 and d == {"ok": True, "name": "imgbox", "has_key": True}
    for body in (
        {"name": "imgbox", "base_url": "https://img.example.com/v1", "model": "m-img-v2"},
        {"name": "imgbox", "base_url": "https://img.example.com/v1", "model": "m-img-v3",
         "api_key": ""},
    ):
        code, d = _request(server, "POST", "/api/settings/ai",
                           {"confirm": True, "action": "save_media_profile", **body})
        assert code == 200 and d["has_key"] is True
    assert ai_profiles.load_media_profile("imgbox")["api_key"] == FAKE_KEY
    assert ai_profiles.load_media_profile("imgbox")["model"] == "m-img-v3"


def test_media_profile_never_echoes_key(server, _isolate_home) -> None:
    """写响应与随后 GET /api/settings 全响应体都不含 key 明文/掩码前缀。"""
    code, d = _request(server, "POST", "/api/settings/ai", {
        "confirm": True, "action": "save_media_profile", "name": "imgbox",
        "base_url": "https://img.example.com/v1", "model": "m-img", "api_key": FAKE_KEY,
    })
    assert code == 200 and FAKE_KEY not in json.dumps(d, ensure_ascii=False)
    code, settings = _request(server, "GET", "/api/settings")
    text = json.dumps(settings, ensure_ascii=False)
    assert code == 200 and FAKE_KEY not in text and FAKE_KEY[:10] not in text
    prof = settings["ai"]["media"]["profiles"]["imgbox"]
    assert set(prof) == {"base_url", "model", "has_key", "configured"}


def test_media_profile_namespace_is_separate(server, _isolate_home) -> None:
    """media 档案不混进 chat profiles（反之亦然）；media 动作不碰 chat routing。"""
    _seed_profiles(media=True)
    code, d = _request(server, "GET", "/api/settings")
    assert code == 200
    assert set(d["ai"]["media"]["profiles"]) == {"imgbox"}
    assert set(d["ai"]["profiles"]["profiles"]) == {"cloud", "local"}
    assert ai_profiles.list_profiles()["routing"] == {}


def test_media_profile_validation_errors(server, _isolate_home) -> None:
    """缺必填 / 非字符串 api_key / 非布尔 set_default → 400 且 ai.json 零变更。"""
    _seed_profiles(media=True)
    before = _ai_json(_isolate_home)
    bad_bodies = [
        {"name": "x", "base_url": "https://i/v1"},                        # 缺 model
        {"name": "x", "base_url": "", "model": "m"},                      # base_url 空白
        {"name": "x", "base_url": "https://i/v1", "model": "m", "api_key": 1},
        {"name": "x", "base_url": "https://i/v1", "model": "m", "set_default": "yes"},
    ]
    for body in bad_bodies:
        code, _ = _request(server, "POST", "/api/settings/ai",
                           {"confirm": True, "action": "save_media_profile", **body})
        assert code == 400, body
        assert _ai_json(_isolate_home) == before, body


def test_set_media_default_switches_and_rejects_unknown(server, _isolate_home) -> None:
    """set_media_default：已存在 → 200 切换；不存在 → 400（可读列出可用档案）。"""
    _seed_profiles(media=True)
    code, d = _request(server, "POST", "/api/settings/ai",
                       {"confirm": True, "action": "set_media_default", "name": "imgbox"})
    assert code == 200 and d == {"ok": True, "default": "imgbox"}
    code, d = _request(server, "POST", "/api/settings/ai",
                       {"confirm": True, "action": "set_media_default", "name": "ghost"})
    assert code == 400 and "imgbox" in d["error"]


# ── 4. 读面增量形状（+0 GET：字段挂在既有 /api/settings 上）──


def test_settings_v2_read_extensions_shape(server, _isolate_home) -> None:
    """ai.routing_groups / profiles.is_local / 顶层 tts·embedding·mcp_snippet 齐备。"""
    _seed_profiles()
    code, d = _request(server, "GET", "/api/settings")
    assert code == 200
    groups = d["ai"]["profiles"]["routing_groups"]
    assert sum(len(g["tasks"]) for g in groups) == len(ai_profiles.TASKS) == 52
    assert set().union(*(set(g["tasks"]) for g in groups)) == set(ai_profiles.TASKS)
    assert [g["id"] for g in groups] == [g["id"] for g in ROUTING_GROUPS]
    profiles = d["ai"]["profiles"]["profiles"]
    assert profiles["local"]["is_local"] is True
    assert profiles["cloud"]["is_local"] is False
    assert d["tts"] == {"engine": "edge_tts", "voices_count": 14, "local_endpoint": None}
    assert d["embedding"]["model"] == "bge-m3"
    assert d["embedding"]["host"].startswith("http://127.0.0.1")
    # OPT-12：中性文案，不硬写「未运行」
    assert "未运行" not in d["embedding"]["install_hint"]
    assert "ollama pull bge-m3" in d["embedding"]["install_hint"]
    assert d["mcp_snippet"]["command"] == "musespiral"
    assert d["mcp_snippet"]["args_readonly"] == ["mcp", "serve", "--read-only"]


def test_settings_v2_backward_compatible(server, _isolate_home) -> None:
    """既有两域一字不动：kb/sources/ai.{media,style,prompts} 键集与形状不变。"""
    code, d = _request(server, "GET", "/api/settings")
    assert code == 200
    assert {"kb", "sources", "ai", "tts", "embedding", "mcp_snippet"} == set(d)
    assert set(d["ai"]) == {"profiles", "media", "style", "prompts"}
    assert d["ai"]["media"] == {"default": None, "profiles": {}}
    assert set(d["ai"]["profiles"]) == {
        "default", "routing", "tasks", "profiles", "routing_groups",
    }
    assert d["ai"]["profiles"]["tasks"] == list(ai_profiles.TASKS)


def test_embedding_section_never_probes_network(server, monkeypatch) -> None:
    """embedding 段纯静态：embed_available/embed_diagnose/_request 一旦被调即红。"""
    from musespiral.infra import embedding

    def _boom(*_a, **_k):
        raise AssertionError("GET /api/settings 触发了 embedding 网络探测")

    monkeypatch.setattr(embedding, "embed_available", _boom)
    monkeypatch.setattr(embedding, "embed_diagnose", _boom)
    monkeypatch.setattr(embedding, "_request", _boom)
    code, d = _request(server, "GET", "/api/settings")
    assert code == 200 and d["embedding"]["model"] == embedding.EMBED_MODEL


def test_unknown_action_still_400_with_new_action_list(server) -> None:
    """未知 action 仍是 400，且错误文案列出全部 8 个动作（防前端猜错）。"""
    code, d = _request(server, "POST", "/api/settings/ai",
                       {"confirm": True, "action": "nuke"})
    assert code == 400 and d["ok"] is False
    for action in ("set_routes_batch", "save_media_profile", "set_media_default"):
        assert action in d["error"]


def test_settings_ext_public_surface_is_callable() -> None:
    """settings_ext 三个入口可独立导入且可调用（无循环 import / 无导入期副作用）。"""
    from musespiral.studio import settings_ext as ext

    assert callable(ext.handle_ai_ext_action) and callable(ext.settings_extra_payload)
    assert callable(ext.routing_groups_payload)
