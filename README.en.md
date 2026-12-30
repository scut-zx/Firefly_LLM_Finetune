# Firefly Journal

Firefly is a Chinese-language companion that runs offline in your browser with a local Python server. Give a companion a name, make a plan together, and pick it up in another conversation.

[中文](README.md) · [User guide (Chinese)](README_zh.md) · [Project notes](docs/README.md) · [Changelog](CHANGELOG.md) · [Report an issue](https://github.com/scut-zx/Firefly_LLM_Finetune/issues/new/choose)

Type **晚舟** (Wanzhou) in the studio. The first draft is a tide guide who draws cats on nautical charts. You can change the greeting, try a different design, or save the companion with a journal of her own.

![Wanzhou's portrait, opening line, speech style and small habit in the studio preview](docs/screenshots/studio.png)

## Change the date, keep the cake

On September 7, I tell Wanzhou I'll practise my interview introduction tomorrow and celebrate with a slice of cake. Then I remember I'm busy tomorrow. “I got the date wrong. Make it the day after tomorrow. Keep the rest.”

The draft moves to September 9. I confirm it once. When I ask about both days, the 8th is clear and the 9th has just one task.

![The conversation on the left revises and checks the date. The journal on the right shows a single commitment with the original reward.](docs/screenshots/journal.png)

Two days later, I mark it complete and open a fresh conversation. “What did we say we'd eat?” The answer comes from the completed entry in Wanzhou's journal.

<img src="docs/screenshots/recall.png" width="620" alt="Wanzhou remembers a cake roll for finishing the interview practice.">

## When I'd like someone to listen

“Just listen for now” applies to this turn. After I choose **只倾听** (listen) in two separate conversations about setbacks, Firefly suggests listening first next time. I can review the two votes, accept the change or roll it back later.

<img src="docs/screenshots/preference.png" width="440" alt="A proposed change from asking first to listening, with both votes and the confirmation button.">

## Ten minutes at a time

I've already chosen a case for a five-minute project talk. I ask for two short sessions to rehearse and review it. My notes from the first step stay put while I check the proposed changes.

![The plan keeps the completed step and its evidence, then suggests two ten-minute sessions.](docs/screenshots/plan.png)

## Try it locally

The [screenshots](docs/screenshots.md) show the Chinese interface and offline responses. Use Python 3.9+ with SQLite. The offline app uses local rules, templates and character data. It needs no model downloads or third-party packages.

```sh
git clone https://github.com/scut-zx/Firefly_LLM_Finetune.git
cd Firefly_LLM_Finetune
python -m firefly --offline
```

Open the [journal](http://127.0.0.1:8765/) or the [studio](http://127.0.0.1:8765/studio). Try pasting `约好明天练自我介绍，完成后吃蛋糕卷`, then `刚才日期说错了，是后天，其他不变。`. Confirm with **记下约定**. For complex changes use **编辑草稿** to review the details.

- Follow-ups are off by default. When enabled they can appear on a return greeting. There are no background notifications.
- Use the same browser, hostname and port to return. A cookie selects your journal in the unencrypted local database at `local/journal.sqlite3`. Run it on your own machine.
- The default Firefly character can use the [original inference service](docs/legacy-bridge.md). Custom companions need a [general-purpose endpoint](docs/voice.md) and an explicit model name. Restart without `--offline` to enable it. Selected conversation and character context may go to that service.

## Under the hood

This project started with [character fine-tuning](https://github.com/scut-zx/Firefly_LLM_Finetune/tree/c4612578d220f165256de094626009a5dcbb0a5c). Today the journal handles commitments, a separate policy proposes preferences, and the user controls changes. The [simulation report](docs/field-trials.md) keeps the failures, including edits that change several fields at once. [Contributions](CONTRIBUTING.md) are welcome.

[MIT](LICENSE) covers the code. This is an unofficial fan project. Characters, datasets and models have their own terms. The optional [PrefEval research weights](docs/reranker.md) are licensed separately under [CC BY-NC 4.0](https://github.com/amazon-science/PrefEval/blob/50795054b5ff5f418d2b768a331d71e480f93331/LICENSE). The journal does not load them.
