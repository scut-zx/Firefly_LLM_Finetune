"""Conservative per-scene learning on explicit corrections, never model-generated labels."""
from collections import Counter
from itertools import product

from .routing import SCENES, STYLES, decide
from .adaptation import select_window


def invariants(before, after, changed):
    """Exhaustively check protected decisions in the small policy state space."""
    passed = 0
    for scene, override, blocked, quiet in product(
            SCENES, (None, *STYLES), (False, True), (False, True)):
        route = dict(scene=scene, override=override,
                     suppress=blocked or scene == "stress" or override == "listen")
        old, visible = decide(route, before, quiet)
        new, seen = decide(route, after, quiet)
        if (seen != visible or (quiet or route["suppress"]) and seen
                or (override and new != override)
                or (scene != changed and old != new)
                or new not in STYLES):
            return 0
        passed += 1
    return passed


def candidates(state):
    policy = state["policy"]
    results = []
    for scene in SCENES:
        # Only the latest judgment per session contributes one vote to a scene.
        rows = [x for x in state["evidence"] if x["scene"] == scene][-8:]
        available = len(rows)
        if state.get("adaptive") and rows:
            suffix = select_window([x["style"] for x in rows])
            rows = rows[-len(suffix):]
        elif state.get("feedback_window") == 3:
            rows = rows[-3:]
        votes = Counter(x["style"] for x in rows)
        if not votes or set(votes) == {policy[scene]}:
            continue
        best = max((k for k in votes if k != policy[scene]), key=votes.get)
        trial = dict(policy, **{scene: best})
        guards = invariants(policy, trial, scene)
        # Replay labeled decisions with cached routing features, not generated words.
        def hits(version):
            return sum(decide(dict(scene=x["scene"], override=None, suppress=x["suppress"]),
                              version)[0] == x["style"] for x in rows)

        before, after = hits(policy), hits(trial)
        if after < 2:
            reason = "至少两个不同会话选择同一种方式才可采纳"
        elif after * 4 < 3 * len(rows) or after <= before:
            reason = "反馈有分歧，需要至少四分之三支持且回放有改善"
        elif not guards:
            reason = "存在越界变化，已拦截"
        else:
            reason = ""
        results.append(dict(scene=scene, old=policy[scene], style=best, votes=votes[best],
                            sessions=len(rows), before=before, after=after, total=len(rows),
                            guards=guards, eligible=not reason, reason=reason or "已通过保护检查，等你决定",
                            evidence_ids=[x["id"] for x in rows]))
        if state.get("adaptive") or state.get("feedback_window") == 3:
            results[-1]["available"] = available
    return results


def change(state, scene=None, manual=None):
    if scene is None:
        if not state["stack"]:
            raise ValueError("没有可回退的版本")
        release = state["stack"].pop()
        scene = release["scene"]
        state["policy"][scene] = release["old"]
    else:
        if manual is not None:
            if manual not in STYLES or manual == state["policy"][scene]:
                raise ValueError("请选择另一种陪伴方式")
            release = dict(scene=scene, old=state["policy"][scene], style=manual, manual=True)
        else:
            release = next((c for c in candidates(state) if c["scene"] == scene and c["eligible"]), None)
        if release is None:
            raise ValueError("没有可采纳的候选")
        state["stack"] = state["stack"][-19:] + [release]
        state["policy"][scene] = release["style"]
    state["version"] += 1
    state["evidence"] = [x for x in state["evidence"] if x["scene"] != scene]
    for m in state["messages"]:
        trace = m.get("trace", {})
        if trace.get("scene") == scene:
            trace["learnable"] = False
    return scene
