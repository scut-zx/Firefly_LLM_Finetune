"""Read open commitments only for a direct question about the speaker's agenda."""
import re
import unicodedata
from datetime import date, timedelta
from typing import Optional


_RELATIVE = {"今天": 0, "今日": 0, "明天": 1, "明日": 1, "后天": 2, "后日": 2, "大后天": 3}
_SHORT = {"今明": ("今天", "明天"), "明后": ("明天", "后天")}
# Recognize uncertain dates too, so they can be clarified without listing all tasks.
_DAY = (rf"(?:{'|'.join(_RELATIVE)}|\d{{4}}-\d{{1,2}}-\d{{1,2}}|"
        r"(?:本|这|下)?(?:周|星期)[一二三四五六日天末]?|这几天|那天)")
_JOIN = re.compile(r"以及|还有|和|与|跟|及|、|,")
_RANGE = re.compile(r"到|至|~|—")
_SCOPE = (rf"(?:(?:今明|明后)[两二2][天日]|(?:从)?{_DAY}"
          rf"(?:(?:{_JOIN.pattern}|{_RANGE.pattern}|或者?|还是){_DAY})*)")
_CLARIFY = "请确认要查的日期，可以用今天、明天、后天或 YYYY-MM-DD。"

_OWNER = r"(?:我们?的?)?(?:在?手账[里上中]?的?)?"
_LOCATION = r"(?:在[\u4e00-\u9fff]{0,4}(?:馆|室|站|店|校|院|园|厂|社|队|部|公司|单位|家)里?的?)?"
_HEAD = re.compile(
    r"(?:(?:流萤|Firefly)[,:]?)?(?:请问|我想问问?|我想知道|请你?|麻烦你?)?,?"
    r"(?P<read>(?:我只?想|帮我|给我)?只?(?:看一下|查一下|看看|查看|查查|列出|告诉我|看|列|报),?)?"
    rf"{_OWNER}(?P<scope>{_SCOPE})?", re.I)
_NOUN = r"(?:约定|任务|待办(?:事项)?|安排|日程)"
_WHICH = r"(?:什么|啥|哪些|哪几[条件个项]?)"
_EACH = r"(?:分别|各自?|都)?"
_QUESTION = re.compile(
    rf"还?(?:有|剩下?)?{_WHICH}{_NOUN}|还?有(?:没有{_NOUN}|{_NOUN}吗)"
    rf"|{_NOUN}{_EACH}还?(?:是|有|剩下?)?{_WHICH}|{_NOUN}还在吗"
    rf"|(?:约定|约好)了?(?:要?做)?{_WHICH}"
    rf"|还?有{_WHICH}(?:事[情项]?)?(?:需要|要)做的?"
    rf"|还?(?:需要|要|得)(?:做|完成|处理){_WHICH}(?:事[情项]?|{_NOUN})?"
    rf"|(?:你)?还?记得{_OWNER}约定吗")

# Due and open are the only filters represented by the supplied active rows.
# Match modifiers in their grammatical slots, never by deleting words globally.
_OPEN = r"(?:(?:还|尚)?(?:没(?:有)?|未)(?:做完?|完成|处理|打勾)|还?(?:需要|要)我?(?:做|完成|处理))"
_FILTER = rf"(?:(?:到期|截止)(?:[、,]?的?{_OPEN})?|{_OPEN})的?"
_DATED_QUESTION = re.compile(
    rf"{_FILTER}{_NOUN}?,?{_EACH}还?(?:是|有|剩下?)?{_WHICH}"
    rf"|还?有(?:{_WHICH}|没有){_FILTER}{_NOUN}吗?|还?有{_FILTER}{_NOUN}吗"
    rf"|(?:{_FILTER})?{_NOUN}(?:里|中)?,?{_WHICH}{_OPEN}")
_LIST_AGAIN = re.compile(
    rf"[,。?!;](?:请|帮我)?(?:把(?:那天|当天)(?:{_FILTER})?{_NOUN}?)?"
    rf"(?:只|都)?(?:列(?:出来|出|一下)?|报|说)(?:(?P<day>{_DAY})(?:{_FILTER}|的){_NOUN}?)?吧?$")


def _query(text: str):
    """Match the whole utterance. Stripping reported clauses can change the speaker."""
    text = re.sub(r"[^\S\n]", "", unicodedata.normalize("NFKC", text)).strip()
    # An explicit first-person read may follow a description of the speaker's mood.
    text = re.sub(r"^我(?:很|有点|挺|好|太)?(?:焦虑|累|难过|紧张)了?,(?:但(?:是)?|不过)(?=我想)", "", text)
    head = _HEAD.match(text)
    scope = head["scope"]
    body = text[head.end():].rstrip("?!.。")
    if scope:
        body = re.sub(rf"^,?的?{_OWNER}{_LOCATION}{_EACH}", "", body)
        # A request to list the same day may repeat its date. Never merge two
        # different constraints or discard a trailing command.
        if extra := _LIST_AGAIN.search(body):
            if extra["day"] and extra["day"] != scope:
                return None
            body = body[:extra.start()]
    body = re.sub(r"(?:来着)?[呢呀啊]?$", "", body)
    if scope and (_DATED_QUESTION.fullmatch(body) or (
            (head["read"] or text.endswith("?")) and re.fullmatch(rf"{_FILTER}{_NOUN}", body))):
        return scope
    if _QUESTION.fullmatch(body) or (
            (head["read"] or text.endswith("?")) and re.fullmatch(_NOUN, body)):
        return scope or ""
    return None


def general_query_allowed(text: str) -> bool:
    """Only an explicit unscoped request may use the journal's general list."""
    return _query(text) == ""


def _day(token: str, today: date) -> str:
    if token in _RELATIVE:
        return str(today + timedelta(days=_RELATIVE[token]))
    return date.fromisoformat(token).isoformat()


def answer(tasks: list, text: str, today: date) -> Optional[str]:
    """Read sorted active rows. Neither a title nor a reward participates in parsing."""
    scope = _query(text)
    if not scope:
        return None
    try:
        if _RANGE.search(scope):
            first, last = (_day(part, today) for part in _RANGE.split(scope.removeprefix("从")))
            if first > last:
                return _CLARIFY
            # Include empty days in short ranges. Never expand an unbounded interval.
            start = date.fromisoformat(first)
            span = (date.fromisoformat(last) - start).days
            if span <= 30:
                days = {str(start + timedelta(days=i)) for i in range(span+1)}
            else:
                days = {t["due"] for t in tasks if first <= t["due"] <= last}
                if not days:
                    return f"{first} 至 {last} 没有正在进行的约定。"
        else:
            tokens = _SHORT.get(scope[:2]) or _JOIN.split(scope)
            days = {_day(part, today) for part in tokens}
    except (OverflowError, ValueError):
        return _CLARIFY

    by_day = {day: [] for day in sorted(days)}
    for task in tasks:
        if task["due"] in by_day:
            by_day[task["due"]].append(task["title"])
    return "\n".join(f"{day} · {title}" for day, titles in by_day.items()
                     for title in titles or ["没有正在进行的约定。"])
