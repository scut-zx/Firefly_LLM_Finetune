"""Recognize bounded, explicit additions to the speaker's quiet dates."""
import re
import unicodedata
from datetime import date, timedelta
from typing import Optional


_RELATIVE = {"今天": 0, "今日": 0, "明天": 1, "明日": 1, "后天": 2, "后日": 2, "大后天": 3}
_CALENDAR = re.compile(r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})[日号]")
_DAY = rf"(?:{'|'.join(_RELATIVE)}|{_CALENDAR.pattern}|\d{{4}}-\d{{2}}-\d{{2}})"
_VERB = r"(?:催促?|提醒|督促|打扰|跟进|追问)(?:我)?"
_REQUEST = re.compile(
    r"(?:我(?:自己|本人|这边)?(?:是|只想|希望|要求|只要|想|的要求是)?)?"
    r"(?:请你?|麻烦你?)?(?:从|自)?"
    rf"(?:(?P<short>今明|明后)(?:两|2|二)[天日]|(?P<start>{_DAY})(?:(?:到|至)(?P<end>{_DAY}))?)"
    r"(?:都|就)?(?:请你?|麻烦你?)?先?"
    rf"(?:(?:别|勿|不要|不用|不必|无需|甭|暂停|停止)(?:再|来|主动)?{_VERB}|免打扰|勿扰)"
    r"(?:了|吧|啦)?")
_EXCEPT = re.compile(rf"(?:除了?(?P<after>{_DAY})(?:以外|之外|外)?|(?P<before>{_DAY})(?:除外|例外))")
_NORMAL = re.compile(rf"(?P<day>{_DAY}|那天)(?:(?:照常|照旧)(?:{_VERB})?|可以{_VERB})")

# A reported sentence can end at its closing quote, without a separating comma.
# Only consider an explicitly first-person continuation, never the quoted words.
_AFTER_QUOTE = re.compile(
    r"(?P<source>(?:\w{1,12}(?:说|讲|写道|表示|留言|发来):?)?)"
    r"""(?:“[^”]*”|「[^」]*」|『[^』]*』|"[^"]*"|‘[^’]*’)"""
    r"[,。!;\n]*(?:但|而|不过|可是|至于)?(?=我)")
_NONCURRENT = re.compile(r"假如|如果|假设|要是|举例|例如|比如|万一|昨天|之前|上次|曾经|当时|以前|过去")


def _day(raw: str, today: date) -> Optional[date]:
    """Resolve one date in [today, today + 30 days], without calendar rollover."""
    try:
        if raw in _RELATIVE:
            result = today + timedelta(days=_RELATIVE[raw])
        elif match := _CALENDAR.fullmatch(raw):
            year, month, day = match.groups()
            result = date(int(year) if year else today.year, int(month), int(day))
            if not year and result < today:
                result = result.replace(year=today.year + 1)
        else:
            result = date.fromisoformat(raw)
    except (ValueError, OverflowError):
        return None
    return result if 0 <= (result - today).days <= 30 else None


def _interval(request: re.Match, today: date, after_quote: bool) -> Optional[set[date]]:
    if request["short"]:
        left, right = ("今天", "明天") if request["short"] == "今明" else ("明天", "后天")
    else:
        left, right = request["start"], request["end"]
        if not right and not after_quote:
            return None  # Ordinary single-day instructions belong to the existing parser.
    start, end = _day(left, today), _day(right or left, today)
    if start is None or end is None or end < start:
        return None
    return {start + timedelta(days=n) for n in range((end - start).days + 1)}


def parse_scope(text: str, today: date) -> Optional[set[str]]:
    """Return new ISO dates only. Defer ordinary or ambiguous input to the caller."""
    text = re.sub(r"[^\S\n]", "", unicodedata.normalize("NFKC", text))
    quote = _AFTER_QUOTE.match(text)
    if quote:
        if _NONCURRENT.search(quote["source"]):
            return None
        text = text[quote.end():]

    selected = None
    normal = set()
    last_exception = None
    for clause in re.split(r"[,。!;\n]+", text.strip(",。!;\n")):
        if request := _REQUEST.fullmatch(clause):
            if selected is not None:
                return None
            selected = _interval(request, today, bool(quote))
            if not selected or normal & selected:
                return None
        elif exception := _EXCEPT.fullmatch(clause):
            last_exception = _day(exception["after"] or exception["before"], today)
            if not selected or last_exception not in selected:
                return None
            normal.add(last_exception)
        elif resume := _NORMAL.fullmatch(clause):
            day = last_exception if resume["day"] == "那天" else _day(resume["day"], today)
            if day is None:
                return None
            normal.add(day)
            last_exception = None
        else:
            return None
    if not selected:
        return None
    # Exceptions apply only within this request. This function cannot unmute a date.
    return {d.isoformat() for d in selected - normal} or None
