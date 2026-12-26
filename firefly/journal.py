"""Local state machine. Only explicit UI actions can mutate a commitment."""
import os
import re
from datetime import date, timedelta

from . import voice
from .learning import candidates, change
from .routing import DEFAULT, LABEL, SCENES, STYLES, decide, parse

DRAFT = re.compile(
    r"^(?:流萤[，, ]*)?(?:我们)?(?:约好|约定|说好|记一下|提醒我|帮我记下|我们约)"
    r"[，,：: ]*(今天|明天|后天|\d{4}-\d{2}-\d{2})[，, ]*(.+)$")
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
                model=bool(os.getenv("FIREFLY_BASE_URL", "").strip()), today=str(today),
                quiet=muted(state, today))


def muted(state, today):
    return state["quiet"] or state["muted_session"] or state["muted_day"] == str(today)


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


def draft(text, today):
    match = DRAFT.fullmatch(text.rstrip("。！! "))
    if not match:
        return None
    when, title = match.groups()
    days = ("今天", "明天", "后天")
    due = str(today + timedelta(days=days.index(when))) if when in days else future(when, today)
    pieces = re.split(r"[，,]\s*(?:做完|结束|完成|打勾)(?:之)?后", title, maxsplit=1)
    return dict(title=field({"title": pieces[0]}, "title", 80), due=due,
                reward=field({"reward": pieces[1] if len(pieces) == 2 else ""}, "reward", 60, True))


def note(state, text, role="system", **extra):
    message = dict(id=state["revision"] * 2 + (role != "user"), role=role, content=text, **extra)
    state["messages"] = state["messages"][-99:] + [message]


def active(state):
    return sorted((t for t in state["tasks"] if t["status"] == "open"),
                  key=lambda t: (t["due"], t["id"]))


def chat(state, text, today):
    proposal = draft(text, today)
    note(state, text, "user")
    if proposal:
        if state["pending"]:
            raise ValueError("请先确认或放弃上一份草稿")
        state["pending"] = proposal
        note(state, "先核对一下这份草稿吧。确认后才会记入手账，我不会在后台发通知。", "assistant")
        return

    tasks = active(state)
    cue = bool(RETURN.fullmatch(text))
    route = parse(text) if not cue else dict(scene="chat", method="回访招呼",
                                            override=None, blocked=False, suppress=False)
    if route["blocked"]:
        if re.search("今天|今晚|今日", text):
            state["muted_day"] = str(today)
        else:
            state["muted_session"] = True
        state["context_start"] = state["revision"]
    if CHANGES.search(text) and not REWARD.search(text) and (tasks or state["pending"]):
        note(state, "手账还没改动。请在对应的约定上确认操作，草稿也可以直接放弃。", "assistant")
        return
    if route["blocked"] and not route["override"]:
        note(state, "好，先不提手账里的事了。想再聊的时候，我在。", "assistant")
        return
    if REWARD.search(text) and not route["blocked"] and route["override"] != "listen":
        recent = [t for t in state["tasks"] if t["reward"] and t["status"] == "done"]
        if recent:
            t = max(recent, key=lambda x: x["closed"])
            answer = f"上次完成「{t['title']}」时，说好要{t['reward']}。"
        else:
            answer = "手账里还没有完成后解锁的庆祝约定。"
        note(state, answer, "assistant")
        return
    if CHECK.search(text) and not route["blocked"] and route["override"] != "listen":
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
        generated = dict(text=(state["nickname"] + "，" if state["nickname"] else "") +
                         "你来啦。今天，想和我聊些什么？", mode="offline", sources=[], warnings=[])
        style, reason = "ask", "回访问候"
    else:
        # Never include tool messages, expired turns, old task titles or other sessions.
        usable = {m["id"] // 2 for m in state["messages"]
                  if m.get("trace", {}).get("dialogue") and m["id"] // 2 > state["context_start"]}
        history = [{"role": m["role"], "content": m["content"]} for m in state["messages"]
                   if m["id"] // 2 in usable]
        generated = voice.respond(text, nickname=state["nickname"], style=style,
                                  history=history[-6:])
        if generated.get("fixed"):
            note(state, generated["text"], "assistant")
            return
    protected = bool(route["override"] or route["blocked"] or cue or generated["sources"] or
                     re.search("我叫什么|我是谁|你是(不是)?AI|提醒我|叫醒|帮我(记|删|发|取消)", text))
    trace = dict(scene=scene, style=style, reason=reason, learnable=not protected,
                 feedback="", suppress=route["suppress"], follow=bool(follow), dialogue=not cue,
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


def apply(state, event, today):
    """Apply to an isolated snapshot. The store checks revision again on commit."""
    kind = event.get("kind")
    state["revision"] += 1
    if kind == "chat":
        chat(state, field(event, "text", 1000), today)
    elif kind == "new_session":
        state.update(session=state["session"] + 1, messages=[], pending=None,
                     muted_session=False, surfaced=False, context_start=state["revision"])
    elif kind == "feedback":
        feedback(state, event)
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
        state.update(quiet=event["enabled"], muted_day="", muted_session=False)
        note(state, "免打扰已开启" if state["quiet"] else "回来打招呼时，我可以问一次到期约定了")
    elif kind in ("create", "confirm"):
        spec = state["pending"] if kind == "confirm" else event
        if not spec:
            raise ValueError("没有可确认的草稿")
        due = future(spec.get("due"), today)
        title = field(spec, "title", 80)
        reward = field({"reward": spec.get("reward", "")}, "reward", 60, True)
        if any(t["title"] == title for t in active(state)):
            raise ValueError("已有同名约定，可以直接改期")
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
            task.update(status="done" if kind == "done" else "cancelled", closed=state["revision"])
            if kind == "done":
                end = "说好了，" + task["reward"] + "。" if task["reward"] else "这一步走完了，真好。"
                note(state, f"已完成「{title}」。{end}")
            else:
                note(state, f"已取消「{title}」，不再跟进。")
    elif kind == "erase" and event.get("confirm") is True:
        revision = state["revision"]
        state.clear()
        state.update(initial(), revision=revision)
    else:
        raise ValueError("操作无效或缺少确认")
    if kind not in ("chat", "feedback"):
        state["context_start"] = state["revision"]
