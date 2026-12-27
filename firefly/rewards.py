"""Resolve a reward reference before asking the journal to check its status."""
import re
from datetime import date, timedelta
from typing import Optional

from .intent import own_text

_DAYS = {"大前天": -3, "前天": -2, "昨天": -1, "昨日": -1, "今天": 0,
         "今日": 0, "明天": 1, "明日": 1, "大后天": 3, "后天": 2}
_DATE = re.compile("|".join(_DAYS) + r"|(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)"
                   r"|(?<!\d)(?:\d{4}年)?\d{1,2}月\d{1,2}[日号]")
_OTHER_TIME = re.compile(r"上周|本周|下周|[上下个这]月|[去今明]年|周[一二三四五六日天]|"
                         r"\d+[年月日号]|[一二三四五六七八九十]+月|\d+[-/.]\d+")
_COMPLETED = re.compile(r"@我?(?:才|刚刚?|已经?|终于)?(?:完成|做完|打勾|打卡)"
                        r"|(?:完成|做完|打勾|打卡)(?:日期|时间)?(?:是|在|于)?@")
_CORRECTION = re.compile(r"(?:不是|并非|不问|不查|不指)[^，,。！？!?；;\n]*?"
                         r"(?=而是|我(?:问|指|说)的是|是(?!什么|啥)|[，,。！？!?；;\n]|$)")
# Avoid binding a known substring of an unknown longer title or a list.
_BEFORE_TITLE = re.compile(r"(?:^|[^\w、]|[的是场次份项条张把我]|完成了?|做完了?|打勾|"
                           r"说说|问问?|查查?|看看|一下|记得|关于|任务|约定|知道)$")
_AFTER_TITLE = re.compile(r"(?:$|[^\w、]|[的那这是我]|奖励|说好|约好|完成|做完|打勾|打卡|庆祝)")
# The whole next message must identify one of the offered dates. A date in
# ordinary conversation is insufficient to revive a previous reward question.
_FOLLOWUP = re.compile(
    r"(?:我?(?:问|指|说|想问)的?是?)?@(?:完成|做完|打勾|打卡)?的?"
    r"(?:[那这]一?[次场份项条张个])?(?:的)?"
    r"(?:(?:说好)?(?:吃|喝|奖励是?)(?:什么|啥|呢))?(?:来着)?[呀啊呢]?"
)
_ASK_DATE = "我没能按这个日期确定是哪一份约定。请核对标题和约定日期再问一次。"


def _day_key(value, today):
    """A bare month/day can match across years. Never fill in a guessed year."""
    if value in _DAYS:
        return str(today + timedelta(days=_DAYS[value]))
    if "-" in value:
        return value
    return "-".join(n.zfill(2) for n in re.findall(r"\d+", value))


def _on_day(tasks, value, completed, today):
    if completed:
        tasks = [t for t in tasks if t["status"] == "done"]
        # An old snapshot has only a completion sequence number. It could
        # coincide with any given day, even if another row has a known day.
        if any(not t.get("closed_on") for t in tasks):
            return []
    key = "closed_on" if completed else "due"
    try:
        day = _day_key(value, today)
    except OverflowError:
        return []
    return [t for t in tasks if t[key].endswith(day)]


def answer(state: dict, text: str, today: date) -> Optional[str]:
    """Return None for non-queries. Only a clarification carries IDs forward."""
    from . import journal

    previous = state.pop("_reward_query", [])
    query = own_text(re.sub(r"^(?:上次|昨天|之前|前天|以前)(?:我们)?", "", text))
    short = re.sub(r"\s+", "", text) if previous else ""
    by_id = re.fullmatch(r"[#＃]([0-9]{1,18})[。!！]?", short)
    if by_id:
        key = int(by_id[1])
        if key in previous:
            item = next((t for t in state["tasks"] if t["id"] == key), None)
            if item:
                return journal.reward_answer([item], item["title"])
        return "这个编号不在刚才的备选中，请核对后再问一次。"
    followup = _DATE.search(short) and _FOLLOWUP.fullmatch(re.sub(r"[，,。！？!?]", "", _DATE.sub("@", short)))
    if not followup and not journal.REWARD.search(query):
        return None

    tasks = state["tasks"]
    if followup:
        ids = set(previous)
        matches = [t for t in tasks if t["id"] in ids]
        context = short
    else:
        focus = _CORRECTION.sub("", text)
        titles = journal.reward_titles(tasks, focus)
        if not titles:
            if focus != text:
                return journal.reward_answer([], text)
            # Scope generic recency to an explicitly requested completion day.
            dates = _DATE.findall(text)
            generic = _DATE.sub("", text)
            if (len(dates) == 1 and _COMPLETED.search(_DATE.sub("@", text))
                    and journal._GENERIC_REWARD.fullmatch(re.sub(r"[\W_]+", "", generic))):
                matched = _on_day(tasks, dates[0], True, today)
                return journal.reward_answer(matched, generic) if matched else _ASK_DATE
            return journal.reward_answer(tasks, text)
        if len(titles) > 1:
            return journal.reward_answer(tasks, focus)
        title = next(iter(titles))
        before, _, after = focus.partition(title)
        if not (_BEFORE_TITLE.search(_DATE.sub("@", before))
                and _AFTER_TITLE.match(_DATE.sub("@", after))):
            return journal.reward_answer([], text)
        matches = [t for t in tasks if t["title"] == title]
        # A date inside a literal card title is part of the title.
        context = focus.replace(title, "")

    dates = _DATE.findall(context)
    frame = _DATE.sub("@", context)
    if len(dates) > 1 or _OTHER_TIME.search(frame):
        return _ASK_DATE
    if dates:
        matches = _on_day(matches, dates[0], _COMPLETED.search(frame), today)
    if not matches:
        return _ASK_DATE
    if len(matches) > 1:
        state["_reward_query"] = [t["id"] for t in matches]
        choices = sorted({t["due"] for t in matches})
        if len(choices) > 1:
            options = "、".join(choices[:5]) + ("等" if len(choices) > 5 else "")
            return f"「{matches[0]['title']}」约在{options}。你想问哪一天的那份？"
        labels = {"open": "未完成", "done": "已完成", "cancelled": "已取消"}
        ids = "、".join(f"#{t['id']}（{labels[t['status']]}）" for t in matches[:5])
        if len(matches) > 5:
            ids += "等，更多编号见手账"
        return f"{choices[0]} 有同名约定，{ids}。你指哪一份？请直接回复 # 加编号。"
    return journal.reward_answer(matches, matches[0]["title"])
