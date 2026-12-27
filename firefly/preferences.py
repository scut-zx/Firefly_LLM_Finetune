"""Conservative local commands. A plan preference always needs the settings dialog."""
import re


_NICKNAME = re.compile(
    r"^(?:流萤[，, ]+)?(?:(?:大家|同事们?|同学们?|师傅们?|朋友们?|家里人)(?:平时)?都叫我"
    r"[\u3400-\u9fffA-Za-z]{1,8}[，, ]+你)?"
    r"(?:请你?|你)?(?:从今以后|以后|从现在起)(?:就|请你?|你)?(?:叫我|称呼我为?)"
    r"([\u3400-\u9fffA-Za-z]{1,8}?)(?:就好[了啦]?|就行[了啦]?|吧)?[！!。 ]*$")
_NOT_NAME = re.compile(
    r"^(?:去|来|在|做|把|不|别|先|帮|写|看|睡|醒|交|打|起|记|开|关|读|吃|喝|背|买|给|学|回|跑|练|带|出|进|说|听|到|多|少|每天|一起)"
    r"|提醒|完成|按时|早点|可以|能不能|就好|任务|闹钟|计划|复习|起床|快递|上班|[的吗呢呀吧了嘛哦]$")
_FAMILIAR = re.compile(r"(?:[小阿老][\u3400-\u9fff]{1,2}|([\u3400-\u9fff])\1|[A-Za-z]{2,8})")
_PLAN_PREFERENCE = re.compile(
    r"^(?:以后|今后|下次)(?:每次|再)?(?:帮我|给我)?(?:安排|做|制订|制定)?"
    r"[\u3400-\u9fff]{0,8}(?:计划|规划|安排)(?:时|的时候)?[，, ]*"
    r"(?:都)?(?:请你?|你)?先问我[^。！!？?\n]{1,32}[。！!,， ]*(?:请)?记(?:下|住)(?:这个|这条)?偏好[吧。！! ]*$")


def nickname(text):
    """A direct address, an ambiguous 叫我 (empty), or unrelated text (None)."""
    seen = _NICKNAME.fullmatch(text)
    # 叫我 can also request an action. Only accept familiar forms or a
    # specifically named form of address. The full name input remains available.
    if seen and not _NOT_NAME.search(seen[1]) and (
            _FAMILIAR.fullmatch(seen[1]) or "称呼我" in text or "都叫我" in text):
        return seen[1]
    return "" if seen else None


def wants_plan_rule(text):
    return bool(_PLAN_PREFERENCE.fullmatch(text) and not re.search(r"不要|如果|假如|不是|别|不用|没说|他说|她说", text))
