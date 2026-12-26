# Firefly · 约定手账

[中文使用指南](README_zh.md) · [离线实验台](reports/explorer.html) · [跨会话验收记录](reports/journal_replay.json) · [历史数据复核](docs/data-audit.md)

**When someone changes their mind, what should a character assistant remember?** Firefly keeps commitments separate from role knowledge. A correction can change one kind of conversation after review. The user can change that preference directly or reverse a release, without rewriting the history of completed tasks.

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
python scripts/build_explorer.py
```

The 31-event [acceptance trace](reports/journal_replay.json) is scripted. The [84 synthetic utterances](docs/routing-results.md) test decisions before generation. The [sequential experiment](docs/policy-stream.md) shows that pooling feedback helps with isolated mistakes but adapts slowly to persistent changes. Neither result measures actual user satisfaction or LLM quality. Open the generated HTML locally for the interactive view.

The original Qwen3 character training stack remains available. [Split audit](docs/data-audit.md), [SFT checks](docs/sft-input.md), [preference audit](docs/preferences.md) and [model evaluation checks](docs/eval-integrity.md) describe the data and evidence requirements. The [previous README](https://github.com/scut-zx/Firefly_LLM_Finetune/blob/c4612578d220f165256de094626009a5dcbb0a5c/README.md) and original project notes are historical. The old simulated report cannot substantiate a gain from DPO.

[MIT code license](LICENSE). This is an unofficial fan project. The code license does not grant rights to characters, third-party content, datasets or model weights.
