"""Small spoken-Chinese repairs for the offline router. No state or tool access."""
import re

from . import intent


# A hesitation before an explicit withdrawal is part of that withdrawal.
# Keep the withdrawal itself for own_text() to scope to one preceding clause.
_SEP = r"[，,。.!！?？;；、…\n]"
_HESITATION = re.compile(
    rf"(^|{_SEP})(?:算了|[哎唉诶欸呃啊]?(?:等等|等一下|慢着|不对)){_SEP}+"
    rf"(?=(?:当我没[说讲]|[撤收]回(?:(?:刚才|刚刚?)?(?:说的)?[这那上]?一?句话?)?)(?:{_SEP}|$))")

# Match requests as whole clauses. In particular, “别只听我叨叨” and
# “听我叨叨完再给建议” are not unconditional requests for listening.
_VENT = re.compile(
    r"(?:今天|今晚|现在|这次|这回|这会儿?)?(?:我|你|请你?)?(?:先|就)?"
    r"(?:(?:只|就)(?:是)?(?:想|想先)?(?:吐(?:个|一?下)槽|发发?牢骚)"
    r"|(?:只)?听我(?:叨叨|絮叨|唠叨|发发?牢骚|吐个槽)(?:两句|几句|一?会儿?)?"
    r"|陪陪?我一?会儿?(?=就))"
    r"(?:就(?:够了|好|行|可以|成))?[吧呀啊啦]?")
_STUCK = re.compile(
    r"我(?:自己)?(?:现在|这次|好像|有点|又|还|也|完全|真的?){0,3}卡(?:住|壳)[了啦啊呢]?$")
_DRAINED = re.compile(
    r"(?:(?:我(?:的)?|今天|今晚|现在|这会儿?)(?:[这那]?一?点)?电量?|社交电量|我(?:的)?(?:精力|体力))"
    r"(?:是|真的?|已经|都|快|要|彻底|完全|又){0,4}(?:见底|耗[尽光]|用[完尽光])[了啦啊呢]?$")
_DEVICE = re.compile(r"手机|电池|耳机|电脑|平板|设备|电车|电费|电表|电源|充电[宝器]|相机")
_INDIRECT = re.compile(
    r"如果|假如|假设|要是|万一|一旦|担心|害怕|不是|并非|不觉得|以前|昨天|曾经|当时|上次|说|转述|问|听见")
_DECLINE_STEP = re.compile(
    r"(?:请你?|你)?(?:现在|这回|今天)?(?:先)?(?:别|不要|不用|不必|无需)(?:再|急着)?"
    r"(?:给我|帮我|替我|为我)?(?:安排|规划|布置|建议|拆解|设计)(?:下一步|行动步骤)(?:了|吧)?")


def _normalize(part, device):
    if _VENT.fullmatch(part) or _DECLINE_STEP.fullmatch(part):
        return "只听我说"
    if re.fullmatch(r"(?:现在|这次|接下来)?我(?:现在)?想听一[个条]建议[了吧]?", part):
        return "只给我一个建议"
    if _INDIRECT.search(part):
        return part
    if not device and _DRAINED.search(part):
        return _DRAINED.sub("我很累", part)
    return _STUCK.sub("我很受挫", part)


def parse(text: str) -> dict:
    """Preserve the base router's permissions and ordering of live requests."""
    base = intent.parse(text)
    repaired = _HESITATION.sub(r"\1", text)
    own = intent.own_text(repaired)
    device = bool(_DEVICE.search(own))
    normalized = "，".join(_normalize(part, device) for part in own.split("，"))
    if normalized == own and repaired == text:
        return base

    # Reuse the existing ordering of explicit requests and recovery cues.
    # Never interpret normalized dialogue as a reminder authorization.
    route = intent.parse(normalized)
    route["blocked"] = base["blocked"]
    route["suppress"] = route["blocked"] or route["scene"] == "stress" or route["override"] == "listen"
    return route
