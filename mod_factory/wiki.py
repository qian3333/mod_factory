"""从本地 Wiki 正文检索与需求相关的章节。检索不访问网络。"""
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from urllib.parse import quote, urlsplit

from .modules import MODULES
from .paths import knowledge_mode
from .wiki_source import SITE, cache_root


# 中文需求对应英文页面和查询词。条目只帮助召回，提供给模型的字段说明来自原文。
TOPICS = (
    ("Schedule data", "日程 行程 路线 巡回 驻点 路径 星期 周一 雨天驻 留在屋 行动轨迹 schedule schedules", "schedule time location rain weekday"),
    ("Gift taste data", "送礼 赠礼 礼物 收礼 最爱 喜好 憎恶 gift gifts tastes", "gift tastes love hate neutral"),
    ("NPC data", "村民 角色关系 新角色 新人物 双胞胎 夫妻 好友 亲友 师徒 立绘 肖像 生日 npc", "characters friendsandfamily home birthday portrait"),
    ("Dialogue", "对白 台词 对话 问答 聊天 谈话 后续话题 dialogue", "dialogue conversation topics response"),
    ("Event data", "剧情 事件 演出 过场 分支 选项 多人同场 cutscene event", "event preconditions commands quickQuestion"),
    ("Quest data", "任务 委托 寻物 失物 讨伐 归还 quest", "quest completion requirements next quests"),
    ("Special orders", "特别订单 特殊订单 收集订单", "objectives rewards duration"),
    ("Shops", "商店 鱼店 鱼铺 杂货店 店里 出售 上架 购买 库存 售卖 shop shops fishshop", "ItemId price shops"),
    ("Fish data", "新鱼 条鱼 鱼种 鱼类 钓鱼 钓到 钓获 能钓 垂钓 四条腿鱼 fish fishing", "fish location time weather chance"),
    ("Objects", "物品 道具 基础售价 出货价 可食用 图标 商品 object", "objects price edibility texture"),
    ("Recipe data", "配方 合成 烹饪 食谱 制作菜单 recipe", "ingredients crafting cooking unlock"),
    ("Crop data", "作物 种子 收获 耕种 crop", "crops seasons regrow stages"),
    ("Machines", "机器 加工 自动化 酿酒 小桶 熔炉 machine", "machines outputrules processing"),
    ("Animal data", "家畜 动物 畜牧 鸡舍 牛棚 animal", "farmanimals produce"),
    ("Pets", "宠物 领养 宠物品种 pet", "pets breeds"),
    ("Buildings", "建筑 建造 建材 工期 building", "buildings construction materials"),
    ("Furniture", "家具 摆件 家装 furniture", "furniture placement"),
    ("Maps", "地图 图块 调查点 传送 交互点 可交互 碰撞 tmx", "maps tiles action warp buildings"),
    ("Location data", "地点 采集 forage 地图入口 钓获条件 海滩钓 湖里钓", "locations forage fish spawn"),
    ("Weather data", "天气 风暴 降雨 weather", "weather conditions"),
    ("Weapons", "武器 刀剑 剑类 武器伤害 weapon", "weapons damage"),
    ("Monster data", "怪物 敌人 刷怪 史莱姆 monster", "monsters health damage drops"),
    ("Festival data", "节日 节庆 festival", "festival actors setup"),
    ("Mail data", "寄信 信件 附件信 次晨收到 回信 邮件 mail", "mail attachments item quest"),
    ("Game state queries", "游戏状态 好感条件 好感门槛 状态查询 随机概率 数值平衡 状态条件 条件查询", "game state queries player friendship"),
    ("Trigger actions", "触发动作 跨日 冷却 自动触发", "trigger actions day started"),
    ("Audio", "音乐 音效 背景乐 audio", "music sound cue"),
    ("Tools", "工具 水壶 鱼竿 锄头 tool", "tools upgrade"),
    ("Buffs", "增益 减益 状态效果 buff", "buffs effects duration"),
    ("Translations", "翻译 本地化 多语言 i18n", "translations localization"),
    ("Modder Guide/APIs/Input", "快捷键 按键 键鼠 手柄", "input buttons pressed"),
    ("Modder Guide/APIs/Events", "界面 面板 hud", "display rendered hud"),
    ("Fish Pond data", "鱼塘 养鱼池", "fish pond population produce"),
    ("Bundles", "献祭 收集包 社区中心", "bundles ingredients rewards"),
    ("Fruit trees", "果树 树苗", "fruittrees fruit seasons"),
    ("Wild trees", "野树 橡树 树液采集", "wildtrees tapper"),
    ("Boots", "靴子 鞋子", "boots defense immunity"),
    ("Hats", "帽子 头饰", "hats texture"),
    ("Shirts", "上衣 衬衫", "shirts texture"),
    ("Pants", "裤子 裤装", "pants texture"),
    ("Wallpaper and flooring", "壁纸 墙纸 地板", "wallpaper flooring"),
    ("Farmer sprite", "玩家外观 农夫换肤 发型", "farmer sprites"),
    ("Items/Object sprites", "物品换肤 物品贴图", "sprite index"),
    ("Minecarts", "矿车", "minecart destinations"),
    ("Monster eradication goals", "讨伐目标 怪物根除", "monsters reward"),
    ("Trinkets", "饰品 饰物", "trinkets effects"),
    ("Achievement data", "成就", "achievements unlock"),
    ("World map", "世界地图 小地图", "world map regions"),
    ("Location contexts", "地区天气 天气上下文", "weather conditions"),
    ("Modder Guide/APIs/Multiplayer", "联机 多人游戏 多人同步", "multiplayer messages"),
    ("Modder Guide/APIs/Config", "模组配置 配置文件", "config settings"),
    ("Content Patcher", "内容补丁 contentpatcher", "content packs"),
)
FOCUS = {
    "Schedule data": {"雨": "rain2 rainy", "周一": "weekday", "星期": "weekday"},
    "NPC data": {"双胞胎": "FriendsAndFamily", "师徒": "FriendsAndFamily", "夫妻": "FriendsAndFamily",
                 "好友": "FriendsAndFamily", "生日": "BirthDay BirthSeason"},
    "Fish data": {"雨": "rainy", "夏季": "season", "垂钓": "weather"},
    "Gift taste data": {"最爱": "neutral reference IDs", "讨厌": "dislike reference IDs"},
    "Shops": {"出售": "ItemId Price", "上架": "ItemId Price", "购买": "Price", "库存": "AvailableStock", "开店": "OpenShop"},
    "Quest data": {"失物": "LostItem", "同时开启": "next quests", "交付": "ItemDelivery"},
    "Event data": {"分支": "quickQuestion", "限时谈话": "addConversationTopic"},
    "Objects": {"图标": "SpriteIndex Texture", "售价": "Price"},
}
ASSET_PAGES = {
    "data/objects": "Objects", "data/shops": "Shops", "data/fish": "Fish data", "data/locations": "Location data",
    "data/characters": "NPC data", "data/npcgifttastes": "Gift taste data", "characters/schedules": "Schedule data",
    "characters/dialogue": "Dialogue", "data/events": "Event data", "data/quests": "Quest data",
    "data/specialorders": "Special orders", "data/mail": "Mail data", "data/craftingrecipes": "Recipe data",
    "data/cookingrecipes": "Recipe data", "data/crops": "Crop data", "data/machines": "Machines",
    "data/farmanimals": "Animal data", "data/buildings": "Buildings", "data/monsters": "Monster data",
    "data/fishponddata": "Fish Pond data", "data/triggeractions": "Trigger actions", "data/weapons": "Weapons",
}
STOP = set("the and with add for new from this mod modding data create an to of in please a make".split())
LEGACY = {"item": "Objects", "recipe": "Recipe data", "skin": "Items/Object sprites"}


def metadata(db):
    return {k: json.loads(v) for k, v in db.execute("SELECT key,value FROM meta")}


def db_path(cache):
    return cache_root(cache) / "modding.sqlite"


@contextmanager
def open_index(path):
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            yield db
    except sqlite3.Error as error:
        raise ValueError(f"无法读取 Wiki 索引。请运行 wiki sync 重建。{error}") from error


def status(cache=None):
    if knowledge_mode() == "skills-only":
        return {"status": "disabled", "hint": "当前工作区仅使用 Skill，已关闭 Wiki 检索。"}
    path = db_path(cache)
    if not path.is_file():
        return {"status": "not_synced", "hint": "请运行 python -m mod_factory wiki sync。"}
    with open_index(path) as db:
        return {"status": "ready", "directory": str(path.parent.resolve()), **metadata(db)}


def words(text):
    raw = re.findall(r"[A-Za-z][A-Za-z0-9_]*", text)
    split = re.sub(r"([a-z])([A-Z])", r"\1 \2", " ".join(raw)).replace("_", " ")
    return list(dict.fromkeys(w.lower() for w in [*raw, *split.split()] if len(w) > 1 and w.lower() not in STOP))


def search(request, module=None, limit=5, cache=None):
    if not 1 <= limit <= 12:
        raise ValueError("Wiki 检索数量须在 1 至 12 之间。")
    if knowledge_mode() == "skills-only":
        return {**status(cache), "sources": []}
    path = db_path(cache)
    if not path.exists():
        return {**status(cache), "sources": []}
    literal = words(request)[:32]
    folded = request.casefold()
    paths = re.findall(r"(?:data|characters)/[a-z][a-z0-9_]*", folded.replace("\\", "/"))
    asset_pages = {ASSET_PAGES[p] for p in paths if p in ASSET_PAGES}
    topics = []
    for title, labels, hints in TOPICS:
        matches = [k for k in labels.split() if (k in literal if k.isascii() else k in folded)]
        if matches or title in asset_pages:
            weight = sum(len(k) for k in matches) + (100 if title in asset_pages else 0)
            topics.append((weight, title, hints))
    topics.sort(key=lambda row: -row[0])
    module_page = LEGACY.get(module)
    url = getattr(MODULES.get(module), "source", "")
    if urlsplit(url).hostname == "stardewvalleywiki.com" and "/Modding:" in url:
        module_page = urlsplit(url).path.split("/Modding:", 1)[1].replace("_", " ")

    with open_index(path) as db:
        info = metadata(db)
        sources, used = [], set()

        def select(tokens, restrict=None, reason="text"):
            tokens = list(dict.fromkeys(tokens))[:55]
            where, args = [], []
            if tokens:
                where.append("passages MATCH ?")
                args.append(" OR ".join('"' + t + '"' for t in tokens))
            if restrict:
                where.append("passages.title=?")
                args.append("Modding:" + restrict)
            if not where or len(sources) >= limit:
                return
            if used:
                where.append("passages.title NOT IN (" + ",".join("?" for _ in used) + ")")
                args.extend(sorted(used))
            rank = "bm25(passages,1,4,1,0)," if tokens else ""
            row = db.execute("SELECT passages.title,section,body,anchor,revision,raw_file FROM passages "
                              "JOIN pages ON pages.title=passages.title WHERE " + " AND ".join(where)
                              + " ORDER BY " + rank + "passages.rowid LIMIT 1", args).fetchone()
            if row:
                title, heading, body, anchor, rev, raw_file = row
                used.add(title)
                sources.append({"title": title, "section": heading, "revision": rev, "match": reason,
                                "url": f"{SITE}/mediawiki/index.php?oldid={rev}" + ("#" + quote(anchor) if anchor else ""),
                                "raw_file": raw_file, "excerpt": body})

        # 优先在对应主题内定位具体字段，再为组合需求保留不同页面。
        requested_title = "Modding:" + re.sub(r"^modding:", "", request.strip(), flags=re.I).replace("_", " ")
        exact_page = db.execute("SELECT title FROM pages WHERE title=? COLLATE NOCASE", (requested_title,)).fetchone()
        if exact_page:
            select([], exact_page[0][len("Modding:"):], "title")
        for _, title, hints in topics:
            if (limit > 1 and module_page and "Modding:" + module_page not in used
                    and len(sources) == limit - 1 and title != module_page):
                continue
            focus = [v for k, v in FOCUS.get(title, {}).items() if k in folded]
            terms = words(" ".join(focus)) if focus else literal
            if terms:
                select(terms, title, "topic")
            if "Modding:" + title not in used:
                select(words(hints), title, "topic")
        # 未命中主题的英文术语可直接定位整个词。拆分复合字段会误召回普通词如 family。
        exact = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9_]*", request)
                 if len(w) > 1 and w.lower() not in STOP]
        # 组合需求中也保留可辨认的字段，例如“NPC 的 AvailableStock”。
        if topics:
            routed_names = {p.rsplit("/", 1)[-1] for p in paths if p in ASSET_PAGES}
            exact = [w.lower() for w in re.findall(r"\b[A-Za-z][A-Za-z0-9_]*", request)
                     if w.lower() not in routed_names and re.search(r"[a-z][A-Z]|[A-Za-z]_[A-Za-z]", w)]
        if exact and not exact_page:
            for _ in range(limit - len(sources)):
                before = len(sources)
                select(exact)
                if len(sources) == before:
                    break
        if module_page and "Modding:" + module_page not in used:
            select(literal, module_page, "module")
            if "Modding:" + module_page not in used:
                select([], module_page, "module")
        result = "matched" if any(s["match"] != "module" for s in sources) else "module_reference" if sources else "no_match"
        return {"status": result, "snapshot": info["snapshot"], "edition": info["edition"],
                "source": info["source"], "license": info["license"], "sources": sources}
