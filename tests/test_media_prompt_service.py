"""infra/media_prompt_store + services/media_prompt_service 测试（W1，设计 §九第 2 行）。

覆盖：目录/路径收敛（kebab 与穿越面）、原子写无半写产物、坏文件宽容读、派生
索引重建；服务层 CRUD（新建/读取/列表/筛选/搜索/排序）、保存的「显式给才覆盖」
与「内容无变化」、追加版本的 out-of-band 出列、删除即移除文件、星标幂等、
恢复为新一版、写严读宽（脏记录读写行为）。

W1 缺陷修复批（D7/D8/D9）：写路径并发（同一 tick 的连点不再撞临时文件、不丢
更新、不死锁）、写侧归一与读侧同口径（同一载荷重发不产生假版本、source 显式给
了才覆盖）、星标不动 updated_at（列表不跳行）。

W4 导入导出与起步模板（设计 §3.1 F7/F8、§4.4、§6.1、§10.1 P4）：导出信封与 ids
筛选；「导出再导入得到同一组记录」；导入全量先校验再落盘（任一项坏 → 整批拒、
一条不写）与逐项严校验；冲突 skip / rename（含同批重复、坏文件也算占用、64 字符
id 截断）；起步模板 6 条合法且不含模型名、按模板 id 幂等、不覆盖用户记录。

隔离：每条用例 `MONKEYPATCH MUSESPIRAL_HOME` 到 tmp_path（设计 §九指定做法），
所以 `config.home_dir()` 解析到临时目录，绝不碰真实 `~/.musespiral`。
时间戳由服务层从 `jobs.store.now_iso` 取——测试不打桩时间，只断言形态与
单调事实（`updated_at` 非空、版本数变化等行为面）。
"""
from __future__ import annotations

import itertools
import json
import threading
from pathlib import Path

import pytest

from musespiral import config
from musespiral.core.prompts import model
from musespiral.infra import media_prompt_store as store
from musespiral.services import media_prompt_service as svc


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """每条用例一个临时家目录（MUSESPIRAL_HOME；与 test_visual_service 同做法）。"""
    home = tmp_path / "musespiral-home"
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    return home


def _save(**overrides):
    """基准保存（最少必填 + 常用字段）。"""
    payload = {
        "title": "文章头图",
        "body": "一张关于{{主题}}的插画",
        "tags": ["配图"],
        "params": {"size": "16:9", "profile": "siliconflow"},
        "slots": {"主题": {"label": "文章主题"}},
    }
    payload.update(overrides)
    return svc.save_prompt(**payload)


def _raw(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# ── store：路径收敛 ────────────────────────────────────────────────


def test_prompts_dir_follows_home() -> None:
    assert store.prompts_dir().name == "media_prompts.d"
    assert store.prompts_dir().parent.name.endswith("musespiral-home")
    assert store.index_path() == store.prompts_dir() / "_index.json"


@pytest.mark.parametrize("pid", ["article-hero", "a", "hero-1", "x9", "a-b-c-1"])
def test_record_path_accepts_kebab(pid: str) -> None:
    path = store.record_path(pid)
    assert path.parent == store.prompts_dir()
    assert path.name == f"{pid}.json"


@pytest.mark.parametrize(
    "pid",
    [
        "../escape", "a/b", "A-Upper", "中文", "-lead", "trail-", "double--dash",
        "_index", "", "  ", None, 7, "with.dot", "with space", "with_underscore",
    ],
)
def test_record_path_rejects_traversal_and_shapes(pid) -> None:
    with pytest.raises(ValueError):
        store.record_path(pid)


def test_record_path_never_escapes_dir() -> None:
    """穿越面的正面证据：合法 id 解析后仍在记录目录内（真路径收敛，不是黑名单）。"""
    for pid in ("article-hero", "a", "x9-y8"):
        assert store.record_path(pid).parent.resolve() == store.prompts_dir().resolve()


def test_record_paths_skips_index_and_tmp() -> None:
    home_dir = store.prompts_dir()
    home_dir.mkdir(parents=True)
    (home_dir / "one.json").write_text("{}", encoding="utf-8")
    (home_dir / "two.json").write_text("{}", encoding="utf-8")
    (home_dir / "_index.json").write_text("{}", encoding="utf-8")
    (home_dir / "three.json.tmp").write_text("{}", encoding="utf-8")
    assert [p.name for p in store.record_paths()] == ["one.json", "two.json"]


def test_record_paths_missing_dir_is_empty() -> None:
    assert not store.prompts_dir().exists()
    assert not store.record_paths()
    # 正向对照：目录存在且有记录时必须读得到（否则「恒返回空」也绿）
    store.write_json(store.record_path("one"), {"id": "one"})
    assert [p.name for p in store.record_paths()] == ["one.json"]


# ── store：原子写与宽容读 ──────────────────────────────────────────


def test_write_json_is_roundtrip_and_leaves_no_tmp() -> None:
    path = store.record_path("one")
    store.write_json(path, {"id": "one", "标题": "中文"})
    assert _raw(path) == {"id": "one", "标题": "中文"}
    assert not (path.parent / "one.json.tmp").exists()


def test_write_json_creates_parent_dir() -> None:
    assert not store.prompts_dir().exists()
    store.write_json(store.record_path("fresh"), {"id": "fresh"})
    assert store.prompts_dir().is_dir()


def test_write_json_overwrites_atomically() -> None:
    """写失败不留半写产物，也不破坏旧内容。"""
    path = store.record_path("victim")
    store.write_json(path, {"id": "victim", "v": 1})
    before = path.read_bytes()
    real = store.atomic_write_bytes
    try:
        store.atomic_write_bytes = lambda *a, **k: (_ for _ in ()).throw(OSError("磁盘满"))
        with pytest.raises(OSError):
            store.write_json(path, {"id": "victim", "v": 2})
    finally:
        store.atomic_write_bytes = real  # 只撤这一个替身（不用 monkeypatch.undo：
        # 那会把 autouse fixture 的 MUSESPIRAL_HOME 隔离一并撤掉，后续断言就
        # 落到真实 ~/.musespiral 上去了）
    assert path.read_bytes() == before  # 旧内容完好
    assert [p.name for p in store.record_paths()] == ["victim.json"]  # 无 .tmp 残留


@pytest.mark.parametrize("content", [b"not json", b"\xff\xfe\x00bad", b'{"id": 1,'])
def test_read_json_is_lenient(content: bytes, tmp_path: Path) -> None:
    """坏 JSON / 坏字节 → None（人工可编辑文件，读侧永不崩）。"""
    path = tmp_path / "x.json"
    path.write_bytes(content)
    assert store.read_json(path) is None


@pytest.mark.parametrize("content", [b"[]", b"null", b'{"id": 1}', b'{"id": "x"}'])
def test_read_json_returns_any_valid_json(content: bytes, tmp_path: Path) -> None:
    """合法 JSON 原样返回（**形状裁决归调用方**：list/None/缺 id 由 _load 丢掉）。"""
    path = tmp_path / "x.json"
    path.write_bytes(content)
    assert store.read_json(path) == json.loads(content)


def test_read_json_missing_file_is_none(tmp_path: Path) -> None:
    assert store.read_json(tmp_path / "nope.json") is None


def test_delete_file_reports_presence(tmp_path: Path) -> None:
    path = tmp_path / "one.json"
    path.write_text("{}", encoding="utf-8")
    assert store.delete_file(path) is True
    assert not path.exists()
    assert store.delete_file(path) is False  # 已经不在了


# ── service：新建 ──────────────────────────────────────────────────


def test_create_new_prompt_writes_v1_and_index() -> None:
    result = _save()
    assert result["ok"] is True and result["created"] is True
    assert result["version"] == 1 and result["evicted"] is None
    path = store.record_path(result["id"])
    assert path.is_file()
    raw = _raw(path)
    assert raw["schema"] == model.SCHEMA
    assert raw["active"] == 1 and len(raw["versions"]) == 1
    assert raw["versions"][0]["message"] == "创建"
    assert raw["stats"] == {"previewed": 0, "adopted": 0, "last_used_at": ""}
    index = json.loads(store.index_path().read_text(encoding="utf-8"))
    assert index["total"] == 1 and index["tags"] == {"配图": 1}


def test_create_derives_kebab_id_from_ascii_title() -> None:
    result = _save(title="Article Hero Shot")
    assert result["id"] == "article-hero-shot"
    assert store.record_path(result["id"]).is_file()


def test_create_chinese_title_gets_stable_hashed_id() -> None:
    """中文标题 slug 为空 → 短散列（不是所有中文提示词都叫 `prompt`）。"""
    first = _save(title="文章头图", body="a")
    second = _save(title="信息图封面", body="b")
    assert first["id"] != second["id"]
    for pid in (first["id"], second["id"]):
        assert pid.startswith("prompt-")
        assert not model.validate_id(pid)  # 仍是合法 kebab id
        assert store.record_path(pid).is_file()
    # 稳定：同标题（删掉再建）得到同 id
    svc.delete_prompt(first["id"])
    assert _save(title="文章头图", body="a")["id"] == first["id"]


def test_create_same_title_twice_suffixes() -> None:
    first = _save(title="重复标题")
    second = _save(title="重复标题")
    assert first["id"] != second["id"]
    assert second["id"].endswith("-2")


def test_write_normalizes_whitespace_but_rejects_out_of_bounds() -> None:
    """写窄门两步：先按原始值校验（超限/重复/空项一律 400），再归一空白。

    旧实现先归一再校验，core 的边界规则成了不可达分支——25 个标签被静默截断
    成 20、30 字符标签被静默丢成 []，用户以为存进去了。
    """
    # 只含空白需要 trim 的合法输入：归一后落盘
    result = _save(tags=[" 配图 "], slots={"主题": {"label": " 文章主题 "}})
    raw = _raw(store.record_path(result["id"]))
    assert raw["tags"] == ["配图"]
    assert raw["slots"] == {"主题": {"label": "文章主题"}}
    # 超限/重复/空项：拒收，且不留半条记录
    for bad in (
        {"tags": [f"标{i}" for i in range(model.TAGS_MAX + 1)]},
        {"tags": ["长" * (model.TAG_MAX_CHARS + 1)]},
        {"tags": ["配图", "配图"]},
        {"tags": ["配图", ""]},
        {"slots": {"主题": {"label": "x", "default": 1}}},
    ):
        with pytest.raises(svc.MediaPromptInputError):
            _save(**bad)
    assert len(store.record_paths()) == 1  # 只有第一条合法记录


def test_create_rejects_bad_input() -> None:
    with pytest.raises(svc.MediaPromptInputError):
        svc.save_prompt(title="", body="x")
    with pytest.raises(svc.MediaPromptInputError):
        svc.save_prompt(title="  ", body="x")
    with pytest.raises(svc.MediaPromptInputError):
        svc.save_prompt(title="t", body="")
    with pytest.raises(svc.MediaPromptInputError):
        svc.save_prompt(title="t", body="x", kind="audio")
    with pytest.raises(svc.MediaPromptInputError):
        svc.save_prompt(title="t", body="x", tags="配图")
    with pytest.raises(svc.MediaPromptInputError):
        svc.save_prompt(title="t", body="x", params=[("size", "1:1")])


def test_create_rejects_record_that_fails_validation() -> None:
    """写严：超出正文上限在落盘前被拒，且不留半条记录。

    先做正向前置（上限整长存得下）——否则「全部拒收」的空实现同样过这条。
    """
    assert _save(body="画" * model.BODY_MAX_CHARS)["ok"] is True
    assert len(store.record_paths()) == 1
    with pytest.raises(svc.MediaPromptInputError) as info:
        svc.save_prompt(title="t", body="画" * (model.BODY_MAX_CHARS + 1))
    assert "body" in str(info.value)
    assert len(store.record_paths()) == 1  # 只有前置那条，没留半条


def test_create_rejects_model_key_in_params() -> None:
    """§6.4：记录只存档案键，`model` 不得落盘。"""
    with pytest.raises(svc.MediaPromptInputError) as info:
        svc.save_prompt(title="t", body="x", params={"model": "某图像模型"})
    assert "model" in str(info.value)
    assert not store.record_paths()  # 拒收后目录里没有任何文件
    # 正向对照：只给白名单键照常落盘，且写进去的 params 里没有 model
    created = _save(params={"size": "1:1", "profile": "p"})
    text = store.record_path(created["id"]).read_text(encoding="utf-8")
    assert json.loads(text)["params"] == {"size": "1:1", "profile": "p"}
    assert "某图像模型" not in text  # 被拒的值没留在磁盘任何位置


# ── service：读取与列表 ────────────────────────────────────────────


def test_get_returns_record_with_current_version() -> None:
    created = _save()
    got = svc.get_prompt(created["id"])
    assert got["ok"] is True
    record = got["record"]
    assert record["id"] == created["id"] and record["title"] == "文章头图"
    assert record["versions"][0]["body"] == "一张关于{{主题}}的插画"


def test_get_missing_vs_bad_shape() -> None:
    """「形状错」与「业务不存在」是两类错误：前者 400，后者 200+ok:false（§6.1）。"""
    with pytest.raises(svc.MediaPromptError) as missing:
        svc.get_prompt("no-such-prompt")
    assert "不存在" in str(missing.value)
    assert not isinstance(missing.value, svc.MediaPromptInputError)  # 不是 400 类
    with pytest.raises(svc.MediaPromptInputError) as bad:
        svc.get_prompt("../etc/passwd")
    assert "kebab" in str(bad.value)
    assert not isinstance(bad.value, svc.MediaPromptError)  # 不是业务失败类


def test_list_projects_required_keys() -> None:
    _save()
    listed = svc.list_prompts()
    assert listed["ok"] is True
    assert len(store.record_paths()) == 1  # 产物取证：自报 total 与磁盘一致
    assert listed["total"] == 1
    item = listed["items"][0]
    assert set(item) == {
        "id", "kind", "title", "starred", "tags", "version", "stats", "updated_at",
        "excerpt", "slots",
    }
    assert item["version"] == 1 and item["excerpt"] == "一张关于{{主题}}的插画"
    # slots = 当前版正文里的变量名（列表要用它渲染琥珀色芯片；excerpt 会截断）
    assert item["slots"] == ["主题"]


def test_list_excerpt_is_whitespace_collapsed_and_truncated() -> None:
    body = "第一行\n\n  第二行  " + "铺" * svc.EXCERPT_CHARS
    _save(body=body)
    excerpt = svc.list_prompts()["items"][0]["excerpt"]
    assert "\n" not in excerpt
    assert len(excerpt) == svc.EXCERPT_CHARS  # 含结尾省略号
    assert excerpt.endswith("…")


def test_list_empty_dir() -> None:
    listed = svc.list_prompts()
    assert not listed["items"]
    assert not store.record_paths()  # 产物取证：目录里确实没有记录文件
    assert listed["total"] == 0


def test_list_filters_by_kind_tag_starred() -> None:
    image_one = _save(title="图像一", body="a", kind="image", tags=["配图"])
    video_one = _save(title="视频一", body="b", kind="video", tags=["片头"])
    image_two = _save(title="图像二", body="c", tags=["配图"])
    svc.star_prompt(image_two["id"], True)
    assert [i["id"] for i in svc.list_prompts(kind="video")["items"]] == [video_one["id"]]
    assert {i["id"] for i in svc.list_prompts(tag="配图")["items"]} == {
        image_one["id"], image_two["id"],
    }
    assert [i["id"] for i in svc.list_prompts(starred=True)["items"]] == [image_two["id"]]
    assert not svc.list_prompts(kind="video", tag="配图")["items"]
    assert len(store.record_paths()) == 3  # 三个筛选都不删文件


def test_list_search_hits_title_body_and_tags() -> None:
    created = _save(title="头图", body="关于缓存的东西", tags=["配图"])
    for needle in ("缓存", "头图", "配图"):
        hits = svc.list_prompts(q=needle)["items"]
        assert [i["id"] for i in hits] == [created["id"]], needle
    assert not svc.list_prompts(q="CACHE")["items"]
    assert not svc.list_prompts(q="完全没出现过的词")["items"]


def test_list_search_only_current_version() -> None:
    """搜历史版会让「这条写了什么」变成猜谜——只搜当前版。"""
    created = _save(body="旧正文里有独角兽")
    svc.save_prompt(pid=created["id"], title="文章头图", body="新正文没有那东西")
    assert not svc.list_prompts(q="独角兽")["items"]
    hits = svc.list_prompts(q="新正文")["items"]
    assert [(i["id"], i["version"]) for i in hits] == [(created["id"], 2)]


def test_list_rejects_bad_filter_values() -> None:
    with pytest.raises(svc.MediaPromptInputError):
        svc.list_prompts(kind="audio")
    with pytest.raises(svc.MediaPromptInputError):
        svc.list_prompts(sort="size")


@pytest.mark.parametrize("sort", svc.SORTS)
def test_list_sorts_are_stable_and_valid(sort: str) -> None:
    for title in ("甲", "乙", "丙"):
        _save(title=title, body=title)
    listed = svc.list_prompts(sort=sort)
    ids = [item["id"] for item in listed["items"]]
    assert len(ids) == len(set(ids)) == len(store.record_paths()) == 3  # 不丢不重


def test_list_sort_by_title() -> None:
    _save(title="B 标题", body="b")
    _save(title="A 标题", body="a")
    titles = [item["title"] for item in svc.list_prompts(sort=svc.SORT_TITLE)["items"]]
    assert titles == ["A 标题", "B 标题"]


def test_tag_counts_aggregates_across_records() -> None:
    _save(title="一", body="a", tags=["配图", "插画"])
    _save(title="二", body="b", tags=["配图"])
    assert svc.tag_counts() == {"配图": 2, "插画": 1}


# ── service：保存（追加 / 无变化 / 部分覆盖）───────────────────────


def test_append_version_on_body_change() -> None:
    created = _save()
    result = svc.save_prompt(
        pid=created["id"], title="文章头图", body="换个说法", message="改正文"
    )
    assert result["created"] is False and result["version"] == 2
    record = svc.get_prompt(created["id"])["record"]
    assert [v["v"] for v in record["versions"]] == [1, 2]
    assert record["active"] == 2
    assert record["versions"][1]["message"] == "改正文"
    assert record["versions"][1]["body"] == "换个说法"


def test_unchanged_body_is_rejected() -> None:
    created = _save()
    with pytest.raises(svc.MediaPromptError) as info:
        svc.save_prompt(pid=created["id"], title="文章头图", body="一张关于{{主题}}的插画")
    assert str(info.value) == "内容无变化"
    assert [v["v"] for v in svc.get_prompt(created["id"])["record"]["versions"]] == [1]


def test_negative_only_change_appends_a_version() -> None:
    """只改负向也是内容变化（一版是三键快照，不是只有正文）。"""
    created = _save(negative="")
    result = svc.save_prompt(
        pid=created["id"], title="文章头图", body="一张关于{{主题}}的插画", negative="水印"
    )
    assert result["version"] == 2
    assert svc.get_prompt(created["id"])["record"]["versions"][1]["negative"] == "水印"


def test_params_only_change_appends_a_version() -> None:
    created = _save()
    result = svc.save_prompt(
        pid=created["id"],
        title="文章头图",
        body="一张关于{{主题}}的插画",
        params={"size": "1:1", "profile": "siliconflow"},
    )
    assert result["version"] == 2
    written = _raw(store.record_path(created["id"]))
    assert written["versions"][1]["params"]["size"] == "1:1"  # 磁盘取证


def test_omitted_negative_and_params_are_inherited_not_cleared() -> None:
    """§6.1 的可选入参：省略 = 沿用，不是清空（否则改标题会悄悄抹掉负向）。"""
    created = _save(negative="水印", params={"size": "1:1", "profile": "p"})
    svc.save_prompt(
        pid=created["id"], title="新标题", body="新的{{主题}}正文"
    )
    written = _raw(store.record_path(created["id"]))
    latest = written["versions"][-1]
    assert latest["v"] == 2  # 真的追加了一版（磁盘取证）
    assert latest["negative"] == "水印"
    assert latest["params"] == {"size": "1:1", "profile": "p"}


def test_meta_only_change_updates_in_place() -> None:
    """标题/标签/备注/变量声明不进版本链 → 原地更新，版本号不动。"""
    created = _save()
    renamed = svc.save_prompt(
        pid=created["id"], title="文章头图·概念插画", body="一张关于{{主题}}的插画",
        tags=["配图", "插画"], notes="公众号头图用，横图",
    )
    assert renamed["version"] == 1
    record = svc.get_prompt(created["id"])["record"]
    assert record["title"] == "文章头图·概念插画"
    assert record["tags"] == ["配图", "插画"]
    assert record["notes"] == "公众号头图用，横图"
    assert len(record["versions"]) == 1


def test_meta_and_body_change_together_appends_version() -> None:
    created = _save()
    result = svc.save_prompt(
        pid=created["id"], title="新标题", body="新正文", tags=["新标签"]
    )
    assert result["version"] == 2
    record = svc.get_prompt(created["id"])["record"]
    assert record["title"] == "新标题" and record["tags"] == ["新标签"]
    assert [v["v"] for v in record["versions"]] == [1, 2]


def test_whitespace_tags_matching_stored_is_not_a_change() -> None:
    """只差首尾空白的同值标签 → 归一后与已存相同，报「内容无变化」而非假新版本。"""
    created = _save(tags=["配图"])
    with pytest.raises(svc.MediaPromptError):
        svc.save_prompt(
            pid=created["id"], title="文章头图",
            body="一张关于{{主题}}的插画", tags=[" 配图 "],
        )
    assert len(svc.get_prompt(created["id"])["record"]["versions"]) == 1


def test_save_version_eviction_reported_at_cap() -> None:
    """满 50 版时追加回报出列的版本号（§4.1「超出时最旧的出列并提示」）。"""
    created = _save()
    pid = created["id"]
    for number in range(2, model.VERSIONS_MAX + 1):
        svc.save_prompt(pid=pid, title="文章头图", body=f"正文 {number}")
    assert len(svc.get_prompt(pid)["record"]["versions"]) == model.VERSIONS_MAX
    result = svc.save_prompt(pid=pid, title="文章头图", body="最后一版")
    assert result["version"] == model.VERSIONS_MAX + 1
    assert result["evicted"] == 1
    record = svc.get_prompt(pid)["record"]
    assert len(record["versions"]) == model.VERSIONS_MAX
    assert record["versions"][0]["v"] == 2


def test_save_to_missing_id_is_business_error() -> None:
    with pytest.raises(svc.MediaPromptError):
        svc.save_prompt(pid="never-existed", title="t", body="x")
    with pytest.raises(svc.MediaPromptInputError):
        svc.save_prompt(pid="../bad", title="t", body="x")


def test_save_keeps_created_at_and_bumps_updated_at() -> None:
    created = _save()
    before = svc.get_prompt(created["id"])["record"]
    svc.save_prompt(pid=created["id"], title="文章头图", body="新内容")
    after = svc.get_prompt(created["id"])["record"]
    assert after["created_at"] == before["created_at"]
    assert after["updated_at"] >= before["updated_at"]
    assert after["updated_at"].count("T") == 1  # ISO 形态


def test_save_preserves_stats_and_source() -> None:
    created = _save()
    path = store.record_path(created["id"])
    raw = _raw(path)
    raw["stats"] = {"previewed": 5, "adopted": 3, "last_used_at": "2026-11-29T11:00:00"}
    raw["source"] = {"origin": "ai", "ref": ""}
    store.write_json(path, raw)
    svc.save_prompt(pid=created["id"], title="文章头图", body="改过")
    after = svc.get_prompt(created["id"])["record"]
    assert after["stats"]["previewed"] == 5
    assert after["source"]["origin"] == "ai"


# ── service：删除 / 星标 / 恢复 ────────────────────────────────────


def test_delete_removes_file_and_index_updates() -> None:
    created = _save()
    path = store.record_path(created["id"])
    assert path.is_file()
    assert svc.delete_prompt(created["id"]) == {"ok": True}
    assert not path.exists()  # 硬删：文件消失，不写墓碑
    assert svc.list_prompts()["total"] == 0
    assert json.loads(store.index_path().read_text(encoding="utf-8"))["total"] == 0


def test_delete_missing_and_bad_shape() -> None:
    with pytest.raises(svc.MediaPromptError):
        svc.delete_prompt("never-existed")
    with pytest.raises(svc.MediaPromptInputError):
        svc.delete_prompt("Bad Shape")


def test_delete_leaves_other_records_alone() -> None:
    keep = _save(title="保留", body="a")
    drop = _save(title="删除", body="b")
    svc.delete_prompt(drop["id"])
    assert [item["id"] for item in svc.list_prompts()["items"]] == [keep["id"]]


def test_star_toggles_and_is_idempotent() -> None:
    created = _save()
    assert svc.star_prompt(created["id"], True) == {"ok": True, "starred": True}
    assert svc.get_prompt(created["id"])["record"]["starred"] is True
    path = store.record_path(created["id"])
    first = path.read_bytes()
    svc.star_prompt(created["id"], True)  # 同值不写盘
    assert path.read_bytes() == first
    assert svc.star_prompt(created["id"], False)["starred"] is False


def test_star_does_not_append_version() -> None:
    """星标是「怎么找」不是「写了什么」——不能吃掉 50 版配额。"""
    created = _save()
    svc.star_prompt(created["id"], True)
    record = svc.get_prompt(created["id"])["record"]
    assert len(record["versions"]) == 1 and record["active"] == 1


def test_star_requires_bool() -> None:
    created = _save()
    for value in ("true", 1, None, [True]):
        with pytest.raises(svc.MediaPromptInputError):
            svc.star_prompt(created["id"], value)


def test_star_missing_and_bad_shape() -> None:
    with pytest.raises(svc.MediaPromptError):
        svc.star_prompt("never-existed", True)
    with pytest.raises(svc.MediaPromptInputError):
        svc.star_prompt("Bad Shape", True)


def test_restore_appends_new_version_with_old_body() -> None:
    created = _save(body="第一版正文")
    pid = created["id"]
    original_body = "第一版正文"
    svc.save_prompt(pid=pid, title="文章头图", body="第二版正文")
    result = svc.restore_prompt(pid, 1)
    assert result["version"] == 3 and result["evicted"] is None
    record = svc.get_prompt(pid)["record"]
    assert record["active"] == 3
    assert record["versions"][-1]["body"] == original_body
    assert record["versions"][-1]["message"] == "恢复到 v1"
    assert [v["v"] for v in record["versions"]] == [1, 2, 3]  # 历史一字未删


def test_restore_unknown_version_is_business_error() -> None:
    created = _save()
    before = store.record_path(created["id"]).read_bytes()
    with pytest.raises(svc.MediaPromptError) as info:
        svc.restore_prompt(created["id"], 9)
    assert "版本不存在" in str(info.value)
    assert "9" in str(info.value)  # 点名是哪一版
    assert store.record_path(created["id"]).read_bytes() == before  # 失败无副作用


def test_restore_requires_int_version() -> None:
    created = _save()
    for value in (True, 1.0, "1", None):
        with pytest.raises(svc.MediaPromptInputError):
            svc.restore_prompt(created["id"], value)


def test_restore_missing_prompt() -> None:
    with pytest.raises(svc.MediaPromptError):
        svc.restore_prompt("never-existed", 1)
    with pytest.raises(svc.MediaPromptInputError):
        svc.restore_prompt("../bad", 1)


# ── service：写严读宽（脏文件与落盘内容）───────────────────────────


def test_read_skips_corrupt_files() -> None:
    created = _save()
    directory = store.prompts_dir()
    (directory / "broken.json").write_text("{not json", encoding="utf-8")
    (directory / "listy.json").write_text("[]", encoding="utf-8")
    (directory / "no-versions.json").write_text('{"id": "no-versions"}', encoding="utf-8")
    (directory / "Bad-Name.json").write_text(
        json.dumps(_raw(store.record_path(created["id"]))), encoding="utf-8"
    )
    listed = svc.list_prompts()
    assert [item["id"] for item in listed["items"]] == [created["id"]]


def test_read_repairs_dirty_fields_but_keeps_addressable_id() -> None:
    """读宽：脏字段降级；但 id 以文件名为准（地址才是落盘真相）。"""
    created = _save()
    path = store.record_path(created["id"])
    raw = _raw(path)
    raw["id"] = "文件里写的别的名字"
    raw["starred"] = "yes"
    raw["kind"] = "audio"
    raw["params"] = {"size": "16:9", "model": "不该落盘"}
    store.write_json(path, raw)
    record = svc.get_prompt(created["id"])["record"]
    assert record["id"] == created["id"]  # 文件名覆盖
    assert record["starred"] is False
    assert record["kind"] == "image"
    assert "model" not in record["params"]


def test_read_tolerates_unknown_schema_by_skipping() -> None:
    directory = store.prompts_dir()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "future.json").write_text(
        json.dumps({"schema": 99, "id": "future"}), encoding="utf-8"
    )
    assert [p.name for p in store.record_paths()] == ["future.json"]  # 文件在
    assert not svc.list_prompts()["items"]  # 但读侧不认它


def test_create_does_not_overwrite_unparsable_file() -> None:
    """写侧不许覆盖坏文件：占用的 id 取自**磁盘上的文件**，不是「能解析的记录」。

    旧实现 `known = {r["id"] for r in _load_all()}`——坏 JSON 的记录读不出来，
    它的 id 不在 known 里，于是 `_new_id` 把**已被占用的文件名**当成空闲候选，
    `store.write_json` 的 os.replace 无条件替换：用户手改坏引号的那条记录被同标题
    新建整个顶掉（单线程即可复现，与并发窗口无关）。
    """
    first = svc.save_prompt(title="甲", body="第一版正文")
    path = store.record_path(first["id"])
    corrupted = path.read_text(encoding="utf-8").replace('"title": "甲"', '"title": "甲')
    assert corrupted != path.read_text(encoding="utf-8")  # 确实改坏了
    path.write_text(corrupted, encoding="utf-8")
    assert svc.list_prompts()["total"] == 0  # 坏文件读不出来（读侧宽容）

    second = svc.save_prompt(title="甲", body="第二版正文")

    assert second["id"] != first["id"]  # 换了一个 id，没复用被占用的那个
    # 坏文件一个字节都没动（用户的原文还在，可手工修复）
    assert path.read_text(encoding="utf-8") == corrupted
    # 新记录落在自己的文件里，内容是新正文
    assert _raw(store.record_path(second["id"]))["versions"][0]["body"] == "第二版正文"


def test_create_does_not_overwrite_file_with_unknown_schema() -> None:
    """schema 未来的文件同样占着 id（`record_paths()` 里有、`_load_all()` 里没有）。"""
    directory = store.prompts_dir()
    directory.mkdir(parents=True, exist_ok=True)
    future = directory / "article-hero.json"
    future.write_text(json.dumps({"schema": 99, "id": "article-hero"}), encoding="utf-8")

    created = svc.save_prompt(title="article hero", body="正文")

    assert created["id"] != "article-hero"
    assert json.loads(future.read_text(encoding="utf-8")) == {"schema": 99, "id": "article-hero"}


def test_written_record_is_valid_by_core_validator() -> None:
    """写严的最终证据：落盘内容过 core 的完整校验（不是只过服务层自检）。"""
    created = _save(negative="水印", tags=["配图"], notes="备注")
    assert not model.validate_record(_raw(store.record_path(created["id"])))
    svc.save_prompt(pid=created["id"], title="文章头图", body="第二版")
    assert not model.validate_record(_raw(store.record_path(created["id"])))


def test_index_is_rebuildable_when_deleted() -> None:
    """派生索引删掉即可重建（§4.2「可随时重建」）。"""
    _save(tags=["配图"])
    store.index_path().unlink()
    assert svc.list_prompts()["total"] == 1
    _save(title="第二条", body="b", tags=["插画"])
    index = json.loads(store.index_path().read_text(encoding="utf-8"))
    assert index["total"] == 2 and index["tags"] == {"配图": 1, "插画": 1}


def test_corrupt_index_does_not_break_reads() -> None:
    _save()
    store.index_path().write_text("{broken", encoding="utf-8")
    assert svc.list_prompts()["total"] == 1
    assert svc.tag_counts() == {"配图": 1}
    _save(title="第二条", body="b")
    assert json.loads(store.index_path().read_text(encoding="utf-8"))["total"] == 2


# ── service：写路径并发（D7）───────────────────────────────────────


def _concurrently(*calls):
    """各调用一线程、栅栏同起（模拟同一 tick 的连点）→ (结果列表, 异常 repr 列表)。

    任一线程超时未结束即判失败：写路径串行化之后最怕的是死锁，而死锁在测试里
    的样子就是「一直不返回」。
    """
    barrier = threading.Barrier(len(calls))
    results: list = [None] * len(calls)
    errors: list = [None] * len(calls)

    def run(index: int) -> None:
        barrier.wait()
        try:
            results[index] = calls[index]()
        except Exception as exc:  # noqa: BLE001 - 测试要记下一切异常，由用例断言
            errors[index] = repr(exc)

    threads = [threading.Thread(target=run, args=(index,)) for index in range(len(calls))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert not any(thread.is_alive() for thread in threads), "写路径卡死（疑似死锁）"
    return results, errors


def _tmp_leftovers() -> list[str]:
    return sorted(p.name for p in store.prompts_dir().iterdir() if p.name.endswith(".tmp"))


def test_write_lock_follows_repo_convention() -> None:
    """锁照抄 services/booksource_service.py:34：进程内 threading.RLock，不是文件锁。"""
    assert type(svc._LOCK) is type(threading.RLock())


@pytest.mark.parametrize(
    "call",
    [
        lambda pid: svc.save_prompt(pid=pid, title="锁", body="改"),
        lambda pid: svc.star_prompt(pid, True),
        lambda pid: svc.restore_prompt(pid, 1),
        lambda pid: svc.delete_prompt(pid),
    ],
    ids=["save", "star", "restore", "delete"],
)
def test_every_write_path_holds_the_write_lock(call) -> None:
    """四条写路径都在 `_LOCK` 里跑：主线程持锁期间调用必须被挡住，放锁后才完成。

    行为面的并发用例只能覆盖到「真的撞上了」的那几条路径；删除路径的竞态
    （删掉之后被并发保存整份写回=记录复活）要靠时机才复现，这条用锁本身做
    确定性判据——任何一个写路径漏加锁，它就会在持锁期间完成。
    """
    pid = _save(title="锁", body="原")["id"]
    done = threading.Event()

    def worker() -> None:
        try:
            call(pid)
        finally:
            done.set()

    with svc._LOCK:
        thread = threading.Thread(target=worker)
        thread.start()
        assert not done.wait(timeout=0.3), "写路径没在 _LOCK 里跑（串行化失效）"
    thread.join(timeout=10)
    assert done.is_set() and not thread.is_alive()


def test_concurrent_double_update_applies_both_and_never_errors() -> None:
    """D7：同一 tick 连点两次保存——两次都落盘成各一版，不报 Errno 2、不丢版。

    旧实现无锁：两个线程共用 <id>.json.tmp，一方 os.replace 时临时文件已被对方
    搬走 → FileNotFoundError；偶尔都不报错时也是后写整份覆盖前写（丢一版）。
    """
    for _ in range(12):
        pid = _save(title="并发保存", body="v1")["id"]
        results, errors = _concurrently(
            lambda: svc.save_prompt(pid=pid, title="并发保存", body="v2"),
            lambda: svc.save_prompt(pid=pid, title="并发保存", body="v3"),
        )
        assert errors == [None, None]
        assert sorted(r["version"] for r in results) == [2, 3]
        record = svc.get_prompt(pid)["record"]
        assert sorted(v["body"] for v in record["versions"]) == ["v1", "v2", "v3"]  # 谁先谁后不限
        assert record["active"] == 3 and record["versions"][-1]["v"] == 3
        assert not model.validate_record(_raw(store.record_path(pid)))
        svc.delete_prompt(pid)
    assert not _tmp_leftovers()


def test_concurrent_star_and_save_keep_both() -> None:
    """D7：星标与保存同时打到一条记录——星标不丢、版本不丢（旧实现 30/40 轮丢其一）。"""
    for _ in range(12):
        pid = _save(title="并发星标", body="v1")["id"]
        _, errors = _concurrently(
            lambda: svc.star_prompt(pid, True),
            lambda: svc.save_prompt(pid=pid, title="并发星标", body="v2"),
        )
        assert errors == [None, None]
        record = svc.get_prompt(pid)["record"]
        assert record["starred"] is True
        assert [v["v"] for v in record["versions"]] == [1, 2]
        svc.delete_prompt(pid)


def test_concurrent_same_title_creates_are_serialized() -> None:
    """同一 tick 两次新建同标题：串行后一前一后各建一条（-2 后缀），不撞临时文件。

    两次请求就是两次新建——落两条是 `_new_id` 的重名语义（由
    test_create_same_title_twice_suffixes 锁定），不是这条要改的行为；这条锁的是
    「不报错、每条都是完整合法的记录、不留半写产物」。
    """
    results, errors = _concurrently(
        lambda: svc.save_prompt(title="Race Title", body="b"),
        lambda: svc.save_prompt(title="Race Title", body="b"),
    )
    assert errors == [None, None]
    assert sorted(r["id"] for r in results) == ["race-title", "race-title-2"]
    assert all(r["created"] is True and r["version"] == 1 for r in results)
    for path in store.record_paths():
        assert not model.validate_record(_raw(path))
    assert not _tmp_leftovers()


def test_mixed_concurrent_writes_all_finish_without_loss() -> None:
    """混合并发（保存/星标/恢复/删除 + 读面）在超时内全部结束，且追加的版本一版不丢。"""
    a = _save(title="甲", body="a1")["id"]
    b = _save(title="乙", body="b1")["id"]
    c = _save(title="丙", body="c1")["id"]
    bodies = itertools.count()  # next() 原子：并发保存的正文互不相同（同正文会报「内容无变化」）

    def repeat(action, times: int):
        def run() -> None:
            for _ in range(times):
                action()
        return run

    def delete_c_then_star_c() -> None:
        svc.delete_prompt(c)
        with pytest.raises(svc.MediaPromptError):  # 丙已删：业务失败，不是 500
            svc.star_prompt(c, True)

    _, errors = _concurrently(
        repeat(lambda: svc.save_prompt(pid=a, title="甲", body=f"甲 改 {next(bodies)}"), 5),
        repeat(lambda: svc.star_prompt(a, True), 5),
        repeat(lambda: svc.restore_prompt(a, 1), 3),
        repeat(lambda: svc.save_prompt(pid=b, title="乙", body=f"乙 改 {next(bodies)}"), 5),
        repeat(lambda: svc.star_prompt(b, True), 5),
        repeat(lambda: svc.list_prompts(), 5),
        repeat(lambda: svc.get_prompt(a), 5),
        delete_c_then_star_c,
    )
    assert errors == [None] * 8
    record_a = svc.get_prompt(a)["record"]
    assert len(record_a["versions"]) == 1 + 5 + 3  # 每次保存/恢复都追加，一版不丢
    assert record_a["starred"] is True
    record_b = svc.get_prompt(b)["record"]
    assert len(record_b["versions"]) == 6 and record_b["starred"] is True
    assert not store.record_path(c).exists()
    assert not _tmp_leftovers()


# ── service：写侧归一与读侧同口径（D8）────────────────────────────


def test_padded_resends_do_not_create_fake_versions() -> None:
    """D8：更新路径的 negative/notes 先归一再比对与落盘。

    旧实现原样落盘而读侧会 strip，于是同一载荷每重发一次都「有变化」：
    v2、v3、v4…把真实历史往 50 版外挤。
    """
    created = _save(negative="水印")
    pid = created["id"]
    payload = dict(
        pid=pid, title="文章头图", body="一张关于{{主题}}的插画",
        negative=" 水印 ", notes=" 公众号头图用 ",
    )
    first = svc.save_prompt(**payload)
    assert first["version"] == 1  # 三键未变：只原地更新备注
    on_disk = _raw(store.record_path(pid))
    assert on_disk["notes"] == "公众号头图用"  # 落盘即归一形态
    assert on_disk["versions"][0]["negative"] == "水印"
    for _ in range(3):
        with pytest.raises(svc.MediaPromptError) as info:
            svc.save_prompt(**payload)
        assert str(info.value) == "内容无变化"
    assert len(svc.get_prompt(pid)["record"]["versions"]) == 1


def test_padded_negative_change_is_stored_normalized_and_stable() -> None:
    """负向真的变了：追加一版，但落盘是归一后的；同载荷再发一次报「内容无变化」。"""
    created = _save(negative="水印")
    pid = created["id"]
    changed = svc.save_prompt(
        pid=pid, title="文章头图", body="一张关于{{主题}}的插画", negative="  模糊、低质 \n",
    )
    assert changed["version"] == 2
    assert _raw(store.record_path(pid))["versions"][1]["negative"] == "模糊、低质"
    with pytest.raises(svc.MediaPromptError):
        svc.save_prompt(
            pid=pid, title="文章头图", body="一张关于{{主题}}的插画", negative=" 模糊、低质 ",
        )
    assert len(svc.get_prompt(pid)["record"]["versions"]) == 2


def test_write_side_strings_share_the_read_side_normalization() -> None:
    """写侧字符串统一走读侧那一条归一：title/negative/notes/message/ref 落盘前去首尾
    空白（读侧 normalize_record 读回来也是这个形态，所以不会再有假变更）。
    正文除外：读侧不 strip 正文（保用户排版），写侧也就不动它。"""
    created = svc.save_prompt(
        title="  标题  ", body="  正文  ", negative="  负向  ", notes="  备注  ",
        message="  首版  ", origin="ai", ref="  ref-1  ",
    )
    pid = created["id"]
    raw = _raw(store.record_path(pid))
    assert raw["title"] == "标题" and raw["notes"] == "备注"
    assert raw["source"] == {"origin": "ai", "ref": "ref-1"}
    assert raw["versions"][0]["negative"] == "负向"
    assert raw["versions"][0]["message"] == "首版"
    assert raw["versions"][0]["body"] == "  正文  "  # 正文原样
    appended = svc.save_prompt(
        pid=pid, title=" 标题 ", body="  正文二  ", message="  改过  ", ref=" ref-2 ",
    )
    assert appended["version"] == 2
    raw = _raw(store.record_path(pid))
    assert raw["versions"][1]["message"] == "改过" and raw["versions"][1]["body"] == "  正文二  "
    assert raw["source"] == {"origin": "ai", "ref": "ref-2"}
    with pytest.raises(svc.MediaPromptError):  # 同一载荷重发：无变化
        svc.save_prompt(
            pid=pid, title=" 标题 ", body="  正文二  ", message="  改过  ", ref=" ref-2 ",
        )


def test_update_applies_origin_and_ref_only_when_given() -> None:
    """D8 后半：source 是记录级字段，不进版本快照（snapshot_matches / append_version
    只认正文/负向/参数），所以与标题/标签同一口径——显式给了才覆盖、原地更新不追加
    版本。旧实现更新路径校验了 origin 却从不落盘。"""
    created = _save()
    pid = created["id"]
    relabelled = svc.save_prompt(
        pid=pid, title="文章头图", body="一张关于{{主题}}的插画", origin="ai", ref="draft-7",
    )
    assert relabelled["version"] == 1 and relabelled["created"] is False
    assert _raw(store.record_path(pid))["source"] == {"origin": "ai", "ref": "draft-7"}
    with pytest.raises(svc.MediaPromptError):  # 再发一次：真的什么都没动
        svc.save_prompt(
            pid=pid, title="文章头图", body="一张关于{{主题}}的插画", origin="ai", ref="draft-7",
        )
    svc.save_prompt(pid=pid, title="文章头图", body="改了正文")  # 不带 origin：保留 ai
    assert svc.get_prompt(pid)["record"]["source"] == {"origin": "ai", "ref": "draft-7"}
    with pytest.raises(svc.MediaPromptInputError):
        svc.save_prompt(pid=pid, title="文章头图", body="x", origin="dream-machine")


# ── service：星标不动 updated_at（D9）──────────────────────────────


def test_star_keeps_updated_at_and_list_position() -> None:
    """D9：星标是「怎么找」不是「写了什么」——不改 updated_at，列表（缺省按 updated
    排序）里那一行不跳到顶部。"""
    older = _save(title="旧", body="a")
    newer = _save(title="新", body="b")
    path = store.record_path(older["id"])
    raw = _raw(path)
    raw["updated_at"] = raw["created_at"] = "2026-01-01T00:00:00"  # 把旧记录的时钟拨到过去
    store.write_json(path, raw)
    assert [i["id"] for i in svc.list_prompts()["items"]] == [newer["id"], older["id"]]
    svc.star_prompt(older["id"], True)
    assert [i["id"] for i in svc.list_prompts()["items"]] == [newer["id"], older["id"]]
    assert svc.get_prompt(older["id"])["record"]["updated_at"] == "2026-01-01T00:00:00"
    assert svc.list_prompts(starred=True)["items"][0]["updated_at"] == "2026-01-01T00:00:00"
    svc.star_prompt(older["id"], False)
    assert svc.get_prompt(older["id"])["record"]["updated_at"] == "2026-01-01T00:00:00"
    svc.save_prompt(pid=older["id"], title="旧", body="a2")  # 保存仍然推进时钟
    assert svc.get_prompt(older["id"])["record"]["updated_at"] > "2026-01-01T00:00:00"


# ── W2 接入生成：统计计数 / 从预览回填 / 生成计划（2026-11-30）──────


def test_bump_stats_increments_and_stamps_but_keeps_updated_at() -> None:
    """`bump_stats` 加一 + 刷新 last_used_at，但**不动 updated_at**（使用痕迹≠改内容）。

    反证：若统计也推进 updated_at，列表按 updated 排序会变成「最近用过」的排序，
    整理动作（星标/生成一次）会把一条旧提示词顶到最上面（D9 星标同纪律）。
    """
    pid = _save()["id"]
    path = store.record_path(pid)
    raw = _raw(path)
    raw["updated_at"] = raw["created_at"] = "2026-01-01T00:00:00"
    store.write_json(path, raw)

    first = svc.bump_stats(pid, "previewed")["stats"]
    assert first["previewed"] == 1 and first["adopted"] == 0
    assert first["last_used_at"] >= "2026-01-01T00:00:00"
    again = svc.bump_stats(pid, "previewed")["stats"]
    assert again["previewed"] == 2  # 累加，不重置
    adopted = svc.bump_stats(pid, "adopted")["stats"]
    assert adopted["adopted"] == 1 and adopted["previewed"] == 2  # 两个键互不覆盖

    record = svc.get_prompt(pid)["record"]
    assert record["updated_at"] == "2026-01-01T00:00:00"  # 时钟不动（核心断言）
    assert record["stats"]["previewed"] == 2
    assert record["stats"]["last_used_at"] == adopted["last_used_at"]
    # 落盘取证：磁盘上真的是这个数（不是只改了内存里的 dict）
    assert _raw(path)["stats"] == adopted


def test_bump_stats_rejects_unknown_key_and_missing_record() -> None:
    """未知统计键 → 形参错（400 面）；记录不存在 → 业务错（调用方吞掉）。"""
    pid = _save()["id"]
    with pytest.raises(svc.MediaPromptInputError, match="统计键"):
        svc.bump_stats(pid, "opened")
    with pytest.raises(svc.MediaPromptInputError, match="统计键"):
        svc.bump_stats(pid, "previewed".upper())
    with pytest.raises(svc.MediaPromptError, match="不存在"):
        svc.bump_stats("never-existed", "previewed")
    with pytest.raises(svc.MediaPromptInputError, match="kebab"):
        svc.bump_stats("Bad Shape", "previewed")
    assert svc.get_prompt(pid)["record"]["stats"]["previewed"] == 0  # 三次拒收都不落盘


def test_generation_plan_renders_and_applies_overrides() -> None:
    """`generation_plan`：服务端渲染 + 记录 params 作默认 + 请求覆盖（§6.2）。"""
    created = _save(
        body="一张关于{{主题}}的{{风格}}插画",
        params={"size": "16:9", "profile": "siliconflow"},
        slots={"主题": {"label": "文章主题"}, "风格": {"label": "风格", "choices": ["扁平插画"]}},
    )
    # 缺值 → 专门的业务异常（表现层 400），名单保序
    with pytest.raises(svc.MediaPromptMissingSlotsError) as caught:
        svc.generation_plan(created["id"], values={})
    assert caught.value.missing == ["主题", "风格"]
    assert "缺少变量：主题、风格" in str(caught.value)
    # 它是 MediaPromptInputError 的子类（400 面），但不是 MediaPromptError（200 面）
    assert isinstance(caught.value, svc.MediaPromptInputError)
    assert not isinstance(caught.value, svc.MediaPromptError)

    plan = svc.generation_plan(
        created["id"], values={"主题": " 山影 ", "风格": "扁平插画", "没用上的键": "x"}
    )
    # 正文模板以「插画」结尾、填值也是「扁平插画」——渲染按字面替换，服务端
    # 不去重（替用户改写正文是错的：模板作者写什么就发什么）
    assert plan.prompt == "一张关于山影的扁平插画插画"
    assert "{{" not in plan.prompt
    assert plan.values == {"主题": "山影", "风格": "扁平插画"}  # 只留真正参与渲染的
    assert plan.size == "1536x864"  # 记录里的比例换算成像素（16:9）
    assert plan.profile == "siliconflow"
    assert plan.prompt_version == 1

    # 请求显式覆盖：size 像素串原样、profile 换档案、负向覆盖记录里的
    over = svc.generation_plan(
        created["id"], values={"主题": "a", "风格": "b"},
        size="512x768", profile="dashscope", negative_prompt="水印",
    )
    assert over.size == "512x768" and over.profile == "dashscope"
    assert over.negative == "水印"
    # 不给覆盖时负向取记录里的当前版
    svc.save_prompt(
        pid=created["id"], title="文章头图", body="一张关于{{主题}}的{{风格}}插画",
        negative="模糊",
    )
    again = svc.generation_plan(created["id"], values={"主题": "a", "风格": "b"})
    assert again.negative == "模糊"


def test_resolve_size_table_pixels_and_fallbacks() -> None:
    """画幅换算：四个芯片比例查表、像素串原样、表外/脏值回退缺省。"""
    from musespiral.core.prompts.generate import DEFAULT_SIZE, RATIO_SIZES, resolve_size

    assert RATIO_SIZES["1:1"] == DEFAULT_SIZE  # 表里 1:1 就是缺省像素，两处口径一致
    for ratio, pixels in RATIO_SIZES.items():
        assert resolve_size(ratio) == pixels, ratio
        assert resolve_size(f"  {ratio}  ") == pixels  # 去空白后再查表
    assert resolve_size("768x768") == "768x768"  # 像素串原样
    for junk in ("4:3", "abc", "", "   ", None, 16, "1:1:1"):
        assert resolve_size(junk) == DEFAULT_SIZE, junk


def test_generation_plan_missing_vs_bad_shape() -> None:
    """id 形状错 → 400 面；形状对但不存在 → 业务失败（「提示词不存在」）。"""
    with pytest.raises(svc.MediaPromptInputError, match="kebab"):
        svc.generation_plan("Bad Shape", values={})
    with pytest.raises(svc.MediaPromptError, match="不存在"):
        svc.generation_plan("never-existed", values={})


def _sidecar(preview_id: str, **payload) -> None:
    """写一份预览旁车（回填面的数据源；不经过生成，零网络）。"""
    from musespiral.services import media_gen_service

    directory = media_gen_service.preview_dir()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{preview_id}.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )


def test_prompt_from_preview_creates_history_record() -> None:
    """从预览回填：正文取自旁车、来源 history、ref 记预览 id、params 取旁车。"""
    pid_preview = "0123456789abcdef"
    _sidecar(
        pid_preview,
        prompt="赛博朋克城市夜景，霓虹反光",
        provider="siliconflow", model="FLUX.1-schnell",
        generated_at="2026-11-30T10:00:00", size="768x768",
        profile="fluxbox",
    )
    created = svc.prompt_from_preview(preview_id=pid_preview)
    assert created["ok"] is True and created["version"] == 1
    record = svc.get_prompt(created["id"])["record"]
    assert record["source"] == {"origin": "history", "ref": pid_preview}
    assert record["versions"][0]["body"] == "赛博朋克城市夜景，霓虹反光"
    assert record["params"] == {"size": "768x768", "profile": "fluxbox"}
    assert record["title"] == "赛博朋克城市夜景，霓虹反光"  # 短于 40 字 → 用全文
    # 旁车仍在（回填不消耗预览——用户还可以继续采纳）
    assert (svc.store.prompts_dir().parent / "media_preview" / f"{pid_preview}.json").is_file()


def test_prompt_from_preview_old_sidecar_without_extras() -> None:
    """老旁车（无 profile/values 四键）照样能回填——只是 params 只剩 size。"""
    old_preview = "fedcba9876543210"
    _sidecar(
        old_preview, prompt="一只橘猫", provider="x", model="y",
        generated_at="2026-01-01T00:00:00",
    )
    created = svc.prompt_from_preview(preview_id=old_preview, title="  橘猫旧图  ")
    record = svc.get_prompt(created["id"])["record"]
    assert record["title"] == "橘猫旧图"  # 显式标题优先并 strip
    assert record["versions"][0]["body"] == "一只橘猫"
    assert record["params"] == {}  # 旁车没有 size/profile → 不造字段


def test_prompt_from_preview_rejects_missing_and_bad_shape() -> None:
    """预览过期 → 业务错（可读「预览不存在或已过期」）；形状错 → 形参错 400。"""
    with pytest.raises(svc.MediaPromptError, match="预览不存在"):
        svc.prompt_from_preview(preview_id="aaaabbbbccccdddd")
    with pytest.raises(svc.MediaPromptInputError, match="形状非法"):
        svc.prompt_from_preview(preview_id="../etc/passwd")
    with pytest.raises(svc.MediaPromptInputError, match="形状非法"):
        svc.prompt_from_preview(preview_id=1234)
    # 旁车在但正文空 → 业务错（不是 500）
    empty = "1111222233334444"
    _sidecar(empty, prompt="   ")
    with pytest.raises(svc.MediaPromptError, match="没有提示词文本"):
        svc.prompt_from_preview(preview_id=empty)


# ── 评审修正（2026-11-30）：按版本统计 / 填值上限 / 带记录的预览不重建 ──────


def test_bump_stats_keeps_per_version_breakdown() -> None:
    """§4.4「按版本的预览/采纳拆行」：给了版本号就同批记进 `stats.versions[<v>]`。"""
    pid = _save()["id"]
    assert "versions" not in svc.get_prompt(pid)["record"]["stats"]  # 没计数前仍是三键形态
    svc.bump_stats(pid, "previewed", version=1)
    svc.bump_stats(pid, "adopted", version=1)
    created = svc.save_prompt(
        pid=pid, title="文章头图", body="一张关于{{主题}}的水彩插画"
    )  # 追加 v2：按版本计数随记录走
    assert created["version"] == 2
    svc.bump_stats(pid, "previewed", version=2)
    svc.bump_stats(pid, "previewed", version=2)
    svc.bump_stats(pid, "adopted", version=2)
    stats = svc.get_prompt(pid)["record"]["stats"]
    assert stats["previewed"] == 3 and stats["adopted"] == 2  # 记录级仍累计
    assert stats["versions"] == {
        "1": {"previewed": 1, "adopted": 1},
        "2": {"previewed": 2, "adopted": 1},
    }
    # 落盘内容过得了核心校验器（下次保存不会被 stats.versions 拦成 400）
    from musespiral.core.prompts import model

    path = store.record_path(pid)
    assert model.validate_record(_raw(path)) == []
    # 没给版本号（老旁车/手写路径）只计记录级，拆行不动
    svc.bump_stats(pid, "previewed")
    stats = svc.get_prompt(pid)["record"]["stats"]
    assert stats["previewed"] == 4 and stats["versions"]["2"]["previewed"] == 2


def _core_errors(row: dict) -> list:
    from musespiral.core.prompts import model

    return model.validate_record(row)


@pytest.mark.parametrize(
    "versions",
    ["x", {"0": {}}, {"-1": {}}, {"1": "x"}, {"1": {"previewed": -1}}, {"a": {}}],
)
def test_record_with_bad_per_version_stats_is_rejected_on_write(versions) -> None:
    """写严：`stats.versions` 形状错（非对象/非法版本号/负数）→ 校验报错。"""
    row = _raw(store.record_path(_save()["id"]))
    row["stats"]["versions"] = versions
    assert any("stats.versions" in err for err in _core_errors(row)), versions


def test_record_with_bad_per_version_stats_is_dropped_on_read() -> None:
    """读宽：手改文件里的坏 `stats.versions` 整项丢弃，记录照常可读（不 500）。"""
    pid = _save()["id"]
    path = store.record_path(pid)
    row = _raw(path)
    row["stats"]["versions"] = {"1": {"previewed": 2, "adopted": 0}, "x": {}, "0": {}}
    store.write_json(path, row)
    stats = svc.get_prompt(pid)["record"]["stats"]
    assert stats["versions"] == {"1": {"previewed": 2, "adopted": 0}}


def test_render_rejects_overlong_values() -> None:
    """填值上限（评审）：单值 > 2,000 或渲染后 > 16,000 → 400 面，不出网。"""
    from musespiral.core.prompts import model
    from musespiral.core.prompts.slots import SlotValueError, render

    assert model.VALUE_MAX_CHARS == 2000 and model.RENDERED_MAX_CHARS == 16000
    long_one = "长" * (model.VALUE_MAX_CHARS + 1)
    with pytest.raises(SlotValueError, match="主题.*过长"):
        render("一张关于{{主题}}的插画", {"主题": long_one})
    # 单值不超、但正文把同一变量重复到渲染后超限
    body = ("{{主题}}" * 4 + "|") * 3  # 4×2000×3 = 24,000 > 16,000
    assert len(body) <= model.BODY_MAX_CHARS
    with pytest.raises(SlotValueError, match="渲染后的提示词过长"):
        render(body, {"主题": "长" * model.VALUE_MAX_CHARS})
    assert render("一张关于{{主题}}的插画", {"主题": "长" * model.VALUE_MAX_CHARS})
    # 服务层把它映射成形参错（400 面），不是业务失败
    created = _save(body="一张关于{{主题}}的插画")
    with pytest.raises(svc.MediaPromptInputError, match="过长") as caught:
        svc.generation_plan(created["id"], values={"主题": long_one})
    assert not isinstance(caught.value, svc.MediaPromptError)  # 落在 400 面，不是 200 面


def test_prompt_from_preview_with_prompt_id_returns_existing_record() -> None:
    """预览来自库里的记录（素材库「从提示词库选」后生成）→ 回原记录，不建重复的 history。"""
    origin = _save(title="雪地柴犬", body="一只在雪地里打滚的柴犬")
    pre = "0123456789abcdef"
    _sidecar(
        pre, prompt="一只在雪地里打滚的柴犬", provider="siliconflow", model="FLUX.1-schnell",
        generated_at="2026-11-30T10:00:00", size="1024x1024",
        prompt_id=origin["id"], prompt_version=1, values={},
    )
    before = len(store.record_paths())
    back = svc.prompt_from_preview(preview_id=pre)
    assert back == {
        "ok": True, "id": origin["id"], "version": 1,
        "title": "雪地柴犬", "existing": True,
    }
    assert len(store.record_paths()) == before  # 没有多出一条 history
    assert all(
        svc.get_prompt(p.stem)["record"]["source"]["origin"] != "history"
        for p in store.record_paths()
    )


def test_prompt_from_preview_with_deleted_prompt_id_backfills() -> None:
    """旁车带 prompt_id 但原记录已删 → 按手写预览回填一条 history 记录（图还在，词不该丢）。"""
    pre = "fedcba9876543210"
    _sidecar(
        pre, prompt="一只橘猫", provider="siliconflow", model="FLUX.1-schnell",
        generated_at="2026-11-30T10:00:00", size="1024x1024",
        prompt_id="gone-away", prompt_version=2, values={},
    )
    back = svc.prompt_from_preview(preview_id=pre)
    assert "existing" not in back and back["id"] != "gone-away"
    record = svc.get_prompt(back["id"])["record"]
    assert record["source"] == {"origin": "history", "ref": pre}
    assert record["versions"][0]["body"] == "一只橘猫"


def test_prompt_from_preview_handwritten_is_deduped_by_preview_id() -> None:
    """评审 R2-6：同一张手写预览重复「存为提示词」→ 回已有记录，不建第二条 history。

    反证：回填故意不删预览、按钮成功后即恢复可点——不查重就会建出两条内容相同的
    history（source.ref 相同）。
    """
    pre = "deadbeefdeadbeef"
    _sidecar(
        pre, prompt="雨夜霓虹", provider="siliconflow", model="FLUX.1-schnell",
        generated_at="2026-11-30T10:00:00", size="1024x1024", profile="fluxbox",
    )
    first = svc.prompt_from_preview(preview_id=pre)
    assert "existing" not in first
    second = svc.prompt_from_preview(preview_id=pre, title="改个标题")
    assert second == {
        "ok": True, "id": first["id"], "version": 1,
        "title": first.get("title") or svc.get_prompt(first["id"])["record"]["title"],
        "existing": True,
    }
    assert len(store.record_paths()) == 1, "同一预览只对应一条记录"
    # 不同预览照常各建一条
    _sidecar("feedfacefeedface", prompt="另一张", provider="x", model="y",
             generated_at="2026-11-30T10:00:00")
    third = svc.prompt_from_preview(preview_id="feedfacefeedface")
    assert third["id"] != first["id"] and len(store.record_paths()) == 2


# ── W4 导入导出与起步模板（2026-11-30，设计 §3.1 F7/F8、§4.4、§6.1、§10.1 P4）──
#
# 导入 / 导出的纯逻辑在 core/prompts/transfer.py（信封、外部记录 → 可落盘记录、
# 冲突规划）；这里测服务层的编排：I/O 真发生（盘上取证）、错误分层（输入错
# MediaPromptInputError ↔ 业务失败 MediaPromptError）、「要么全进、要么一条不进」、
# 起步模板随包读取与幂等。


def _v(body: str, **extra) -> dict:
    """一版（极简：只写校验必填以外的键；message / saved_at 缺了由导入补）。"""
    return {"v": 1, "body": body, **extra}


def _item(pid: str, *, body: str | None = None, **overrides) -> dict:
    """一条极简的可导入记录——**记录形状**（§4.1：正文在版本里，不是 prompt_save
    的入参形状）；其余键靠导入补缺省。"""
    row = {
        "id": pid,
        "title": f"标题 {pid}",
        "versions": [_v(f"正文 {pid}" if body is None else body)],
    }
    row.update(overrides)
    return row


def _wipe() -> None:
    for path in store.record_paths():
        path.unlink()


def _ids() -> list[str]:
    return sorted(path.stem for path in store.record_paths())


# ── 导出 ────────────────────────────────────────────────────────────


def test_export_envelope_holds_full_records_in_list_order() -> None:
    """导出 = `{schema, exported_at, items}`；items 是完整记录原样，顺序同列表缺省。"""
    _save(title="甲", body="甲的正文 {{主题}}", tags=["配图"],
          slots={"主题": {"label": "文章主题"}}, params={"size": "16:9", "profile": "siliconflow"})
    _save(title="乙", body="乙的正文")
    out = svc.export_prompts()
    data = out["data"]
    assert out["ok"] is True and set(data) == {"schema", "exported_at", "items"}
    assert data["schema"] == 1 and data["exported_at"]
    assert [row["id"] for row in data["items"]] == [
        item["id"] for item in svc.list_prompts()["items"]
    ]
    for row in data["items"]:
        assert row == svc.get_prompt(row["id"])["record"]   # 与盘上读回的逐键相同
    first = next(row for row in data["items"] if row["title"] == "甲")
    assert first["slots"] == {"主题": {"label": "文章主题"}}
    assert first["params"] == {"size": "16:9", "profile": "siliconflow"}
    assert first["versions"][0]["body"] == "甲的正文 {{主题}}"
    assert first["source"] == {"origin": "manual", "ref": ""}


def test_export_ids_filters_in_given_order_and_dedupes() -> None:
    a, b, c = (_save(title=name)["id"] for name in ("甲", "乙", "丙"))
    data = svc.export_prompts(ids=[c, a, c])["data"]
    assert [row["id"] for row in data["items"]] == [c, a]
    assert svc.export_prompts(ids=[])["data"]["items"] == []


def test_export_unknown_id_is_business_failure_and_bad_shape_is_400() -> None:
    """点名要的 id 不存在 → 业务失败（不能静默给一份少一条的备份）；形状错 → 400。"""
    _save(title="甲")
    with pytest.raises(svc.MediaPromptError, match="提示词不存在: nope"):
        svc.export_prompts(ids=["nope"])
    with pytest.raises(svc.MediaPromptInputError, match="kebab"):
        svc.export_prompts(ids=["Bad_ID"])
    with pytest.raises(svc.MediaPromptInputError, match="ids 必须是"):
        svc.export_prompts(ids="a,b")
    with pytest.raises(svc.MediaPromptInputError, match="ids 必须是"):
        svc.export_prompts(ids=[7])


def test_export_empty_library_is_an_empty_envelope() -> None:
    data = svc.export_prompts()["data"]
    assert data["schema"] == 1 and data["items"] == [] and data["exported_at"]
    assert not store.prompts_dir().exists(), "导出是纯读，不该顺手建目录"


# ── 导入：验收 + 冲突 ────────────────────────────────────────────────


def test_import_roundtrip_restores_the_same_records() -> None:
    """§10.1 P4 验收：导出再导入得到同一组记录。

    三条形态各异（手写带变量声明与档案 / AI 起草来源 / 两版 + 星标 + 使用统计）
    → 导出 → 清空库 → 导入。id、标题、全部版本、标签、备注、变量声明、参数、
    星标、统计、两个时间戳逐一相同；**只有 `source.origin` 变**——它回答的是
    「这条记录怎么进的这个库」，导入进来的就是 `import`（§4.1 来源枚举）。
    """
    plain = _save(title="甲", body="甲 v1", tags=["配图"], notes="一句备注",
                  slots={"主题": {"label": "主题"}}, params={"size": "16:9"})["id"]
    drafted = _save(title="乙", body="乙的正文", origin="ai", ref="draft-1")["id"]
    grown = _save(title="丙", body="丙 v1")["id"]
    _save(pid=grown, title="丙", body="丙 v2", message="改一版")
    svc.star_prompt(grown, True)
    svc.bump_stats(grown, "previewed", now="2026-11-30T10:00:00")

    before = {row["id"]: row for row in svc.export_prompts()["data"]["items"]}
    assert len(before) == 3
    _wipe()
    assert not store.record_paths()

    assert svc.import_prompts(items=list(before.values())) == {
        "ok": True, "imported": 3, "skipped": 0,
    }
    after = {row["id"]: row for row in svc.export_prompts()["data"]["items"]}
    assert sorted(after) == sorted([plain, drafted, grown])
    for pid, original in before.items():
        assert after[pid]["source"]["origin"] == "import", pid
        assert {**after[pid], "source": original["source"]} == original, pid
    assert [v["v"] for v in after[grown]["versions"]] == [1, 2]
    assert after[grown]["starred"] is True and after[grown]["stats"]["previewed"] == 1


def test_import_roundtrip_survives_hand_edited_oversize_records() -> None:
    """评审 2026-11-30 第 1 条（high）：§10.1 P4「导出再导入得到同一组记录」必须对
    **人工编辑过**的记录也成立。

    判例：读侧明确「读到 9,000 字的正文时保留原文」（`model.py` 模块头），可导出
    这份文件再导入，旧实现在导入面走写侧严校验 → 整批拒（9,000 字正文 / 2,500 字
    备注 / 90 字标题三项全拒），「无备份时用导出的 JSON 找回」就成了假承诺。
    修后导入走 `validate_record(lax_limits=True)`：结构/类型仍严，长度上限放行；
    **保存路径仍严**（下面是同一条用例的后半段）。
    """
    pid = _save(title="合规标题", body="合规正文")["id"]
    path = store.record_path(pid)
    raw = _raw(path)
    raw["title"] = "标" * 90
    raw["notes"] = "注" * 2500
    raw["versions"] = [
        {"v": n, "body": ("正" * 9000) if n == 1 else f"第 {n} 版",
         "negative": "", "params": {}, "message": "", "saved_at": "2026-11-30T00:00:00"}
        for n in range(1, 61)
    ]
    raw["active"] = 60
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    assert len(svc.get_prompt(pid)["record"]["versions"]) == 60   # 读宽：60 版 / 90 字标题都读得出来

    exported = svc.export_prompts()["data"]["items"]
    _wipe()
    assert svc.import_prompts(items=exported) == {"ok": True, "imported": 1, "skipped": 0}
    back = svc.get_prompt(pid)["record"]
    assert (len(back["title"]), len(back["notes"]), len(back["versions"])) == (90, 2500, 60)
    assert len(back["versions"][0]["body"]) == 9000 and back["active"] == 60

    # 写侧仍严：导入进来的超限内容一保存就被拦下并点名（读宽不截断、写严报出来）
    with pytest.raises(svc.MediaPromptInputError) as excinfo:
        svc.save_prompt(pid=pid, title=back["title"], body="新正文")
    assert "title 超过 80 字符" in str(excinfo.value)


def test_import_length_limits_are_lax_but_types_are_still_strict() -> None:
    """放行的只有**长度**：类型/结构错仍整批拒（否则「读宽」就成了「不校验」）。"""
    svc.import_prompts(items=[_item("long-ok", body="正" * (model.BODY_MAX_CHARS + 1))])
    assert len(svc.get_prompt("long-ok")["record"]["versions"][0]["body"]) == model.BODY_MAX_CHARS + 1
    with pytest.raises(svc.MediaPromptInputError, match=r"versions\[0\]\.body 必须是非空字符串"):
        svc.import_prompts(items=[_item("blank", body="")])
    with pytest.raises(svc.MediaPromptInputError, match="title 必须是非空字符串"):
        svc.import_prompts(items=[_item("no-title", title="")])
    with pytest.raises(svc.MediaPromptInputError, match="不接受键 model"):
        svc.import_prompts(items=[_item("bad-params", params={"model": "x"})])
    assert not store.record_path("blank").exists() and not store.record_path("no-title").exists()


def test_import_rejects_non_string_timestamps_instead_of_rewriting_them() -> None:
    """评审第 7 条：模块头承诺「给了的键按原值严校验」，时间戳曾例外——`created_at: 123456`
    被悄悄换成 now 并回 `{ok:true}`。现在：没给 / 空串才补 now，给了别的就 400。"""
    with pytest.raises(svc.MediaPromptInputError, match=r"items\[0\]\.created_at 必须是时间串"):
        svc.import_prompts(items=[{**_item("t"), "created_at": 123456}])
    with pytest.raises(svc.MediaPromptInputError, match=r"versions\[0\]\.saved_at 必须是时间串"):
        svc.import_prompts(items=[_item("t2", versions=[{"v": 1, "body": "x", "saved_at": ["no"]}])])
    assert store.record_paths() == []
    # 没给 / 空串 → 补当前时间（正常路径不受影响）
    svc.import_prompts(items=[{**_item("t3"), "created_at": "", "updated_at": None}])
    record = svc.get_prompt("t3")["record"]
    assert record["created_at"] and record["updated_at"]


def test_import_keeps_unknown_keys_of_hand_edited_records() -> None:
    """读侧保留的未知键（外部工具写的字段）导出时带着、导入时原样带回——备份不丢别人的字段。"""
    pid = _save(title="甲")["id"]
    path = store.record_path(pid)
    raw = _raw(path)
    raw["x_external_tool"] = {"rank": 3}
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    exported = svc.export_prompts()["data"]["items"]
    assert exported[0]["x_external_tool"] == {"rank": 3}
    _wipe()
    svc.import_prompts(items=exported)
    assert _raw(store.record_path(pid))["x_external_tool"] == {"rank": 3}


def test_import_skip_conflict_leaves_the_existing_record_untouched() -> None:
    pid = _save(title="甲")["id"]
    before = store.record_path(pid).read_bytes()
    out = svc.import_prompts(items=[_item(pid, title="同 id 的外来记录"), _item("fresh")])
    assert out == {"ok": True, "imported": 1, "skipped": 1}
    assert store.record_path(pid).read_bytes() == before, "跳过 = 原文件一个字节不动"
    assert svc.get_prompt(pid)["record"]["title"] == "甲"
    assert svc.get_prompt("fresh")["record"]["source"]["origin"] == "import"


def test_import_rename_conflict_writes_a_copy_under_the_next_free_id() -> None:
    svc.import_prompts(items=[_item("foo", title="原来的"), _item("foo-2", title="占位")])
    out = svc.import_prompts(items=[_item("foo", title="外来的")], on_conflict="rename")
    assert out == {"ok": True, "imported": 1, "skipped": 0}
    assert svc.get_prompt("foo")["record"]["title"] == "原来的"
    assert svc.get_prompt("foo-2")["record"]["title"] == "占位"
    assert svc.get_prompt("foo-3")["record"]["title"] == "外来的"
    assert _ids() == ["foo", "foo-2", "foo-3"]


def test_import_rename_fits_the_id_length_cap() -> None:
    """64 字符的 id 撞名后改 `xxx…x-2`：给后缀让位后再截基名，落盘的仍是合法 kebab。"""
    long_id = "a" * model.ID_MAX_CHARS
    svc.import_prompts(items=[_item(long_id)])
    svc.import_prompts(items=[_item(long_id)], on_conflict="rename")
    assert _ids() == sorted([long_id, "a" * (model.ID_MAX_CHARS - 2) + "-2"])
    for pid in _ids():
        assert model.validate_id(pid) == [] and store.record_path(pid).exists()


def test_import_duplicate_ids_inside_one_batch_follow_the_policy() -> None:
    """同一文件里重复的 id：后一条撞前一条，按同一策略处理。"""
    batch = [_item("dup", title="第一条"), _item("dup", title="第二条")]
    assert svc.import_prompts(items=batch) == {"ok": True, "imported": 1, "skipped": 1}
    assert svc.get_prompt("dup")["record"]["title"] == "第一条"
    _wipe()
    assert svc.import_prompts(items=batch, on_conflict="rename") == {
        "ok": True, "imported": 2, "skipped": 0,
    }
    assert [svc.get_prompt(pid)["record"]["title"] for pid in ("dup", "dup-2")] == [
        "第一条", "第二条",
    ]


def test_import_treats_an_unreadable_file_as_occupied() -> None:
    """盘上有同名坏文件（读不出来、列表里看不见）也算冲突：不顶掉它，改名另起。"""
    store.prompts_dir().mkdir(parents=True)
    broken = store.record_path("foo")
    broken.write_text("{not json", encoding="utf-8")
    assert svc.list_prompts()["total"] == 0            # 列表里看不见它
    assert svc.import_prompts(items=[_item("foo")]) == {"ok": True, "imported": 0, "skipped": 1}
    assert broken.read_text(encoding="utf-8") == "{not json"
    assert svc.import_prompts(items=[_item("foo")], on_conflict="rename")["imported"] == 1
    assert broken.read_text(encoding="utf-8") == "{not json"
    assert store.record_path("foo-2").exists()


def test_import_refreshes_the_derived_index() -> None:
    svc.import_prompts(items=[_item("one"), _item("two")])
    assert store.read_index()["total"] == 2


def test_concurrent_imports_of_one_record_never_share_a_renamed_id() -> None:
    """查重 → 落盘是 check-then-act：八个线程同时导入同一条并要求改名，必须落在
    八个不同的 id 上（`@_serialized` 把整段串行；不锁会有两个线程都选中 `race-2`）。"""
    svc.import_prompts(items=[_item("race")])
    results: list[dict] = []
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            results.append(
                svc.import_prompts(items=[_item("race")], on_conflict="rename")
            )
        except BaseException as exc:  # pragma: no cover - 线程里抛错由下面的断言点名
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert not errors, errors
    assert all(r == {"ok": True, "imported": 1, "skipped": 0} for r in results)
    assert _ids() == ["race"] + [f"race-{n}" for n in range(2, 10)]


# ── 导入：校验 ──────────────────────────────────────────────────────


def test_import_rejects_the_whole_batch_when_any_item_is_bad() -> None:
    """要么全进、要么一条不进：第 3 项坏了，前两项也不落盘（不留半截导入）。"""
    with pytest.raises(svc.MediaPromptInputError, match=r"items\[2\]"):
        svc.import_prompts(items=[_item("ok-a"), _item("ok-b"), _item("bad", body="")])
    assert store.record_paths() == []
    assert not store.prompts_dir().exists(), "校验阶段不碰文件系统（连目录都不建）"


@pytest.mark.parametrize("item,fragment", [
    ("not an object", "必须是对象"),
    ({"title": "没有 id", "versions": [_v("x")]}, "items[1].id"),
    ({"id": "Bad_ID", "title": "t", "versions": [_v("x")]}, "kebab"),
    ({"id": "../escape", "title": "t", "versions": [_v("x")]}, "kebab"),
    # 顶层 body 是 prompt_save 的入参形状，不是记录形状：没有 versions 就不是一条记录
    ({"id": "x1", "title": "t", "body": "x"}, "versions"),
    ({"id": "x1", "schema": 2, "title": "t", "versions": [_v("x")]}, "schema"),
    ({"id": "x1", "title": "t", "versions": [_v("")]}, "body 必须是非空字符串"),
    # 评审第 1 条：长度上限对导入放行（读宽），但仍须是字符串——用类型错顶替原「超长」样例
    ({"id": "x1", "title": "t", "versions": [_v(123)]}, "必须是非空字符串"),
    ({"id": "x1", "title": "", "versions": [_v("x")]}, "title"),
    ({"id": "x1", "title": "t", "versions": [_v("x")], "tags": ["a"] * (model.TAGS_MAX + 1)}, "tags 超过"),
    ({"id": "x1", "title": "t", "versions": [_v("x")], "tags": [1]}, "tags[0]"),
    (
        {"id": "x1", "title": "t", "versions": [_v("x", params={"model": "whatever"})]},
        "不接受键 model",
    ),
    ({"id": "x1", "title": "t", "versions": [_v("x")], "params": {"size": "huge"}}, "size"),
    ({"id": "x1", "title": "t", "versions": [_v("x")], "starred": "yes"}, "starred"),
    ({"id": "x1", "title": "t", "versions": [_v("x")], "slots": {"主题": {}}}, "label"),
    ({"id": "x1", "title": "t", "versions": []}, "versions"),
    ({"id": "x1", "title": "t", "versions": "v1"}, "versions"),
    (
        {"id": "x1", "title": "t", "versions": [
            {"v": 2, "body": "b", "message": "", "saved_at": "2026-11-30T00:00:00"},
            {"v": 2, "body": "c", "message": "", "saved_at": "2026-11-30T00:00:00"},
        ]},
        "递增",
    ),
    ({"id": "x1", "title": "t", "versions": [_v("x")], "active": 9}, "active"),
    ({"id": "x1", "title": "t", "versions": [_v("x")], "kind": "3d"}, "kind"),
])
def test_import_item_validation_is_strict(item, fragment: str) -> None:
    """写严：给了的键按原值严校验（不静默截断 / 丢弃 / 改写），错误带 items[i] 定位。"""
    with pytest.raises(svc.MediaPromptInputError) as excinfo:
        svc.import_prompts(items=[_item("ok"), item])
    assert "items[1]" in str(excinfo.value) and fragment in str(excinfo.value)
    assert store.record_paths() == []


def test_import_bad_envelope_fields_are_input_errors() -> None:
    for items in ("x", {"id": "a"}, None):
        with pytest.raises(svc.MediaPromptInputError, match="items 必须是"):
            svc.import_prompts(items=items)
    with pytest.raises(svc.MediaPromptInputError, match="on_conflict"):
        svc.import_prompts(items=[_item("a")], on_conflict="overwrite")
    assert store.record_paths() == []


def test_import_empty_items_is_a_noop() -> None:
    assert svc.import_prompts(items=[]) == {"ok": True, "imported": 0, "skipped": 0}
    assert not store.prompts_dir().exists()


def test_import_fills_defaults_and_records_the_import_origin() -> None:
    """极简项补缺省；来源改写为 import（项里自带的 source 不读）；给了的键原样进。"""
    stats = {"previewed": 3, "adopted": 1, "last_used_at": "2026-11-01T00:00:00"}
    out = svc.import_prompts(items=[
        _item("mini", source={"origin": "ai", "ref": "x"}, stats=stats,
              versions=[{"v": 1, "body": "正文 mini"}]),
    ])
    assert out == {"ok": True, "imported": 1, "skipped": 0}
    record = svc.get_prompt("mini")["record"]
    assert record["source"] == {"origin": "import", "ref": ""}
    assert record["kind"] == "image" and record["starred"] is False and record["active"] == 1
    assert record["tags"] == [] and record["slots"] == {} and record["params"] == {}
    assert record["created_at"] and record["updated_at"] and record["versions"][0]["saved_at"]
    assert record["stats"] == stats
    assert record["versions"][0] == {
        "v": 1, "body": "正文 mini", "negative": "", "params": {}, "message": "",
        "saved_at": record["versions"][0]["saved_at"],
    }
    assert model.validate_record(record) == []


def test_import_fills_active_and_version_defaults_on_multi_version_items() -> None:
    """多版项没给 active → 指向最新一版（读侧同口径）；每版只写了正文也能落盘。"""
    svc.import_prompts(items=[{
        "id": "multi", "title": "多版",
        "versions": [
            {"v": 1, "body": "第一版"},
            {"v": 2, "body": "第二版", "negative": "不要文字", "message": "改一版"},
        ],
    }])
    record = svc.get_prompt("multi")["record"]
    assert record["active"] == 2
    assert [v["negative"] for v in record["versions"]] == ["", "不要文字"]
    assert [v["message"] for v in record["versions"]] == ["", "改一版"]
    assert all(v["saved_at"] and v["params"] == {} for v in record["versions"])


def test_import_rejects_a_partial_stats_object() -> None:
    """「给了的键严校验」：stats 是一个整体，只写半个不补全、直接拒。"""
    with pytest.raises(svc.MediaPromptInputError, match="stats.adopted"):
        svc.import_prompts(items=[_item("half", stats={"previewed": 3})])
    assert not store.prompts_dir().exists()


def test_import_normalizes_only_after_validation() -> None:
    """合法但带首尾空白的值归一后落盘（读侧同口径，不留假变更）；空白到非法的值仍拒。"""
    svc.import_prompts(items=[
        _item("tidy", title="  标题  ", tags=[" 配图 "], params={"size": " 16:9 "}),
    ])
    record = svc.get_prompt("tidy")["record"]
    assert record["title"] == "标题" and record["tags"] == ["配图"]
    assert record["params"] == {"size": "16:9"}
    with pytest.raises(svc.MediaPromptInputError, match="tags"):
        svc.import_prompts(items=[_item("dup-tag", tags=["配图", " 配图 "])])
    assert store.record_path("dup-tag").exists() is False


# ── 起步模板 ─────────────────────────────────────────────────────────


def _keys(value) -> set[str]:
    found = set()
    if isinstance(value, dict):
        for key, inner in value.items():
            found.add(key)
            found |= _keys(inner)
    elif isinstance(value, list):
        for inner in value:
            found |= _keys(inner)
    return found


def test_seed_templates_are_six_valid_records_without_model_names() -> None:
    """§4.4：六条；id 唯一且 kebab；每条都能落盘；不含任何模型名，也不绑定档案。"""
    templates = svc.seed_templates()
    assert len(templates) == 6
    ids = [template["id"] for template in templates]
    assert len(set(ids)) == 6 and all(model.validate_id(pid) == [] for pid in ids)
    for template in templates:
        assert model.validate_record(template) == []
        assert template["source"] == {"origin": "seed", "ref": ""}
        assert template["active"] == 1 and len(template["versions"]) == 1
        assert template["versions"][0]["body"].strip(), "占位也得有正文，否则载入后是条空记录"
        # 模板不绑档案：档案名因人而异，绑了就可能在用户机器上指向一个不存在的档案
        assert set(template["params"]) <= {"size"}
        assert set(template["versions"][0]["params"]) <= {"size"}
    raw = store.read_seed_templates()
    keys = _keys(raw)
    assert not keys & {"model", "profile"}, keys & {"model", "profile"}
    text = json.dumps(raw, ensure_ascii=False).lower()
    for token in config.DIALECT_FORBIDDEN:   # 与方言守门同一张禁用子串表
        assert token not in text, f"起步模板出现了模型/供应商名: {token!r}"


def test_seed_data_files_exist_via_resources() -> None:
    """起步模板随包可读：走 importlib.resources（zip 安装态同一条路径），文件名就是模板 id
    （幂等按 id 认的落点）。不依赖 TOML 解析，任何 Python 版本都跑。"""
    names = sorted(entry.name for entry in store.seed_dir().iterdir())
    assert len(names) == 6 and all(name.endswith(".json") for name in names), names
    assert [item["id"] for item in store.read_seed_templates()] == [
        name[:-len(".json")] for name in names
    ]


def test_seed_data_is_declared_as_package_data() -> None:
    """pyproject 的 package-data **列表**里有这一条 glob（解析出来判，不做子串匹配——
    注释里提到同一个串不算数）。编辑安装态下文件本来就在磁盘上，所以只有这条声明能
    保证打进 wheel；上面那条资源测试证明不了它。

    `tomllib` 是 3.11 才进标准库的，而项目声明 `requires-python >= 3.10`、CI 矩阵含 3.10：
    那里没有它就如实跳过这一条（不能 importorskip——pytest 9 起函数内用会直接报错）。
    """
    try:
        import tomllib
    except ImportError:
        pytest.skip("Python < 3.11 标准库无 tomllib：package-data 声明未核（3.11+ 的矩阵里核）")
    pyproject = tomllib.loads(
        (Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    )
    patterns = pyproject["tool"]["setuptools"]["package-data"]["musespiral"]
    assert "core/prompts/seed_data/*.json" in patterns, patterns


def test_seed_prompts_loads_all_six_and_is_idempotent() -> None:
    """§6.1：第一次全进，`added` 列出新进的 id；第二次 `added` 为空且盘上一个字节不动。"""
    ids = [template["id"] for template in svc.seed_templates()]
    assert svc.seed_prompts() == {"ok": True, "added": ids}
    assert _ids() == sorted(ids)
    record = svc.get_prompt(ids[0])["record"]
    assert record["source"] == {"origin": "seed", "ref": ""}
    assert record["created_at"] and record["versions"][0]["saved_at"]
    assert store.read_index()["total"] == 6
    snapshots = {path.name: path.read_bytes() for path in store.record_paths()}
    assert svc.seed_prompts() == {"ok": True, "added": []}
    assert {path.name: path.read_bytes() for path in store.record_paths()} == snapshots
    assert svc.list_prompts()["total"] == 6


def test_seed_skips_existing_ids_and_never_overwrites() -> None:
    """库里已有同 id 的记录（用户自己写的、加了星标）→ 跳过它、只补其余五条，原记录不动。"""
    svc.import_prompts(items=[_item("seed-article-hero", title="我自己写的头图")])
    svc.star_prompt("seed-article-hero", True)
    before = store.record_path("seed-article-hero").read_bytes()
    out = svc.seed_prompts()
    assert len(out["added"]) == 5 and "seed-article-hero" not in out["added"]
    assert store.record_path("seed-article-hero").read_bytes() == before
    assert svc.get_prompt("seed-article-hero")["record"]["title"] == "我自己写的头图"
    assert svc.get_prompt("seed-article-hero")["record"]["starred"] is True
    assert len(_ids()) == 6


def test_seed_readds_a_template_the_user_deleted() -> None:
    """删掉之后「它已经不在库里了」：再点一次载入只补回那一条，其余不动。"""
    seeded = svc.seed_prompts()["added"]
    svc.delete_prompt(seeded[0])
    assert svc.seed_prompts() == {"ok": True, "added": [seeded[0]]}
    assert svc.list_prompts()["total"] == 6


def test_seed_with_a_broken_template_is_a_business_failure(monkeypatch) -> None:
    """安装包损坏不是用户的输入错：`MediaPromptError`（200 + ok:false，不是 400），且一条不写。"""
    monkeypatch.setattr(
        store, "read_seed_templates",
        lambda: [_item("ok-one"), {"id": "Bad", "title": "t", "versions": [_v("x")]}],
    )
    with pytest.raises(svc.MediaPromptError, match=r"起步模板损坏：items\[1\]"):
        svc.seed_prompts()
    assert store.record_paths() == []


def test_seed_reports_a_single_broken_template_instead_of_silently_loading_fewer(
    tmp_path, monkeypatch,
) -> None:
    """评审第 2 条：坏模板曾在读面被静默丢弃——「6 条」会变成 5 条并回 `{ok:true}`，
    与「一条都读不到要报错」自相矛盾（`seed_prompts` 自己的理由）。修后：坏文件在
    读面以带文件名的错误条目返回，载入报错点名文件、且一条不写。

    这里走真的 `read_seed_templates`（假 seed 目录 + 真 JSON 解析），只换目录。
    """
    seed = tmp_path / "seed"
    seed.mkdir()
    (seed / "a.json").write_text(json.dumps(_item("seed-a"), ensure_ascii=False), encoding="utf-8")
    (seed / "b.json").write_text("{broken", encoding="utf-8")
    (seed / "c.json").write_text(json.dumps(_item("seed-c"), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(store, "seed_dir", lambda: seed)

    raw = store.read_seed_templates()
    assert len(raw) == 3, "坏模板不该被静默丢弃（否则「少载几条」无从察觉）"
    assert [item.get("seed_file") for item in raw if "seed_error" in item] == ["b.json"]
    with pytest.raises(svc.MediaPromptError, match=r"起步模板损坏：b\.json"):
        svc.seed_prompts()
    assert store.record_paths() == [], "整批拒：连好的 a/c 也不写（不留半截）"


def test_read_seed_templates_survives_a_missing_directory_on_any_traversable(monkeypatch) -> None:
    """评审第 4 条：`zipfile.Path.iterdir()` 在目录缺失时抛 `ValueError`（不是 OSError），
    只兜 OSError 会让「装包缺 seed_data」变成 500。这里用一个抛 ValueError 的假目录
    覆盖这条路径；真实文件系统（不存在 → FileNotFoundError）另用 tmp 路径对照。"""
    class _ZipLike:
        def iterdir(self):
            raise ValueError("Can't listdir a file")

    monkeypatch.setattr(store, "seed_dir", lambda: _ZipLike())
    assert store.read_seed_templates() == []
    monkeypatch.setattr(store, "seed_dir", lambda: Path("/nonexistent/seed_data"))
    assert store.read_seed_templates() == []


def test_seed_prompts_without_packaged_data_is_a_readable_business_failure(
    monkeypatch,
) -> None:
    """package-data 漏装（目录读不到）→ 读面回空，载入报可读的业务失败而不是静默成功。"""
    monkeypatch.setattr(store, "read_seed_templates", lambda: [])
    with pytest.raises(svc.MediaPromptError):
        svc.seed_prompts()


def test_restore_still_works_for_an_over_limit_imported_record() -> None:
    """评审 2026-11-30 第 7 条：恢复是**修复手段**，不该被记录级长度挡死。

    判例：导入一条 90 字标题 + 两版的记录（导入是读宽口径，进得来），此后
    `restore v1` 报「恢复后记录不合法：title 超过 80 字符: 90」——用户连回滚
    都做不到，且没有任何提示告诉他原因。修后：结构/类型坏仍拒；只超长则照常
    恢复，响应里带 `warnings` 让界面提醒「保存前先改」。保存路径仍严（同一条用例后半）。
    """
    svc.import_prompts(items=[{
        "id": "long-title", "title": "标" * 90,
        "versions": [{"v": 1, "body": "第一版"}, {"v": 2, "body": "第二版"}],
    }])
    out = svc.restore_prompt("long-title", 1)
    assert out["ok"] is True and out["version"] == 3
    assert out["warnings"] == ["title 超过 80 字符: 90"]
    record = svc.get_prompt("long-title")["record"]
    assert [v["v"] for v in record["versions"]] == [1, 2, 3]
    assert record["versions"][-1]["body"] == "第一版"
    # 保存仍严：同一条记录改不了（用户必须先处理超限字段）
    with pytest.raises(svc.MediaPromptInputError, match="title 超过 80 字符"):
        svc.save_prompt(pid="long-title", title="标" * 90, body="第三版")


def test_restore_still_rejects_structurally_broken_records() -> None:
    """放行的只有长度：结构/类型坏仍拒。

    构造面：`_load` 读记录时会先归一（未知 params 键会被丢掉），所以「手改坏文件 →
    归一后仍剩下结构错」的可用载体是**空标题**（`title: 123` 归一成空串）——归一
    与 `validate_record` 都判它是结构错，与长度无关。
    """
    store.prompts_dir().mkdir(parents=True, exist_ok=True)
    raw = {
        "schema": 1, "id": "broken-shape", "kind": "image", "title": 123, "starred": False,
        "tags": [], "notes": "", "slots": {}, "params": {}, "active": 1,
        "versions": [{"v": 1, "body": "x", "negative": "", "params": {}, "message": "", "saved_at": "2026-11-30T00:00:00"},
                     {"v": 2, "body": "y", "negative": "", "params": {}, "message": "", "saved_at": "2026-11-30T00:00:00"}],
        "source": {"origin": "manual", "ref": ""},
        "stats": {"previewed": 0, "adopted": 0, "last_used_at": ""},
        "created_at": "2026-11-30T00:00:00", "updated_at": "2026-11-30T00:00:00",
    }
    store.record_path("broken-shape").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(svc.MediaPromptError, match="恢复后记录不合法"):
        svc.restore_prompt("broken-shape", 1)
