"""Local state machine. Only explicit UI actions can mutate a commitment."""
import os
import re
from datetime import date, timedelta

from . import agenda, date_scope, draft_dates, preferences, rewards, studio, voice
from .learning import candidates, change
from .routing import DEFAULT, LABEL, SCENES, STYLES, decide
from .intent import parse, own_text
from .conversation import parse as parse_conversation

DRAFT = draft_dates.DRAFT
CHECK = re.compile(r"(?:约定|任务|待办).{0,6}(?:什么|哪|还在吗|还记得吗)|(?:什么|哪些|哪几[个条项]?|查看|看看|查一下).{0,4}(?:约定|任务|待办)|"
                   r"记得.{0,6}约定吗|还有什么要做|约好.{0,5}什么|查一下约定")
CHANGES = re.compile(r"取消|改期|改到|改成|推迟|提前到|算了不|删掉|划掉|不要了|不做了|标记完成|打勾")
REWARD = re.compile(r"(?:说好|做完|完成|奖励|庆祝|打勾).{0,9}(?:什么|啥|哪|怎么)|奖励呢")
RETURN = re.compile(r"^(?:流萤[！!，, ]*)?(?:早(?:呀|安|上好)?|晚上好|下午好|你好|嗨|回来啦|我(?:又)?回来[啦了咯]?|我来了|继续吧|开始吧|好久不见)[!！~～。… ]*$")


def initial():
    return dict(revision=0, session=1, nickname="", quiet=True, muted_day="", muted_session=False,
                tasks=[], messages=[], pending=None, policy=DEFAULT.copy(), version=0,
                stack=[], evidence=[], surfaced=False, surfaced_day="", context_start=0)


def public(state, today):
    result = {k: state[k] for k in ("revision", "session", "nickname", "tasks",
                                   "messages", "pending", "policy", "version")}
    mode = "adaptive" if state.get("adaptive") else ("short" if state.get("feedback_window") == 3 else "stable")
    return dict(result, candidates=candidates(state), can_rollback=bool(state["stack"]), memory_mode=mode,
                studio=studio.view(state),
                mission=state.get("mission"),
                model=bool(os.getenv("FIREFLY_BASE_URL", "").strip()), today=str(today),
                quiet=muted(state, today), quiet_default=state["quiet"],
                quiet_session=state["muted_session"], quiet_dates=quiet_dates(state, today))


def quiet_dates(state, today):
    # Support V1 snapshots too. Dates expire even if the user never opens a new chat.
    days = set(state.get("quiet_dates", [])) | {state.get("muted_day", "")}
    return sorted(d for d in days if d >= str(today))


def muted(state, today):
    return state["quiet"] or state["muted_session"] or str(today) in quiet_dates(state, today)


_DELTA = {"今天": 0, "今晚": 0, "今日": 0, "明天": 1, "明早": 1, "明晚": 1, "后天": 2}
_DAY = re.compile("|".join(_DELTA))
_DENIAL = re.compile(r"(?:没|并未|并不|不是|并非|从没|从未)(?:有)?(?:说|让|叫|希望|要求|想让)|"
                     r"(?:昨天|上次|过去|假如|如果|假设|比如|例如)|(?:他|她|朋友|同学|同事|室友).{0,6}(?:说|提醒|问|要求|让我)")
_PAUSE = re.compile(r"(?:别|勿|不要|不必|不用|无需|甭|暂停|停止|先不|不可以|不能|不准|不许|不希望你|不想让你|不允许你)(?:再|来|主动|跟我|老是|给我|去|追着我){0,3}"
                    r"(?:催|督促|提醒|打扰|跟进|问(?!我?(?:要不要|想不想|愿不愿|是否|需不需))|过问|追问|提起|提到|提及|检查|提(?:我|这|那|作业|进度|任务|待办))|免打扰|勿扰")
_RESUME = re.compile(r"(?:可以|照常|照旧|恢复|欢迎|正常|继续|允许)(?:来|主动|再)?(?:催|提醒|跟进|问|$)")
_MUTE_OFF = re.compile(r"(?:关掉?|关闭|取消|退出|停用|解除|不要|不用|别开|不想开|不需要|别再用|结束).{0,4}免打扰|免打扰.{0,4}(?:关掉|关闭|取消|解除)")
_OTHER_TARGET = re.compile(r"(?:催促?|提醒|督促|追?问|打扰)(?:一下)?(?:[他她你]|小[\u4e00-\u9fff]|(?:我(?:的)?)?"
                           r"(?:室友|朋友|同事|同学|队友|搭档|别人|家人|同桌|妈妈?|爸爸?|姐姐?|哥哥?|弟弟?|妹妹?|老师|对象))")
_SPEECH = re.compile(r"(?:跟|和|对|向)(?!你|流萤).{1,8}(?:说|讲|要求|交代|表示)(?:过|了|的是)?$")
_TOPIC = re.compile(r"催|提醒|打扰|跟进|督促|进度|约定|待办|问我")
_DATE_CLAUSE = re.compile(r"(?:仅限|只限|只在|就|光|只|限)?(?:" + _DAY.pattern + r")(?:一天|这天|那天|而已|就好|就行|我?回来(?:时|后|的时候))?$")
_PREFERRED_QUOTE = re.compile(r'[“「『"]([^”」』"]{1,120})[”」』"]')


def pause_text(text, own):
    """Treat quoted commands as data unless the speaker explicitly adopts one."""
    quotes = _PREFERRED_QUOTE.findall(text)
    if (len(quotes) == 1 and not re.search(r"不是|并非|没说|不要照|别照|不再", text)
            and re.search(r"(?:这句|这话|那句)(?:话)?是我(?:跟|对)你说的|"
                          r"(?:现在|这次|这回).{0,6}照(?:这|那|原来)(?:句|样|话).{0,3}(?:办|做|执行)", text)):
        return own_text(quotes[0]) + "，" + own
    return own


def quiet_scope(state, own, today):
    """Bind dates to their own negative clauses. Text never grants permission."""
    selected = set()
    session = False
    # Resolve within this utterance first. No text instruction can lift a previously
    # saved mute. Clearing one requires the switch or the date's own remove action.
    clauses = own.split("，")
    topic = False
    for index, clause in enumerate(clauses):
        prefix = clauses[index - 1] if index else ""
        suffix = clauses[index + 1] if index + 1 < len(clauses) else ""
        if _DENIAL.search(clause) or _OTHER_TARGET.search(clause) or _SPEECH.search(prefix):
            continue
        times = set(_DELTA[x] for x in _DAY.findall(clause))
        if not times and re.match(r"(?:那|这)(?:天|一天|两天|几天)", clause):
            times.update(_DELTA[x] for x in _DAY.findall(prefix))
        if not times:
            # Adjacent date-only modifiers change scope. An unrelated appointment
            # mentioning a different day must not supply the missing date.
            times.update(_DELTA[_DAY.search(s).group()] for s in (prefix, suffix)
                         if _DATE_CLAUSE.fullmatch(s))
        when = {str(today + timedelta(days=n)) for n in times}
        elliptical = topic and times and re.search(r"(?:不(?:可以|行|许|能|要|必|用)|免|算|停|跳过)(?:了)?$", clause)
        topic = topic or bool(_TOPIC.search(clause))
        if _RESUME.search(clause) and not (_PAUSE.search(clause) or elliptical):
            selected.difference_update(when)
            continue
        if not elliptical and not _PAUSE.search(clause) and not parse(clause)["blocked"]:
            continue
        if (len(times) > 1 and not re.search(r"(?:今天|明天)(?:和|及|还有|跟|与)(?:明天|后天)", clause)
                and not re.match(r"(?:那|这)(?:两天|几天)", clause)
                or re.search(r"下周|下个月|以后|永远|周[一二三四五六日天]|\d+月|\d+号|\d{4}-", clause)):
            return "日期范围还不明确。请分开说今天、明天或后天。当前设置未变。"
        if times:
            selected.update(when)
        else:
            session = True
    return apply_quiet(state, selected, session, today)


def apply_quiet(state, selected, session, today, *, horizon=2):
    """Only narrow permissions, never clear a previously committed restriction."""
    if type(session) is not bool or not isinstance(selected, set) or not selected.issubset(
            {str(today + timedelta(days=n)) for n in range(horizon + 1)}):
        raise ValueError("无效的免打扰范围")
    if not selected and not session:
        return ""
    dates = set(quiet_dates(state, today)) | selected
    if len(dates) > 31:
        raise ValueError("最多可预留 31 个免打扰日期，原设置未变")
    state["quiet_dates"] = sorted(dates)
    state["muted_session"] |= session
    state["context_start"] = state["revision"]
    periods = sorted(selected) + (["本段对话"] if session else [])
    return "好，" + "、".join(periods) + "不主动问起约定。"


def field(data, key, limit, empty=False):
    value = data.get(key)
    if not isinstance(value, str) or (not empty and not value.strip()) or len(value) > limit:
        raise ValueError(f"请检查 {key}，最多 {limit} 字")
    if re.search(r"[\x00-\x08\x0b-\x1f\ud800-\udfff]", value):
        raise ValueError("请移除特殊控制字符")
    return value.strip()


def future(raw, today):
    try:
        parsed = date.fromisoformat(raw)
        if parsed < today or str(parsed) != raw:
            raise ValueError()
        return raw
    except (ValueError, TypeError):
        raise ValueError("请选择今天或之后的有效日期") from None


def due_date(when, today):
    days = ("今天", "明天", "后天")
    if when in days:
        return str(today + timedelta(days=days.index(when)))
    return future(when, today)


def draft(text, today):
    # A reported plan must never create a draft. Only consider a new, explicit
    # first-person request addressed to this assistant outside paired quotes.
    if re.search(r"(?:我(?:想|要)?(?:和|跟)你|咱们)(?:约好|约定|说好)", text):
        clean = _PREFERRED_QUOTE.sub("。", text).rstrip("。！ ")
        tail = re.split(r"[。！？；\n]", clean)[-1].strip(" ，,")
        if re.match(r"^(?:我(?:想|要)?(?:和|跟)你|咱们)(?:约好|约定|说好)", tail):
            text = re.sub(r"^(?:我(?:想|要)?(?:和|跟)你|咱们)", "", tail)
    text, corrected = draft_dates.split_correction(text)
    match = DRAFT.fullmatch(text.rstrip("。！! "))
    if not match:
        return None
    when, title = match.groups()
    due = due_date(corrected or when, today)
    pieces = draft_dates.REWARD.split(title, maxsplit=1)
    return dict(title=field({"title": pieces[0]}, "title", 80), due=due,
                reward=field({"reward": pieces[1] if len(pieces) == 2 else ""}, "reward", 60, True))


def note(state, text, role="system", **extra):
    message = dict(id=state["revision"] * 2 + (role != "user"), role=role, content=text, **extra)
    state["messages"] = state["messages"][-99:] + [message]


def active(state):
    return sorted((t for t in state["tasks"] if t["status"] == "open"),
                  key=lambda t: (t["due"], t["id"]))


_GENERIC_REWARD = re.compile(
    r"^(?:流萤)?(?:那|还记得|记得|请问|我想知道)?(?:我们|我)?"
    r"(?:上次|这次|上一份|最近|刚才|之前|昨天|那次)?(?:我们|我)?"
    r"(?:(?:待办|任务|约定)?(?:都)?(?:完成|做完|打勾)(?:了|后|以后)?)?"
    r"(?:说好(?:了)?|约好(?:了)?)?(?:的)?(?:奖励|庆祝|要)?"
    r"(?:是|去|要|要去)?(?:吃|喝|做|去|怎么庆祝)?(?:什么|啥|呢|哪种|哪一个)(?:呀|啊|吗|呢)?$")


def reward_titles(tasks, text):
    """Resolve explicit references before looking at completion or recency."""
    spans = []
    for title in {t["title"] for t in tasks}:
        for match in re.finditer(re.escape(title), text):
            spans.append((*match.span(), title))
    # Prefer the longest overlapping title. Disjoint mentions are separate
    # references, even if one title is a substring of another.
    occupied, names = set(), set()
    for left, right, title in sorted(spans, key=lambda s: (s[0] - s[1], s[0], s[2])):
        if occupied.isdisjoint(range(left, right)):
            occupied.update(range(left, right))
            names.add(title)
    return names


def reward_answer(tasks, text):
    names = reward_titles(tasks, text)
    if names:
        matches = [t for t in tasks if t["title"] in names]
        if len(matches) != 1:
            return "我找到了不止一份约定。请在手账里核对标题和日期，选中你想看的那一份。"
        task = matches[0]
        if task["status"] == "cancelled":
            return "这份约定已取消，没有解锁奖励。"
        if task["status"] != "done":
            return "这份约定还没有确认完成。"
        if not task["reward"]:
            return "这份约定没有设置奖励。"
    else:
        # Never silently substitute a different task for an unknown named one.
        if not _GENERIC_REWARD.fullmatch(re.sub(r"[\W_]+", "", text)):
            return "我还没认出你说的是哪份约定。能用手账中的标题再问一次吗？"
        recent = [t for t in tasks if t["reward"] and t["status"] == "done"]
        if not recent:
            return "手账里还没有完成后解锁的庆祝约定。"
        task = max(recent, key=lambda x: x["closed"])
    return f"上次完成「{task['title']}」时，说好要{task['reward']}。"


def chat(state, text, today, *, candidate=None):
    previous_reward = state.pop("_reward_query", None)
    card = studio.active_card(state)
    if card:
        text = re.sub(r"^" + re.escape(card["name"]) + r"[，,、：: ]+", "", text, count=1).strip() or "你好"
    if studio.handle_memo(state, text):
        return
    name = preferences.nickname(text)
    if name is not None:
        if not name:
            note(state, "称呼没有改变。若要改称呼，请点「设置称呼」或当前称呼。我不能定时叫你。", "assistant")
        elif os.getenv("FIREFLY_BASE_URL", "").strip():
            note(state, "已启用模型接口，称呼可能发给模型。请点「设置称呼」或当前称呼，确认后保存。", "assistant")
        else:
            state.update(nickname=name, context_start=state["revision"])
            note(state, f"好，以后在这本手账里叫你「{name}」。点称呼可以修改或清空。", "assistant")
        return
    proposal = draft(text, today)
    note(state, text, "user")
    if proposal:
        if state["pending"]:
            raise ValueError("请先确认或放弃上一份草稿")
        if draft_dates.has_alternatives(proposal["title"]) or draft_dates.has_alternatives(proposal["reward"]):
            note(state, "这里有不同的日期。请先选择一个日期和事项，再告诉我一条约定。", "assistant")
            return
        state["pending"] = proposal
        note(state, "先核对一下这份草稿吧。确认后才会记入手账，我不会在后台发通知。", "assistant")
        return
    if state["pending"]:
        when = draft_dates.correction(text)
        if when:
            original = draft_dates.original_day(text)
            if original and due_date(original, today) != state["pending"]["due"]:
                note(state, "原日期和这份草稿不一致。请先核对，草稿未变。", "assistant")
                return
            due = due_date(when, today)
            state["pending"]["due"] = due
            next_action = "请点「编辑草稿」核对其余改动。" if state["pending"].get("needs_review") else "请核对后再确认。"
            note(state, f"草稿的日期改为 {due}，其他内容保留。" + next_action, "assistant")
            return

    tasks = active(state)
    own = own_text(text)
    cue = bool(RETURN.fullmatch(text))
    route_fn = candidate.parse if candidate else parse_conversation
    route = route_fn(text) if not cue else dict(scene="chat", method="回访招呼",
                                               override=None, blocked=False, suppress=False)
    if _MUTE_OFF.search(own):
        note(state, "设置没有变化。要恢复跟进，请在手账里关闭免打扰，或移除对应的单日设置。", "assistant")
        return
    scope = pause_text(text, own)
    if candidate and not cue:
        selected, session = candidate.quiet_decision(text, today)
        quiet_reply = apply_quiet(state, selected, session, today)
    else:
        interval = date_scope.parse_scope(text, today)
        if interval:
            quiet_reply = apply_quiet(state, interval, False, today, horizon=30)
        else:
            quiet_reply = quiet_scope(state, scope, today) if route["blocked"] or _PAUSE.search(scope) or _TOPIC.search(scope) else ""
    if quiet_reply:
        route.update(blocked=True, suppress=True)
    if state["pending"] and draft_dates.needs_review(text):
        state["pending"]["needs_review"] = True
        note(state, quiet_reply + "我没能确认要改哪些内容。草稿保留原值，请点「编辑草稿」核对后再保存。", "assistant")
        return
    # A reference to a past commitment is a legitimate read query. The
    # current-speaker filter intentionally ignores historical instructions.
    query = own_text(re.sub(r"^(?:上次|昨天|之前|前天|以前)(?:我们)?", "", text))
    if not route["blocked"] and re.fullmatch(
            r"(?:流萤，?)?(?:我们|我|我的)?(?:长期|长程|目标)?计划(?:的)?(?:下一步|进度|到哪了|做到哪了|还剩什么)(?:是|有)?(?:什么|怎么做|呢)?", query):
        # This is a read, not a model call. Never feed evidence into chat history.
        plan = state.get("mission")
        status = plan.get("status") if plan else None
        if status == "active":
            remaining = [step["text"] for step in plan["steps"] if not step["evidence"]]
            reply = ("当前计划还有 %d 步。下一步是%s" % (len(remaining), remaining[0])
                     if remaining else "手账里没有剩余步骤。")
        else:
            reply = {"draft": "计划还在草稿中，等你确认。", "paused": "计划已暂停，准备好了再恢复。",
                     "cancelled": "这份计划已取消。", "done": "你已确认完成这份计划里的全部步骤。"}.get(
                         status, "你还没有制定计划，可以在「目标计划」里创建。")
        note(state, reply, "assistant")
        return
    if CHANGES.search(own) and not REWARD.search(own) and (tasks or state["pending"]):
        help_text = ("可以点「编辑草稿」核对事项、日期和奖励，再确认。" if state["pending"]
                     else "请在对应的约定上确认操作。")
        note(state, quiet_reply + "约定还没改动。" + help_text, "assistant")
        return
    if quiet_reply and not route["override"]:
        note(state, quiet_reply, "assistant")
        return
    if not route["blocked"] and route["override"] != "listen":
        if preferences.wants_plan_rule(text):
            note(state, "目前可以在给建议前先问你的意愿，还不能固定每次问可用时间。"
                 "长期偏好没有改变，请在「推进计划时」选择并确认。", "assistant", edit_scene="plan")
            return
        dated = agenda.answer(tasks, text, today)
        if dated is not None:
            note(state, dated, "assistant")
            return
        if previous_reward:
            state["_reward_query"] = previous_reward
        answer = rewards.answer(state, text, today)
        if answer is not None:
            note(state, answer, "assistant")
            return
    if (CHECK.search(query) and agenda.general_query_allowed(text)
            and not route["blocked"] and route["override"] != "listen"):
        titles = [f"{t['due']} · {t['title']}" for t in tasks[:5]]
        note(state, ("还在进行的约定\n" + "\n".join(titles) if titles else "目前没有正在进行的约定。"), "assistant")
        return

    scene = route["scene"]
    style, allowed = decide(route, state["policy"], muted(state, today))
    # A positive return cue is required even when the classifier sees no refusal.
    follow = (allowed and cue and not state["surfaced"] and state.get("surfaced_day") != str(today) and tasks
              and tasks[0]["due"] <= str(today) and not state["pending"])
    reason = "听从本次要求" if route["override"] else f"{route['method']} · {LABEL[scene]}偏好"
    if follow:
        task = tasks[0]
        message = f"回来啦。手账翻到了「{task['title']}」那一页。现在想继续，还是先歇一会儿？"
        state["surfaced"] = True
        state["surfaced_day"] = str(today)
        generated = dict(text=message, mode="offline", sources=[], warnings=[])
        style, reason = "ask", "本次会话首次回访到期约定"
    elif cue:
        salute = "你来啦。今天，想和我聊些什么？"
        if card:
            from .persona_chat import greeting
            salute = ("你回来啦。想接着上次的话题聊，还是换个新的？" if state.get("met")
                      else greeting(card))
        generated = dict(text=(state["nickname"] + "，" if state["nickname"] else "") + salute,
                         mode="offline", sources=[], warnings=[])
        style, reason = "ask", "回访问候"
    else:
        # Never include tool messages, expired turns, old task titles or other sessions.
        usable = {m["id"] // 2 for m in state["messages"]
                  if m.get("trace", {}).get("dialogue") and m["id"] // 2 > state["context_start"]}
        history = [{"role": m["role"], "content": m["content"]} for m in state["messages"]
                   if m["id"] // 2 in usable]
        if card and (card["kind"] != "firefly" or card.get("customized")):
            from . import persona_chat
            generated = persona_chat.respond(text, card=card, nickname=state["nickname"], style=style,
                                             history=history[-6:], memory=state.get("memo", ""))
        else:
            generated = voice.respond(text, nickname=state["nickname"], style=style,
                                      history=history[-6:], routed_text=own)
        if quiet_reply:
            generated["text"] = quiet_reply + "\n" + generated["text"]
        if generated.get("fixed"):
            if generated.get("local_memo"):
                state["messages"][-1]["local_memo"] = True
                note(state, generated["text"], "assistant", local_memo=True)
            elif generated.get("applied_style"):
                trace = dict(scene=scene, style=generated["applied_style"], reason="本轮按要求在本地回应",
                             learnable=False, feedback="", suppress=True, follow=False, dialogue=False,
                             version=state["version"], **{k: generated[k] for k in ("sources", "mode", "warnings")})
                note(state, generated["text"], "assistant", trace=trace)
            else:
                note(state, generated["text"], "assistant")
            return
    protected = bool(route["override"] or route["blocked"] or cue or generated["sources"] or
                     re.search("我叫什么|我是谁|你是(不是)?AI|提醒我|叫醒|帮我(记|删|发|取消)", text))
    trace = dict(scene=scene, style=style, reason=reason, learnable=not protected,
                 feedback="", suppress=route["suppress"], follow=bool(follow), dialogue=not cue and not quiet_reply,
                 version=state["version"], **{k: generated[k] for k in ("sources", "mode", "warnings")})
    note(state, generated["text"], "assistant", trace=trace)


def feedback(state, event):
    target = event.get("id")
    style = event.get("style")
    if type(target) is not int or style not in STYLES:
        raise ValueError("请在回复下选择希望的陪伴方式")
    message = next((m for m in state["messages"] if m["id"] == target), {})
    tr = message.get("trace", {})
    if not tr.get("learnable"):
        raise ValueError("这条消息不能参与学习")
    scene = tr["scene"]
    # Replacing feedback cannot inflate support. No verbatim user content in evidence.
    state["evidence"] = [x for x in state["evidence"]
                         if (x["scene"], x["session"]) != (scene, state["session"])]
    for m in state["messages"]:
        if m.get("trace", {}).get("scene") == scene:
            m["trace"]["feedback"] = ""
    tr["feedback"] = style
    state["evidence"].append(dict(id=target, session=state["session"], scene=scene,
                                  style=style, suppress=tr["suppress"]))
    state["evidence"] = [x for key in SCENES for x in
                         [r for r in state["evidence"] if r["scene"] == key][-8:]]


def apply(state, event, today, *, candidate=None):
    """Apply to an isolated snapshot. The store checks revision again on commit."""
    kind = event.get("kind")
    state["revision"] += 1
    if kind != "chat":
        state.pop("_reward_query", None)
    if kind == "chat":
        # Candidate injection is only for isolated evaluation. The HTTP payload
        # cannot opt itself into an unapproved strategy.
        chat(state, field(event, "text", 1000), today, candidate=candidate)
        if studio.active_card(state):
            state["met"] = True
    elif kind == "new_session":
        state.update(session=state["session"] + 1, messages=[], pending=None,
                     muted_session=False, surfaced=False, context_start=state["revision"])
    elif kind == "feedback":
        feedback(state, event)
    elif isinstance(kind, str) and kind.startswith("persona_"):
        studio.apply(state, event)
        return
    elif isinstance(kind, str) and kind.startswith("plan_"):
        from . import mission
        mission.apply(state, event, today)
    elif kind == "memory_mode":
        mode = event.get("mode")
        if mode not in ("adaptive", "short", "stable"):
            raise ValueError("请选择有效的反馈窗口")
        state.update(adaptive=mode == "adaptive", feedback_window=3 if mode == "short" else 8)
        note(state, "已调整用于生成建议的反馈范围。当前偏好仍然有效。")
    elif kind in ("adopt", "rollback", "set_style"):
        if kind != "rollback" and event.get("scene") not in SCENES:
            raise ValueError("请选择要改变的情境")
        if kind == "set_style" and event.get("style") not in STYLES:
            raise ValueError("请选择希望的陪伴方式")
        scene = change(state, event.get("scene") if kind != "rollback" else None,
                       event.get("style") if kind == "set_style" else None)
        verb = {"adopt": "采纳", "rollback": "回退", "set_style": "调整"}[kind]
        note(state, f"已{verb} · {LABEL[scene]}时{LABEL[state['policy'][scene]]}")
    elif kind == "nickname":
        state["nickname"] = field(event, "name", 20, True)
        note(state, "已更新称呼" if state["nickname"] else "已清空称呼")
    elif kind == "quiet":
        if type(event.get("enabled")) is not bool:
            raise ValueError("请指定是否免打扰")
        # This event controls only the standing preference. One-off refusals
        # require an explicit removal, so temporarily toggling cannot erase them.
        state["quiet"] = event["enabled"]
        note(state, "长期免打扰已开启" if state["quiet"] else (
            "长期免打扰已关闭，临时免打扰仍在生效。" if muted(state, today)
            else "回来打招呼时，我可以问一次到期约定了"))
    elif kind == "unmute_session":
        if not state["muted_session"]:
            raise ValueError("当前对话没有临时免打扰设置")
        state["muted_session"] = False
        note(state, "本段对话的临时免打扰已解除，其他设置不变。")
    elif kind == "mute_date":
        day = future(event.get("day"), today)
        dates = set(quiet_dates(state, today))
        if day in dates:
            raise ValueError("这一天已经单独设置了免打扰")
        if len(dates) >= 31:
            raise ValueError("最多可预留 31 个免打扰日期")
        state["quiet_dates"] = sorted(dates | {day})
        note(state, f"已设置 {day} 单日免打扰。")
    elif kind == "unmute_date":
        day = event.get("day")
        days = quiet_dates(state, today)
        if day not in days:
            raise ValueError("这一天没有单独设置免打扰")
        state.update(quiet_dates=[d for d in days if d != day], muted_day="")
        note(state, f"已移除 {day} 的单日免打扰，其他设置不变。")
    elif kind == "edit_draft":
        if not state["pending"]:
            raise ValueError("没有可编辑的草稿")
        state["pending"] = dict(title=field(event, "title", 80), due=future(event.get("due"), today),
                                reward=field(event, "reward", 60, True))
        note(state, "已更新草稿。请核对，确认后才会记入手账。")
    elif kind in ("create", "confirm"):
        spec = state["pending"] if kind == "confirm" else event
        if not spec:
            raise ValueError("没有可确认的草稿")
        if kind == "confirm" and spec.get("needs_review"):
            raise ValueError("修改尚未核对。请先点「编辑草稿」核对并更新，再记下约定。")
        due = future(spec.get("due"), today)
        title = field(spec, "title", 80)
        reward = field({"reward": spec.get("reward", "")}, "reward", 60, True)
        # Commitments are separate events. Retrying a single event is deduped
        # in Store by request ID, never by a user-visible label.
        state["tasks"].append(dict(title=title, due=due, status="open", id=state["revision"], reward=reward))
        if kind == "confirm":
            state["pending"] = None
        note(state, f"已约好 · {due} {title}")
    elif kind == "discard" and state["pending"]:
        state["pending"] = None
        note(state, "已放弃草稿")
    elif kind in ("done", "cancel", "reschedule"):
        task = next((t for t in active(state) if type(event.get("id")) is int and t["id"] == event["id"]), None)
        if not task:
            raise ValueError("这份约定不存在或已经结束")
        title = task["title"]
        if kind == "reschedule":
            task["due"] = future(event.get("due"), today)
            note(state, f"已改期 · {task['due']} {title}")
        else:
            task.update(status="done" if kind == "done" else "cancelled",
                        closed=state["revision"], closed_on=str(today))
            if kind == "done":
                end = "说好了，" + task["reward"] + "。" if task["reward"] else "这一步走完了，真好。"
                note(state, f"已完成「{title}」。{end}")
            else:
                note(state, f"已取消「{title}」，不再跟进。")
    elif kind == "erase" and event.get("confirm") is True:
        revision = state["revision"]
        book = state.get("_studio")
        state.clear()
        state.update(initial(), revision=revision)
        if book:
            book["preview"] = None
            state["_studio"] = book
    else:
        raise ValueError("操作无效或缺少确认")
    if kind not in ("chat", "feedback"):
        state["context_start"] = state["revision"]
