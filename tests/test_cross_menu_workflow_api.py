"""跨菜单工作流打通与交互重构 · 后端全链路 API & E2E 测试（v0.12.0）。

覆盖 6 项核心后端契约：
  1. POST /api/book/export_txt + GET /api/book/export/file?id=（整书导出 UTF-8 TXT、
     自动注册本地书架、安全三道门下载与非法 id 400）
  2. POST /api/materials/from-chapters mode="bundle"（突破 30 章上限、零 LLM、1 条
     sub_type="book_bundle" 主记录 + book_cache 缓存复用；digest=True 400；老模式回归）
  3. GET /api/materials/books（网络书分章 + 聚合包 + 本地书混合折叠、q 筛选、
     book+page+page_size 分页展开、_deconstruct run 关联）
  4. POST /api/pipelines/run config_overrides（合法节点覆写生效、未知节点 400 零 job）
  5. POST /api/pipelines/runs/save-material（output artifact + 节点内联 article/segments
     编辑版优先、provenance.op="plugin_pipeline"、标签与集合追加、幂等 dedup、路径穿越 400）
"""
from __future__ import annotations

import http.client
import json
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest

from musespiral import studio
from musespiral.core.localbook import (
    build_export_filename,
    format_book_txt,
    parse_chapters,
    sanitize_export_filename,
)
from musespiral.core.materials import model as material_model
from musespiral.infra import plugins_loader
from musespiral.jobs.store import JobStore
from musespiral.services import (
    book_fetch_service,
    collections_service,
    localbook_service,
    materials_service,
    pipeline_service_plugins as psp,
)
from musespiral.studio import actions as studio_actions


class _FakeBookEngine:
    """最小确定性 bookengine 替身：记录 content 调用次数以便校验缓存复用。"""

    def __init__(self, chapters: list[dict[str, Any]]) -> None:
        self._chapters = chapters
        self.content_calls: int = 0

    def available(self) -> bool:
        return True

    def toc(self, source_url: str, book_url: str) -> dict[str, Any]:
        return {"chapters": list(self._chapters), "total": len(self._chapters)}

    def content(self, source_url: str, book_url: str, chapter_url: str) -> dict[str, Any]:
        self.content_calls += 1
        for ch in self._chapters:
            if ch["url"] == chapter_url:
                return {
                    "title": ch["title"],
                    "content": f"这是{ch['title']}的正文内容，用于跨菜单工作流自动化测试。第{ch['index']}章完。",
                }
        return {"title": "", "content": ""}


SRC_MANIFEST = {
    "id": "wf-source",
    "version": "1.0.0",
    "kind": "source",
    "inputs": {},
    "outputs": {"media": {"type": "file/path"}},
    "config_schema": {"override_msg": {"type": "string", "default": "default-msg"}},
    "runtime": {"type": "python", "entry": "plugin.py:run"},
}
SRC_CODE = (
    "from pathlib import Path\n"
    "def run(inputs, config, ctx):\n"
    "    msg = str(config.get('override_msg') or 'default-msg')\n"
    "    p = ctx.artifacts_dir / 'src.txt'\n"
    "    p.parent.mkdir(parents=True, exist_ok=True)\n"
    "    p.write_text(msg, encoding='utf-8')\n"
    "    return {'media': str(p)}\n"
)
SINK_MANIFEST = {
    "id": "wf-sink",
    "version": "1.0.0",
    "kind": "sink",
    "inputs": {"media": {"type": "file/path", "required": True}},
    "outputs": {"note": {"type": "text/markdown"}},
    "runtime": {"type": "python", "entry": "sink.py:run"},
}
SINK_CODE = (
    "from pathlib import Path\n"
    "def run(inputs, config, ctx):\n"
    "    src = Path(inputs['media'])\n"
    "    return {'note': '# 流水线笔记\\n\\n' + src.read_text(encoding='utf-8')}\n"
)


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    plugins = home / "plugins"
    for pid, manifest, code, entry in (
        ("wf-source", SRC_MANIFEST, SRC_CODE, "plugin.py"),
        ("wf-sink", SINK_MANIFEST, SINK_CODE, "sink.py"),
    ):
        d = plugins / pid
        d.mkdir(parents=True)
        (d / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (d / entry).write_text(code, encoding="utf-8")
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    monkeypatch.setattr(plugins_loader, "builtin_plugins_dir", lambda: tmp_path / "no-builtin")
    studio_actions._reset_runner()
    yield home
    studio_actions._reset_runner()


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


def _req(server, method: str, path: str, body: dict[str, Any] | None = None):
    _, port = server.server_address[:2]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    headers: dict[str, str] = {}
    payload = None
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    resp_headers = dict(resp.getheaders())
    conn.close()
    return resp.status, resp_headers, raw


def _json_req(server, method: str, path: str, body: dict[str, Any] | None = None):
    status, headers, raw = _req(server, method, path, body)
    return status, json.loads(raw.decode("utf-8")) if raw else None, headers


def _wait_job(server, job_id: str, timeout: float = 10.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, data, _ = _json_req(server, "GET", f"/api/jobs/{job_id}")
        if status == 200 and data and data.get("status") in ("done", "failed"):
            return data
        time.sleep(0.05)
    raise TimeoutError(f"job {job_id} did not finish within {timeout}s")


# ── 1. Book Export TXT + Localbook 注册 + 下载流 ────────────────────────


def test_book_export_txt_and_download(server, monkeypatch: pytest.MonkeyPatch) -> None:
    chapters = [
        {"url": f"https://b.test/ch/{i}", "index": i, "title": f"第{i}章 起点{i}"}
        for i in range(1, 4)
    ]
    fake = _FakeBookEngine(chapters)
    monkeypatch.setattr(book_fetch_service, "get_engine_client", lambda: fake)

    # 缺 confirm → 400
    st, _, _ = _json_req(
        server,
        "POST",
        "/api/book/export_txt",
        {
            "sourceUrl": "https://src.test",
            "bookUrl": "https://b.test/book/1",
            "book": {"name": "星辰测试书", "author": "测试作者"},
        },
    )
    assert st == 400

    # 正常提交（省略 chapters，由 job 自动拉取全书目录）
    st, data, _ = _json_req(
        server,
        "POST",
        "/api/book/export_txt",
        {
            "confirm": True,
            "sourceUrl": "https://src.test",
            "bookUrl": "https://b.test/book/1",
            "book": {"name": "星辰测试书", "author": "测试作者"},
            "register_local": True,
        },
    )
    assert st == 200 and data["ok"] is True
    job = _wait_job(server, data["job_id"])
    assert job["status"] == "done", job
    res = job["result"]
    assert res["chapters_total"] == 3
    assert res["chapters_ok"] == 3
    assert res["localbook_id"]
    assert res["download_url"] == f"/api/book/export/file?id={res['localbook_id']}"
    exported_file = localbook_service.exported_dir() / res["filename"]
    assert exported_file.is_file()

    # 已注册至本地书架
    st, lb_list, _ = _json_req(server, "GET", "/api/localbook/list")
    assert st == 200
    assert any(b["id"] == res["localbook_id"] for b in lb_list["books"])

    # 下载流返回 200 UTF-8 正文与 attachment 头
    st, hdrs, raw = _req(server, "GET", res["download_url"])
    assert st == 200
    assert "text/plain" in hdrs.get("Content-Type", "")
    assert "attachment" in hdrs.get("Content-Disposition", "")
    text = raw.decode("utf-8")
    assert "《星辰测试书》" in text
    assert "第1章" in text and "第3章" in text

    # 非法 id / 越界 id → 400
    st_bad, _, _ = _req(server, "GET", "/api/book/export/file?id=../../etc/passwd")
    assert st_bad == 400
    st_miss, _, _ = _req(server, "GET", "/api/book/export/file?id=000000000000")
    assert st_miss == 400


# ── 2. Book Bundle 突破 30 章上限（零 LLM + 缓存复用）────────────────────


def test_book_bundle_mode_over_30_chapters(server, monkeypatch: pytest.MonkeyPatch) -> None:
    chapters = [
        {"url": f"https://b.test/bundle/{i}", "index": i, "title": f"章{i}"}
        for i in range(1, 36)
    ]
    fake = _FakeBookEngine(chapters)
    monkeypatch.setattr(book_fetch_service, "get_engine_client", lambda: fake)

    # 老调用不传 mode 且 31 章 → 仍返回 400（零回归）
    st, _, _ = _json_req(
        server,
        "POST",
        "/api/materials/from-chapters",
        {
            "confirm": True,
            "sourceUrl": "https://src.test",
            "bookUrl": "https://b.test/bundle",
            "book": {"name": "长篇大书", "author": "大作者"},
            "chapters": chapters[:31],
            "digest": False,
        },
    )
    assert st == 400

    # mode="bundle" + digest=True → 400（零 job）
    st, _, _ = _json_req(
        server,
        "POST",
        "/api/materials/from-chapters",
        {
            "confirm": True,
            "sourceUrl": "https://src.test",
            "bookUrl": "https://b.test/bundle",
            "book": {"name": "长篇大书", "author": "大作者"},
            "chapters": chapters,
            "mode": "bundle",
            "digest": True,
        },
    )
    assert st == 400

    # mode="bundle" + digest=False + 35 章 → 成功，仅 1 条主记录 + 35 份缓存文件
    st, data, _ = _json_req(
        server,
        "POST",
        "/api/materials/from-chapters",
        {
            "confirm": True,
            "sourceUrl": "https://src.test",
            "bookUrl": "https://b.test/bundle",
            "book": {"name": "长篇大书", "author": "大作者"},
            "chapters": chapters,
            "mode": "bundle",
            "digest": False,
        },
    )
    assert st == 200 and data["ok"] is True
    job = _wait_job(server, data["job_id"])
    assert job["status"] == "done", job
    assert job["result"]["mode"] == "bundle"
    assert job["result"]["fetched_n"] == 35
    assert len(job["result"]["materials"]) == 1
    assert fake.content_calls == 35

    mats = materials_service.list_materials()
    assert len(mats) == 1
    row = mats[0]
    meta = row["payload"]["meta"]
    assert meta["sub_type"] == "book_bundle"
    assert meta["is_book_root"] is True
    assert len(meta["bundle_chapters"]) == 35

    # 35 个缓存文件全部落盘
    bhash = meta["book"]["book_hash"]
    cached_files = list((book_fetch_service.cache_root() / bhash).glob("*.txt"))
    assert len(cached_files) == 35

    # 再次 bundle 同书 → 直接命中 book_cache，零额外网络调用
    st2, data2, _ = _json_req(
        server,
        "POST",
        "/api/materials/from-chapters",
        {
            "confirm": True,
            "sourceUrl": "https://src.test",
            "bookUrl": "https://b.test/bundle",
            "book": {"name": "长篇大书", "author": "大作者"},
            "chapters": chapters,
            "mode": "bundle",
            "digest": False,
        },
    )
    assert st2 == 200
    job2 = _wait_job(server, data2["job_id"])
    assert job2["status"] == "done"
    assert fake.content_calls == 35  # 全命中缓存


# ── 3. GET /api/materials/books 整书折叠聚合 + 分页 + 拆书联动 ────────────


def test_materials_books_grouping_pagination_and_deconstruct_link(
    server, studio_root: Path, tmp_path: Path
) -> None:
    # 1) 普通非书素材（不应出现在 /api/materials/books）
    materials_service.add_material(
        material_model.make_material(
            mtype="text",
            source_id="manual",
            uri="note://plain-1",
            title="普通笔记",
            license="UNKNOWN",
            payload={"text": "普通内容", "meta": {}},
            fetched_at="2026-12-07T08:00:00",
        )
    )

    # 2) 网络书分章（2 章，其中 1 章已提炼）
    for idx, distilled in ((1, True), (2, False)):
        materials_service.add_material(
            material_model.make_material(
                mtype="text",
                source_id="book",
                uri=f"book://hashA/{idx}",
                title=f"《诡秘之主》第 {idx} 章 标题{idx}",
                license="AI-GENERATED" if distilled else "UNKNOWN",
                payload={
                    "text": f"正文 {idx}",
                    "meta": {
                        "book": {
                            "name": "诡秘之主",
                            "author": "爱潜水的乌贼",
                            "source_name": "起点书源",
                            "chapter_index": idx,
                            "chapter_title": f"标题{idx}",
                            "original_chars": 3000,
                            "distilled": distilled,
                        },
                        "original_ref": {"path": f"hashA/{idx}-标题{idx}.txt", "chars": 3000},
                    },
                },
                provenance={"chain": [{"from_id": "https://qidian.test", "op": "book_fetch"}], "derived_from": []},
                fetched_at=f"2026-12-07T09:0{idx}:00",
            )
        )

    # 3) 整书聚合包（5 章）
    materials_service.add_material(
        material_model.make_material(
            mtype="text",
            source_id="book",
            uri="book://hashB/bundle/5ch",
            title="《三体》整书聚合包（5 章）",
            license="UNKNOWN",
            payload={
                "text": "三体概览",
                "meta": {
                    "sub_type": "book_bundle",
                    "is_book_root": True,
                    "book": {
                        "name": "三体",
                        "author": "刘慈欣",
                        "source_name": "科幻源",
                        "chapter_index": 0,
                        "chapter_title": "整书聚合包",
                        "original_chars": 50000,
                        "distilled": False,
                        "source_url": "https://scifi.test",
                        "book_url": "https://scifi.test/3body",
                    },
                    "bundle_chapters": [
                        {"index": i, "title": f"章节{i}", "ref": f"hashB/{i}-章节{i}.txt", "chars": 10000}
                        for i in range(1, 6)
                    ],
                },
            },
            provenance={"chain": [{"from_id": "https://scifi.test", "op": "book_fetch"}], "derived_from": []},
            fetched_at="2026-12-07T10:00:00",
        )
    )

    # 4) 本地书入库（3 章书取前 2 章）
    txt_file = tmp_path / "local_novel.txt"
    txt_file.write_text(
        "《本地奇书》\n作者：本地作者\n\n"
        "第1章 开篇\n\n本地正文第一段。\n\n"
        "第2章 续篇\n\n本地正文第二段。\n\n"
        "第3章 终篇\n\n本地正文第三段。\n",
        encoding="utf-8",
    )
    lb_meta = localbook_service.add_book(str(txt_file), title="本地奇书", author="本地作者")
    localbook_service.run_fetch(lb_meta["id"], [1, 2])

    # 5) 写入一条匹配《诡秘之主》的拆书 run manifest
    dec_dir = studio_root / "_deconstruct" / "dec-20261207-001"
    dec_dir.mkdir(parents=True)
    (dec_dir / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": "dec-20261207-001",
                "status": "done",
                "created_at": "2026-12-07T11:00:00",
                "source": {"kind": "bookengine", "book_name": "诡秘之主"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # 列表态
    st, data, _ = _json_req(server, "GET", "/api/materials/books")
    assert st == 200 and data["ok"] is True
    assert data["total_books"] == 3
    by_name = {b["name"]: b for b in data["books"]}
    assert by_name["诡秘之主"]["chapter_count"] == 2
    assert by_name["诡秘之主"]["distilled_count"] == 1
    assert by_name["诡秘之主"]["deconstruct_run_id"] == "dec-20261207-001"
    assert by_name["三体"]["bundle_id"]
    assert by_name["三体"]["bundle_chapters_count"] == 5
    assert by_name["三体"]["chapter_count"] == 5
    assert by_name["本地奇书"]["source_kind"] == "local"
    assert by_name["本地奇书"]["localbook_id"] == lb_meta["id"]
    assert by_name["本地奇书"]["chapter_count"] == 2

    # q 筛选
    st, filtered, _ = _json_req(server, "GET", f"/api/materials/books?q={quote('刘慈欣')}")
    assert st == 200 and filtered["total_books"] == 1
    assert filtered["books"][0]["name"] == "三体"

    # 分页展开单书（三体 5 章，page=1&page_size=2）
    bkey = quote("三体::刘慈欣")
    st, detail, _ = _json_req(server, "GET", f"/api/materials/books?book={bkey}&page=1&page_size=2")
    assert st == 200 and detail["ok"] is True
    assert detail["book"]["name"] == "三体"
    assert [c["chapter_index"] for c in detail["chapters"]] == [1, 2]
    assert detail["pagination"] == {"page": 1, "page_size": 2, "total": 5, "pages": 3}

    st, detail3, _ = _json_req(server, "GET", f"/api/materials/books?book={bkey}&page=3&page_size=2")
    assert st == 200
    assert [c["chapter_index"] for c in detail3["chapters"]] == [5]


# ── 4 & 5. 流水线 config_overrides + save-material 全闭环 ───────────────


def test_pipeline_config_overrides_and_save_material(server) -> None:
    # 先保存一条 2 节点流水线
    st, saved, _ = _json_req(
        server,
        "POST",
        "/api/pipelines",
        {
            "confirm": True,
            "id": "wf-demo",
            "nodes": [
                {"id": "n1", "plugin": "wf-source"},
                {"id": "n2", "plugin": "wf-sink"},
            ],
        },
    )
    assert st == 200 and saved["ok"] is True

    # 非法 config_overrides（未知 node_id）→ 400 且零 job
    before_jobs = len(JobStore().list())
    st, _, _ = _json_req(
        server,
        "POST",
        "/api/pipelines/run",
        {
            "confirm": True,
            "id": "wf-demo",
            "config_overrides": {"no_such_node": {"override_msg": "bad"}},
        },
    )
    assert st == 400
    assert len(JobStore().list()) == before_jobs

    # 合法 config_overrides → 节点实收覆写 config 并写出产物
    st, run_resp, _ = _json_req(
        server,
        "POST",
        "/api/pipelines/run",
        {
            "confirm": True,
            "id": "wf-demo",
            "config_overrides": {"n1": {"override_msg": "injected-from-material"}},
        },
    )
    assert st == 200 and run_resp["ok"] is True
    run_id = run_resp["run_id"]
    job = _wait_job(server, run_resp["job_id"])
    assert job["status"] == "done", job

    run_dir = psp.pipeline_runs_root() / run_id
    out_note = run_dir / "output" / "note.json"
    assert out_note.is_file()
    assert "injected-from-material" in out_note.read_text(encoding="utf-8")

    # 创建集合用于验证 save-material 自动追加集合
    col = collections_service.create_collection("流水线精选", "jade")

    # 路径穿越 artifact → 400
    st, _, _ = _json_req(
        server,
        "POST",
        "/api/pipelines/runs/save-material",
        {"confirm": True, "run_id": run_id, "artifact": "../meta.json"},
    )
    assert st == 400

    # 不存在的 run_id → 404
    st, _, _ = _json_req(
        server,
        "POST",
        "/api/pipelines/runs/save-material",
        {"confirm": True, "run_id": "pl-20261207-000000-0000", "artifact": "note.json"},
    )
    assert st == 404

    # 正常保存 artifact 到素材库 + 标签 + 集合
    st, sm, _ = _json_req(
        server,
        "POST",
        "/api/pipelines/runs/save-material",
        {
            "confirm": True,
            "run_id": run_id,
            "artifact": "note.json",
            "title": "流水线成稿素材",
            "tags": ["高光切片"],
            "collection_id": col["id"],
        },
    )
    assert st == 200 and sm["ok"] is True
    assert sm["dedup"] is False
    assert sm["type"] == "derived"
    mid = sm["id"]

    # 详情核验 provenance 与 tags
    st, det, _ = _json_req(server, "GET", f"/api/materials/detail?id={mid}")
    assert st == 200
    mat = det["material"]
    assert mat["provenance"]["chain"][0] == {"from_id": run_id, "op": "plugin_pipeline"}
    assert "高光切片" in mat["triage"]["tags"]
    assert "injected-from-material" in mat["payload"]["text"]

    # 集合已包含该素材
    cols = collections_service.list_collections()
    target_col = next(c for c in cols if c["id"] == col["id"])
    assert mid in target_col["member_ids"]

    # 重复保存同一 artifact → dedup=True，同 id
    st, sm2, _ = _json_req(
        server,
        "POST",
        "/api/pipelines/runs/save-material",
        {"confirm": True, "run_id": run_id, "artifact": "note.json"},
    )
    assert st == 200 and sm2["dedup"] is True and sm2["id"] == mid

    # 造节点内联 segments + edited 版，验证编辑版优先沉淀
    seg_dir = run_dir / "workspace" / "n_seg"
    seg_dir.mkdir(parents=True, exist_ok=True)
    (seg_dir / "outputs.json").write_text(
        json.dumps(
            {
                "inline": {
                    "segments": [{"start": 0.0, "end": 5.0, "text": "原始转写"}],
                    "article": {"title": "内联成稿标题", "body": "内联成稿正文内容"},
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (seg_dir / "segments.edited.json").write_text(
        json.dumps([{"start": 0.0, "end": 5.0, "text": "人工精修转写"}], ensure_ascii=False),
        encoding="utf-8",
    )

    st, seg_sm, _ = _json_req(
        server,
        "POST",
        "/api/pipelines/runs/save-material",
        {"confirm": True, "run_id": run_id, "node_id": "n_seg", "port": "segments"},
    )
    assert st == 200 and seg_sm["ok"] is True and seg_sm["dedup"] is False
    saved_seg = materials_service.get_material(seg_sm["id"])
    assert saved_seg is not None
    assert "人工精修转写" in saved_seg["payload"]["text"]
    assert saved_seg["provenance"]["chain"][0]["op"] == "plugin_pipeline"

    st, art_sm, _ = _json_req(
        server,
        "POST",
        "/api/pipelines/runs/save-material",
        {"confirm": True, "run_id": run_id, "node_id": "n_seg", "port": "article"},
    )
    assert st == 200 and art_sm["ok"] is True and art_sm["title"] == "内联成稿标题"
    saved_art = materials_service.get_material(art_sm["id"])
    assert saved_art is not None
    assert "内联成稿正文内容" in saved_art["payload"]["text"]


# ── 6. BE-1: L2 core/localbook/export.py 纯函数单测 ──────────────────────


def test_localbook_export_pure_functions() -> None:
    # sanitize_export_filename: 空值、特殊字符、路径穿越、长度截断
    assert sanitize_export_filename("") == "book"
    assert sanitize_export_filename("   ") == "book"
    assert sanitize_export_filename("///...***") == "book"
    assert sanitize_export_filename("", fallback="untitled") == "untitled"
    assert sanitize_export_filename("../../etc/passwd") == "etc_passwd"
    assert "/" not in sanitize_export_filename("a/b\\c:d*e?f\x00g")
    assert "\\" not in sanitize_export_filename("a/b\\c:d*e?f\x00g")
    assert sanitize_export_filename("星辰/测试:书 *1*") == "星辰_测试_书_1"
    assert len(sanitize_export_filename("测" * 80, max_len=40)) == 40

    # build_export_filename: 哈希 + 安全书名 + .txt
    assert build_export_filename("0123456789abcdef", "三体：地球往事") == "0123456789abcdef-三体_地球往事.txt"
    assert build_export_filename("0123456789abcdef", "   ") == "0123456789abcdef-book.txt"
    assert build_export_filename("0123456789abcdef", "../evil") == "0123456789abcdef-evil.txt"

    # format_book_txt: 书名/作者头、章节标题格式、空标题、UTF-8 文本与 localbook 回切兼容
    chapters = [
        {"index": 1, "title": "序幕·星海", "cleaned": "第一段 UTF-8 正文：繁體与 emoji 🌌。\n第二段延续。"},
        {"index": 2, "title": "", "cleaned": "无标题章正文。"},
        {"index": 3, "title": "终章", "cleaned": "完结撒花。"},
    ]
    txt = format_book_txt("星辰大海", chapters, author="测试作者")
    assert txt.startswith("《星辰大海》\n作者：测试作者\n\n")
    assert txt.endswith("\n")
    assert "\n\n第1章 序幕·星海\n\n第一段 UTF-8 正文：繁體与 emoji 🌌。\n第二段延续。" in txt
    assert "\n\n第2章\n\n无标题章正文。" in txt
    assert "\n\n第3章 终章\n\n完结撒花。" in txt

    # 验证输出可被 core.localbook.parse_chapters 100% 回切
    parsed = parse_chapters(txt)
    assert len(parsed) == 3
    assert [c["n"] for c in parsed] == [1, 2, 3]

    # 无作者 & 空书名兜底
    txt_no_author = format_book_txt("  ", [{"index": 1, "title": "起", "content": "正文"}])
    assert txt_no_author.startswith("《未命名书籍》\n\n第1章 起\n\n正文\n")
    assert "作者：" not in txt_no_author


# ── 7. BE-2: 安全护栏（confirm 闸门 + 路径穿越 + bookengine 降级）────────


class _UnavailableBookEngine:
    """模拟 bookengine 服务未启动。"""

    def available(self) -> bool:
        return False


def test_workflow_security_confirm_path_traversal_and_engine_degradation(
    server, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1) 缺少 confirm: true → 全部写接口返回 HTTP 400
    st, _, _ = _json_req(
        server,
        "POST",
        "/api/pipelines/runs/save-material",
        {"run_id": "pl-20261207-000000-0000", "artifact": "note.json"},
    )
    assert st == 400

    st, _, _ = _json_req(
        server,
        "POST",
        "/api/materials/from-chapters",
        {
            "sourceUrl": "https://src.test",
            "bookUrl": "https://b.test/bundle",
            "book": {"name": "未确认书", "author": "作者"},
            "chapters": [{"url": "https://b.test/c/1", "index": 1, "title": "章1"}],
            "mode": "bundle",
            "digest": False,
        },
    )
    assert st == 400

    st, _, _ = _json_req(
        server,
        "POST",
        "/api/book/export_txt",
        {
            "confirm": False,
            "sourceUrl": "https://src.test",
            "bookUrl": "https://b.test/book/1",
            "book": {"name": "未确认导出"},
        },
    )
    assert st == 400

    # 2) GET /api/book/export/file?id=../etc/passwd → HTTP 400
    st_trav, _, _ = _req(server, "GET", "/api/book/export/file?id=../etc/passwd")
    assert st_trav == 400

    # 3) bookengine 不可用 → 优雅降级返回 200 {ok: false, error: ...}（非 500）
    monkeypatch.setattr(book_fetch_service, "get_engine_client", lambda: _UnavailableBookEngine())

    st_exp, data_exp, _ = _json_req(
        server,
        "POST",
        "/api/book/export_txt",
        {
            "confirm": True,
            "sourceUrl": "https://src.test",
            "bookUrl": "https://b.test/book/1",
            "book": {"name": "降级测试书", "author": "作者"},
        },
    )
    assert st_exp == 200
    assert data_exp["ok"] is False
    assert "bookengine" in data_exp["error"]

    st_bun, data_bun, _ = _json_req(
        server,
        "POST",
        "/api/materials/from-chapters",
        {
            "confirm": True,
            "sourceUrl": "https://src.test",
            "bookUrl": "https://b.test/bundle",
            "book": {"name": "降级测试书", "author": "作者"},
            "chapters": [{"url": "https://b.test/c/1", "index": 1, "title": "章1"}],
            "mode": "bundle",
            "digest": False,
        },
    )
    assert st_bun == 200
    assert data_bun["ok"] is False
    assert "bookengine" in data_bun["error"]
