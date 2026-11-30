"""提示词中心 HTTP 面测试（W1 第 4 条，设计 §6.1 本批四条 POST + 两 GET）。

覆盖（全部走真实 stdlib HTTP server，不 mock 传输层）：
  - confirm 闸门：四条 POST 缺 confirm → 400，带 confirm → 正常；
  - 参数错误 400（缺必填 / 形状错 / 类型错），业务失败 200 + {ok:false}（三类：
    「内容无变化」「提示词不存在」「版本不存在」）；
  - 完整链：新建 → 列表 → 详情 → 改正文（v2）→ 星标 → 恢复 v1（v3）→ 删除；
  - 两 GET 的筛选参数（kind/q/tag/starred/sort 与非法值 400）；
  - 契约锁：本批四条 POST / 两 GET 都在后端路由面内（防「文档登记、代码没接」）。

W1 缺陷修复批（D7/D8/D9）的 HTTP 面：真实 ThreadingHTTPServer 下同一 tick 并发
保存全部 200 且一版不丢；同一载荷（带首尾空白）重发报「内容无变化」而非追加版本；
星标后列表顺序不动。

W3 AI 起草（2026-11-30，设计 §6.1/§7.2/§八）的 HTTP 面：`prompt_copilot` 受 confirm
闸门管；入参错 400；对话能力未配置 / 预算触顶 / 调用失败 / LLM 返回结构不可用都是
200 + `{ok:false, error}`（不 5xx，错误文本过脱敏管道）；起草与打磨只回草稿，提示词
库零新增（端到端场景 5、7 的后端半边——「输入保留」是前端状态）。

W4 导入导出与起步模板（2026-11-30，设计 §3.1 F7/F8、§4.4、§6.1）的 HTTP 面：导出
`GET /api/prompts/export?ids=`（不需 confirm；全库或指定 id）；导入 `prompt_import`
（受 confirm 闸门管；入参错 400 且一条不写；缺省冲突策略 skip）；`prompt_seed`
幂等、不覆盖用户改过的记录；三条路由都在后端路由面内。

隔离：`MUSESPIRAL_HOME` 指向 tmp_path（服务层目录归 config.home_dir()），
所以用例绝不读写真实 `~/.musespiral`。
"""
from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest

from musespiral import studio
from musespiral.infra import media_prompt_store as store
from musespiral.studio.actions import _ACTION_ROUTES
from musespiral.studio.routing import _GET_ROUTES


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "musespiral-home"
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    return home


@pytest.fixture
def studio_root(tmp_path: Path) -> Path:
    root = tmp_path / "articles"
    root.mkdir()
    return root


@pytest.fixture
def server(studio_root: Path):
    httpd = studio.make_server(studio_root, port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def _request(server, method: str, path: str, body=None):
    _, port = server.server_address[:2]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers, payload = {}, None
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp.status, json.loads(data.decode("utf-8"))


def _post(server, path: str, body: dict):
    """带 confirm:true 的动作调用（闸门是全局的，正确调用方永远带它）。"""
    return _request(server, "POST", path, {**body, "confirm": True})


def _get(server, path: str, params: dict[str, str] | None = None):
    """GET 调用：`params` 走 urllib 编码（中文标签/搜索词的真实形态）。"""
    if params:
        from urllib.parse import quote

        query = "&".join(f"{quote(str(k))}={quote(str(v))}" for k, v in params.items())
        path = f"{path}?{query}"
    return _request(server, "GET", path)


def _save(server, **body):
    payload = {"title": "文章头图", "body": "一张关于{{主题}}的插画", "tags": ["配图"]}
    payload.update(body)
    status, data = _post(server, "/api/action/prompt_save", payload)
    return status, data


# ── confirm 闸门 ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "path,body",
    [
        ("/api/action/prompt_save", {"title": "t", "body": "x"}),
        ("/api/action/prompt_delete", {"id": "some-id"}),
        ("/api/action/prompt_star", {"id": "some-id", "starred": True}),
        ("/api/action/prompt_restore", {"id": "some-id", "version": 1}),
        # W2（2026-11-30）：从预览回填——同样受全局 confirm 闸门管
        ("/api/action/prompt_from_preview", {"preview_id": "aaaabbbbccccdddd"}),
        # W3（2026-11-30）：AI 起草 / 打磨——同样受全局 confirm 闸门管
        ("/api/action/prompt_copilot", {"mode": "compose", "idea": "一只橘猫"}),
        # W4（2026-11-30）：导入 / 载入起步模板——写库动作，同样受全局 confirm 闸门管
        ("/api/action/prompt_import", {"items": []}),
        ("/api/action/prompt_seed", {}),
    ],
)
def test_post_requires_confirm(server, path: str, body: dict) -> None:
    """人审闸门：缺 confirm 一律 400（server 全局收口，动作面无例外）。"""
    status, data = _request(server, "POST", path, body)
    assert status == 400
    assert data["ok"] is False and "confirm" in data["error"]


def test_get_does_not_require_confirm(server) -> None:
    status, data = _get(server, "/api/prompts")
    assert status == 200 and data["ok"] is True


# ── 完整链 ─────────────────────────────────────────────────────────


def test_full_lifecycle_over_http(server) -> None:
    """新建 → 列表 → 详情 → 改正文 → 星标 → 恢复 → 删除（一条链走通）。"""
    status, created = _save(server, slots={"主题": {"label": "文章主题"}})
    assert status == 200 and created["ok"] is True and created["created"] is True
    assert created["version"] == 1 and created["evicted"] is None
    pid = created["id"]

    status, listed = _get(server, "/api/prompts")
    assert status == 200
    assert [p.name for p in store.record_paths()] == [f"{pid}.json"]  # 磁盘取证
    assert listed["total"] == 1
    assert [item["id"] for item in listed["items"]] == [pid]
    assert listed["items"][0]["excerpt"] == "一张关于{{主题}}的插画"

    status, detail = _get(server, f"/api/prompt?id={pid}")
    assert status == 200 and detail["ok"] is True
    assert detail["record"]["versions"][0]["body"] == "一张关于{{主题}}的插画"

    status, second = _post(
        server, "/api/action/prompt_save",
        {"id": pid, "title": "文章头图", "body": "换个说法", "message": "改正文"},
    )
    assert status == 200 and second["version"] == 2 and second["created"] is False

    status, starred = _post(server, "/api/action/prompt_star", {"id": pid, "starred": True})
    assert status == 200 and starred == {"ok": True, "starred": True}

    status, restored = _post(
        server, "/api/action/prompt_restore", {"id": pid, "version": 1}
    )
    assert status == 200 and restored["version"] == 3 and restored["evicted"] is None

    status, detail = _get(server, f"/api/prompt?id={pid}")
    record = detail["record"]
    assert [v["v"] for v in record["versions"]] == [1, 2, 3]
    assert record["active"] == 3
    assert record["versions"][-1]["body"] == "一张关于{{主题}}的插画"  # 恢复到 v1 的内容
    assert record["starred"] is True

    status, deleted = _post(server, "/api/action/prompt_delete", {"id": pid})
    assert status == 200 and deleted == {"ok": True}
    assert not store.record_path(pid).exists()
    assert _get(server, "/api/prompts")[1]["total"] == 0


# ── 业务失败：200 + ok:false ───────────────────────────────────────


def test_unchanged_body_is_200_with_ok_false(server) -> None:
    """§6.1 明文：正文与当前版相同 → 200 `{ok:false, error:"内容无变化"}`。"""
    _, created = _save(server)
    status, data = _post(
        server, "/api/action/prompt_save",
        {"id": created["id"], "title": "文章头图", "body": "一张关于{{主题}}的插画"},
    )
    assert status == 200
    assert data == {"ok": False, "error": "内容无变化"}


def test_missing_prompt_is_200_with_ok_false(server) -> None:
    for path, body in (
        ("/api/action/prompt_delete", {"id": "never-existed"}),
        ("/api/action/prompt_star", {"id": "never-existed", "starred": True}),
        ("/api/action/prompt_restore", {"id": "never-existed", "version": 1}),
    ):
        status, data = _post(server, path, body)
        assert status == 200 and data["ok"] is False, path
        assert "不存在" in data["error"]
    status, data = _get(server, "/api/prompt?id=never-existed")
    assert status == 200 and data["ok"] is False and "不存在" in data["error"]


def test_restore_unknown_version_is_200_with_ok_false(server) -> None:
    _, created = _save(server)
    status, data = _post(
        server, "/api/action/prompt_restore", {"id": created["id"], "version": 9}
    )
    assert status == 200 and data["ok"] is False
    assert "版本不存在" in data["error"]


# ── 参数错误：400 ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "path,body,fragment",
    [
        ("/api/action/prompt_save", {"body": "x"}, "title"),
        ("/api/action/prompt_save", {"title": "t"}, "body"),
        ("/api/action/prompt_save", {"title": "t", "body": "x", "kind": "audio"}, "kind"),
        ("/api/action/prompt_save", {"title": "t", "body": "x", "tags": "配图"}, "tags"),
        ("/api/action/prompt_save", {"id": 7, "title": "t", "body": "x"}, "id"),
        ("/api/action/prompt_save", {"id": "Bad Shape", "title": "t", "body": "x"}, "kebab"),
        ("/api/action/prompt_delete", {}, "id"),
        ("/api/action/prompt_delete", {"id": "  "}, "id"),
        ("/api/action/prompt_star", {"id": "a"}, "starred"),
        ("/api/action/prompt_star", {"id": "a", "starred": "yes"}, "starred"),
        ("/api/action/prompt_restore", {"id": "a"}, "version"),
        ("/api/action/prompt_restore", {"id": "a", "version": "1"}, "version"),
        ("/api/action/prompt_restore", {"id": "a", "version": True}, "version"),
    ],
)
def test_bad_inputs_are_400(server, path: str, body: dict, fragment: str) -> None:
    status, data = _post(server, path, body)
    assert status == 400, (path, body, data)
    assert data["ok"] is False
    assert fragment in data["error"]


def test_params_with_model_key_is_400(server) -> None:
    """§6.4：记录只存档案键，`model` 不得落盘——HTTP 面同样 400。"""
    status, data = _save(server, params={"model": "某图像模型"})
    assert status == 400 and data["ok"] is False
    assert "model" in data["error"]
    assert not store.record_paths()


def test_bad_list_query_values_are_400(server) -> None:
    assert _get(server, "/api/prompts?kind=audio")[0] == 400
    assert _get(server, "/api/prompts?sort=size")[0] == 400
    assert _get(server, "/api/prompt")[0] == 400  # 缺 id


# ── GET 筛选 ───────────────────────────────────────────────────────


def test_list_filters_over_http(server) -> None:
    _save(server, title="图像一", body="a", kind="image", tags=["配图"])
    _save(server, title="视频一", body="b", kind="video", tags=["片头"])
    _, starred = _save(server, title="图像二", body="c", tags=["配图"])
    _post(server, "/api/action/prompt_star", {"id": starred["id"], "starred": True})

    assert {i["title"] for i in _get(server, "/api/prompts?kind=image")[1]["items"]} == {
        "图像一", "图像二",
    }
    assert [i["title"] for i in _get(server, "/api/prompts?kind=video")[1]["items"]] == ["视频一"]
    # 中文参数按真实形态 URL 编码（未编码的裸中文不是合法请求行，测它没有意义）
    assert len(store.record_paths()) == 3  # 磁盘取证：三个筛选都不影响落盘
    assert {i["title"] for i in _get(server, "/api/prompts", {"tag": "配图"})[1]["items"]} == {
        "图像一", "图像二",
    }
    assert [i["title"] for i in _get(server, "/api/prompts?starred=1")[1]["items"]] == ["图像二"]
    assert _get(server, "/api/prompts", {"q": "视频"})[1]["total"] == 1
    assert _get(server, "/api/prompts", {"q": "根本不存在的词"})[1]["total"] == 0
    assert [i["title"] for i in _get(server, "/api/prompts?sort=title")[1]["items"]] == [
        "图像一", "图像二", "视频一",
    ]


def test_starred_absent_does_not_filter(server) -> None:
    """`starred` 缺省/假值不当成「只看星标」——否则默认列表会是空的。"""
    _save(server, title="未星标")
    assert len(store.record_paths()) == 1  # 磁盘取证：确实有一条
    for path in ("/api/prompts", "/api/prompts?starred=0", "/api/prompts?starred=no"):
        items = _get(server, path)[1]["items"]
        assert [i["title"] for i in items] == ["未星标"], path


# ── 契约面 ─────────────────────────────────────────────────────────


def test_new_routes_are_registered_in_backend_surface() -> None:
    """本批六条端点确实在后端路由面内（防「文档登记、代码没接」）。"""
    for path in (
        "/api/action/prompt_save",
        "/api/action/prompt_delete",
        "/api/action/prompt_star",
        "/api/action/prompt_restore",
    ):
        assert path in _ACTION_ROUTES, path
    for path in ("/api/prompts", "/api/prompt"):
        assert path in _GET_ROUTES, path


def test_get_routes_reject_post_and_vice_versa(server) -> None:
    """方法语义：GET 两个只认 GET（POST 过去是 405 或动作面缺失），动作只认 POST。"""
    assert _request(server, "POST", "/api/prompts", {"confirm": True})[0] == 405
    status, data = _get(server, "/api/action/prompt_star")
    assert status == 405 and data["ok"] is False


# ── W1 缺陷修复批（D7/D8/D9）─────────────────────────────────────


def test_concurrent_saves_over_http_all_succeed(server) -> None:
    """D7：真实 ThreadingHTTPServer 下同一 tick 并发保存同一条记录——全部 200、
    没有 500（旧实现撞 <id>.json.tmp 报 Errno 2）、追加的版本一版不丢。"""
    _, created = _save(server)
    pid = created["id"]
    count = 4  # HTTPServer 的监听 backlog 缺省 5，同时连接数不超过它
    for round_no in range(4):
        barrier = threading.Barrier(count)
        outcomes: list = [None] * count

        def fire(index: int) -> None:
            barrier.wait()
            outcomes[index] = _post(
                server, "/api/action/prompt_save",
                {"id": pid, "title": "文章头图", "body": f"并发正文 r{round_no} {index}"},
            )

        threads = [threading.Thread(target=fire, args=(index,)) for index in range(count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        assert not any(thread.is_alive() for thread in threads), "请求卡死（疑似死锁）"
        assert [o[0] for o in outcomes] == [200] * count, outcomes
        assert all(o[1]["ok"] is True for o in outcomes), outcomes
    record = _get(server, f"/api/prompt?id={pid}")[1]["record"]
    assert len(record["versions"]) == 1 + count * 4  # 16 次并发保存一版不丢
    assert record["versions"][-1]["v"] == 1 + count * 4
    assert not [p for p in store.prompts_dir().iterdir() if p.name.endswith(".tmp")]


def test_padded_resend_over_http_is_unchanged(server) -> None:
    """D8：同一载荷（负向/备注带首尾空白）重发 → 200 `{ok:false, "内容无变化"}`，
    版本数不动（旧实现每发一次多一版）。"""
    _, created = _save(server, negative="水印")
    payload = {
        "id": created["id"], "title": "文章头图", "body": "一张关于{{主题}}的插画",
        "negative": " 水印 ", "notes": " 备注 ",
    }
    status, first = _post(server, "/api/action/prompt_save", payload)
    assert status == 200 and first["ok"] is True and first["version"] == 1
    for _ in range(2):
        status, again = _post(server, "/api/action/prompt_save", payload)
        assert status == 200 and again == {"ok": False, "error": "内容无变化"}
    record = _get(server, f"/api/prompt?id={created['id']}")[1]["record"]
    assert len(record["versions"]) == 1
    assert record["notes"] == "备注" and record["versions"][0]["negative"] == "水印"


def test_star_over_http_keeps_list_order(server) -> None:
    """D9：星标后列表（缺省按 updated 排序）顺序不动，那一行的 updated_at 不变。"""
    _, older = _save(server, title="旧", body="a")
    _, newer = _save(server, title="新", body="b")
    path = store.record_path(older["id"])
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["updated_at"] = raw["created_at"] = "2026-01-01T00:00:00"  # 把旧记录的时钟拨到过去
    store.write_json(path, raw)
    assert [i["id"] for i in _get(server, "/api/prompts")[1]["items"]] == [newer["id"], older["id"]]
    status, starred = _post(server, "/api/action/prompt_star", {"id": older["id"], "starred": True})
    assert status == 200 and starred == {"ok": True, "starred": True}
    items = _get(server, "/api/prompts")[1]["items"]
    assert [i["id"] for i in items] == [newer["id"], older["id"]]
    assert items[1]["starred"] is True and items[1]["updated_at"] == "2026-01-01T00:00:00"


# ── W2 接入生成的路由面（2026-11-30）─────────────────────────────


def test_prompt_from_preview_route_is_registered() -> None:
    """契约面：`prompt_from_preview`（W2 新增）在后端动作表内；GET 面本批零新增。"""
    assert "/api/action/prompt_from_preview" in _ACTION_ROUTES
    assert "/api/action/prompt_from_preview" not in _GET_ROUTES


def test_prompt_from_preview_over_http_full_chain(server) -> None:
    """建记录 → 写预览旁车 → 存为提示词 → 列表出现来源 history 的新记录。"""
    from musespiral.services import media_gen_service

    _, created = _save(server, title="原始父本")
    assert created["ok"] is True  # 先有一条无关记录（证明回填不覆盖它）

    preview_id = "abcdef0123456789"
    sidecar_dir = media_gen_service.preview_dir()
    sidecar_dir.mkdir(parents=True, exist_ok=True)
    (sidecar_dir / f"{preview_id}.json").write_text(
        json.dumps({
            "prompt": "雨夜霓虹的城市街景",
            "provider": "siliconflow", "model": "某图像模型",
            "generated_at": "2026-11-30T12:00:00", "size": "1024x1024",
            "profile": "fluxbox",
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    start, data = _post(server, "/api/action/prompt_from_preview",
                        {"preview_id": preview_id, "title": "雨夜"})
    assert start == 200 and data["ok"] is True and data["version"] == 1
    assert data["id"] != created["id"]  # 新建，不是改既有

    _, detail = _get(server, f"/api/prompt?id={data['id']}")
    record = detail["record"]
    assert record["source"] == {"origin": "history", "ref": preview_id}
    assert record["versions"][0]["body"] == "雨夜霓虹的城市街景"
    assert record["params"] == {"size": "1024x1024", "profile": "fluxbox"}
    assert record["title"] == "雨夜"
    # 列表里两条都在（原有那条没被动过）
    assert {i["id"] for i in _get(server, "/api/prompts")[1]["items"]} == {
        created["id"], data["id"],
    }
    assert len(store.record_paths()) == 2  # 磁盘取证


def test_prompt_from_preview_400_when_preview_gone(server) -> None:
    """预览过期/不存在 → 400 可读（预览是临时态：这是形参失效，不是业务态）。"""
    status, data = _post(server, "/api/action/prompt_from_preview",
                         {"preview_id": "aaaabbbbccccdddd"})
    assert status == 400 and data["ok"] is False
    assert "预览不存在" in data["error"]
    assert not store.record_paths()  # 没有留下半条记录


# ── W2 评审修正（2026-11-30）：端到端场景 6 的「界面有一句说明」────────


def _media_profile(name: str, model: str, *, set_default: bool = True) -> None:
    """隔离 home 下写一份 media 档案（MUSESPIRAL_HOME 由 autouse 夹具指向 tmp）。"""
    from musespiral.infra.ai.profiles import save_media_profile

    save_media_profile(
        name, "https://example.invalid/v1", "sk-test-canary", model, set_default=set_default
    )


# 场景 6：负向填了内容但档案是 FLUX 系 → 请求不带负向，界面有一句说明（hint 由读面带给前端）


def test_prompt_detail_carries_negative_policy(server) -> None:
    """`GET /api/prompt` 多带 `negative_policy`：按生效档案的模型查方言表（§4.3）。

    - 没有任何媒体档案 → 兜底方言（未核实=不发）；
    - media_default 是 FLUX 系 → `unsupported`，hint 里有「不支持负向提示」；
    - 记录自己指定了别的档案 → 跟记录的档案走，不跟 default；
    - 记录不存在 → 业务失败载荷里没有这个键。
    """
    _, created = _save(server, negative="水印, 模糊")
    pid = created["id"]

    _, detail = _get(server, f"/api/prompt?id={pid}")
    bare = detail["negative_policy"]
    assert set(bare) == {"send", "dialect", "negative", "hint"}
    assert bare["send"] is False and bare["dialect"] == "generic" and bare["negative"] == "unknown"
    assert "尚未核实" in bare["hint"]

    _media_profile("fluxbox", "FLUX.1-schnell")
    policy = _get(server, f"/api/prompt?id={pid}")[1]["negative_policy"]
    assert policy["send"] is False and policy["dialect"] == "flux"
    assert policy["negative"] == "unsupported"
    assert "不支持负向提示" in policy["hint"] and "不会随请求发送" in policy["hint"]

    _media_profile("otherbox", "some-image-model", set_default=False)
    _, created2 = _save(server, title="指定档案", params={"profile": "otherbox"})
    policy2 = _get(server, f"/api/prompt?id={created2['id']}")[1]["negative_policy"]
    assert policy2["dialect"] == "generic" and policy2["negative"] == "unknown"

    _, missing = _get(server, "/api/prompt?id=never-existed")
    assert missing["ok"] is False and "negative_policy" not in missing


# ── W3 AI 起草的路由面（2026-11-30，设计 §6.1/§6.4/§7.2/§八）──────────

COPILOT = "/api/action/prompt_copilot"
_COMPOSE_REPLY = json.dumps(
    {"candidates": [{"title": "窗边午睡", "body": "晨光里趴在窗台的橘猫", "negative": ""}]},
    ensure_ascii=False,
)
_REFINE_REPLY = json.dumps({
    "critique": ["没写构图", "光线含糊", "风格不明确"],
    "candidates": [{"title": "改写版", "body": "改写后的画面", "negative": ""}],
}, ensure_ascii=False)
_CANARY_KEY = "sk-e3-canary-7c1d5"


def _chat_profile() -> None:
    """隔离 home 下写一个对话档案（起草 / 打磨走 chat 域；与 media 域同文件不同命名空间）。"""
    from musespiral.infra.ai.profiles import save_ai_profile

    save_ai_profile("local", "http://127.0.0.1:9/v1", "", "mock", set_default=True)


def _fake_chat(replies: list[str]):
    """gateway 形态假件（经 `_real_chat` 猴补，签名=client.chat）：按序返回，用完保持最后一条。"""
    calls: list[dict] = []

    def fake(messages, *, task, temperature=0.6, timeout=120, profile=None, model=None):
        calls.append({"task": task, "content": messages[0]["content"]})
        return replies[min(len(calls) - 1, len(replies) - 1)]

    return fake, calls


def test_prompt_copilot_route_is_registered() -> None:
    """契约面：`prompt_copilot`（W3 新增）在后端动作表内、不在 GET 面。"""
    assert COPILOT in _ACTION_ROUTES
    assert COPILOT not in _GET_ROUTES


def test_prompt_copilot_only_accepts_post(server) -> None:
    assert _get(server, COPILOT)[0] == 405


@pytest.mark.parametrize("body,fragment", [
    ({}, "mode"),
    ({"mode": "polish", "idea": "一只橘猫"}, "mode"),
    ({"mode": "compose"}, "idea"),
    ({"mode": "refine"}, "prompt"),
    ({"mode": "compose", "idea": "一只橘猫", "count": 4}, "count"),
    ({"mode": "compose", "idea": "一只橘猫", "lang": "fr"}, "lang"),
    ({"mode": "compose", "idea": "一只橘猫", "reroll": "yes"}, "reroll"),
    ({"mode": "compose", "kind": "video", "idea": "片头"}, "图像"),
    # 可选 profile 决定「目标模型说明」取哪个档案的方言：**类型**错才 400；
    # 档案不存在 / 没配齐不 400（回落 media_default，见
    # test_prompt_copilot_ignores_unusable_note_profile——评审 2026-11-30 第 3 条）
    ({"mode": "compose", "idea": "一只橘猫", "profile": 7}, "profile"),
])
def test_prompt_copilot_bad_inputs_are_400(server, body: dict, fragment: str) -> None:
    status, data = _post(server, COPILOT, body)
    assert status == 400, (body, data)
    assert data["ok"] is False and fragment in data["error"], (body, data)
    assert not store.record_paths()


def test_prompt_copilot_unconfigured_is_200_ok_false_and_readable(server) -> None:
    """端到端场景 7 的后端半边：没配对话模型 → 200 + `ok:false` + 可读中文（说清能做什么）。

    只配了出图档案（media 域）不算配置过对话能力——错误里点明两者分开；不 5xx、不写库。
    「输入保留、可重试」是前端状态：本接口对同一请求幂等地再报一次同样的错。
    """
    _media_profile("box", "some-image-model")
    for _ in range(2):
        status, data = _post(server, COPILOT, {"mode": "compose", "idea": "一只橘猫"})
        assert status == 200 and data["ok"] is False
        assert data["error"].startswith("AI 未配置"), data
        assert "musespiral ai config" in data["error"], "错误要说清楚能做什么"
        assert set(data) == {"ok", "error"}
    assert _get(server, "/api/prompts")[1]["total"] == 0
    assert not store.record_paths()


def test_prompt_copilot_returns_drafts_without_touching_the_library(
    server, studio_root: Path, _isolate_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """起草与打磨各走各的任务键、只回草稿；提示词库零新增、工作目录零写入、不建 job。"""
    from musespiral.infra.ai import gateway

    _chat_profile()
    _media_profile("box", "FLUX.1-schnell")  # 生效档案是「不支持负向提示」的方言
    fake, calls = _fake_chat([_COMPOSE_REPLY, _REFINE_REPLY])
    monkeypatch.setattr(gateway, "_real_chat", fake)
    before = sorted(p.name for p in studio_root.rglob("*"))

    status, composed = _post(server, COPILOT, {
        "mode": "compose", "kind": "image", "idea": "一只橘猫", "count": 1, "lang": "zh",
    })
    assert status == 200 and composed == {
        "ok": True,
        "candidates": [{"title": "窗边午睡", "body": "晨光里趴在窗台的橘猫", "negative": ""}],
    }
    status, refined = _post(server, COPILOT, {
        "mode": "refine", "prompt": "一只猫", "feedback": "太暗了",
    })
    assert status == 200 and refined == {
        "ok": True,
        "critique": ["没写构图", "光线含糊", "风格不明确"],
        "candidates": [{"title": "改写版", "body": "改写后的画面", "negative": ""}],
    }

    assert [call["task"] for call in calls] == ["prompt_compose", "prompt_refine"]
    # 输入都进了消息；模型差异以数据形式进消息（方言表的 hint，按生效档案算）
    assert "【一句话想法】\n一只橘猫" in calls[0]["content"] and "【候选数量】1" in calls[0]["content"]
    assert "【目标模型说明】负向提示：不支持。" in calls[0]["content"]
    assert "【当前提示词】\n一只猫" in calls[1]["content"] and "【哪里不满意】\n太暗了" in calls[1]["content"]
    # 草稿不落盘
    assert _get(server, "/api/prompts")[1]["total"] == 0 and not store.record_paths()
    assert sorted(p.name for p in studio_root.rglob("*")) == before
    assert not (_isolate_home / "jobs.jsonl").exists(), "同步形态不得建 job（job result 即留痕）"


def test_prompt_copilot_profile_picks_the_dialect_note(
    server, monkeypatch: pytest.MonkeyPatch
) -> None:
    """请求里的 `profile` 决定方言说明取哪个档案：指定档案与 media_default 不同时，跟请求走。"""
    from musespiral.infra.ai import gateway

    _chat_profile()
    _media_profile("plain", "some-image-model")  # media_default：未核实的方言
    _media_profile("fluxbox", "FLUX.1-schnell", set_default=False)
    fake, calls = _fake_chat([_COMPOSE_REPLY])
    monkeypatch.setattr(gateway, "_real_chat", fake)

    status, data = _post(server, COPILOT, {"mode": "compose", "idea": "一只橘猫"})
    assert status == 200 and data["ok"] is True
    assert "【目标模型说明】负向提示：未核实。" in calls[0]["content"]

    status, data = _post(server, COPILOT, {"mode": "compose", "idea": "一只橘猫", "profile": "fluxbox"})
    assert status == 200 and data["ok"] is True
    assert "【目标模型说明】负向提示：不支持。" in calls[1]["content"]


def test_prompt_copilot_bad_json_is_200_ok_false_not_5xx(server, monkeypatch: pytest.MonkeyPatch) -> None:
    """§八：LLM 返回先过结构校验，坏结构按业务失败处理（200 + ok:false），不 5xx、不写库。"""
    from musespiral.infra.ai import gateway

    _chat_profile()
    fake, _ = _fake_chat(["抱歉，我今天只能用散文回答。"])
    monkeypatch.setattr(gateway, "_real_chat", fake)
    status, data = _post(server, COPILOT, {"mode": "compose", "idea": "一只橘猫"})
    assert status == 200 and data["ok"] is False
    assert data["error"].startswith("AI 返回的不是 JSON"), data
    assert not store.record_paths()


def test_prompt_copilot_budget_exceeded_is_200_ok_false(server, monkeypatch: pytest.MonkeyPatch) -> None:
    """日预算触顶：可读中文（任务名 / 已用 / 上限 / 怎么调），不 5xx；超限后不再调模型。"""
    from musespiral.infra.ai import budget, gateway

    _chat_profile()
    budget.save({"daily_calls": 1, "daily_out_chars": 200_000, "per_task": {}})
    fake, calls = _fake_chat([_COMPOSE_REPLY])
    monkeypatch.setattr(gateway, "_real_chat", fake)
    assert _post(server, COPILOT, {"mode": "compose", "idea": "第一个想法"})[1]["ok"] is True
    status, data = _post(server, COPILOT, {"mode": "compose", "idea": "第二个想法"})
    assert status == 200 and data["ok"] is False
    assert "prompt_compose" in data["error"] and "上限 1" in data["error"] and "musespiral ai budget" in data["error"]
    assert len(calls) == 1


def test_prompt_copilot_error_text_is_sanitized(server, monkeypatch: pytest.MonkeyPatch) -> None:
    """调用失败 → 200 `{ok:false}`；错误文本走脱敏管道（密钥打码 + root 外路径打码）。"""
    from musespiral.infra.ai import AIError, gateway

    _chat_profile()

    def boom(messages, *, task, temperature=0.6, timeout=120, profile=None):
        raise AIError(f"上游失败 api_key={_CANARY_KEY} 路径=/etc/passwd")

    monkeypatch.setattr(gateway, "_real_chat", boom)
    status, data = _post(server, COPILOT, {"mode": "compose", "idea": "一只橘猫"})
    assert status == 200 and data["ok"] is False
    assert _CANARY_KEY not in json.dumps(data, ensure_ascii=False), "密钥不得回显"
    assert "/etc/passwd" not in data["error"] and "***" in data["error"]


# ── 评审 2026-11-30 第 3 条：profile 与起草无关，不该挡住它 ────────────────


@pytest.mark.parametrize("profile", ["never-existed", "half"])
def test_prompt_copilot_ignores_unusable_note_profile(
    server, monkeypatch: pytest.MonkeyPatch, profile: str
) -> None:
    """编辑器下拉会把记录里存的档案键原样发出来，而记录只存档案键、档案可能后删或没配齐
    （复现：`half` → 400「媒体档案未配置」、`stale` → 400「档案不存在」——起草被一个与
    它无关的媒体配置问题挡住）。修后：这些名字**不 400**，方言说明回落到 media_default；
    只有类型不对（非字符串）才 400。"""
    from musespiral.infra.ai import gateway
    from musespiral.infra.ai.profiles import save_media_profile

    _chat_profile()
    save_media_profile("plain", "https://example.invalid/v1", "", "some-image-model", set_default=True)
    save_media_profile("half", "", "", "", set_default=False)   # 半配置：缺 base_url 与 model
    fake, calls = _fake_chat([_COMPOSE_REPLY])
    monkeypatch.setattr(gateway, "_real_chat", fake)

    status, data = _post(server, COPILOT, {"mode": "compose", "idea": "一只橘猫", "profile": profile})
    assert status == 200 and data["ok"] is True, (profile, status, data)
    assert "【目标模型说明】负向提示：未核实。" in calls[0]["content"], \
        "方言说明回落到 media_default（plain 是未核实的方言），而不是拿坏档案去判"

    status, data = _post(server, COPILOT, {"mode": "compose", "idea": "一只橘猫", "profile": 7})
    assert status == 400 and "profile" in data["error"]


# ── W4 导入导出与起步模板的路由面（2026-11-30，设计 §3.1 F7/F8、§4.4、§6.1）──
#
# 服务层的校验 / 冲突 / 幂等语义在 test_media_prompt_service.py；这里只测 HTTP 半边：
# 路由面、方法语义、confirm 闸门、状态码分流、query 解析、磁盘取证。


IMPORT = "/api/action/prompt_import"
SEED = "/api/action/prompt_seed"
EXPORT = "/api/prompts/export"


def _item(pid: str, title: str = "外来记录") -> dict:
    """一条极简的可导入记录（记录形状：正文在 v1 里；其余键靠导入补缺省）。"""
    return {"id": pid, "title": title, "versions": [{"v": 1, "body": "外来正文", "message": ""}]}


def test_import_export_seed_routes_are_registered() -> None:
    """契约面：两条动作在动作表内、导出在 GET 面内，各不串台（防「文档登记、代码没接」）。"""
    for path in (IMPORT, SEED):
        assert path in _ACTION_ROUTES, path
        assert path not in _GET_ROUTES
    assert EXPORT in _GET_ROUTES
    assert EXPORT not in _ACTION_ROUTES


def test_export_only_accepts_get_and_seed_only_accepts_post(server) -> None:
    status, data = _get(server, EXPORT)
    assert status == 200 and data["ok"] is True and data["data"]["items"] == []
    assert _request(server, "POST", EXPORT, {"confirm": True})[0] == 405
    assert _get(server, SEED)[0] == 405


def test_export_over_http_returns_envelope_for_all_or_selected_ids(server) -> None:
    _, first = _save(server, title="甲", body="甲的正文")
    _, second = _save(server, title="乙", body="乙的正文")
    status, data = _get(server, EXPORT)
    assert status == 200 and data["ok"] is True
    assert set(data["data"]) == {"schema", "exported_at", "items"}
    assert data["data"]["schema"] == 1 and data["data"]["exported_at"]
    assert {row["id"] for row in data["data"]["items"]} == {first["id"], second["id"]}
    assert all(
        row["versions"][0]["body"] for row in data["data"]["items"]
    ), "导出的是完整记录（带版本），不是列表投影"
    status, data = _get(server, EXPORT, {"ids": f"{first['id']},{second['id']},{first['id']}"})
    assert [row["id"] for row in data["data"]["items"]] == [first["id"], second["id"]]
    status, data = _get(server, EXPORT, {"ids": f", {first['id']} ,"})
    assert [row["id"] for row in data["data"]["items"]] == [first["id"]], "空段与空白忽略"
    status, data = _get(server, EXPORT, {"ids": ","})
    assert len(data["data"]["items"]) == 2, "没点任何一条 = 导全库"


def test_export_unknown_id_is_200_ok_false_and_bad_id_is_400(server) -> None:
    """与单条详情同一分流：形状对但不存在 → 200 ok:false；形状错 → 400。"""
    _save(server)
    status, data = _get(server, EXPORT, {"ids": "nope"})
    assert status == 200 and data == {"ok": False, "error": "提示词不存在: nope"}
    status, data = _get(server, EXPORT, {"ids": "Bad_ID"})
    assert status == 400 and data["ok"] is False and "kebab" in data["error"]


def test_import_over_http_roundtrip_with_skip_and_rename(server) -> None:
    """导出 → 删库 → 导入 → 再导两次（skip / rename）：§10.1 P4 验收的 HTTP 半边。"""
    _, a = _save(server, title="甲", body="甲的正文", tags=["配图"])
    _, b = _save(server, title="乙", body="乙的正文")
    exported = _get(server, EXPORT)[1]["data"]["items"]
    for pid in (a["id"], b["id"]):
        assert _post(server, "/api/action/prompt_delete", {"id": pid})[1] == {"ok": True}
    assert _get(server, "/api/prompts")[1]["total"] == 0

    status, data = _post(server, IMPORT, {"items": exported})
    assert status == 200 and data == {"ok": True, "imported": 2, "skipped": 0}
    assert _get(server, "/api/prompts")[1]["total"] == 2
    # 磁盘取证（弱断言门 P4）：不只是服务上报的计数，这两条真的落成文件、内容也对
    for pid, body in ((a["id"], "甲的正文"), (b["id"], "乙的正文")):
        on_disk = json.loads(store.record_path(pid).read_text(encoding="utf-8"))
        assert on_disk["versions"][0]["body"] == body and on_disk["source"]["origin"] == "import"
    detail = _get(server, f"/api/prompt?id={a['id']}")[1]["record"]
    assert detail["tags"] == ["配图"] and detail["source"]["origin"] == "import"
    again = _get(server, EXPORT)[1]["data"]["items"]

    status, data = _post(server, IMPORT, {"items": again, "on_conflict": "skip"})
    assert status == 200 and data == {"ok": True, "imported": 0, "skipped": 2}
    status, data = _post(server, IMPORT, {"items": again, "on_conflict": "rename"})
    assert status == 200 and data == {"ok": True, "imported": 2, "skipped": 0}
    assert _get(server, "/api/prompts")[1]["total"] == 4
    renamed = _get(server, f"/api/prompt?id={a['id']}-2")[1]["record"]
    assert renamed["title"] == "甲" and renamed["tags"] == ["配图"]
    # 磁盘取证：改名副本是独立文件、原文件没被覆盖（同名两版并存）
    original = json.loads(store.record_path(a["id"]).read_text(encoding="utf-8"))
    copy = json.loads(store.record_path(f"{a['id']}-2").read_text(encoding="utf-8"))
    assert original["id"] == a["id"] and copy["id"] == f"{a['id']}-2"
    assert original["versions"][0]["body"] == copy["versions"][0]["body"] == "甲的正文"


def test_import_conflict_policy_defaults_to_skip(server) -> None:
    item = _item("dup")
    assert _post(server, IMPORT, {"items": [item]})[1] == {"ok": True, "imported": 1, "skipped": 0}
    assert _post(server, IMPORT, {"items": [item]})[1] == {"ok": True, "imported": 0, "skipped": 1}
    assert [path.stem for path in store.record_paths()] == ["dup"]


@pytest.mark.parametrize("body,fragment", [
    ({}, "items"),
    ({"items": {"id": "a"}}, "items"),
    ({"items": [{"id": "a", "title": "t"}]}, "versions"),
    ({"items": [_item("Bad_ID")]}, "kebab"),
    ({"items": [_item("ok"), _item("x", title="")], "on_conflict": "skip"}, "items[1]"),
    ({"items": [_item("x")], "on_conflict": "overwrite"}, "on_conflict"),
    ({"items": [_item("x")], "on_conflict": None}, "on_conflict"),
    ({"items": [_item("x")], "on_conflict": ["skip"]}, "on_conflict"),
])
def test_import_bad_inputs_are_400_and_write_nothing(server, body: dict, fragment: str) -> None:
    status, data = _post(server, IMPORT, body)
    assert status == 400, (body, data)
    assert data["ok"] is False and fragment in data["error"], (body, data)
    assert not store.record_paths()


def test_import_error_names_the_bad_item_and_leaves_the_library_untouched(server) -> None:
    """第 3 项坏：错误点出 items[2]，前两项也不落盘（磁盘取证，不留半截导入）。"""
    items = [_item("one"), _item("two")]
    items.append({
        "id": "three", "title": "坏项",
        "versions": [{"v": 1, "body": "x", "message": "", "params": {"model": "whatever"}}],
    })
    status, data = _post(server, IMPORT, {"items": items})
    assert status == 400 and "items[2]" in data["error"], data
    assert "model" in data["error"], data
    assert not store.record_paths()


def test_seed_over_http_loads_six_then_is_idempotent(server) -> None:
    status, data = _post(server, SEED, {})
    assert status == 200 and data["ok"] is True
    assert len(data["added"]) == 6
    assert sorted(path.stem for path in store.record_paths()) == sorted(data["added"])
    assert _get(server, "/api/prompts")[1]["total"] == 6
    record = _get(server, f"/api/prompt?id={data['added'][0]}")[1]["record"]
    assert record["source"]["origin"] == "seed"
    assert record["versions"][0]["message"] == "起步模板"
    snapshots = {path.name: path.read_bytes() for path in store.record_paths()}
    status, data = _post(server, SEED, {})
    assert status == 200 and data == {"ok": True, "added": []}
    assert {path.name: path.read_bytes() for path in store.record_paths()} == snapshots


def test_seed_over_http_does_not_overwrite_a_record_the_user_edited(server) -> None:
    """载入后用户改了其中一条（追加一版），再点载入：那条不重复、不被模板顶回去。"""
    target = _post(server, SEED, {})[1]["added"][0]
    status, edited = _post(
        server, "/api/action/prompt_save",
        {"id": target, "title": "我改过的标题", "body": "我改过的正文"},
    )
    assert status == 200 and edited["ok"] is True and edited["version"] == 2
    status, again = _post(server, SEED, {})
    assert status == 200 and again == {"ok": True, "added": []}
    record = _get(server, f"/api/prompt?id={target}")[1]["record"]
    assert record["title"] == "我改过的标题" and record["active"] == 2
    assert _get(server, "/api/prompts")[1]["total"] == 6
