"""Prequential simulation of preference changes. No language model or holdout data."""
import argparse
import json
from collections import Counter
from datetime import date, timedelta
from itertools import product
from pathlib import Path

from firefly import journal, learning
from firefly.routing import DEFAULT, SCENES, STYLES, decide


REPORT = Path(__file__).resolve().parents[1] / "reports" / "policy_stream.json"
START = date(2026, 1, 1)
ROUNDS = 21
FLIP = {"stress": 11, "plan": 12, "chat": 13}
MISTAKES = {
    "stable": {},
    "isolated": {"stress": [6, 14], "plan": [7, 15], "chat": [8, 16]},
    "burst": {scene: [1, 2] for scene in SCENES},
    "drift": {},
    "sparse_drift": {},
}
METHODS = ("default", "global_last", "scene_last", "gated", "setup_once")


def rotate(style):
    return STYLES[(STYLES.index(style) + 1) % len(STYLES)]


def schedule(profile, condition):
    """Feedback is an observation, not the target used for scoring."""
    for visit in range(1, ROUNDS + 1):
        truth = dict(profile)
        for scene in SCENES:
            if condition.endswith("drift") and visit >= FLIP[scene]:
                truth[scene] = rotate(profile[scene])
        for scene in SCENES:
            vote = truth[scene]
            if visit in MISTAKES[condition].get(scene, []):
                vote = rotate(vote)
            if condition == "sparse_drift" and visit % 3 != 2:
                vote = None
            yield visit, scene, truth, vote


def submit(state, scene, style, vote, today):
    """Inject a labeled route in place of chat, use real feedback and adoption."""
    if vote is None:
        return False
    state["revision"] += 1
    journal.note(state, "", "assistant", trace=dict(
        scene=scene, style=style, learnable=True, feedback="",
        version=state["version"], suppress=scene == "stress"))
    journal.apply(state, dict(kind="feedback", id=state["messages"][-1]["id"], style=vote), today)
    if any(c["scene"] == scene and c["eligible"] for c in learning.candidates(state)):
        # A deliberately permissive human simulator accepts every eligible change.
        journal.apply(state, dict(kind="adopt", scene=scene), today)
        return True
    return False


def replay(profile, condition):
    state = journal.initial()
    policies = {name: DEFAULT.copy() for name in METHODS}
    policies["setup_once"] = profile.copy()
    policies["gated"] = state["policy"]
    for visit, scene, truth, vote in schedule(profile, condition):
        today = START + timedelta(days=visit - 1)
        if visit > 1 and scene == SCENES[0]:
            journal.apply(state, dict(kind="new_session"), today)
        route = dict(scene=scene, override=None, suppress=scene == "stress")
        # Freeze ALL five predictions before applying this turn's label.
        before = {k: v.copy() for k, v in policies.items()}
        predictions = {k: decide(route, v)[0] for k, v in before.items()}
        adopted = submit(state, scene, predictions["gated"], vote, today)
        if vote is not None:
            policies["global_last"] = dict.fromkeys(SCENES, vote)
            policies["scene_last"][scene] = vote
        edits = {}
        for name, new in policies.items():
            edits[name] = {key: (before[name][key], new[key])
                           for key in SCENES if before[name][key] != new[key]}
        yield dict(visit=visit, scene=scene, truth=truth, vote=vote,
                   predictions=predictions, edits=edits, adopted=adopted)


def summarize(condition):
    metrics = {name: Counter() for name in METHODS}
    lag = {name: Counter() for name in METHODS}
    totals = Counter()
    example = []
    for i, vector in enumerate(product(STYLES, repeat=3)):
        first_hit = {name: {} for name in METHODS}
        for row in replay(dict(zip(SCENES, vector)), condition):
            visit, scene, truth = row["visit"], row["scene"], row["truth"]
            changed = condition.endswith("drift") and visit >= FLIP[scene]
            totals["turns"] += 1
            totals["feedback"] += int(row["vote"] is not None)
            totals["wrong_feedback"] += int(row["vote"] not in (None, truth[scene]))
            totals["cold_turns"] += int(visit <= 2)
            totals["post_change_turns"] += int(changed)
            totals[scene + "_turns"] += 1
            for name, prediction in row["predictions"].items():
                counts = metrics[name]
                hit = prediction == truth[scene]
                counts["hits"] += int(hit)
                counts[scene + "_hits"] += int(hit)
                counts["cold_hits"] += int(hit and visit <= 2)
                counts["post_change_hits"] += int(hit and changed)
                if changed and hit:
                    first_hit[name].setdefault(scene, visit - FLIP[scene])
                for key, (old, new) in row["edits"][name].items():
                    counts["cell_updates"] += 1
                    counts["wrong_updates"] += int(new != truth[key])
                    counts["regressive_updates"] += int(old == truth[key] and new != truth[key])
            if i == 0 and scene == "stress":
                example.append(dict(visit=visit, truth=truth[scene], vote=row["vote"],
                                    predictions=row["predictions"], adopted=row["adopted"]))
        if condition.endswith("drift"):
            for name in METHODS:
                for scene in SCENES:
                    lag[name][str(first_hit[name].get(scene, "not_reached"))] += 1
    for name in METHODS:
        counts = metrics[name]
        for key in ("cell_updates", "wrong_updates", "regressive_updates"):
            counts.setdefault(key, 0)
        counts["hit_rate"] = round(counts["hits"] / totals["turns"], 6)
    return dict(totals=totals, metrics=metrics, first_hit_lag_histogram=lag,
                example_all_listen_stress=example)


def report():
    return dict(scope="Synthetic style decisions only. Oracle scenes. No model, user or task claims.",
                visits=ROUNDS, profiles=len(STYLES) ** len(SCENES), order=SCENES, styles=STYLES,
                defaults=DEFAULT, first_new_preference_visit=FLIP, wrong_vote_visits=MISTAKES,
                sparse_votes_at=[v for v in range(1, ROUNDS + 1) if v % 3 == 2],
                conditions={k: summarize(k) for k in MISTAKES})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=REPORT)
    args = parser.parse_args()
    result = report()
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("scenario", *METHODS)
    for k, record in result["conditions"].items():
        print(k, *(record["metrics"][name]["hits"] for name in METHODS))


if __name__ == "__main__":
    main()
