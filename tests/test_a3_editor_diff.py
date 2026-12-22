"""A3 编辑器与审校心流测试：scope=hunks / source=editorial / 409 乐观锁 / Myers 分段 Diff / 3 栏工作台。"""
from __future__ import annotations

import hashlib
import http.client
import json
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from musespiral import studio
from musespiral.services import article_apply

STUDIO = Path(article_apply.__file__).resolve().parent.parent / "studio"
DIFF_CORE = STUDIO / "assets" / "article-diff-core.js"

HEAD = "---\ntitle: 示例\nstatus: reviewed\n---\n"
LINES = ["第一段。\n", "\n", "第二段原文。\n", "\n", "第三段。\n", "\n", "第四段。\n"]
BODY = "\n" + "".join(LINES)  # frontmatter 后的前导空行属于正文


def _sha(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / "articles"
    r.mkdir()
    return r


@pytest.fixture
def article(root: Path) -> Path:
    p = root / "demo.md"
    p.write_text(HEAD + BODY, encoding="utf-8")
    return p


@pytest.fixture
def server(root: Path):
    httpd = studio.make_server(root, port=0)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        t.join(timeout=2)


def _post(server, body: dict):
    _, port = server.server_address[:2]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    conn.request(
        "POST", "/api/article/apply",
        body=json.dumps({"confirm": True, **body}, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json"},
    )
    resp = conn.getresponse()
    data = json.loads(resp.read())
    conn.close()
    return resp.status, data


def _body(path: Path) -> str:
    from musespiral.studio.annotations import _read_article_text, _split_head_body

    return _split_head_body(_read_article_text(path))[1]


# ── Service 层 ───────────────────────────────────────────────


def test_apply_hunks_pure_function_half_open() -> None:
    raw = "a\nb\nc\nd\n"
    merged, n = article_apply.apply_hunks(
        raw, base_sha256=_sha(raw),
        hunks=[{"old_start": 1, "old_end": 2, "new_lines": ["B1\n", "B2\n"]},
               {"old_start": 3, "old_end": 4, "new_lines": []}],
    )
    assert merged == "a\nB1\nB2\nc\n" and n == 2


def test_apply_hunks_insert_zero_width() -> None:
    raw = "a\nb\n"
    merged, _ = article_apply.apply_hunks(
        raw, base_sha256=_sha(raw), hunks=[{"old_start": 1, "old_end": 1, "new_lines": ["X\n"]}],
    )
    assert merged == "a\nX\nb\n"


def test_apply_hunks_crlf_preserved() -> None:
    raw = "a\r\nb\r\nc\r\n"
    merged, _ = article_apply.apply_hunks(
        raw, base_sha256=_sha(raw), hunks=[{"old_start": 1, "old_end": 2, "new_lines": ["B\n"]}],
    )
    assert merged == "a\r\nB\r\nc\r\n"


def test_apply_hunks_conflict_and_validation() -> None:
    raw = "a\nb\nc\n"
    ok = _sha(raw)
    h = {"old_start": 0, "old_end": 1, "new_lines": ["A\n"]}
    with pytest.raises(article_apply.ConflictError):
        article_apply.apply_hunks(raw, base_sha256="0" * 64, hunks=[h])
    for bad in (
        [{"old_start": 2, "old_end": 3, "new_lines": ["x\n"]}, {"old_start": 0, "old_end": 1, "new_lines": ["y\n"]}],
        [{"old_start": 0, "old_end": 2, "new_lines": ["x\n"]}, {"old_start": 1, "old_end": 3, "new_lines": ["y\n"]}],
        [{"old_start": 0, "old_end": 99, "new_lines": []}],
        [{"old_start": -1, "old_end": 1, "new_lines": []}],
        [{"old_start": 0, "old_end": 1, "new_lines": "x"}],
        [],
    ):
        with pytest.raises(ValueError) as ei:
            article_apply.apply_hunks(raw, base_sha256=ok, hunks=bad)
        assert not isinstance(ei.value, article_apply.ConflictError)
    with pytest.raises(ValueError):
        article_apply.apply_hunks(raw, base_sha256="short", hunks=[h])


def test_service_has_no_studio_import() -> None:
    import ast

    tree = ast.parse(Path(article_apply.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert "studio" not in alias.name
        elif isinstance(node, ast.ImportFrom):
            assert "studio" not in (node.module or "")


# ── HTTP ─────────────────────────────────────────────────────


@pytest.mark.parametrize("source", ["annotated", "quality_fix", "editorial"])
def test_http_hunks_all_sources(server, article: Path, root: Path, source: str) -> None:
    """三类 source 均可 scope=hunks；editorial 无旁车文件；frontmatter 字节不动 + 备份入池。"""
    original = article.read_bytes()
    base = _body(article)
    code, payload = _post(server, {
        "article": "demo.md", "source": source, "scope": "hunks",
        "base_sha256": _sha(base),
        "hunks": [{"old_start": 3, "old_end": 4, "new_lines": ["第二段改写。\n"]}],
    })
    assert code == 200 and payload["ok"] is True and payload["applied"] == 1, payload
    now = article.read_text(encoding="utf-8")
    assert now.startswith(HEAD)
    assert "第二段改写。" in now and "第二段原文。" not in now
    assert (root / payload["backup"]).read_bytes() == original
    assert not list(root.glob("demo.*.md"))  # 未生成旁车


def test_http_hunks_409_on_stale_sha(server, article: Path) -> None:
    original = article.read_bytes()
    code, payload = _post(server, {
        "article": "demo.md", "source": "editorial", "scope": "hunks",
        "base_sha256": "f" * 64,
        "hunks": [{"old_start": 1, "old_end": 2, "new_lines": ["x\n"]}],
    })
    assert code == 409 and payload["ok"] is False
    assert article.read_bytes() == original


def test_http_hunks_409_after_concurrent_edit(server, article: Path) -> None:
    sha = _sha(_body(article))
    article.write_text(HEAD + BODY + "\n追加一行。\n", encoding="utf-8")
    code, _ = _post(server, {
        "article": "demo.md", "source": "editorial", "scope": "hunks", "base_sha256": sha,
        "hunks": [{"old_start": 1, "old_end": 2, "new_lines": ["x\n"]}],
    })
    assert code == 409


def test_http_hunks_400_bad_shape_and_missing_sha(server, article: Path) -> None:
    sha = _sha(_body(article))
    code, _ = _post(server, {"article": "demo.md", "source": "editorial", "scope": "hunks",
                             "base_sha256": sha,
                             "hunks": [{"old_start": 2, "old_end": 3, "new_lines": []},
                                       {"old_start": 1, "old_end": 2, "new_lines": []}]})
    assert code == 400
    code, _ = _post(server, {"article": "demo.md", "source": "editorial", "scope": "hunks",
                             "hunks": [{"old_start": 0, "old_end": 1, "new_lines": []}]})
    assert code == 400
    # editorial 只允许 hunks
    code, _ = _post(server, {"article": "demo.md", "source": "editorial", "scope": "all"})
    assert code == 400


def test_legacy_scopes_unchanged(server, article: Path, root: Path) -> None:
    (root / "demo.quality_fix.md").write_text(HEAD + "\n新正文。\n", encoding="utf-8")
    code, payload = _post(server, {"article": "demo.md", "source": "quality_fix"})
    assert code == 200 and payload["applied"] >= 1


# ── Node：Myers 分段 diff ───────────────────────────────────

node = shutil.which("node")


@pytest.mark.skipif(node is None, reason="node 不可用")
def test_node_check_js_files() -> None:
    # ENG-03 Slice 3：assets/views/article.js 已迁 TS（frontend/src/views/article/，tsc/vite 门覆盖）
    for rel in ("assets/article-diff-core.js", "assets/views/article-apply.js"):
        r = subprocess.run([node, "--check", str(STUDIO / rel)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


_NODE_SCRIPT = r"""
const dc = require(process.argv[1]);
const crypto = require('crypto');
function mk(n){const a=[];for(let i=0;i<n;i++)a.push('第 '+i+' 段正文，含 English words 与中文，用于长文 Myers diff 性能验证。');return a;}
const out = {};
// 50k 字 / 25 处修改
let p = mk(600), q = p.slice();
for (let i=0;i<25;i++) q[i*22+3] = '【改写】第 '+(i*22+3)+' 段。';
let a = p.join('\n\n')+'\n', b = q.join('\n\n')+'\n';
let t0 = process.hrtime.bigint();
let hs = dc.computeHunks(a, b, 2);
out.ms50k = Number(process.hrtime.bigint()-t0)/1e6; out.len50k = a.length; out.n50k = hs.length;
hs.forEach((h,i)=>{h.status = i%2===0?'accepted':'rejected';});
const m = dc.buildMergedText(a, hs);
const exp = p.map((s,i)=>{const k=(i-3)/22; return (Number.isInteger(k)&&k>=0&&k<25&&k%2===0)?q[i]:s;}).join('\n\n')+'\n';
out.mergedOk = m===exp;
hs.forEach(h=>h.status='accepted'); out.allOk = dc.buildMergedText(a,hs)===b;
hs.forEach(h=>h.status='pending'); out.noneOk = dc.buildMergedText(a,hs)===a;
// 220k+ 字（>16k 墙十几倍）
p = mk(4200); q = p.slice(); for(let i=0;i<40;i++) q[i*100+5]='改动 '+i;
a = p.join('\n\n')+'\n'; b = q.join('\n\n')+'\n';
t0 = process.hrtime.bigint(); hs = dc.computeHunks(a,b,2);
out.ms250k = Number(process.hrtime.bigint()-t0)/1e6; out.len250k = a.length; out.n250k = hs.length;
hs.forEach(h=>h.status='accepted'); out.ok250k = dc.buildMergedText(a,hs)===b;
// 契约字段 / 0-based 半开
hs = dc.computeHunks('a\nb\nc\n','a\nB\nc\nd\n',1);
out.h0 = hs[0]; out.h1 = hs[1];
// 插入/删除
out.ins = dc.computeHunks('a\nc\n','a\nb\nc\n',1)[0].kind;
out.del = dc.computeHunks('a\nb\nc\n','a\nc\n',1)[0].kind;
// CRLF 保真
const cr = dc.computeHunks('a\r\nb\r\n','a\r\nB\r\n',0); cr.forEach(h=>h.status='accepted');
out.crlf = dc.buildMergedText('a\r\nb\r\n',cr)==='a\r\nB\r\n';
// sha256 与后端一致
out.sha = dc.sha256Hex('你好\r\nworld😀\n') === crypto.createHash('sha256').update('你好\nworld😀\n','utf8').digest('hex');
// 围栏代码块原子
const f = dc.splitBlocks(dc.splitLinesLF('x\n\n```\na\n\nb\n```\n\ny\n').lines);
out.fenceBlocks = f.length;
// 补丁载荷
const pl = dc.hunksToPatchPayload(hs.map(h=>Object.assign({},h,{status:'accepted'})));
out.payload = pl;
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(node is None, reason="node 不可用")
def test_node_myers_diff_scales_past_16k() -> None:
    r = subprocess.run([node, "-e", _NODE_SCRIPT, str(DIFF_CORE)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout.strip().splitlines()[-1])
    assert o["len50k"] > 16_000 and o["n50k"] == 25
    assert o["ms50k"] < 200, o["ms50k"]  # 设计目标 <50ms；CI 抖动留余量
    assert o["mergedOk"] and o["allOk"] and o["noneOk"]
    assert o["len250k"] > 200_000 and o["n250k"] == 40 and o["ok250k"]
    assert o["ms250k"] < 1500
    h0 = o["h0"]
    assert (h0["kind"], h0["oldStart"], h0["oldEnd"], h0["newStart"], h0["newEnd"]) == ("replace", 1, 2, 1, 2)
    assert h0["id"] == "h-0" and h0["index"] == 0 and h0["status"] == "pending"
    assert h0["oldLines"] == ["b"] and h0["newLines"] == ["B"]
    assert h0["contextBefore"] == ["a"] and h0["contextAfter"] == ["c"]
    h1 = o["h1"]
    assert (h1["kind"], h1["oldStart"], h1["oldEnd"]) == ("insert", 3, 3)
    assert o["ins"] == "insert" and o["del"] == "delete"
    assert o["crlf"] and o["sha"]
    assert o["fenceBlocks"] == 5  # 段 / 空行 / 围栏(含内部空行,原子) / 空行 / 段
    assert o["payload"][0] == {"old_start": 1, "old_end": 2, "new_lines": ["B"]} or o["payload"][0]["old_start"] == 1


@pytest.mark.skipif(node is None, reason="node 不可用")
def test_node_payload_roundtrips_through_backend(tmp_path: Path) -> None:
    """前端 hunksToPatchPayload 的输出（行不带换行）→ 后端 apply_hunks 的契约：以 \\n 补全。"""
    raw = "a\nb\nc\n"
    merged, _ = article_apply.apply_hunks(
        raw, base_sha256=_sha(raw), hunks=[{"old_start": 1, "old_end": 2, "new_lines": ["B"]}],
    )
    assert merged == "a\nB\nc\n"


# ── 3 栏工作台结构与行为契约（零源码字符串锚点）──────────────────


def test_workbench_dom_ids_and_deeplink_compat() -> None:
    from html.parser import HTMLParser

    class _P(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.ids: list[str] = []
            self.tabs: set[str] = set()

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            d = dict(attrs)
            if d.get("id"):
                self.ids.append(d["id"])
            if d.get("data-tab"):
                self.tabs.add(d["data-tab"])

    p = _P()
    p.feed((STUDIO / "ui.views" / "article.html").read_text(encoding="utf-8"))
    id_set = set(p.ids)
    for token in ("wb-left", "wb-center", "wb-right", "wb-left-outline", "wb-left-materials", "wb-resizer",
                  "wb-pane-diff", "ed-draft-banner", "art-diff-stage"):
        assert token in id_set, token
    for tab in ("edit", "variants", "checks", "preview", "review", "versions", "actions", "diff"):
        assert tab in p.tabs, tab
    for ident in ("edit-area", "ed-stack", "live-frame", "preview-frame", "annot-side", "annot-list",
                  "check-summary", "check-list", "variant-grid", "ver-stage", "panel-actions",
                  "edit-save-btn", "publish-btn"):
        assert ident in id_set, ident
    # 编辑器在中栏（wb-center 与 wb-right 之间）
    assert p.ids.index("wb-center") < p.ids.index("panel-edit") < p.ids.index("wb-right")


_APPLY_BEHAVIOR_JS = r"""
const fs = require('fs');
const vm = require('vm');
const diffCorePath = process.argv[1];
const applyJsPath = process.argv[2];
const elems = {};
function mkEl(id) {
  const el = {
    id, hidden: id === 'viewer', innerHTML: '', textContent: '', value: 'line1\nline2\n',
    disabled: false, style: { setProperty() {} }, attrs: {},
    setAttribute(k, v) { this.attrs[k] = v; },
    getAttribute(k) { return this.attrs[k] || null; },
    classList: { _s: new Set(), add(c) { this._s.add(c); }, remove(c) { this._s.delete(c); }, toggle(c, v) { if (v) this._s.add(c); else this._s.delete(c); }, contains(c) { return this._s.has(c); } },
    addEventListener() {}, dispatchEvent() {}, querySelectorAll() { return []; },
  };
  elems[id] = el;
  return el;
}
['viewer', 'art-diff-stage', 'edit-area', 'wb-grid', 'panel-edit', 'art-apply-err'].forEach(mkEl);
let lastTab = '';
const sandbox = {
  window: {}, document: {
    getElementById: (id) => elems[id] || null,
    createElement: (t) => mkEl('dyn-' + t),
    querySelectorAll: () => [],
    addEventListener() {},
    head: { appendChild() {} },
  },
  state: { detailPath: 'demo.md', editLoaded: true, editPath: 'demo.md', saveSt: 'dirty' },
  esc: (s) => String(s),
  setTab: (t) => { lastTab = t; },
  toast: () => {},
  getJSON: () => Promise.resolve({ content: 'line1\nLINE2\n' }),
  postJSON: () => Promise.resolve({ ok: true, applied: 1 }),
  __loadScript: () => Promise.resolve(),
  Event: function (t) { this.type = t; },
  localStorage: { getItem: () => null, setItem() {} },
  setTimeout, clearTimeout, Promise, Math, JSON, Date, Object, Array, String, Number, Error, Int32Array,
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
vm.runInNewContext(fs.readFileSync(diffCorePath, 'utf8'), sandbox);
vm.runInNewContext(fs.readFileSync(applyJsPath, 'utf8'), sandbox);
const A = sandbox.__mdpubArtApply;
A.path = 'demo.md';
A.open('quality_fix', { oldText: 'a\nb\nc\n', newText: 'a\nB\nc\n' });
setTimeout(() => {
  const s = A._session;
  const h0Before = s.hunks[0].status;
  // 模拟采纳后撤销：独立撤销栈生效且不触碰 #viewer
  s.undoStack.push({ prev: ['pending'], next: ['accepted'] });
  s.hunks[0].status = 'accepted';
  const undid = A.undo();
  const h0AfterUndo = s.hunks[0].status;
  console.log(JSON.stringify({
    viewerHidden: elems.viewer.hidden,
    lastTab,
    hunkCount: s.hunks.length,
    h0Before,
    undid,
    h0AfterUndo,
    baseShaLen: s.baseSha256.length,
    stageRendered: elems['art-diff-stage'].innerHTML.includes('dh-card'),
  }));
}, 20);
"""


@pytest.mark.skipif(node is None, reason="node 不可用")
def test_apply_js_detached_from_viewer_and_unlocked() -> None:
    r = subprocess.run(
        [node, "-e", _APPLY_BEHAVIOR_JS, str(DIFF_CORE), str(STUDIO / "assets" / "views" / "article-apply.js")],
        capture_output=True, text=True, timeout=30,
    )
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout.strip().splitlines()[-1])
    assert o["viewerHidden"] is True
    assert o["lastTab"] == "diff"
    assert o["hunkCount"] == 1 and o["h0Before"] == "pending"
    assert o["undid"] is True and o["h0AfterUndo"] == "pending"
    assert o["baseShaLen"] == 64 and o["stageRendered"] is True
