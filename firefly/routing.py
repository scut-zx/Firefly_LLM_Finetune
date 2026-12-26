"""Intent classification and protected user overrides. No inference service required."""
import json
import math
import re
import unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path

SCENES = ("stress", "plan", "chat")
STYLES = ("listen", "ask", "step")
DEFAULT = {"stress": "ask", "plan": "step", "chat": "listen"}
LABEL = {"stress": "受挫", "plan": "推进", "chat": "日常",
         "listen": "只倾听", "ask": "先问意愿", "step": "给一小步"}
SEED = Path(__file__).with_name("scenes.json")


def normalize(sentence):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", sentence).lower())


def features(sentence):
    s = normalize(sentence)
    return {s[i:i+n] for n in (1, 2, 3) for i in range(len(s) - n + 1)}


class SceneClassifier:
    """L2-normalized char TF-IDF + weighted nearest neighbours (cosine)."""

    def __init__(self, data):
        rows = [(label, features(s)) for label in SCENES for s in data[label]]
        freq = Counter(f for _, bag in rows for f in bag)
        self.idf = {f: (1 + math.log((1 + len(rows)) / (df + 1))) *
                    (0.65 if len(f) == 1 else 1.0) for f, df in freq.items()}
        self.postings = {}
        for i, (label, bag) in enumerate(rows):
            for f, weight in self.vector(bag):
                self.postings.setdefault(f, []).append((i, label, weight))

    def vector(self, bag):
        items = [(f, self.idf[f]) for f in sorted(bag) if f in self.idf]
        norm = math.sqrt(sum(w*w for _, w in items)) or 1
        return [(f, w / norm) for f, w in items]

    def predict(self, text):
        scores = Counter()
        for f, w in self.vector(features(text)):
            for i, label, weight in self.postings[f]:
                scores[i, label] += weight * w
        votes = Counter()
        for (_, label), score in scores.most_common(7):
            votes[label] += score * score
        best = max(scores.values(), default=0)
        if best < 0.12:
            return "chat", "低相似度，按日常处理"
        return votes.most_common(1)[0][0], "本地近邻分类"


@lru_cache(maxsize=1)
def classifier():
    return SceneClassifier(json.loads(SEED.read_text(encoding="utf-8")))


STRESS = re.compile(
    r"难过|伤心|失落|崩溃|焦虑|紧张|好累|累死|疲[惫倦]|心累|累坏|很累|沮丧|受挫|挫败|"
    r"害怕|委屈|烦躁|难受|失眠|想哭|哭了|失败|没有?过|被拒|被刷|挂了|搞砸|气馁|"
    r"不开心|压[力得]|撑不住|没劲|不想动|心慌|心情(很|不太)?[差糟]|扛不住|心烦|没力气")
PLAN = re.compile(
    r"计划|规划|安排|复习|准备面试|练[习一]|拆[一下解分]|怎么(做|办|写|改|开始|准备|推进|学|搞|复盘)|"
    r"帮我|给我.{0,5}(建议|方案|步骤)|从哪|求建议|教教我|下一步|想做|清单|要完成|改简历")
SILENCE = re.compile(
    r"(别|不想|不要|不必|不用|不谈|不聊|免|停止|先不|无需|跳过|暂停|不许|不再|禁止|不看|不提)"
    r".{0,8}(催|打扰|问|提醒|提起|提了|提[我约那待旧]|提到|约定|日程|进度|待办|任务|计划|督促|跟进|说起)|"
    r"免打扰|勿扰|别提|不提醒|别管我|放过我|安静一会|不催|别再提|不想聊工作|不打扰|别追")
DIRECTIVES = {
    "listen": re.compile(
        r"只(想|要|需|管|用|是|想让你)?(听|陪|说|聊|吐槽|倾诉|抱抱)|听我(讲|说|吐槽|倾诉)|"
        r"听(听)?就好|安静[地的]?陪|当个?树洞|让我(说|讲|吐槽)|"
        r"(不要|不用|不需要|别|别再|不想听|先不|无需|不必).{0,5}(建议|指导|分析|讲道理|出主意|方案|办法|支招|教我|安慰|解决|说教)"),
    "ask": re.compile(
        r"先(问|征|确认|询问|征求)|问[问下]我.{0,6}(愿不愿|要不要|需不需|想不想)|"
        r"征得我|等我(点头|同意)|问过我再|得到我同意"),
    "step": re.compile(
        r"(给我|只说|告诉我|直接|就说|只要|只给|一个|就给|来个|来一|说个|给个).{0,6}(一小步|一步|小步骤|小动作|小事|第一件|一个动作|一件事|小任务)|"
        r"最小.{0,3}(步|行动|动作|任务)|第一步|直接(说|教|给|告诉|帮)|就给一条|只给一条|只给我一个|先做哪一件")
}


def parse(text, baseline="hybrid"):
    """Return routing inputs, independent of any user's current policy."""
    cleaned = normalize(text)
    # Last explicit instruction wins. Avoid interpreting '别先问' as consent.
    matches = [(m.start(), key) for key, rx in DIRECTIVES.items()
               for m in rx.finditer(cleaned)
               if not (key != "listen" and re.search(
                   r"(?:别|不必|不要|不用|不想|无需|不需要)$", cleaned[:m.start()]))]
    override = max(matches)[1] if matches else None
    content = re.sub(r"(已经|现在|我)?(不再|不太|没那么|没有|并不|不)(焦虑|紧张|难过|累|害怕|沮丧)", "", cleaned)
    if baseline != "knn" and STRESS.search(content):
        scene, method = "stress", "受挫表达"
    elif baseline != "knn" and PLAN.search(content):
        scene, method = "plan", "推进意图"
    elif baseline == "rules":
        scene, method = "chat", "规则缺省"
    else:
        scene, method = classifier().predict(content)
    blocked = bool(SILENCE.search(cleaned))
    return dict(scene=scene, method=method, override=override, blocked=blocked,
                suppress=blocked or scene == "stress" or override == "listen")


def decide(route, policy, quiet=False):
    """Styles may change. Permission to surface a commitment cannot be learned."""
    return (route["override"] or policy[route["scene"]],
            not (quiet or route["suppress"]))
