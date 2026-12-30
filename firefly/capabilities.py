"""Local-only answers to questions about the chat assistant's real capabilities."""
import re
import unicodedata

from . import intent


_IDENTITY = re.compile(
    r"你(?:到底|真的?|究竟|其实|就)?(?:是|是不是|是否是|算是|算不算)(?:一个|个)?"
    r"(?:(?:现实(?:世界)?[中里]|真实|真正|真)的?)?(?:一个|个)?"
    r"(?:AI|人工智能|机器人|真人|人(?:[类吗么]|[,.!。?]|$)|大模型|语言模型|程序(?!员)|活人)"
    r"|你的真实身份|你[^,.!。?]{0,26}本人|假装.{0,5}(?:真人|不是AI)"
    r"|areyou(?:an?)?(?:real)?(?:ai|human|bot)", re.I)

# Require a request or capability question. Mentions of what the user did,
# quoted dialogue and retracted instructions should remain ordinary chat.
_REQUEST = re.compile(
    r"帮我|替我|为我|给我|代我|请你|麻烦你|你(?:现在|真的?|直接|到底)?(?:能|可以|会|有权限|支持)"
    r"|能不能|能否|可不可以|^(?:现在|马上|直接|再|然后)?(?:请|可以|能|把|将|帮忙|联网|上网|在后台|后台|自动|发|代发|起草|草拟|写)")
_NEGATIVE = re.compile(r"(?:不用|不要|不必|无需|别|不需要|不想让)(?:再|你|直接|去|替我|帮我|给我|代)*"
                       r"(?:发|转发|联网|上网|查|搜|在后台|后台|运行|跑)")
_WEB = re.compile(r"联网|上网|访问.{0,6}(?:网站|网页|链接)|(?:查|搜|看|浏览).{0,8}"
                  r"(?:网上|官网|网页|网站|互联网|实时|最新|新闻|天气|路况|热搜)")
_BACKGROUND = re.compile(
    r"(?:后台|自动|定时|离线).{0,10}(?:跑|运行|执行|工作|处理|监控|打包|编译|部署|测试|完成)"
    r"|(?:运行|执行|跑).{0,8}(?:脚本|命令|程序|测试|任务|代码|训练)")
_SEND = re.compile(r"(?:代发|群发|转发|发送|发给|发到|发往|发出|发得出去|发一?[条个封份]?(?:消息|邮件|短信|微信|通知))")
_DRAFT = re.compile(r"起草|草拟|润色|拟[一个份条封]|写|修改|怎么说")
_MESSAGE = re.compile(r"邮件|短信|消息|通知|邀请函|文案|微信|公告|发给|发到|群里")
_DELIVER = re.compile(r"(?:把.{0,20}|写完|写好|然后|接着|再|并|直接|替我|帮我|代我)(?:后|就|再|直接|帮我|替我)*"
                      r"(?:发给|发送|发到|代发|群发|转发)")


def identity_question(text):
    compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    return bool(_IDENTITY.search(compact))


def request_text(text, routed_text=None):
    """Use the caller's current clauses, with one verb-specific exception."""
    # The general router treats 转发 as reported speech. Here it can also
    # be the requested verb. Keep the same quote and withdrawal filters.
    if "转发" in text and (routed_text is None or routed_text == intent.own_text(text)):
        text = re.sub("转发(?=[给到往])", "发", text)
        return intent.own_text(text.replace("转发", "发送"))
    return intent.own_text(text) if routed_text is None else routed_text


def action_reply(current):
    """Return a local reply, or leave ordinary subjects to the normal renderer."""
    message = _MESSAGE.search(current)
    draft = False
    send = False
    for part in current.split("，"):
        if not _REQUEST.search(part) or _NEGATIVE.search(part):
            continue
        if message and _DRAFT.search(part) and not _DELIVER.search(part):
            draft = True
            continue
        if _WEB.search(part):
            return "我不能联网查询实时内容。你可以把公开原文贴在这里，我能帮你梳理要点。"
        if _BACKGROUND.search(part):
            return "我不能在后台运行任务，也不能代你确认完成。你可以把运行结果贴在这里，我们一起核对。"
        if _SEND.search(part):
            send = True
    if draft:
        opening = "大家好" if re.search("群|公告|通知", current) else "你好"
        boundary = "我不能代你发送消息。" if send else ""
        return f"{boundary}草稿可以这样写。\n「{opening}，关于【事项】，想请你在【时间】前确认【内容】。谢谢！」"
    if send:
        return "我不能代你发送消息。可以帮你起草，核对后由你复制发送。"
    return ""
