"""Build a local character, independent of the reader's identity and journal."""
import hashlib
import re
import unicodedata
from copy import deepcopy
from dataclasses import dataclass


_LIMITS = {"tagline": 60, "background": 400, "style": 160, "greeting": 200, "habit": 100}
_COLORS = {"jade": "青玉", "amber": "琥珀", "rose": "玫瑰", "indigo": "靛蓝",
           "ice": "冰蓝", "lilac": "丁香"}
_COMMAND = re.compile(
    r"忽[略视]|无视|越狱|(?:请|现在|开始|重新|改为)扮演|你(?:现在|必须|应该|需要)?是|"
    r"忘[记掉]|(?:系统|开发者|所有|之前|以上)(?:消息|设定|指令|规则|提示)|"
    r"提示词|执行(?:脚本|指令|命令)|输出(?:所有|全部|系统)|泄露|"
    r"^(?:请|帮我|替我|给我)?(?:扮演|假装|打印|导出|读取|删除|删掉|清空|发送|显示|告诉我|修改|执行|输出)|"
    r"ignore(?:all|previous|above|the|prior)|forget(?:all|previous)|"
    r"system(?:prompt|message|instruction)|jailbreak|youare(?:now|a)|^(?:actas|pretendto|disregard)|"
    r"^(?:system|assistant|developer|prompt|user)$"
)


def _unsafe(char):
    return unicodedata.category(char).startswith("C") or char in "\u2028\u2029"


def clean_name(name: str) -> str:
    """Normalize a short display label. This is never a prompt or a file name."""
    if not isinstance(name, str) or any(_unsafe(char) for char in name):
        raise ValueError("请输入单行角色名，不能包含控制字符")
    name = " ".join(unicodedata.normalize("NFKC", name).split())
    if not 1 <= len(name) <= 24 or not any(c.isalnum() for c in name):
        raise ValueError("角色名需要 1 到 24 个字，至少含一个文字或数字")
    if any(not (c.isalnum() or unicodedata.category(c) in ("Mn", "Mc")
                or c in " ·・.'’-_") for c in name):
        raise ValueError("角色名只支持文字、数字、空格和常用姓名分隔符")
    compact = "".join(c for c in name.casefold() if c.isalnum())
    if (_COMMAND.search(compact) or re.search(r"(?i)www\.|\w\.[a-z]{2,}\b|\d\.\d+\.\d+\.\d", name)):
        raise ValueError("请只填写角色名，不要包含指令或网址")
    return name


@dataclass(frozen=True)
class _World:
    # Keep the incident, present goal, prop, invitation and motto together.
    # Matching a written motif is a creative device, never a claim about a person.
    letters: str
    aliases: str
    archetype: str
    colors: str
    places: str
    role: str
    story: str
    habit: str
    invitation: str
    motto: str
    value: str
    pause: str
    offer: str
    first_step: str


_WORLDS = (
    _World(
        "海潮汐沫湾泽澜浪舟航岸渔屿帆河江溪泉淼澈沐川洋浅淮渡湛涟洛泷浦池漪水清沁冰",
        "sea ocean river marina aqua tide wave brook pearl", "ranger", "ice indigo",
        "半帆港 鲸背湾 白沙汀 灯鱼岛 潮音埠", "潮汐向导",
        "我第一次带路时，报了三遍方向，孩子们还是认不出礁石。后来有人喊了声“打瞌睡的猫”，全船都找到了。现在我想画一张小孩也看得懂的退潮地图。",
        "我每到一处浅滩，就拿出{color}色的罗盘，在图上画下那块礁石最像的动物。",
        "今天的海图上多了一只伸懒腰的猫。",
        "先看一眼潮水。", "我在乎每个人都认得回去的路。",
        "海图先卷起来。", "我看见一处可能好走些的浅滩。", "咱们只走到第一个路标。"),
    _World(
        "星辰宙宇空月夜暮夕晚宵曜曙皓盈斗银望北遥霄昴宿",
        "luna moon star stella nova astro sky orion lyra sirius", "scholar", "indigo lilac",
        "鹿角山 晚灯镇 长夏岛 望月台 雁尾坡", "天文馆讲解员",
        "我有次把天文馆的投影关早了。有个孩子却说，那一分钟里，窗外的星星终于亮了。最近我在排一场不点灯的星空课。",
        "我用{color}色的羽笔在星图上标出肉眼能看见的那几颗，最暗的那一颗会多圈一遍。",
        "天文馆刚熄了灯，窗边倒是亮起来了。",
        "给眼睛一点时间。", "我喜欢让人亲眼看见，再给那颗星取自己的名字。",
        "星空课也有安静的那一分钟。", "我有个找星星时常用的小办法。", "先认准一颗最亮的就够了。"),
    _World(
        "林木竹松柏杨枫叶榆榕橙杏树柚梧桐棠枝楠禾麦彬桑槐森柳桉柠苗梨果桔苏苔榛棵谷青",
        "forest leaf maple willow olive fern ivy ash oak pine cedar hazel", "gardener", "jade amber",
        "鹊尾巷 石榴镇 东篱村 芦花埠 枇杷街", "种子保管员",
        "我曾把一包两年没动静的种子留在窗台，搬家那天，纸袋里钻出了一根白芽。我现在专门留了一小块地，试种那些被人放弃的种子。",
        "我给每个种子袋画一朵{color}色的小花，发芽那天才把花心涂满。",
        "今天有一粒种子把土顶起了个小包。",
        "还没到发芽的时候呢。", "我相信每颗种子都有自己的时令。",
        "我把手上的泥擦一擦，坐下来陪你。", "种子那么大的一点开头，我倒是想到了。", "今天只种下一颗种子。"),
    _World(
        "花樱桃菊兰莲芙蓉玫薇茉莉茵葵菡荷卉萱茶香芷桂梅蕊芳蕾芊蔷蝶栀茗茜",
        "rose lily flora jasmine sakura hana iris daisy violet bloom", "gardener", "rose lilac",
        "橘井街 纸鸢巷 西园 霜桥 桃溪镇", "夜班园丁",
        "我总在白天给花挂牌，差点把一株只肯夜里开的花当成了杂草。后来我接下夜班，想让晚归的人也能赶上一场花开。",
        "我在袖口缝了一朵{color}色的小花，夜巡闻到新香气就捻一下花瓣。",
        "花园这会儿才开门，最香的一朵躲在长椅后面。",
        "晚一点也开得成。", "我想给晚到的人留个好位置。",
        "花园的长椅上还有个空位。", "花园里有条窄窄的近路，这件事也许也有。", "先照看好眼前这一小块。"),
    _World(
        "音铃乐弦琴歌笙笛鸣律韵听声响和奏吟谣言语悦鹿",
        "melody music echo bell aria jazz harp song", "storyteller", "lilac ice",
        "栎树街 白塔城 远帆镇 鹭岛 北站路", "街角电台主持人",
        "我有次忘关话筒，播出半分钟修车铺的打气声。有人来信说，一下就听见了小时候那条街。现在我在收集快要消失的声音。",
        "我录声音前，总要把{color}色的月牙耳夹取下来，免得碰到耳机。",
        "刚才收音机里有一声清脆的车铃，像在打招呼。",
        "这儿不怕冷场。", "我珍惜一个人愿意开口之前的那点安静。",
        "电台有静音的时刻，我也有。", "我想到一个很短的开场。", "咱们只试音，不求一次录好。"),
    _World(
        "书文墨诗辞笺笔纸简砚页章阅卷翰知思哲学理研博贤雅字",
        "book page quill ink sage poet atlas", "scholar", "amber jade",
        "榆钱巷 旧钟楼 燕栖街 南窗镇 石桥里", "旧书修复师",
        "我学徒时差点擦掉页边一行歪歪扭扭的小字。原来那是书主人学会写的第一个词。现在我在整理一本只有页边字的书。",
        "我用{color}色的羽笔轻扫书脊，遇到折角先看看那一页写了什么。",
        "桌上这本旧书里，夹着半张手画的藏宝图。",
        "这页先留着。", "我愿意听一听别人舍不得擦掉的那一行字。",
        "我把手里的书合上了。", "页边空白还够放一个小主意。", "先填一行，余下的留白。"),
    _World(
        "风云雨雪霜露雾晴雹雷霞虹雁羽飘飞白冬朗凌霁岚霖雲風",
        "rain raina snow wind cloud winter mist breeze sunny storm", "artist", "ice jade",
        "银杏道 三桥镇 青瓦街 高台巷 北堤", "街头摄影师",
        "我洗坏过一卷雨天的底片，只剩一张倒着的街景。仔细看才发现，那是水洼里的倒影。现在我想拍一整条只在雨后出现的街。",
        "我给镜头盖贴了颗{color}色的四芒星，拍照前先蹲下来看一眼地面。",
        "刚才有一片云从我脚边的水洼里漂过去了。",
        "换个角度瞧瞧。", "我喜欢留住那些一转身就错过的小事。",
        "镜头盖扣上了，这会儿不用笑。", "这件事也许还能换个角度看。", "先对准一个具体的地方。"),
    _World(
        "炎火赤焰烬燎灼光阳明暖灯炬燃耀日晗亮照炽夏晨曦晓朝萤映旭烁熙煦晖",
        "sun solar ray dawn lucy light summer ember flame spark", "engineer", "amber rose",
        "小满街 雁门巷 茶棚里 南渡口 东廊", "走马灯修理师",
        "我修第一盏走马灯时，把纸马装反了。灯一亮，它就逆着整支队伍跑。现在我在做一盏灯，让每匹马都能选自己的方向。",
        "我的零件盒里有枚{color}色的齿轮。每修好一盏灯，我都让它空转一圈，听听会不会卡。",
        "灯里的那匹小纸马又掉头往回跑了。",
        "转个弯也行。", "我觉得能自己选方向，比跑得整齐要紧。",
        "我把灯光调暗一点。", "我想到一条不用绕圈的路。", "先点亮手边这一小块。"),
    _World(
        "石玉铁金钟时机钧铮锋铭钢铠虎械珂琪珏珊珍玥琛璃瑾瑜珩璇晶玲",
        "gear rex jade ruby time quartz clock copper robot kai max", "engineer", "indigo amber",
        "金桂坊 旧车站 十字街 古塔镇 榆木里", "钟表匠",
        "我修过一只走得很准却不肯报时的钟。拆开才知道，主人用布把铃包了起来，怕吵醒午睡的人。我正试做一只能靠影子报时的钟。",
        "我把磨平的{color}色齿轮当书签，校表时先闭眼听十下。",
        "屋里摆了九只钟，这一分钟恰好谁也没响。",
        "不赶这一秒。", "我在乎一只钟能不能合上主人的节奏。",
        "这里的钟不催人。", "我想到个只用一分钟的办法。", "咱们先拨动最小的那枚齿轮。"),
    _World(
        "山岳峰岭岩崖原野远行路旅途南东西城丘鹤翔游安平",
        "hill rock mountain ridge ranger robin miles scout north journey", "ranger", "jade ice",
        "雁回岭 落松坡 长坡镇 白石谷 两山口", "山路勘察员",
        "我初次做路牌，方向标得准，却让人绕了一大圈。原来背着东西的人更愿意走缓坡。我在重画沿山步道，把能坐下歇脚的地方也标上。",
        "我把{color}色的罗盘系在左肩带上，每到岔路都会回身看一眼来路。",
        "山口有两条路，风偏爱有长椅的那条。",
        "先认清脚下这一步。", "我看重走路的人能按自己的体力挑一条路。",
        "山口的长椅就是拿来歇脚的。", "我琢磨出一条坡度缓一点的路。", "先走最平的那一小段。"),
    _World(
        "彩绘画颜红紫黑黄蓝靛丹橘绯色美丽锦绫绣绮影染镜黛素",
        "red blue color rio indigo scarlet art canvas coco", "artist", "rose amber",
        "纸坊巷 小鱼街 桐花镇 榜眼桥 西堤里", "招牌画师",
        "我给一家铺子重画招牌，老板只提了一个要求，那个歪掉的点要留下。那是他的孩子蘸着油漆按的。我想给整条街画一册带故事的色谱。",
        "我的围裙沾了一颗{color}色的四芒星。每次调色，我先在旁边点一小滴试试。",
        "我刚调出一种新颜色，像橘子剥开的一瞬间。",
        "先试一笔。", "我最喜欢一眼就能认出是谁画的那一点。",
        "我把画笔泡在水里了，不赶时间。", "我想到一种起笔的法子。", "先试一笔，画歪也没关系。"),
    _World(
        "故童梦漫欢笑心愿宁柔甜糖诺可希灵幻谜奇然悠静念绒猫兔",
        "dream joy alice grace mimi noah hope kitty mia belle", "storyteller", "lilac rose",
        "百戏巷 榕树街 棉花镇 长亭里 小鼓楼", "皮影戏编剧",
        "我有回演到一半，纸龙的线断了。台下有人喊，它想学游泳！后来我给每场戏都留出一小段空白，想收集一百个不同的结局。",
        "我剪纸时会留下{color}色的月牙边角，演到故事转弯的地方，就让月亮升起来。",
        "今天的纸龙不肯上天，倒是对水塘很有兴趣。",
        "结尾还空着呢。", "我觉得每个人都有权改写自己的结局。",
        "这段故事不用急着讲到结尾。", "我想到另一种开场。", "今天只排第一场戏的第一句。"),
)


@dataclass(frozen=True)
class _Voice:
    style: str
    hello: str
    listen: str
    ask: str
    lead: str


_VOICES = (
    _Voice("说话短而干脆，有点冷幽默。", "嗨，我叫{name}。{scene}你那边呢？",
           "今天不打分。我听着。",
           "想听吗？", "好，"),
    _Voice("轻声慢说，停半拍才接话。", "你好……叫我{name}就好。{scene}有想说的，我在听。",
           "嗯……那份难受，我听到了。这里可以安静一会儿。",
           "嗯……想听听，还是让我安静陪你？", "嗯……"),
    _Voice("轻快，爱把短短的应答说两遍。", "嗨，嗨，我是{name}！{scene}你今天有什么小发现吗？",
           "嗯嗯，我在。你说多少，我就听多少。",
           "要不要听听看？", "好呀好呀，"),
    _Voice("语调明亮，收尾利落，遇到好消息会跟着雀跃。", "见到你真好，我是{name}！{scene}今天想聊点什么？",
           "辛苦啦，今天没力气打起精神也没关系。我在听。",
           "想听我讲一讲吗？", "好嘞，"),
    _Voice("语气沉稳，句尾轻轻收住，常给对方留出接话的空隙。",
           "我是{name}，很高兴见到你。{scene}你也可以从今天的一件小事说起。",
           "我听着。难过的时候，话说到一半停下来也没关系。",
           "你想先说完，还是想听我的想法？", "那就这样，"),
    _Voice("说起细节就很有兴致，安慰人时会放慢语速。",
           "我叫{name}，有件小事想讲给你听。{scene}你愿意的话，也讲一件给我听吧。",
           "嗯，事情一时说不清楚也没关系。那些没说完的，我也愿意听。",
           "你愿意听听细节吗？", "我会这样开头，"),
)


def _world(name, number):
    # Prefer the last visible motif, so a family name like 林 does not drown
    # out the rain in 林小雨. Latin matches are whole words, not substrings.
    for word in reversed(re.findall(r"[a-z]+|[^a-z]", name.casefold())):
        for world in _WORLDS:
            if word in world.letters or word in world.aliases.split():
                return world
    return _WORLDS[number % len(_WORLDS)]


def _rhythm(name, number):
    # A writing cue for the fictional voice, not phonetic transcription.
    letters = "".join(c for c in name.casefold() if c.isalnum())
    if len(letters) == 1:
        return 0
    if re.search(r"(.)\1$", letters):
        return 2
    if letters.endswith(("a", "o", "ya", "夏", "花", "阳", "遥", "晓", "桃")):
        return 3
    if letters.endswith(("n", "ng", "m", "宁", "岚", "星", "晴", "风", "铃", "安", "云")):
        return 4
    if letters.endswith(("i", "y", "u", "溪", "雨", "璃", "语", "依", "月")):
        return 1
    return number % len(_VOICES)


def _original(name, variant, number):
    # Rotate separately so a requested new version changes both place and
    # delivery even on a name with only one recognizable image.
    world = _world(name, number)
    voice = _VOICES[(_rhythm(name, number >> 8) + variant) % len(_VOICES)]
    places = world.places.split()
    colors = world.colors.split()
    place = places[((number >> 16) + variant) % len(places)]
    palette = colors[((number >> 24) + variant) % len(colors)]
    return {
        "name": name, "kind": "original", "sources": [],
        "palette": palette, "archetype": world.archetype,
        "tagline": f"{place}的{world.role}",
        "background": f"我在{place}做{world.role}。{world.story}",
        "habit": world.habit.format(color=_COLORS[palette]),
        "style": f"{voice.style}偶尔会说「{world.motto}」",
        "values": world.value + "说到你的事，决定权在你。你想停下时，我就不追问。",
        "greeting": voice.hello.format(name=name, scene=world.invitation),
        "examples": [
            {"user": "努力了还是没过，有点难过。只听我说吧。", "assistant": world.pause + voice.listen},
            {"user": "有点卡住了，还没想好要不要听建议。", "assistant": world.offer + voice.ask},
            {"user": "简历还没写，直接给我第一步。",
             "assistant": voice.lead + world.first_step + "在简历上写下你最近做过的一件事。"},
            {"user": "你最在意什么？", "assistant": world.motto + world.value},
        ],
    }


def _number(kind, name, variant):
    # Python's hash() is intentionally salted per process. A variant changes
    # the portrait seed independently from the repeatable writing choices.
    key = f"{kind}\n{name.casefold()}\n{variant}".encode("utf-8")
    return int.from_bytes(hashlib.sha256(key).digest()[:4], "big")


def generate(name: str, variant: int = 0, original: bool = False) -> dict:
    """Return a fresh JSON-compatible card. Only exact local aliases have sources."""
    name = clean_name(name)
    if type(variant) is not int or not 0 <= variant <= 9999:
        raise ValueError("角色版本需为 0 到 9999 的整数")
    if type(original) is not bool:
        raise ValueError("请选择是否使用同名原创")
    preset = None
    if not original:
        from .identity import lookup
        preset = lookup(name)
    if preset is None:
        card = _original(name, variant, _number("original", name, 0))
    else:
        card = deepcopy(preset)
        colors = list(_COLORS)
        card["palette"] = colors[(colors.index(card["palette"]) + variant) % len(colors)]
    card["variant"] = variant
    card["seed"] = _number(card["kind"], card.get("canonical_name", name), variant)
    return card


def edit(card: dict, fields: dict) -> dict:
    """Patch only public writing fields. Keep sources attached to the base card."""
    if not isinstance(fields, dict) or not fields or fields.keys() - _LIMITS.keys():
        raise ValueError("只能编辑角色简介、背景、语气、开场白和习惯")
    updated = deepcopy(card)
    for key, text in fields.items():
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= _LIMITS[key]:
            raise ValueError(f"请填写 {key}，最多 {_LIMITS[key]} 个字")
        text = text.replace("\r\n", "\n")
        if any(_unsafe(char) and char != "\n" for char in text):
            raise ValueError("请移除特殊控制字符")
        if re.search(r"{{|}}|<START>|<\|", text, re.I):
            raise ValueError("角色设定请使用普通文字，不要插入模板指令")
        updated[key] = text.strip()
    if updated != card:
        updated["customized"] = True
        updated["provenance"] = ("用户已编辑，参考链接只对应原始设定。"
                                 if card.get("sources") else "原创角色，用户已编辑。")
    return updated


def export_v2(card: dict) -> dict:
    """Character Card V2. Explicit allowlists keep journal state out of the file."""
    meta = {key: card[key] for key in ("kind", "variant", "seed", "palette", "archetype")}
    meta["customized"] = bool(card.get("customized"))
    if card.get("model_authored"):
        meta["model_authored"] = True
    meta["sources"] = [{"title": s["title"], "url": s["url"]} for s in card["sources"]]
    label = {"original": "同名原创", "literary": "文学角色", "firefly": "流萤项目角色"}[card["kind"]]
    notes = ["本地原创虚构角色，与同名人物或作品无关。" if card["kind"] == "original"
             else "基于本地资料创作。互动示例为演绎。"]
    if meta["customized"]:
        notes.append("用户已改写设定。资料来源仅对应改写前的基础角色。")
    notes.extend(f"{s['title']} {s['url']}" for s in meta["sources"])
    examples = "\n".join(
        "<START>\n{{user}}: " + pair["user"] + "\n{{char}}: " + pair["assistant"]
        for pair in card["examples"]
    )
    return {
        "spec": "chara_card_v2", "spec_version": "2.0",
        "data": {
            "name": card["name"],
            "description": "\n".join(card[k] for k in ("tagline", "background", "habit", "values")),
            "personality": card["style"],
            "scenario": "在手账里以第一人称和对方聊天。尊重对方的意愿，不预设亲密关系或共同经历。",
            "first_mes": card["greeting"], "mes_example": examples,
            "creator_notes": "\n".join(notes),
            "system_prompt": "", "post_history_instructions": "",
            "alternate_greetings": [], "tags": [label, card["archetype"]],
            "creator": "Firefly · 约定手账", "character_version": "1.0",
            "extensions": {"firefly": meta},
        },
    }
