# Firefly · 约定手账

![Six portraits rendered from name-only cards](docs/portrait-gallery.svg)

**[Create a companion from a name](docs/studio.md)** · [Open the local studio](http://localhost:8765/studio) · [Product study](docs/persona-product.md) · [Quality checks and failure cases](docs/persona-quality.md)

Enter one name to preview a portrait, character background, speaking style, greeting and dialogue examples. The default path is local and deterministic. Seven curated identities include source links. Other names create original fictional assistants. A user can choose a namesake, edit the draft or explicitly send an original seed to a configured generic model. Each saved companion has a separate journal, plan, memo and feedback history. Export a Character Card V2 JSON and SVG separately.

**[20 simulated users and 620 scenarios](docs/field-trials.md)** · [Open the local case viewer](http://127.0.0.1:8765/field) · [20 concurrent clients](docs/parallel-users.md) · [State model](docs/state-properties.md)

The main regression set improved from 439 to 479 passes out of 500. The first fixes made no difference on the original 100 held-out cases. On 120 additional targeted cases, the frozen build passed 77 against 46 on the original version. After inspecting the failures, the team reproduced 92 passes. CI replays the exact outcomes, including 49 unmet expectations across the two sets.

[Research review](docs/research.md) · [评测研究台](reports/research.html) · [长程目标与规划复核](docs/mission.md) · [公开基准选型](docs/benchmark-atlas.md)

The research follow-up to [PR #1](https://github.com/scut-zx/Firefly_LLM_Finetune/pull/1) keeps the experimental challenger out of the live conversation path. It improved strict pair accuracy on new Chinese examples but introduced five unwanted follow-ups and failed the predeclared promotion check. CI also verifies that this rejection is reproducible.

Start the app below. Open [the research lab](http://localhost:8765/research) to inspect the 192 observations, 13 release checks, public memory retrieval, six generations of bounded self-improvement, and planner/reviewer fault injection. [Resumable plans](http://localhost:8765/plans) retain evidence across sessions and revisions. Model use is optional and requires configuration.

Research-only model artifacts include [eight learned weights](reports/reranker_weights.json) trained on a filtered [PrefEval](https://github.com/amazon-science/PrefEval) split under [CC BY-NC 4.0](https://github.com/amazon-science/PrefEval/blob/50795054b5ff5f418d2b768a331d71e480f93331/LICENSE). The code license does not extend to this parameter bundle. Raw benchmark data and encoder weights are not included. See [training and evaluation details](docs/reranker.md).

[中文使用指南](README_zh.md) · [Harness 评测与失败分析](docs/harness-results.md) · [离线实验台](reports/explorer.html) · [历史数据复核](docs/data-audit.md)

**When someone changes their mind, what should a character assistant remember?** Firefly keeps commitments separate from role knowledge. A correction can change one kind of conversation after review. The user can change that preference directly or reverse a release, without rewriting the history of completed tasks.

“今天别催我，明天照常” and “明天别催我，今天照常” share almost every word. The assistant needs to change its behavior on opposite days. The local runtime resolves who is speaking and when a request applies, checks permission, records the change and exposes the evidence to the user.

| Offline comparison | First journal | Current | Important limitation |
|---|---:|---:|---|
| Both sides correct on 64 synthetic [intent pairs](reports/pairs.json) | 16 | 31 | 20 repaired, 5 regressed. Missed suppression rose from 14 to 17 of 64. |
| All eight return probes correct on 24 separate [calendar pairs](reports/acceptance.json) | 6 | 17 | 19 of 59 expected quiet probes still showed the task. Follow-ups default to off. |
| Render calls for 12 eight-client [retry bursts](docs/transport.md) | 96 | 12 | Two paths of the same server, fixed 40 ms stub. Concurrent independent journals pay extra write costs. |

The table above describes [the previous comparison](docs/harness-results.md). The [feedback study](docs/drift.md) compares latest vote, three votes, eight votes and change-point detection. The detector did not beat the short window in any of eight simulated conditions. Both alternatives are opt-in.

## Try the local demo

Python 3.9+ with SQLite. No package install, network, model weights or GPU required for the offline path.

```sh
python -m firefly --offline
```

Open [the journal](http://localhost:8765/). Use the same host and browser on the next visit. The offline answers are templates with retrieval from the project's original character card. To use an existing model endpoint, see [generation options](docs/voice.md) and [the original FastAPI bridge](docs/legacy-bridge.md). The journal is a local single-person application. It does not send notifications, execute shell commands or retrain weights.

- Send `约好明天练自我介绍，完成后吃蛋糕卷`. Inspect the draft and confirm it. Marking the commitment done unlocks the celebration.
- Send `今天面试没过，有点难过`. Choose `只倾听` under the answer. Open a new conversation, send `又失败了，真沮丧` and select the same preference. Inspect the proposal, then accept or leave it pending.
- Ask for a first step explicitly. That request takes priority for the current turn. Roll back the previous change and verify that the completed commitment remains.

## Reproduce the evidence

```sh
python -m unittest discover -s tests
python -m evaluation.journal_replay
python -m evaluation.run_companion
python -m evaluation.policy_stream
python -m evaluation.pairs
python -m evaluation.return_replay --output tmp/acceptance.json
node --test tests/transport.test.cjs
python scripts/build_explorer.py
python scripts/build_research.py
```

Add `--verify-baseline` to the return replay to re-run the old journal from the full Git history. The 31-event [acceptance trace](reports/journal_replay.json) is scripted. The [84 original utterances](docs/routing-results.md) are now development data. These checks do not measure actual user satisfaction or LLM quality. Open [the lab](http://localhost:8765/lab) or the generated HTML locally to inspect individual successes and failures.

The original Qwen3 character training stack remains available. [Split audit](docs/data-audit.md), [SFT checks](docs/sft-input.md), [preference audit](docs/preferences.md) and [model evaluation checks](docs/eval-integrity.md) describe the data and evidence requirements. The [previous README](https://github.com/scut-zx/Firefly_LLM_Finetune/blob/c4612578d220f165256de094626009a5dcbb0a5c/README.md) and original project notes are historical. The old simulated report cannot substantiate a gain from DPO.

[MIT code license](LICENSE). This is an unofficial fan project. The code license does not grant rights to characters, third-party content, datasets or model weights.
