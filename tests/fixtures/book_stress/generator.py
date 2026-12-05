"""合成压测书生成器（Tier C 02 §2.2 / §7.2 验收 #7）。

120 章 / 50 角色 / 约 18.4 万字，**确定性生成**（同输入恒同输出）——夹具
不落盘为正文，而是按需在 tmp_path 里现建一本书，避免把 18 万字提交进仓。

用法（测试内）：

    from tests.fixtures.book_stress.generator import build_stress_book
    book = build_stress_book(tmp_path)      # → StressBook（slug、各 id、游标等）
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from musespiral.core.entities import CardField, EntityCard, Progression
from musespiral.core.tree import NodeMeta
from musespiral.services.book import store
from musespiral.services.fiction import codex_service

CHAPTERS = 120
CHARACTERS = 50
PARAS_PER_CHAPTER = 20
PARA_CHARS = 77  # 每段恰好 77 个非空白字符 → 120 × 20 × 77 = 184,800 字

# 确定性取样的轮转表（无随机数——保证每次生成一致）
_PLACES = ("jiangning_inn", "lin_manor", "city_gate", "river_dock", "old_temple")
_LORE = ("world_law", "calendar_rule")
_NAMES = (
    "林晚", "顾岩", "老王", "沈青", "周瑜", "苏小小的", "赵敏", "钱多多",
    "孙策", "李莫愁", "吴用", "郑屠", "王熙凤", "冯渊", "陈平", "褚英",
    "卫子夫", "蒋干", "沈从文", "韩非", "杨过", "朱棣", "秦琼", "尤三姐",
    "许仙", "何九叔", "吕布", "施耐庵", "张三丰", "孔明", "曹孟德", "严嵩",
    "华佗", "金圣叹", "魏征", "陶渊明", "姜子牙", "戚继光", "谢安", "邹忌",
    "窦娥", "潘金莲", "岳飞", "穆桂英", "萧峰", "陆逊", "傅青主", "百里奚",
    "宋江", "杜丽娘",
)


@dataclass(frozen=True)
class StressBook:
    slug: str
    root: Path
    node_ids: tuple[str, ...]       # 按章序
    character_ids: tuple[str, ...]
    place_ids: tuple[str, ...]
    lore_ids: tuple[str, ...]
    last_node: str
    total_chars: int


def _pid(i: int) -> str:
    return f"char_{i:02d}"


_FILLER = "夜雨敲窗烛影摇红更漏声声入梦来"


def _para(chapter: int, para: int) -> str:
    """一段**恰好** PARA_CHARS 个非空白字符的正文（嵌入角色名供别名命中）。

    填充串按需重复后截断到目标长度，所以全书字数可由常数推出、不靠试凑：
    全书 ≈ CHAPTERS × PARAS_PER_CHAPTER × PARA_CHARS（围栏是注释，不计字数）。
    """
    names = "、".join(_NAMES[(chapter + para + k) % CHARACTERS] for k in range(3))
    head = f"{names}三人立在檐下。"
    tail = f"（第{chapter + 1}章第{para + 1}段）"
    need = PARA_CHARS - len(head) - len(tail)
    fill = (_FILLER * (need // len(_FILLER) + 1))[:max(need, 0)]
    return f"{head}{fill}{tail}"


def build_stress_book(root: Path, *, slug: str = "stress") -> StressBook:
    """在 root 下现建压测书（已存在同名书会失败——测试请用 tmp_path）。"""
    store.create_book(root, slug, "压测书")
    node_ids: list[str] = []
    for c in range(CHAPTERS):
        node = store.create_node(
            root, slug, None, NodeMeta(id="", title=f"第{c + 1}章", extra={"pov_default": "char_00"})
        )
        node_id = node["node_id"]
        node_ids.append(node_id)
        pov = _pid(c % CHARACTERS)
        present = " ".join({_pid(c % CHARACTERS), _pid((c + 1) % CHARACTERS), _pid((c + 2) % CHARACTERS)})
        place = _PLACES[c % len(_PLACES)]
        paras = "\n\n".join(_para(c, p) for p in range(PARAS_PER_CHAPTER))
        text = (
            f"<!-- ms:scene s01 pov={pov} present=\"{present}\" place={place} -->\n"
            f"{paras}\n"
            f"<!-- /ms:scene -->\n"
        )
        store.save_node(root, slug, node_id, text, store.load_node(root, slug, node_id).sha256)

    character_ids: list[str] = []
    for i in range(CHARACTERS):
        cid = _pid(i)
        character_ids.append(cid)
        status = "无伤" if i else "左肩有伤，未愈"
        codex_service.save_card(
            root, slug,
            EntityCard(
                id=cid, type="character", name=_NAMES[i], aliases=(f"{_NAMES[i]}大人",),
                importance=5 if i < 5 else 3,
                notes="作者笔记，永不进上下文",
                fields={
                    "identity": CardField(type="line", value=f"第{i + 1}号人物，身份成谜"),
                    "gender": CardField(type="enum", value="female" if i % 2 else "male",
                                        values=("female", "male", "other")),
                    "personality": CardField(type="text", value="外柔内韧，遇事先算退路，从不轻信旁人"),
                    "speech": CardField(type="text", value="短句，少用敬语，偶尔反问"),
                    "status": CardField(type="text", value=status),
                    "appearance": CardField(type="text", value="身量中等，左眉有一道细疤，常穿月白襦裙，腰系丝绦"),
                    "faction": CardField(type="ref", value="han_yi_men"),
                    "secrecy": CardField(type="enum", value="inner", values=("public", "inner", "secret")),
                    "draft_ideas": CardField(type="text", ai="never", value="（只给人看）雪夜戏"),
                },
                progressions=(
                    Progression(at=f"{i + 10}/0", scene=f"{node_ids[(i + 10) % CHAPTERS]}/s01",
                                field="status", mode="replace", value="开始咳嗽，寒毒发作"),
                ),
                body="幼年失怙，由姑母抚养长大。擅长针黹与辨药。" * 6,
            ),
        )
    place_ids: list[str] = []
    for pid_ in _PLACES:
        place_ids.append(pid_)
        codex_service.save_card(
            root, slug,
            EntityCard(id=pid_, type="location", name=pid_, fields={"identity": CardField(type="line", value="城中一处要地")}),
        )
    faction = EntityCard(id="han_yi_men", type="faction", name="寒衣门", fields={"identity": CardField(type="line", value="江湖门派")})
    codex_service.save_card(root, slug, faction)
    lore_ids: list[str] = []
    for i, lid in enumerate(_LORE):
        lore_ids.append(lid)
        codex_service.save_card(
            root, slug,
            EntityCard(id=lid, type="lore", name=lid, include="always" if i == 0 else "detect",
                       fields={"identity": CardField(type="line", value="世界规则条目")},
                       body="天地灵气自东而来，每逢甲子大潮。" * 8),
        )
    total = store.load_book(root, slug).stats.get("total_chars", 0)
    return StressBook(
        slug=slug, root=root, node_ids=tuple(node_ids), character_ids=tuple(character_ids),
        place_ids=tuple(place_ids), lore_ids=tuple(lore_ids), last_node=node_ids[-1],
        total_chars=int(total),
    )
