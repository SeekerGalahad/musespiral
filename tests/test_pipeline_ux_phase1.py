"""Studio 2.0 Phase 1 · S1 后端配方与预检闭环测试（2026-12-10）。

正典=《musespiral-Studio2.0-Phase1-设置重构与流水线心流-详细设计-2026-12-10》
§2.1（4 条官方配方冻结契约 + 保留 id 拒存）/ §2.2（预检五条判定语义）/ C4
（配方链全部实测过 validate_pipeline_contract）/ C7（内置配方只读回退 +
material_ids → 首节点必填 file/path 端口自动绑定）。

分工边界：两条新 GET（/api/pipelines/{recipes,preflight}）路由注册归
Integrator 收口单元（S5），本文件对载荷函数直连函数级调用；已存在路由
（GET/POST /api/pipelines/<id>、/api/pipelines/run）走真 HTTP 服务器。
"""
from __future__ import annotations

import http.client
import json
import threading
import time
from pathlib import Path

import pytest

from musespiral import studio
from musespiral.core.materials import model as material_model
from musespiral.core.pipeline.recipes import BUILTIN_RECIPES, get_builtin_recipe
from musespiral.core.plugins.manifest import validate_pipeline_contract
from musespiral.services import materials_service, plugins_service
from musespiral.services.pipeline import recipes_service
from musespiral.studio.plugin_actions import recipes_actions
from musespiral.studio.security import _HttpError, _StudioContext

RECIPE_IDS = {
    "recipe-video-to-article", "recipe-subtitle-to-article",
    "recipe-doc-extract", "recipe-video-keyframes",
}


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """隔离 ~/.musespiral（pipelines/materials/ai.json 全落 tmp）；内置插件区
    保持真实包内 plugins_builtin/（配方链契约对拍需要真 manifest）。"""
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


def _call(server, method: str, path: str, body: dict | None = None):
    host, port = server.server_address[:2]
    conn = http.client.HTTPConnection(host, port, timeout=20)
    headers = {"Content-Type": "application/json"} if body is not None else {}
    conn.request(method, path, body=json.dumps(body) if body is not None else None,
                 headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    try:
        return resp.status, json.loads(raw)
    except json.JSONDecodeError:
        return resp.status, raw.decode("utf-8", "replace")


def _wait_job_done(server, job_id: str, timeout: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout
    job: dict = {}
    while time.monotonic() < deadline:
        status, job = _call(server, "GET", f"/api/jobs/{job_id}")
        assert status == 200
        if job.get("status") in ("done", "failed"):
            return job
        time.sleep(0.1)
    raise AssertionError(f"job 未在 {timeout}s 内终态: {job}")


def _ctx(tmp_path: Path) -> _StudioContext:
    return _StudioContext(root=tmp_path / "articles")


def _add_file_material(
    home: Path, mid: str, mtype: str, filename: str, body: str = "# 标题\n\n正文内容若干。"
) -> str:
    """造一条带真实本地文件的素材（素材仓 materials/files 形态，upload 同款）。"""
    files = home / "materials" / "files"
    files.mkdir(parents=True, exist_ok=True)
    (files / filename).write_text(body, encoding="utf-8")
    materials_service.add_material(material_model.make_material(
        mtype=mtype, source_id="pipeline-ux", uri=f"file://{filename}",
        title=filename, material_id=mid,
        payload={"local_path": f"materials/files/{filename}"},
        fetched_at="2026-12-10T00:00:00"))
    return mid


def _add_ai_profile(home: Path, name: str = "main") -> None:
    """配置一个已就绪 chat 档案（纯落盘；预检零网络零探测，不触发任何调用）。"""
    (home / "ai.json").write_text(json.dumps({
        "default": name,
        "profiles": {name: {"base_url": "http://127.0.0.1:9/v1", "api_key": "", "model": "demo"}},
        "routing": {}}, ensure_ascii=False), encoding="utf-8")


def _preflight(tmp_path: Path, pid: str, mids: str | None = None) -> dict:
    query: dict[str, list[str]] = {"id": [pid]}
    if mids is not None:
        query["mids"] = [mids]
    return recipes_actions._pipelines_preflight_payload(_ctx(tmp_path), query)


def _run_meta(home: Path, run_id: str) -> dict:
    return json.loads((home / "pipeline_runs" / run_id / "meta.json").read_text(encoding="utf-8"))


# ── ① 官方配方契约（C4：4 条 100% 过 validate_pipeline_contract） ────────────


def test_builtin_recipes_pass_pipeline_contract() -> None:
    valid, _skipped = plugins_service.scan_plugins()
    by_id = {item["manifest"]["id"]: item["manifest"] for item in valid}
    for recipe in BUILTIN_RECIPES:
        nodes = [{"id": str(n["id"]), "plugin": by_id[str(n["plugin"])]}
                 for n in recipe["nodes"]]
        errs = validate_pipeline_contract(nodes)
        assert errs == [], f"{recipe['id']} 契约未过: {errs}"
        ids = {str(n["id"]) for n in recipe["nodes"]}
        assert len(ids) == len(recipe["nodes"]), recipe["id"]
    assert {str(r["id"]) for r in BUILTIN_RECIPES} == RECIPE_IDS
    # 深拷贝语义：改副本不污染常量；未命中 None
    copy_ = get_builtin_recipe("recipe-doc-extract")
    assert copy_ is not None and copy_["nodes"][0]["id"] == "doc"
    copy_["nodes"][0]["id"] = "mutated"
    again = get_builtin_recipe("recipe-doc-extract")
    assert again is not None and again["nodes"][0]["id"] == "doc" and get_builtin_recipe("x") is None


# ── ② GET /api/pipelines/recipes 载荷（§2.1 冻结形状） ───────────────────────


def test_recipes_payload_shape_and_builtin_ready(tmp_path: Path) -> None:
    out = recipes_actions._pipelines_recipes_payload(_ctx(tmp_path))
    assert out["ok"] is True and len(out["recipes"]) == 4
    recipes = out["recipes"]
    assert {r["id"] for r in recipes} == RECIPE_IDS and len(recipes) == 4
    video = next(r for r in recipes if r["id"] == "recipe-video-to-article")
    assert video["name"] == "视频/播客 → 带时间戳图文稿" and video["category"] == "av"
    assert video["accepts_material_types"] == ["video", "audio"] and video["batch_mode"] == "single_first"
    assert video["accepts_extensions"] == [
        ".mp4", ".mov", ".mkv", ".avi", ".webm", ".wav", ".mp3", ".m4a", ".flac"]
    assert video["uses_ai"] is True and video["ai_nodes_count"] == 2
    assert video["nodes"] == [
        {"id": "src", "plugin": "local-file"}, {"id": "asr", "plugin": "transcribe"},
        {"id": "ks", "plugin": "key-segment"}, {"id": "aw", "plugin": "article-writer"},
        {"id": "sink", "plugin": "material-sink"}]
    assert all(r["ready"] is True and r["missing_plugins"] == [] for r in recipes)
    doc = next(r for r in recipes if r["id"] == "recipe-doc-extract")
    assert doc["uses_ai"] is False and doc["ai_nodes_count"] == 0 and len(doc["nodes"]) == 1


def test_recipes_ready_false_when_plugin_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """缺插件 → ready:false + missing_plugins（不 500）。"""
    real = plugins_service.list_plugins

    def _drop_article_writer(root=None):
        out = real(root)
        out["plugins"] = [i for i in out["plugins"]
                          if i["manifest"]["id"] != "article-writer"]
        return out

    monkeypatch.setattr(plugins_service, "list_plugins", _drop_article_writer)
    out = recipes_service.list_recipes()
    video = next(r for r in out["recipes"] if r["id"] == "recipe-video-to-article")
    assert video["ready"] is False and video["missing_plugins"] == ["article-writer"]


# ── ③ 保留 id 拒存（§2.1：recipes/preflight/runs 400 不落盘） ─────────────────


def test_reserved_pipeline_ids_reject_save(server, _isolate_home: Path) -> None:
    nodes = [{"id": "doc", "plugin": "doc-extract"}]
    for reserved in ("recipes", "preflight", "runs"):
        status, data = _call(server, "POST", "/api/pipelines",
                             {"id": reserved, "nodes": nodes, "confirm": True})
        assert status == 400 and "保留" in data["error"], reserved
        assert not (_isolate_home / "pipelines" / f"{reserved}.json").exists()
    # 对照：普通 id 照常可存（保留面不是一刀切）
    status, data = _call(server, "POST", "/api/pipelines",
                         {"id": "smoke-ok", "nodes": nodes, "confirm": True})
    assert status == 200 and data["ok"] is True
    assert (_isolate_home / "pipelines" / "smoke-ok.json").is_file()


# ── ④ GET /api/pipelines/<id> 内置配方只读回退（C7） ────────────────────────


def test_pipeline_detail_falls_back_to_builtin_recipe(server) -> None:
    status, detail = _call(server, "GET", "/api/pipelines/recipe-subtitle-to-article")
    assert (status, detail["id"], detail["name"]) == (
        200, "recipe-subtitle-to-article", "字幕文件 → 重点切片与成稿")
    assert [n["id"] for n in detail["nodes"]] == ["sub", "ks", "aw"]
    # 再水化：plugin 回完整 manifest（画布 in/out 类型数据源）
    first = detail["nodes"][0]["plugin"]
    assert first["id"] == "subtitle" and first["outputs"]["transcript"]["type"] == "segments"
    assert detail["warnings"] == [] and _call(server, "GET", "/api/pipelines/recipe-none")[0] == 404
    # 查找序：已存同名定义优先于内置配方
    _call(server, "POST", "/api/pipelines", {
        "id": "recipe-doc-extract", "confirm": True, "name": "用户自定义文档链",
        "nodes": [{"id": "doc", "plugin": "doc-extract"}]})
    status, detail = _call(server, "GET", "/api/pipelines/recipe-doc-extract")
    assert status == 200 and detail["name"] == "用户自定义文档链"


# ── ⑤ 预检：10 条混合素材 0 兼容 → can_run=false + 推荐配方（S1 验收） ────────


def test_preflight_zero_compatible_mixed_ten(tmp_path: Path, _isolate_home: Path) -> None:
    mids = [  # 6 条文本文档（.md，无一是字幕）+ 4 条图片素材
        _add_file_material(_isolate_home, f"doc{i:02d}", "text", f"note{i:02d}.md")
        for i in range(6)] + [
        _add_file_material(_isolate_home, f"img{i:02d}", "image", f"cover{i:02d}.png")
        for i in range(4)]
    out = _preflight(tmp_path, "recipe-subtitle-to-article", ",".join(mids))
    assert out["ok"] is True and out["can_run"] is False and "无兼容" in out["block_reason"]
    check = out["input_check"]
    assert check["total"] == 10 and check["compatible"] == [] and len(check["skipped"]) == 10
    assert check["skipped"][0]["reason"] == "首节点仅支持 .srt/.vtt"
    # 推荐配方：匹配该批素材后缀（.md → 文档提取；.png 谁也不匹配）
    assert out["suggested_recipes"] == ["recipe-doc-extract"]
    compute = out["compute"]
    assert compute["uses_ai"] is True and compute["ai_nodes_count"] == 2
    assert compute["estimated_llm_calls"] == 2 and compute["ai_configured"] is False
    safety = out["safety"]
    assert not safety["mutates_source_materials"] and not safety["writes_preview_material"]
    assert safety["output_scope"] == "preview_workspace"
    assert out["nodes_display"][0]["display_title"] == "解析字幕段落"


def test_preflight_compatible_true_when_ai_configured(tmp_path: Path, _isolate_home: Path) -> None:
    _add_ai_profile(_isolate_home)
    mid = _add_file_material(_isolate_home, "sub001", "text", "访谈字幕.srt",
                             "1\n00:00:01,000 --> 00:00:03,000\n\n一句话\n")
    out = _preflight(tmp_path, "recipe-subtitle-to-article", mid)
    assert out["can_run"] is True and out["block_reason"] is None
    assert out["input_check"]["total"] == 1 and out["input_check"]["skipped"] == []
    assert out["input_check"]["compatible"] == [
        {"id": "sub001", "title": "访谈字幕.srt", "type": "text", "ext": ".srt"}]
    assert out["suggested_recipes"] == [] and out["compute"]["ai_configured"] is True
    compute = out["compute"]
    assert {p["profile"] for p in compute["routed_profiles"]} == {"main"}
    assert "2 个 AI 节点" in compute["label"]
    first = out["nodes_display"][0]  # §2.2 人话卡：step_no/端口契约行
    assert first["id"] == "sub" and first["plugin_id"] == "subtitle" and first["step_no"] == 1
    assert first["ports_raw"] == "in: file/path → out: segments, number, string, file/path"


def test_preflight_video_recipe_ai_gate_and_sink_safety(tmp_path: Path, _isolate_home: Path) -> None:
    out = _preflight(tmp_path, "recipe-video-to-article")
    assert out["can_run"] is False and "AI" in out["block_reason"]  # 规则②：AI 未配置
    assert out["input_check"]["total"] == 0 and out["compute"]["ai_nodes_count"] == 2
    safety = out["safety"]
    assert safety["writes_preview_material"] is True  # 规则⑤：链尾 material-sink
    assert safety["output_scope"] == "material_preview" and "enabled=false" in safety["note"]
    assert [n["step_no"] for n in out["nodes_display"]] == [1, 2, 3, 4, 5]


def test_preflight_saved_pipeline_and_lookup_order(server, tmp_path: Path, _isolate_home: Path) -> None:
    status, _ = _call(server, "POST", "/api/pipelines", {
        "id": "smoke-doc", "name": "本地文档提取", "confirm": True,
        "nodes": [{"id": "doc", "plugin": "doc-extract"}]})
    assert status == 200
    mid = _add_file_material(_isolate_home, "note01", "text", "note01.md")
    out = _preflight(tmp_path, "smoke-doc", mid)
    assert out["pipeline_name"] == "本地文档提取"
    assert out["can_run"] is True  # 单节点纯本地：不受 AI 闸约束
    assert out["input_check"]["compatible"][0]["ext"] == ".md"
    assert out["compute"]["label"] == "纯本地处理 · 0 次大模型调用（免费）"


def test_preflight_contract_error_blocks_run(tmp_path: Path, _isolate_home: Path) -> None:
    """规则①：链上静态契约错（sink 在前，绕过保存面直落文件）→ can_run=false。"""
    (_isolate_home / "pipelines").mkdir()
    (_isolate_home / "pipelines" / "bad-chain.json").write_text(json.dumps({
        "id": "bad-chain", "name": "坏链",
        "nodes": [{"id": "sink", "plugin": "material-sink"},
                  {"id": "doc", "plugin": "doc-extract"}]}), encoding="utf-8")
    out = _preflight(tmp_path, "bad-chain")
    assert out["can_run"] is False and "契约校验未过" in out["block_reason"]


def test_preflight_validation_faces(tmp_path: Path, _isolate_home: Path) -> None:
    def _err(query: dict[str, list[str]]) -> _HttpError:
        with pytest.raises(_HttpError) as info:
            recipes_actions._pipelines_preflight_payload(_ctx(tmp_path), query)
        return info.value

    assert _err({}).code == 400
    assert _err({"id": ["bad id!"]}).code == 400
    assert _err({"id": ["no-such-pl"]}).code == 404
    # mids 上限 50：51 项 → 400；恰好 50 项（均不存在）→ 200 全 skipped
    over = _err({"id": ["recipe-doc-extract"], "mids": [",".join(f"m{i}" for i in range(51))]})
    assert over.code == 400 and "50" in over.message
    out = _preflight(tmp_path, "recipe-doc-extract", ",".join(f"m{i}" for i in range(50)))
    assert out["input_check"]["total"] == 50
    assert out["input_check"]["skipped"][0]["reason"] == "素材不存在或已删"
    # 去重保序：重复 id 计一次
    assert _preflight(tmp_path, "recipe-doc-extract", "dup1,dup1")["input_check"]["total"] == 1


# ── ⑥ 运行：内置配方回退 + material_ids 自动绑定首节点（C7，S1 验收） ────────


def test_run_binds_first_compatible_material_path(server, _isolate_home: Path) -> None:
    mid = _add_file_material(_isolate_home, "bind01", "text", "bind01.md",
                             "# 绑定\n\n这条素材应被自动注入 doc_path。")
    status, data = _call(server, "POST", "/api/pipelines/run", {
        "id": "recipe-doc-extract", "confirm": True,
        "config_overrides": {"doc": {"material_ids": [mid]}}})
    assert status == 200 and data["ok"] is True and data["run_id"]
    assert _wait_job_done(server, data["job_id"])["status"] == "done"
    meta = _run_meta(_isolate_home, data["run_id"])
    expected = (_isolate_home / "materials" / "files" / "bind01.md").resolve()
    assert meta["nodes"] == ["doc"] and meta["plugins"] == ["doc-extract"]
    assert meta["status"] == "done" and meta["steps"][0]["status"] == "ok"
    spec = meta["node_specs"][0]
    assert spec["inputs"]["doc_path"] == str(expected)
    assert "material_ids" not in (spec.get("config") or {})  # 不落节点 config


def test_run_recipe_unknown_and_confirm_and_zero_compatible(server, _isolate_home: Path) -> None:
    assert _call(server, "POST", "/api/pipelines/run",
                 {"id": "recipe-none", "confirm": True})[0] == 404
    status, data = _call(server, "POST", "/api/pipelines/run", {"id": "recipe-doc-extract"})
    assert status == 400 and "confirm" in data["error"]
    # 0 兼容（.md 素材喂字幕配方）→ 400 可读拒绝，零 run 零 job
    mid = _add_file_material(_isolate_home, "mdonly", "text", "mdonly.md")
    status, data = _call(server, "POST", "/api/pipelines/run", {
        "id": "recipe-subtitle-to-article", "confirm": True,
        "config_overrides": {"sub": {"material_ids": [mid]}}})
    assert status == 400 and "无兼容" in data["error"]
    assert not (_isolate_home / "pipeline_runs").exists()
    # material_ids 非法形状 → 400
    status, data = _call(server, "POST", "/api/pipelines/run", {
        "id": "recipe-doc-extract", "confirm": True,
        "config_overrides": {"doc": {"material_ids": "not-a-list"}}})
    assert status == 400 and "material_ids" in data["error"]


def test_run_recipe_without_binding_unchanged(server, _isolate_home: Path) -> None:
    """OPT-06：不带 material_ids 的配方运行，内层流水线 failed 时外层 job 同步标 failed（附 failed_at/detail）。"""
    status, data = _call(server, "POST", "/api/pipelines/run", {
        "id": "recipe-doc-extract", "confirm": True,
        "config_overrides": {"doc": {"min_chars_per_page": 1}}})
    assert status == 200 and data["run_id"]
    job = _wait_job_done(server, data["job_id"])
    assert job["status"] == "failed"
    assert "doc" in (job.get("error") or "")
    assert job["result"]["failed_at"] == "doc"
    meta = _run_meta(_isolate_home, data["run_id"])
    assert meta["status"] == "failed" and meta["failed_at"] == "doc"
    assert "doc_path" in meta["steps"][0]["detail"]  # 无输入 → 可读失败
    assert meta["node_specs"][0]["inputs"] == {}  # wiring 恒四键形状——无绑定时为空
    assert meta["node_specs"][0]["config"] == {"min_chars_per_page": 1}


def test_preflight_blocks_when_required_file_port_missing(tmp_path: Path, _isolate_home: Path) -> None:
    """OPT-07：未传 mids 且首节点有必填无默认 file/path 端口时，can_run=false + 中文 block_reason。"""
    out = _preflight(tmp_path, "recipe-doc-extract")
    assert out["ok"] is True
    assert out["can_run"] is False
    assert out["block_reason"] and "勾选至少 1 份文档" in out["block_reason"]
    assert ".pdf" in out["block_reason"] and ".docx" in out["block_reason"] and ".md" in out["block_reason"]

    # 已直供首节点 inputs.doc_path 的自定义流水线不阻断
    (_isolate_home / "pipelines").mkdir(parents=True, exist_ok=True)
    (_isolate_home / "pipelines" / "wired-doc.json").write_text(json.dumps({
        "id": "wired-doc", "name": "已直供路径文档链",
        "nodes": [{"id": "doc", "plugin": "doc-extract", "inputs": {"doc_path": "/tmp/demo.md"}}],
    }), encoding="utf-8")
    wired = _preflight(tmp_path, "wired-doc")
    assert wired["can_run"] is True and wired["block_reason"] is None


def test_run_accepts_inputs_and_top_level_material_ids(server, _isolate_home: Path) -> None:
    """OPT-07：POST /api/pipelines/run 兼容 inputs（file/doc_path/material_ids）与 config_overrides 首节点绑定。"""
    mid = _add_file_material(_isolate_home, "inp01", "text", "inp01.md", "# 标题\n\n正文通过 inputs 注入。")
    file_path = str((_isolate_home / "materials" / "files" / "inp01.md").resolve())

    # 1) inputs.file 自动映射到首节点必填端口 doc_path
    st1, d1 = _call(server, "POST", "/api/pipelines/run", {
        "id": "recipe-doc-extract", "confirm": True, "inputs": {"file": file_path}})
    assert st1 == 200 and _wait_job_done(server, d1["job_id"])["status"] == "done"
    assert _run_meta(_isolate_home, d1["run_id"])["node_specs"][0]["inputs"]["doc_path"] == file_path

    # 2) inputs.material_ids 自动绑定首条兼容素材路径
    st2, d2 = _call(server, "POST", "/api/pipelines/run", {
        "id": "recipe-doc-extract", "confirm": True, "inputs": {"material_ids": [mid]}})
    assert st2 == 200 and _wait_job_done(server, d2["job_id"])["status"] == "done"
    assert _run_meta(_isolate_home, d2["run_id"])["node_specs"][0]["inputs"]["doc_path"] == file_path


# ── ⑦ 素材路径安全边界（C7：local_path 只认素材仓/KB 根内真实文件） ───────────


def test_material_local_file_boundary(_isolate_home: Path) -> None:
    files = _isolate_home / "materials" / "files"
    files.mkdir(parents=True)
    (files / "real.md").write_text("x", encoding="utf-8")
    # 素材仓内真实文件 / 不存在 / 越界逃逸 / 绝对路径 / 无 local_path
    cases = [
        ({"local_path": "materials/files/real.md"}, True),
        ({"local_path": "materials/files/missing.md"}, False),
        ({"local_path": "materials/../../etc/hosts"}, False),
        ({"local_path": "/etc/hosts"}, False), ({}, False)]
    for i, (payload, ok) in enumerate(cases):  # 逐 case 直调解析函数
        material = material_model.make_material(
            mtype="text", source_id="pipeline-ux", uri=f"ux://{i}",
            material_id=f"b{i:011d}", payload=payload,
            fetched_at="2026-12-10T00:00:00")
        path = recipes_service._material_local_file(material)
        assert (path is not None) is ok, payload
    # 越界/绝对路径素材在预检里全部 skipped（不 500 不猜测）
    materials_service.add_material(material_model.make_material(
        mtype="text", source_id="pipeline-ux", uri="ux://escape",
        material_id="esc000000001", payload={"local_path": "/etc/hosts"},
        fetched_at="2026-12-10T00:00:00"))
    out = recipes_service.preflight_pipeline("recipe-doc-extract", ["esc000000001"])
    assert out["input_check"]["skipped"][0]["reason"] == "无本地文件（链接/正文类素材不能作输入文件）"
