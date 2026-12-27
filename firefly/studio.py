"""Per-owner character workspace. No network lookup or user-controlled prompts to tools."""
from __future__ import annotations

import copy
import re
from functools import lru_cache

MAX_PERSONAS = 8
DEFAULT = "default"
_MEMO = re.compile(r"^(?:请|帮我)?记住[：:]\s*(.*)$", re.S)
_READ = re.compile(r"^(?:你还?记得什么|我让你记住了?什么|我的备忘(?:是什么)?|查看备忘|看看备忘|读出备忘)[?？。!！]*$")
_WHEN = r"(?:上次|之前|先前|刚才|刚刚|昨天|前天|以前|那次)"
_NAMED_READ = re.compile(
    r"(?:请问|告诉我|能告诉我)?(?:你?还?记得)?"
    rf"(?:{_WHEN}我?|我{_WHEN}?)?"
    r"(?:(?:拜托|托|请|让|叫)你(?:帮我|替我)?|你(?:帮我|替我))"
    r"(?:记住|记下|记录|保存|记)(?:过|了)?的"
    r"(?![\w-]*(?:不是|并非|不要|不必|不用|别说|别提|别告诉))"
    # Leave generic questions to the existing persona memory reader.
    r"(?!(?:事情?|内容|是?什么|哪些|啥)[吗呢])(?P<key>[\w-]+?)"
    r"(?:是(?:什么|啥|多少)(?:来着)?[吗呢呀啊]?|吗|呢)[?？。!！]*")
_NAMED_MEMO = re.compile(r"(?P<key>[\w-]+?)[ \t]*(?:是|[:：=＝])[ \t]*[^，,。；;\n]+")
_FORGET = re.compile(r"^(?:请)?(?:忘记这条记忆|忘记备忘|清除备忘|忘掉备忘|删掉备忘)[?？。!！]*$")


def active_id(state):
    return state.get("_studio", {}).get("active", DEFAULT)


def active_card(state):
    key = active_id(state)
    return None if key == DEFAULT else state["_studio"]["cards"][key]


@lru_cache(maxsize=1)
def _default_card():
    from .persona import generate
    return generate("流萤")


def view(state):
    from .author import available
    from .identity import list_presets
    book = state.get("_studio", {})
    roster = {DEFAULT: _default_card(), **book.get("cards", {})}
    active = active_id(state)
    return copy.deepcopy(dict(active=active, card=roster[active], preview=book.get("preview"),
                              roster=[dict(c, id=i) for i, c in roster.items()],
                              presets=list_presets(), has_memo=bool(state.get("memo")), can_expand=available()))


def export(state, key):
    from .persona import export_v2
    card = _default_card() if key == DEFAULT else state.get("_studio", {}).get("cards", {}).get(key)
    if not card:
        raise ValueError("找不到该角色")
    # Export only the card, never the owning journal, preview or memory data.
    return export_v2(copy.deepcopy(card))


def switch(state, key):
    from .journal import initial
    book = state["_studio"]
    if not isinstance(key, str) or (key != DEFAULT and key not in book["cards"]):
        raise ValueError("请选择本手账已保存的角色")
    book["preview"] = None
    current = book["active"]
    if current == key:
        return
    # The revision is global to this browser. A stale tab always conflicts,
    # including when it used to display the same name or a previous version.
    revision = state["revision"]
    book["saved"][current] = {k: v for k, v in state.items() if k not in ("_studio", "revision")}
    restored = book["saved"].pop(key, None)
    book["active"] = key
    state.clear()
    state.update(restored if restored is not None else initial())
    state.update(_studio=book, revision=revision)


def apply(state, event):
    from . import persona
    book = state.setdefault("_studio", dict(active=DEFAULT, cards={}, saved={}, preview=None))
    cards = book["cards"]
    key = event.get("id")
    kind = event["kind"]
    allowed = {
        "persona_preview": {"name", "variant", "original"},
        "persona_expand": {"confirm"},
        "persona_adopt": {"fields"},
        "persona_switch": {"id"},
        "persona_edit": {"fields"},
        "persona_delete": {"id", "confirm"},
    }
    if kind not in allowed or set(event) - allowed[kind] - {"revision", "kind", "request_id"}:
        raise ValueError("角色操作或参数无效")
    if kind == "persona_preview":
        variant, original = event.get("variant", 0), event.get("original", False)
        if type(variant) is not int or not 0 <= variant < 10000 or type(original) is not bool:
            raise ValueError("请检查版本与创作方式")
        book["preview"] = persona.generate(event.get("name"), variant=variant, original=original)
    elif kind == "persona_expand":
        from .author import expand
        if event.get("confirm") is not True:
            raise ValueError("请先确认向模型发送原创设定")
        book["preview"] = expand(book.get("preview"))
    elif kind == "persona_adopt":
        if not book["preview"]:
            raise ValueError("请先输入名字并生成一份预览")
        fields = event.get("fields", {})
        if not isinstance(fields, dict):
            raise ValueError("请检查卡片字段")
        card = book["preview"]
        changes = {k: v for k, v in fields.items() if k not in card or card[k] != v}
        if not set(fields) <= {"tagline", "background", "style", "greeting", "habit"}:
            raise ValueError("不允许修改身份和来源字段")
        if changes:
            card = persona.edit(card, changes)
        if card["kind"] == "firefly" and not changes and not card.get("variant"):
            return switch(state, DEFAULT)
        key = next((idx for idx, old in cards.items() if old == card), None)
        if key is None:
            if len(cards) >= MAX_PERSONAS:
                raise ValueError("你已有 8 位自建助手。请先导出并删除不再使用的角色。")
            key = "p" + str(state["revision"])
            cards[key] = card
        switch(state, key)
    elif kind == "persona_edit":
        active = book["active"]
        if active == DEFAULT:
            raise ValueError("请先采用一个自建角色")
        fields = event.get("fields")
        if not isinstance(fields, dict) or not fields:
            raise ValueError("请至少修改一项")
        cards[active] = persona.edit(cards[active], fields)
        state["context_start"] = state["revision"]
        book["preview"] = None
    elif kind == "persona_switch":
        switch(state, key)
    else:
        if not isinstance(key, str) or key not in cards or event.get("confirm") is not True:
            raise ValueError("请确认你要删除的自建角色")
        if key == book["active"]:
            switch(state, DEFAULT)
        del cards[key]
        book["saved"].pop(key, None)
        book["preview"] = None


def handle_memo(state, text):
    """An explicit, local-only slot. Never enter retrieval, feedback or API history."""
    from .journal import field, note
    if active_id(state) == DEFAULT:
        text = re.sub(r"^(?:流萤|Firefly)[，,、：: ]+", "", text, count=1, flags=re.I)
    seen = _MEMO.fullmatch(text)
    named = _NAMED_READ.fullmatch(text)
    if seen:
        value = field({"memo": seen.group(1)}, "memo", 200)
        action = "已在本地记下这条备忘。可以问「我让你记住了什么？」或说「忘记这条记忆」。"
    elif named or _READ.fullmatch(text):
        value = state.get("memo", "")
        if named:
            # Never substitute the whole slot for a missing key, or echo a second clause.
            item = _NAMED_MEMO.match(value)
            value = item[0].strip() if item and item["key"] == named["key"] else ""
        missing = "这个角色没有这项备忘。" if named else "这本手账还没有备忘。"
        note(state, text, "user", local_memo=True)
        note(state, "你让我记住的是「" + value + "」。" if value else missing, "assistant",
             local_memo=True)
        return True
    elif _FORGET.fullmatch(text):
        value = ""
        action = "这本手账的备忘已清空。"
    else:
        return False
    # Previous recall responses must not resurrect a replaced or forgotten slot.
    state["messages"] = [m for m in state["messages"] if not m.get("local_memo")]
    state["memo"] = value
    state["context_start"] = state["revision"]
    note(state, action, "assistant", local_memo=True)
    return True
