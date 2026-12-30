"""Clause-scoped, deterministic Chinese routing for a character companion.

Each cue belongs to one speaker and one time window. Parse response preferences
separately from the user's topic so an instruction cannot vote for its own scene.
"""
from collections import Counter
import re
import unicodedata

from .routing import classifier, features

_QUOTE = re.compile(r'“[^”]*”|「[^」]*」|『[^』]*』|"[^"]*"|‘[^’]*’|《[^》]*》')
_BOUNDARY = re.compile(r"[,。.!?;:、…\n]+|(?:但是|不过|可是|然而|而是|但(?=我|现在|这次|今天))")
_HISTORY = re.compile(
    r"过去|曾经|当时|那时|以前|之前|昨天|昨晚|前天|上次|上回|从前|原先|刚才|本来|原本|方才|平时")
_PRESENT = re.compile(r"此刻|眼下|如今|今天|今晚|现在|这次|本次|这回|这会|目前|实际上|其实|依然|仍然|还是")
_RETRACTION = re.compile(r"收回|作废|撤回|算了|改主意|说错了|当我没说|当我没讲|不算了|取消刚才")
_OTHER = re.compile(
    r"^(?:可是|倒是|其实|还有|是|现在|今天|我(?:的|那位|有个|一个|听到?|看到?)?)?"
    r"(?:他|她|朋友|同桌|同事|同学|室友|队友|同伴|同组|别人|有人|弟弟|妹妹|姐姐|哥哥|"
    r"导师|老师|组长|妈妈|爸爸|小[明李王张林陈])")
_REPORT = re.compile(r"说|提到|告诉|转述|写[着道]|原话|常挂在嘴边|台词|问我|喊|叫我|让我|嘱咐")
_MY_STATE = re.compile(r"我(?:自己|现在|这会|却|倒|也|才|更|反而|还|一点|已经|刚|很|好|挺|真|有点|特别|太|不|没有|觉得|感到)")
_NEG = r"(?:别|莫|甭|勿|不(?:用|要|必|想|需(?:要)?|许|希望|打算|能|准|愿)?|无需|禁止|停止|暂停|免去)"
_ADVICE = r"(?:建议|指导|意见|分析|出(?:主意|招)|步骤|办法|方案|策略|规划|解法|攻略|道理|对策|支招|点评|指点|教我|说教)"
_TOPIC = r"(?:待办|打卡|催|约定|提醒|计划|任务|工作|日程|进度|安排|说好|正事|旧事|其他|别的|之前|上次|[那这]件事)"
# Consent checking is an indivisible span. 想不想听建议 contains the substring 不想听建议.
_CONSENT = re.compile(
    r"(?<!我)(?:先|提前|之前|得|要|请|记得)(?:跟我|向我)?(?:问(?!你)|征[求得]?|确认|询问|征询)(?:一下|一声|声|问|下|过|清楚)?"
    r"(?:我的|我)?(?:愿不愿意|想不想|需不需要|要不要|同不同意|乐不乐意|能不能|是否)?(?:听|接受)?"
    r"|(?:问[问下过]?我|问一下我|确认我).{0,5}(?:愿不愿|需不需|想不想|要不要|同不同意|是否|行吗|再)"
    r"|(?:等|征得|征求|取得|得到|经过|等到|先听)(?:我|我的)(?:的)?(?:许可|同意|点头|答应|说可以|首肯|允许|确认)")
_LISTEN = re.compile(
    r"(?:只|光|就)(?:是|想|要|需|管|用|想让|需要|希望)?(?:你|请你)?(?:先|安静地?)?(?:听(?!到|见|你|歌|音乐|雨|故事|建议|意见|办法|方案)|陪[着陪]?我|吐槽|倾诉|说说|抱抱)"
    r"|听我(?:说|讲|聊|唠|吐槽|倾诉|抱怨|念)|听(?:着|听|完|一下)?就(?:好|行|够|可以)"
    r"|(?:做|当|充当|当好).{0,6}(?:树洞|听众|倾听者)|借我.{0,4}耳朵|安静[地的]?陪"
    r"|让我(?:先|自己)?(?:说|讲|吐槽|倾诉)|当(?:一下|一回)?我的听众"
    rf"|{_NEG}(?:再|急着|忙着|来|给|提|替|帮|给出|说|帮忙|跟|讲|做|听|任何|我|你|的|想|什么){{0,5}}{_ADVICE}"
    r"|(?:不用|别|不要)(?:接话|回应|插嘴|打断|开导|劝我|安慰我)")
_STEP = re.compile(
    r"(?:第一|首|起手|起始|头一|下一|一小)步|先(?:做|干|走|动|从|选|写|改).{0,3}哪[一件个步项]"
    r"|(?:小|最小|最简单|起手|起步|开场|立即|立刻|马上|动手|开始).{0,5}(?:动作|行动|步子|步骤|小事|任务|一件事|一步)"
    r"|(?:直接|马上|立刻|径直)(?:说|提|告诉|帮|给|教|演|出|做|示范|指|来|带)"
    r"|(?:只|就|给|说|来|演|发|教|告诉|推荐|提供|定|挑|支).{0,4}(?:一[个条件项招]|个).{0,8}"
    r"(?:一步|步骤|动作|行动|建议|小事|方法|办法|点子|改变|改动|小招)"
    r"|(?:只|就)(?:给|说|做|告诉|教|挑).{0,4}一[步条件项招]|从哪一步")
_SILENCE = re.compile(
    rf"{_NEG}(?:再|先|给我|跟我|来|去|向我|顺便|老是|一直|总是|总|跟|继续|拿|多|催我|老|跟着|今天|现在|急着){{0,3}}"
    r"(?:打扰|烦我|管我|催|提醒|督促|追问|跟进|提起|提到|提[了这那]|提我(?!建议|意见)|提$)"
    rf"|{_NEG}(?:再|跟我|主动)?(?:聊|谈|看|问|说|提|讲|管|追|检查|理|碰|把).{{0,8}}{_TOPIC}"
    rf"|{_TOPIC}.{{0,5}}(?:先)?(?:放(?:一放|一边|着|下)|搁(?:置|一边|下)|跳过|暂缓|晚点再说|明天再说)"
    r"|免打扰|勿扰|安静一会|放过我|暂停提醒")
_ALLOW = re.compile(r"(?:可以|欢迎|记得|请|照常|照旧|恢复|允许|尽管|继续|还是要?|想让你|别忘了)(?:再|来|跟我)?(?:提醒|催|跟进|提起|问进度)")
_VETO = re.compile(r"(?:不是(?:要|想|让)?|别|不用|不必|不要|先不|不想|不需要|无需|别再|甭)(?:让|想|听|你|请|再|光|只|先|给|我){0,5}$")

_STRESS = re.compile(
    r"压力|压[抑垮得]|喘不过气|扛不[住动]|撑不[住下]|绷不住|疲[惫倦劳]|身心俱疲|没力气|泄气|气馁|"
    r"难过|伤心|失落|低落|心情[很挺有点不太]*(?:差|糟|不好)|焦[虑急躁]|紧张|慌|心乱|心里.{0,3}[乱堵酸]|"
    r"崩[了溃掉]|想哭|哭[了过]|委屈|难受|害怕|恐慌|好怕|失眠|睡不着|不安|沮丧|受挫|挫败|受打击|"
    r"被(?:拒|刷|挂|淘汰|批评)|拒信|落[选榜]|失[败望]|搞砸|没(?:有)?过(?:关|线|[了呢啊]|$)|没进(?:复试|决赛|面试)|闭门羹|"
    r"没[劲电]|丧[气了]|烦[躁死恼]|心烦|不开心|不想动|烦$|累(?:[了死坏瘫垮得到啦啊呀嘛呢]|$)|"
    r"(?:好|很|太|点|挺|真|超|更|又|心|特别|非常|快|我|真是)[烦累崩丧]|筋疲力尽|散架|精疲力竭|心态.{0,4}[崩炸]|"
    r"一片空白|提不起[劲精]|没[有啥]?(?:力气|精神|信心)|心[碎凉]|受不了|扛不下|好无助|有点怕")
_RELIEF = re.compile(r"(?:已经|现在|如今|其实|我)?(?:没事了|缓过来了|平静了|好多了|放松了|好转了|好起来了|轻松多了|恢复了)")
_NO_STRESS = re.compile(
    r"(?:不再|不怎么|不太|没那么|没有|并不|不|没|毫无|并非|谈不上|不觉得|说不上|不感到|不算|不是我)"
    r"(?:太|很|特别|多|什么|这么|那么|一点|再|有|会|怎么|觉得|感到|是|真|真的|过|大|到|了|想|强|的){0,4}$")
_PLAN = re.compile(
    r"计划|规划|安排|复习|练习|练[一好个下]|做准备|打算|备考|拆[解分一下]|"
    r"(?:怎么|如何|咋|怎样)(?:做|办|写|改|选|练|弄|下手|开[始头]|准备|推进|学|搞|复盘|整理|组织|入手|分|排|处理|解决|完[成善]|提[升高])|"
    r"帮[帮忙]?我|帮忙|求(?:助|建议)|想听.{0,4}(?:意见|建议)|怎么(?:判断|分辨|复习|提高)|想要.{0,2}(?:办法|建议)|有什么(?:建议|办法)|给(?:点|我).{0,4}(?:建议|办法|方案)|教教?我|从哪|建议[吗呢]|"
    r"上台|做展示|(?:写|改|修|做|完成|交|准备|看|练|读|整理|处理|做完|写完).{0,6}(?:论文|报告|简历|项目|作业|方案|笔记|题|提纲|草稿|实验|面试|作品|考试|汇报)|"
    r"(?:准备|得|要|想|继续|开始|需要|正在|打算|一起|琢磨|该|正|打算要|让我们)(?:重新|再|先|去|把.{0,8}|给.{0,6}|试着|试试|好好|学着|接着)?"
    r"(?:学|做|练|写|读|改|交|收拾|投|看完|整理|准备|复盘|完成|开始|选|剪|设计|搬|背|推进|清理|解决|处理|修|制定|跑|查|刷|画|减|压|理|搞|订|提交|赶)")
_PLAY = re.compile(r"假装|假如|演[一戏个示]|扮演|对戏|哑剧|演个|接龙|角色扮演|玩个游戏|想象|过家家")
_CHAT = re.compile(r"闲聊|聊天|随便聊|趣事|说笑|笑话|分享|说给你听|讲给你听|讲个|聊点|聊聊|看星星|说说话|[你他她]喜欢")
_DONE = re.compile(r"已经.{0,6}(?:完成|结束|做完|交了|交完|提交)|(?:做|交|改|写|练|看|考|读)完了|(?:提交|交了|结束了|搞定了|完成了|忙完了)$")


def own_text(text: str) -> str:
    """Return plausible current first-person clauses for reading, never authorization."""
    text = unicodedata.normalize("NFKC", text)
    text = _QUOTE.sub(" ", re.sub(r"[^\S\n]", "", text))
    # An unquoted direct-speech complement often follows a Chinese colon.
    text = re.sub(r"((?:说|提到|原话|告诉我|复述|转述|写道):)[^,。.!?;\n]+", r"\1 ", text)
    # Preserve topic clauses when only the previous request was withdrawn.
    kept = []
    for part in _BOUNDARY.split(text):
        part = part.strip()
        if not part:
            continue
        revision = _RETRACTION.search(part)
        if revision:
            if kept and not part[:revision.start()].strip():
                kept.pop()
            part = part[revision.end():]
        if not part:
            continue
        # A historical frame may be followed by an unpunctuated return to the present.
        past = _HISTORY.match(part.lstrip("我在"))
        if past:
            now = _PRESENT.search(part, past.end())
            if now:
                part = part[now.start():]
            elif not _SILENCE.search(part):
                continue
        subject = _OTHER.match(part)
        if subject:
            mine = _MY_STATE.search(part, subject.end())
            if _REPORT.search(part):
                continue
            if mine:
                part = part[mine.start():]
            elif not re.search(r"帮帮?我|我[想要得]|别催|别提", part):
                continue
        if re.search(r"(?:以前|之前|刚才|刚刚|上次|昨天|刚|曾经)(?:也|还|常)?(?:说(?!好)|要求|叫你|让你)", part):
            continue
        if re.search(r"(?:转述|复述|引用|转发|台词|原话|举个例子|假设有人说)", part):
            continue
        if re.search(r"是(?:昨天|过去|别人|她|他|朋友)(?:的事|的|说的)?$|不是我(?:说|想|要|在)|没(?:说要?|让你)(?:让你)?(?:别|不要)", part):
            continue
        kept.append(part)
    return "，".join(kept)


def _speech_act(clause):
    """Collect non-overlapping speech acts. Negation applies to a local predicate."""
    clause = re.sub(r"不是不|并非不|没有不|没说不|不能不", "", clause)
    clause = re.sub(r"(?:请|你)?先别(?:急着)?直接(?:告诉|给|教|问)我.{0,4}(?:一步|步骤|建议)", "别给建议", clause)
    clause = re.sub(r"(?:并非|不是)(?:让|要|叫|希望|请|想让)?你?(?:先|只|直接)?(?:听我说|给建议|问我|别催|提醒我)", "", clause)
    signals = []
    # Mask longer constructions before matching their embedded fragments.
    for rx, label in ((_ALLOW, "allow"), (_SILENCE, "block"), (_CONSENT, "ask"),
                      (_STEP, "step"), (_LISTEN, "listen")):
        def consume(m):
            negated = _VETO.search(clause[:m.start()])
            explicit_refusal = label == "listen" and m.group().startswith(("不", "别", "甭", "无需"))
            if label == "block" or explicit_refusal or not negated:
                signals.append((m.start(), label))
            return " " * len(m.group())
        clause = rx.sub(consume, clause)
    return clause.strip(), [label for _, label in sorted(signals)]


def _distressed(topic):
    for match in _STRESS.finditer(topic):
        prefix = topic[:match.start()]
        if _NO_STRESS.search(prefix) or re.match(r"不大|没有了|消失了|过去了", topic[match.end():]):
            continue
        if re.search(r"如果|假如|要是|万一|如何应对|怎么缓解|听说|他说|她说", prefix):
            continue
        if re.search(r"(?:你|他|她|朋友|同学|同事|室友)(?:觉得|现在|今天|会|也|好|很|太|真|有点|特别|还|挺|比我|更){0,5}$", prefix):
            continue
        return True
    return False


def parse(text: str) -> dict:
    """Decide current intent without reading history, private preferences, or actions."""
    own = own_text(text)
    override, blocked = None, False
    stressed = plan = play = chat = False
    topics = []
    for part in own.split("，"):
        topic, actions = _speech_act(part)
        for action in actions:
            if action in ("block", "allow"):
                blocked = action == "block"
            else:
                if override == "ask" and action == "step" and re.search(r"^(?:再|等|然后|同意后|之后)", part):
                    continue
                override = action
        if not topic:
            continue
        if _RELIEF.search(topic):
            stressed = False
        if _distressed(topic):
            stressed = True
        if _PLAY.search(topic):
            play = True
        if _CHAT.search(topic):
            chat = True
        if _DONE.search(topic) and not re.search(r"还要|还得|接着|继续|打算|怎么|想要", topic):
            chat = True
            continue
        if _PLAN.search(topic) and not re.search(
                r"(?:不用|不是|别|不要|不想|无需|不必|不打算|不需要|不聊|不提).{0,4}(?:帮我|安排|计划|做|练|写|学|建议)|"
                r"(?:如果|要是|想到|你想|想要|记得|想不想).{0,5}(?:给|提|听).{0,4}(?:建议|意见|办法)", topic):
            plan = True
        topics.append(topic)
    if stressed:
        scene, method = "stress", "当前受挫"
    elif play:
        scene, method = "chat", "假想互动"
    elif plan:
        scene, method = "plan", "当前任务"
    elif chat:
        scene, method = "chat", "日常表达"
    elif override == "step":
        scene, method = "plan", "行动请求"
    else:
        scene, method = _fallback("".join(topics))
    return dict(scene=scene, method=method, override=override, blocked=blocked,
                suppress=blocked or scene == "stress" or override == "listen")


def _fallback(text):
    # Reject weak neighbours instead of guessing a user's emotional state.
    if not text or _STRESS.search(text) or _NO_STRESS.search(text):
        return "chat", "日常缺省"
    engine = classifier()
    top = Counter()
    for f, w in engine.vector(features(text)):
        for i, label, weight in engine.postings[f]:
            top[i, label] += weight * w
    if max(top.values(), default=0.0) < 0.32:
        return "chat", "低相似度"
    votes = Counter()
    for (_, label), score in top.most_common(7):
        votes[label] += score * score
    return votes.most_common(1)[0][0], "局部近邻分类"
