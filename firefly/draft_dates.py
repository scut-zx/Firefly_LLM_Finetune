"""Recognize an explicit replacement date without mutating a journal entry."""
import re
from typing import Optional


_DAY = r"(?:今天|明天|后天|\d{4}-\d{2}-\d{2})"
DRAFT = re.compile(
    r"^(?:流萤[，, ]*)?(?:我们)?(?:约好|约定|说好|记一下|提醒我|帮我记下|我们约)"
    rf"[，,：: ]*({_DAY})[，, ]*(.+)$")
REWARD = re.compile(r"[，,]\s*(?:做完|结束|完成|打勾)(?:之)?后")

_FIELD = r"(?:日期|时间|日子|截止日期|截止时间)"
_CHANGE = r"(?:改成|改为|改到|改期到|调整到|换成|换到|挪到|更正为)"
_ERROR = rf"(?:{_FIELD}|{_DAY})?我?(?:[说记写填打弄搞](?:错|岔)了?|口误了?|错了|不对)"
_EDIT = re.compile(
    r"(?:流萤,?)?(?:(?:哎呀?|诶|啊|等等|等一下|抱歉),?)?(?:不对,)?"
    r"(?:我?刚[才刚]?)?我?(?:[这那]一?[份条个]草稿的?)?,?"
    r"(?:请你?|麻烦你?)?(?:帮我)?"
    rf"(?:(?:把?(?:{_FIELD}|{_DAY}))?{_CHANGE}"
    rf"|(?:{_ERROR}|(?:更正|纠正)(?:一下)?|不是{_DAY}),?"
    rf"(?:{_FIELD})?(?:{_CHANGE}|应该是|应是|而是|是|我说的是))"
    rf"(?P<day>{_DAY})(?:吧|啦)?"
    r"(?:,?(?:其他|其它|其余|别的|标题和奖励|奖励|标题)(?:都)?(?:不变|不改|照旧|保持不变))?"
)
_BREAK = re.compile(r"[，,。！!；;…—\n]+")
_ALTERNATIVES = re.compile(rf"(?:或者?|还是|要不然?)[，, ]*(?:(?:约好|约定|说好)[，, ]*)?{_DAY}")
# Do not salvage the final fragment of a longer correction, quotation, denial
# or reported instruction by treating its earlier clauses as part of the title.
_UNSAFE = re.compile(
    rf"{_DAY}|[?？“”「」『』‘’《》\"']|如果|假如|要是|比如|例如|假设|昨天|上次|"
    r"没说|没有|不是|不用|不要|别改|别$|不想|不对|不改|没错|错了|口误|可能|"
    r"(?<!小)说(?!明)|转述|原话|建议|表示|写道|告诉我|让我|要求|发来|假装|"
    r"台词|文案|标题|名字|文件名")


def has_alternatives(title: str) -> bool:
    """Two competing dates require a choice before there is a draft to confirm."""
    return bool(_ALTERNATIVES.search(title))


def needs_review(text: str) -> bool:
    """Catch attempted edits that the single-date parser cannot safely perform."""
    unquoted = re.sub(r'“[^”]*”|「[^」]*」|『[^』]*』|"[^"]*"|‘[^’]*’|《[^》]*》', " ", text)
    for part in _BREAK.split(unquoted):
        if re.search(r"如果|假如|比如|例如|假设|没说|转述|台词|原话|(?:不[要用]|别)(?:再|帮我)?(?:改|换)|不改了", part):
            continue
        if re.search(rf"^(?:(?:请|麻烦)你?)?(?:帮我)?(?:{_CHANGE}|改一下|更正一下|改期)", part):
            return True
        if re.search(rf"(?:日期|标题|奖励|时间|草稿|任务|事项|[这那]一?条|刚才).{{0,12}}"
                     rf"(?:{_CHANGE}|(?:说|记|弄)错了|改一下|改期)", part):
            return True
        if re.fullmatch(rf"(?:请|帮我)?把.{{1,24}}{_CHANGE}(?!了).+", part):
            return True
    return False


def correction(text: str) -> Optional[str]:
    """Accept an entire correction only. Calendar checks belong to the journal."""
    clause = _BREAK.sub(",", re.sub(r"\s+", "", text).rstrip("。！!"))
    match = _EDIT.fullmatch(clause)
    return match["day"] if match else None


def original_day(text: str) -> Optional[str]:
    """Call only after correction() succeeded. A named source must agree with the draft."""
    tokens = re.findall(_DAY, re.sub(r"\s+", "", text))
    return tokens[0] if len(tokens) > 1 else None


def split_correction(text: str) -> tuple[str, Optional[str]]:
    """Return the original draft and its replacement day, preserving any reward."""
    draft = DRAFT.fullmatch(text)
    if not draft:
        return text, None
    reward = REWARD.search(text, draft.start(2))
    for boundary in _BREAK.finditer(text, draft.start(2)):
        # A reward can appear either before or after the date correction.
        end = reward.start() if reward and reward.start() > boundary.start() else len(text)
        tail = text[boundary.end():end]
        day = correction(tail)
        if not day:
            continue
        title = text[draft.start(2):boundary.start()].strip()
        original = original_day(tail)
        if (not title or _UNSAFE.search(title) or _UNSAFE.search(text[end:])
                or (original and original != draft[1])):
            return text, None
        return text[:boundary.start()].rstrip() + text[end:], day
    return text, None
