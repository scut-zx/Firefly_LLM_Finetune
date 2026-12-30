"""Experimental Chinese discourse router. Pure, with no action or memory permissions.

The dialogue and calendar decisions share speaker attribution. Feeling stressed
can suppress the immediate turn, but never writes a calendar preference.
"""
from datetime import date, timedelta
import re
import unicodedata

from . import intent


_QUOTES = re.compile(r'[“「『‘"〈《]([^”」』’"〉》]{1,240})[”」』’"〉》]')
_QUOTED_SOURCE = re.compile(r"台词|口号|标语|转(?:发|述)|复述|文章|引用|示例|例句|小说|原文|截图|剧本|剧中|歌词|假设|举例|写着|写道")
_ENDORSED = re.compile(
    r"(?:我|本人|自己).{0,7}(?:感受|心里话|心声|真心话|原意|想法|意思|请求|要求|指令|诉求|真实感受)"
    r"|(?:我(?:自己|本人)?|现在|这次|这回|此刻|今天|真的|想|要|是)(?:刚刚?|也|想|要|想要|现在|这次|今天|特别|亲自|此刻|给){0,4}"
    r"(?:(?:向|对|跟|和|给)(?:你|流萤)(?:说|讲|提|发|表达|的)|说的是|想说的|想说|想讲)"
    r"|(?:现在|这回|这次|此刻|请).{0,6}(?:照|按照|按).{0,7}(?:办|执行|做|要求|来)|我也(?:这么想|一样|想这么说)|"
    r"(?:就是|是)(?:我(?:的)?|给你|对你)(?:本人)?(?:真正|现在|这回|当前)?(?:的)?(?:意思|需求|愿望|命令|心情)")
_NON_AUTHOR = re.compile(
    r"(?:没|不|并非)(?:有|是|代表)?(?:我|对你|跟你|我的意思|照|要求|想|让|给你)|"
    r"(?:借用|翻译|分析这句|转述|举例|假设)|(?:是|来自)(?:书|剧|电影|广告|视频|播客|群|朋友圈|[他她]|别人)")
_PERSON = (
    r"(?:(?<!其)[他她]们?|小[\u4e00-\u9fff]|阿[\u4e00-\u9fff]|老[王张刘李赵陈周徐孙黄吴马杨]|"
    r"(?:我(?:的|家|那个|那位|有个|一个)?|这位|那位)?(?:同[伴学事桌屋]|师[兄姐弟妹傅]|学[长姐弟妹]|教练|邻居|朋友|"
    r"室友|家人|搭档|女友|男友|对象|同组|队友|伙伴|闺蜜|顾客|客户|同寝|同伙|同僚|网友|同胞|老师|"
    r"组长|老板|导师|爸{1,2}|妈{1,2}|哥{1,2}|姐{1,2}|妹{1,2}|弟{1,2}|孩子|父亲|母亲|家属|同窗|爱人)|别人|旁人|有人)")
_REPORT = re.compile(
    rf"{_PERSON}.{{0,6}}(?:说|问|叫我|写道|希望|喊|要求|提醒|告诉|嘱咐|让我|发给我|发来)"
    rf"|(?:对|跟|向|和|告诉|请|通知|要求|叫|让|拜托|给){_PERSON}.{{0,5}}(?:说|写|讲|交代|表示|提醒|要求|转告|发|嘱咐|喊|留言)"
    rf"|(?:我|刚|已经|想)(?:请|告诉|嘱咐|要求|叫|让|拜托){_PERSON}")
_ADDRESSED = re.compile(r"^(?:但|不过|可是|而|然后|现在|这次|今天|明天|后天|至于|所以|可|其实)*(?:你|流萤|麻烦你|请你|我(?:也|自己|现在|想|呢|还|却|这边|倒|正|需要))")
_OTHER_STATE = re.compile(
    rf"^(?:其实|今天|现在|是|原来|可是|刚刚?|但|不过|倒是|而|可|换成|至于|我看|看到)*{_PERSON}"
    rf"|(?:的|那个人|那个|感到|紧张的|受挫的|害怕的)是{_PERSON}")
_NEGATED = re.compile(r"(?:没|不是|并非|从没|并未)(?:有|在|要|想)?(?:说|让|叫|希望|请|要求|想让|要你)|不要求你|"
                      r"不代表|不是我|假设|打个比方|要是有人|如果有人")
_REVISE = re.compile(r"^(?:哎|啊|噢|等下|等一下|不对|我|刚才|刚刚|前面|刚才那句|这句|那句|刚才说的)*"
                     r"(?:撤回|撤销|打错|写错|改口|改主意|讲错|口误|说反|算了|不算|说错|记岔|弄错|收回|作废|当我没说)")
_HIST = re.compile(r"^(?:我|在)?(?:之前|昨天|昨晚|上周|前天|上个?月|去年|上次|上回|过去|曾经|原本|刚才|刚刚|以前|那时|本来)")
_NOW = re.compile(r"今天|现在|仍然|这回|当前|此刻|依然|眼下|这次|还是|刚好|如今")
_SAY = re.compile(r"说|叫你|告诉你|要求|提到|让你|对你讲|写过")
_FUTURE = re.compile(r"^(?:过一阵|以后|未来|下周|下星期|下个月|每次|每天|一直|永远|之后一直|今后)")
_DATE = r"(?:今天|今早|今晚|今日|今儿|明天|明晚|明早|明日|明儿|后天|后晚|后日)"
_DAY = re.compile(_DATE)
_SIMPLE_DAY = re.compile(rf"^(?:就|仅|限|只|只限|只在|仅限|单指|等到|等|说的是|时间是|只说|就限|到|仅指)*{_DATE}"
                         r"(?:一天|这一天|这天|那天|而已|就好|就行|啊|吧|我?回来(?:时|后|的时候))?$")


def _expand_dates(text):
    """Expand coordination before punctuation splitting, preserving temporal order."""
    text = re.sub(r"(?:今明后|今明两?日?(?:和|及)后)(?:三天|三日)?", "今天和明天和后天", text)
    text = re.sub(r"今明(?:两天|两日|俩天|二天|两晚|天|日)?", "今天和明天", text)
    text = re.sub(r"明后(?:两天|两日|俩天|二天|两晚|天|日)?", "明天和后天", text)
    text = re.sub(r"(?:从)?(?:今天|今日|今晚)(?:开始)?(?:一直)?(?:到|直至|至|~|-)(?:后天|后日|后晚)", "今天和明天和后天", text)
    text = re.sub(rf"({_DATE})[、及跟与到至]?(?={_DATE})", r"\1和", text)
    text = re.sub(rf"(^|[,.!?:;。])({_DATE}(?:和{_DATE}){{0,2}}),(?={_DATE})", r"\1\2和", text)
    return text


def _quote_scope(text):
    def retain(match):
        # Attribution belongs to this quote only. A statement containing several
        # quotes without explicit scope is insufficient to derive authorization.
        left = re.split(r"[,。.!?;]", text[:match.start()])[-1][-26:]
        right = re.split(r"[,。.!?;]", text[match.end():].lstrip(",。!？"))[0][:26]
        historic = re.search(r"说过|讲过|问过|曾经|刚才|原本|上次|上回|昨天|以前|曾说", left)
        prefix = _ENDORSED.search(left) and not (historic or _QUOTED_SOURCE.search(left) or _REPORT.search(left))
        suffix = _ENDORSED.search(right) and not _NON_AUTHOR.search(right)
        if (prefix or suffix) and not (_NON_AUTHOR.search(left) or _NON_AUTHOR.search(right)):
            return "," + match.group(1) + ","
        return " "
    return _QUOTES.sub(retain, text)


def _clauses(text):
    normalized = unicodedata.normalize("NFKC", text)
    text = _expand_dates(_quote_scope(re.sub(r"[^\S\n]", "", normalized)))
    chunks = re.split(r"[,。.!?;:、…\n]+|(?:但是|不过|可是|然而|而是|但(?=我|现在|这次|今天))", text)
    kept = []
    speech = False
    for i, clause in enumerate(chunks):
        s = clause.strip()
        if not s:
            continue
        if speech and not _ADDRESSED.search(s):
            speech = False
            continue
        speech = False
        if _REPORT.search(s) or _QUOTED_SOURCE.search(s):
            speech = (s.endswith(("说", "说了", "说道", "要求", "讲", "问", "台词", "原话", "告诉我", "写道", "说的是"))
                      and " " not in clause)
            # Do not drop the user's reaction following a reported event.
            reaction = re.search(r"(?:让我|我却|我也|我倒|而我|我自己|我现在|我还是)(?:好|真|很|超|特别|有点|十分|都)", s)
            if not reaction:
                continue
            s = s[reaction.start():]
        elif _OTHER_STATE.search(s):
            mine = re.search(r"(?:让我|我却|我也|我倒|我更|我自己|我现在|我很|我特别|我挺|我好|我还是|我有点)", s)
            if not mine:
                continue
            s = s[mine.start():]
        if "谁" in s and i + 1 < len(chunks) and _OTHER_STATE.match(chunks[i + 1]):
            continue
        if _NEGATED.search(s) and not re.search(r"(?:不是不|没有不|没说我不|并非不)", s):
            continue
        if _REVISE.search(s):
            if kept and not re.search(r"(?:撤回|收回|作废).{1,8}(?:说|提|讲|那句|这句)", s):
                kept.pop()
            s = _REVISE.sub("", s, count=1).lstrip("了")
            if not s:
                continue
        if _HIST.match(s):
            if _SAY.search(s) and not re.search("说好", s):
                continue
            if not (_NOW.search(s) or re.search(r"让我|使我|一想|一看|的.{0,7}(?:别|不要|不必|不用|先不|甭)", s)):
                continue
            s = _HIST.sub("", s, count=1)
        kept.append(s)
    return kept


# A persistent side effect needs a direct request, not just an emotional cue.
_NEG = r"(?:不用|无需|不要|不想|别|莫|勿|不许|不必|不准|不可以|不能|先不|请不|能不|可不可以不|不希望|不需要|不愿|甭|暂停|停止|禁止|免去)"
_ASPECT = r"(?:再|了|继续|你|流萤|老是|总是|来|顺便|顺口|顺带|主动|追着我|追着|跟我|去|督着我|向我|给我|一直|着急|急着|多|老|又|被|受|听|让你|开口|一回来就|老盯着|提早|老想着)"
_ACTION = r"(?:催促?|提醒|督促|追问|跟进|过问|打扰|问起|问(?:我)?(?!要不要|愿不愿|需不需|想不想|是否|同不同意)|提起|提到|提及|盯着我|念叨)"
_BLOCK = re.compile(rf"{_NEG}{_ASPECT}{{0,4}}{_ACTION}|(?:免打扰|勿扰|先放过我|别管我|暂停跟进)|"
                    rf"{_NEG}{_ASPECT}{{0,3}}(?:提|打听|管|追).{{0,5}}(?:作业|进展|打卡|计划|进度|目标|任务|约定)")
_TOPIC = re.compile(r"任务|待办|约定|进度|正事|工作|计划|打卡|日程|目标|提醒|督促|清单|跟进|催|检查|安排|昨天的|原来的|上次的|旧事|手头的事|问我|说好的|提我|提[这那]")
_MUTE_OFF = re.compile(r"(?:关掉?|关闭|取消|退出|停用|解除|不要|不用|别开|不想开|不需要|别再用|结束).{0,4}免打扰|免打扰.{0,4}(?:关掉|关闭|取消|解除)")
_OTHER = re.compile(rf"(?:催促?|提醒|督促|追?问|跟进|打扰|追着)(?:一下)?(?:{_PERSON}|你)|"
                    rf"(?:让|请|叫|告诉|提醒|安排){_PERSON}.{{0,6}}(?:别|不必|不要|不准|不许|不用)")
_ALLOW = re.compile(r"(?:照常|照旧|正常|继续|还是要|随时|尽管|可以|允许|欢迎|记得|恢复|别忘了|别忘记|还得|得)(?:再|来|我)?(?:催|问|提醒|督促|跟进|打扰|$)")
_NEGATE_BLOCK = re.compile(r"(?:不是|并非|没说|没让|不要理解成|并没有|别以为|没有要求|不代表|别理解成)(?:我|让你|要你|希望你|要|今天|明天|后天|说|想|请你|在|不想){0,4}(?:别|不|甭|暂停|停止)")
_CONSENT_QUESTION = re.compile(r"(?:别|不要|不用|无需|不必)再?问我?(?:要不要|愿不愿|需不需|想不想|是否|同不同意)")


def _days(clause):
    return {{"今": 0, "明": 1, "后": 2}[day[0]] for day in _DAY.findall(clause)}


def _directive(s, topic):
    if _MUTE_OFF.search(s) or _OTHER.search(s) or _NEGATE_BLOCK.search(s) or _CONSENT_QUESTION.search(s):
        return None
    if re.search(r"别忘(?:了|记)|不要忘(?:了|记)|不介意|并不反对|不是不能|不是不让", s):
        return "allow"
    if _BLOCK.search(s):
        return "pause"
    if topic and re.search(rf"{_NEG}{_ASPECT}{{0,3}}(?:提|聊|谈|问|说|检查|碰|看|追|管|理)|"
                            r"(?:放一放|放一边|暂缓|搁置|搁一边|先放下)", s):
        return "pause"
    if topic and _DAY.search(s) and re.search(r"(?:不(?:可以|行|许|能|要|必|用)|免|算|停|跳过)(?:了)?$", s):
        return "pause"
    if _ALLOW.search(s) and re.search(r"提醒|问|催|跟进|打扰|照常|照旧|督促", s):
        return "allow"
    return None


def _schedule(clauses):
    selected = set()
    session = topic = False
    for i, clause in enumerate(clauses):
        topic = topic or bool(_TOPIC.search(clause))
        times = _days(clause)
        if not times:
            if i and re.match(r"(?:那|这)(?:天|一天|两天|几天)", clause):
                times = _days(clauses[i-1])
            for adjacent in (clauses[max(i-1, 0):i] + clauses[i+1:i+2]):
                if _SIMPLE_DAY.fullmatch(adjacent):
                    times.update(_days(adjacent))
        action = _directive(clause, topic)
        if action == "allow":
            selected.difference_update(times)
            if not times and not re.search(r"另开|下次|以后|换个|换一|新对话|下回|换对话", clause):
                session = False
            continue
        if action != "pause":
            continue
        if (_FUTURE.match(clause) or re.search(r"下周|下个月|以后|永远|周[一二三四五六日天]|\d+月|\d+号|\d{4}-", clause)
                or len(times) > 1 and "和" not in clause and not re.match(r"(?:那|这)(?:两天|几天)", clause)):
            continue
        if times:
            selected.update(times)
        else:
            session = True
    return selected, session


def quiet_decision(text: str, today: date) -> tuple[set[str], bool]:
    """Return proposed additional ISO dates and a current-session flag.

    A positive instruction never clears an existing quiet period. This function
    only proposes extra restrictions. The caller owns all state and permissions.
    """
    selected, session = _schedule(_clauses(text))
    return {str(today + timedelta(days=delta)) for delta in selected}, session


# Evidence for topic and stress not covered by the original nearest neighbours.
_STRESS = re.compile(
    r"慌得|急[得坏哭疯]|着急|恼火|恼怒|气死|烦得|烦透|烦死|烦了|内疚|胆怯|发怵|不知所措|"
    r"七上八下|提心吊胆|心神不宁|忐忑|没底|心里没谱|坐立不安|透不过气|筋疲力尽|"
    r"喘不过气|提不起劲|没精神|心情不好|心情差|状态不好|特别丧|很丧|挺丧|很怕|害怕|想放弃|"
    r"丧气|灰心|受伤|失落|吃力|发愁|好愁|难熬|好难|疲乏|被否|不顺|没通过|没中|难熬|"
    r"有点累|太累|心好堵|失望|超累|精疲力尽|挫折|挫败|不舒服|有点闷|郁闷|抑郁|消沉|烦闷|"
    r"没什么力气|想哭|忙到哭|快哭|崩掉|哭出来|胆战心惊|心跳加速|撑不动|累坏了|没精力|身心俱疲|很想逃|浑身没劲")
_PLAN = re.compile(
    r"(?:要|想|准备|得|需要|正在|正要|打算|计划|该|得先|试着|接下来|希望|决定|今天|今晚|明天|如何|怎么|继续)"
    r"(?:把.{0,15}|再|重|重新|好好|认真|着手|开始|去|先|一下|试|一试|赶快|给.{0,6}|一起来|一起|试着){0,3}"
    r"(?:做|选|写|练|读|学|整理|准备|收拾|修|交|改|办|搞|推进|报|过一遍|买|处理|挑|讨论|练习|控制|规划|排|组织|撰写|创作|想想|决定|完成|搭建|备考|提高|改进|复习|复盘|搬|联系|订|申请|弹|跑|开会|演讲|报名|求职|训练|工作)"
    r"|(?:怎么|怎样|如何|咋).{0,4}(?:把|补|做|处理|安排|学|练|写|改|入手|开始|进行|推荐|拆|选|定|判断|准备|解决|规划|提高|调整|组织|完成|清理|推进)"
    r"|(?:做|准备|重写|练|选|改|学|参加|订|组织|写|申请|安排|复习|练习|整理|收拾|完成|推进|复盘|买|挑战|制定).{0,6}(?:什么|哪|这事|如何|面试|考试|试讲|路演|报告|比赛|演讲|试题|文章|计划|试验|方案|作业|报名|好呢|合适|建议|方向|思路)"
    r"|(?:有什么|有啥|给我|有|一起想想|帮忙|想听点|能给点).{0,5}(?:建议|办法|思路|方案|主意|意见|对策|方法|推荐|去哪)"
    r"|(?:请你|麻烦你|你帮我|帮我|帮忙|能不能|能否).{0,4}(?:看|做|改|写|复核|整理|安排|对比|选|创作|检查|修改|提供)"
    r"|想问问|有个问题|给点建议|求个建议|该不该|从哪里|从哪儿|从哪步|几步走|选哪个|用哪种")
_SHARE = re.compile(r"读给你听|念给你听|讲给你听|分享|说给你听|聊聊|闲聊|想和你聊|听你说|听你的感受|看星星|想跟你聊")
_LISTEN = re.compile(r"听我(?:倒|抱怨|说|念|发|吐|唠|讲)|(?:只|光|就|先)(?:要|需要|想|想请|管)?(?:你)?(?:静静|安静|耐心|静静地|好好|默默|静下心来)?(?:地)?听(?:着|我|完|就好|就行|就够|下去|一下|一会)|"
                     r"(?:别|不要|不用|无需|不想).{0,4}(?:评价|点评|建议|支招|办法|解决|分析|讲道理|提意见)|"
                     r"(?:抱抱我|陪我坐坐|陪着我|(?:安静|静静|默默)地?陪我|让我倾诉|让我说完|给我点安慰|借个肩膀|当个听众|只当听众)|"
                     r"(?:只想|就想|让我)(?:先|把.{1,6})?(?:讲完|说完|倾诉|发泄|吐槽|倒苦水|聊聊天)|不需要你告诉我怎么做")
_ASK = re.compile(r"(?:先|请|必须|打算给建议前|提意见前).{0,3}(?:征求|征得|询问|问过|确认)(?:我|一下|一声|下|再|意愿)|"
                  r"问(?:问|一下|一声|下)?我.{0,4}(?:愿不愿|要不要|想不想|需不需|同不同意|有没有兴趣|乐不乐意|能不能接受)|"
                  r"(?:等|得到|在|等到|取得)我(?:说好|回答|答应|点头|同意|说行|允许|说可以)")
_STEP = re.compile(r"(?:给|说|提|告诉|教|挑|指出|指点|来|做|演)(?:我|个|一个|一条|一件|件|点|一项|只|个能|最|先|很|立刻|马上|能|最小|就|一招|简单|开头){1,5}"
                   r"(?:小事|行动|动作|开头|步骤|任务|具体做法|一件事|一步|第一步|第一件事|小步骤|小目标|小动作|起步动作)|"
                   r"(?:先干嘛|先做什么|先试什么|从哪一步开始|最先做什么|先练哪|先做哪|先改哪|先写哪|说个能马上做的|直接教我|只给一个)")
_NOT = re.compile(r"(?:没有|并不|不|没|不用|无需|不必|没必要|不要|别|不需要|不想|不是|不愿|并非|不打算|不让)"
                  r"(?:再|特别|直接|急着|很|太|怎么|这么|那么|让|让我|想|你|自己|觉得|真的|只|给|我|就|希望){0,4}$")


def _extra(s, pattern):
    return any(not _NOT.search(s[:m.start()]) for m in pattern.finditer(s))


def _canonical(s):
    """Keep denied directives out of both action and topic matching."""
    s = re.sub(r"(?:不|没)(?:再|会|那么|太)?(?:堵|烦|怕|慌|紧张|难受|生气|委屈|焦虑)(?:得慌|了)?", "平静", s)
    s = re.sub(r"(?:不要|别|不需要|没必要|不用|不想|不必)(?:让你|你|直接|现在|就|再|先){0,3}"
               r"(?:给我|告诉我|说|讲|教我|指出).{0,6}(?:第[一二]步|下一步|第一件事|一小步)", " ", s)
    return re.sub(r"没有(?:什么)?需要(?:我|你)?(?:解决|办|处理|安排|帮忙)的", "无关的", s)


def parse(text: str) -> dict:
    clauses = _clauses(text)
    words = [_canonical(s) for s in clauses]
    route = intent.parse("，".join(words))
    scene, style = route["scene"], None
    planning = sharing = stressed = False
    for s in words:
        topic, actions = intent._speech_act(s)
        explicit = [a for a in actions if a in ("ask", "listen", "step")]
        if explicit:
            for action in explicit:
                if style == "ask" and action == "step" and re.search(
                        r"^(?:再|等|然后|同意后|之后)|(?:先问|我同意|我点头|征求).{0,12}(?:以后|之后|再|然后|才)", s):
                    continue
                style = action
        else:
            if _extra(s, _ASK):
                style = "ask"
            elif _extra(s, _LISTEN):
                style = "listen"
            elif _extra(s, _STEP):
                style = "step"
        if intent._RELIEF.search(topic):
            stressed = False
        if _extra(topic, _STRESS) or intent._distressed(topic):
            stressed = True
        if (_extra(topic, _PLAN) and not _SHARE.search(topic) and
                not re.search(r"要是|假如|如果|想象|假装|(?:别|不要|不想|不用).{0,4}(?:建议|提起|提到|给|催|问|帮|分析)", topic)
                and not ("ask" in actions and re.fullmatch(r"有(?:什么|啥)?(?:建议|意见|点子|主意)", topic))):
            planning = True
        if _SHARE.search(s):
            sharing = True
    if stressed:
        scene = "stress"
    elif planning and scene == "chat" and not any(intent._PLAY.search(s) for s in words):
        scene = "plan"
    elif sharing and not planning and not any(intent._PLAN.search(s) and not _SHARE.search(s) for s in words):
        scene = "chat"
    selected, session = _schedule(clauses)
    blocked = bool(selected or session)
    return dict(scene=scene, method="分句角色与时间约束", override=style, blocked=blocked,
                suppress=blocked or scene == "stress" or style == "listen")
