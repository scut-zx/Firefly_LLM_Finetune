# 一个请求中，谁在说话、现在想怎么做

用户发来「同桌说『别催我』，我想学素描」。如果整段只查关键词，同桌的要求就可能让用户的手账进入免打扰。再补一句「别问我的进度」，这次应当抑制主动追问。两种输入都需要保留学素描的意图。类似地，「先问我想不想听建议」中嵌着「不想听建议」，优先匹配后者会把征求同意误读成只听。

[候选路由器](../firefly/intent.py)与[旧实现](../firefly/routing.py)遵守相同返回协议，均可离线运行。无需重新训练生成模型。仅使用当前轮文本，输出包含情境、临时要求、用户是否主动拒绝跟进、本轮是否应当安静，以及决策依据。后两种状态用途不同。一时受挫只影响本轮主动提及，明确拒绝才可能延长免打扰。

## 具体处理

1. `own_text` 先对字符和标点做规范化，屏蔽成对引语，切分短句，处理第三方转述、时间范围和临时撤销。这个函数是阅读辅助，不构成执行授权。写入、改期、删除和发布策略仍须显式确认。
2. `_speech_act` 在短句内部依次识别跟进许可和禁止、先问、给一步、只听。较早匹配的区间用等长空格屏蔽，避免内部否定词重复投票，再按原位置合并。显式许可不能解除已设置的免打扰开关。
3. 剩余主题用来判断情境。当前受挫优先，虚构互动与现实任务分开识别。明确的风格指令不会自动把闲聊变成任务。后续恢复平静、任务完成或意见撤回也会影响判断。
4. 没有强线索时复用 [288 句种子语料](../firefly/scenes.json)及原始字符 TF-IDF 索引，计算加权七近邻。最近邻余弦相似度不足 0.32 则回落到日常。阈值为开发选择，未经过线上校准。把低置信请求归为日常也可能漏掉需要照顾的用户。

## 原 84 条已成为开发集

实现者看过 [原 84 条](../evaluation/companion_cases.json)和旧版失败案例。以下数字**只用于开发回归**，不得作为独立新题的效果结论。旧报告可在[首轮记录](routing-results.md)中复查。

| 同一批输入 | 情境正确 | 当轮要求正确 | 抑制正确 | 三项同时正确 | 漏抑制 / 60 | 误抑制 / 24 |
|---|---:|---:|---:|---:|---:|---:|
| 旧混合路由 | 63 | 68 | 70 | 55 | 6 | 8 |
| 只给旧路由增加当前说话者预处理 | 66 | 69 | 74 | 58 | 6 | 4 |
| 候选完整路由 | 83 | 84 | 84 | 83 | 0 | 0 |

最后一行相对首行修复 29 条，破坏 1 条。退化项为 `ff-029`，用户想过一遍下周演讲大纲，同时要求只听。行动线索没有被识别，近邻相似度偏低，最终选择了日常。上述差值还混合了词典覆盖、时间和主语处理、区间屏蔽、邻居阈值等因素。中间行不能分辨各因子的独立作用。更换测试分布需要重新验证。

在仓库根目录运行 `python -S -m unittest discover -s tests -p test_intent.py -v` 检查[八组自造对照](../tests/test_intent.py)。开发回归可用下列标准库代码复算。

```python
from firefly import intent, routing
from pathlib import Path
import json

rows = json.loads(Path("evaluation/companion_cases.json").read_text(encoding="utf8"))
methods = [routing.parse, lambda s: routing.parse(intent.own_text(s)), intent.parse]
results = []
for fn in methods:
    scores = []
    for row in rows:
        p = fn(row["text"])
        ok = [p[k] == row[k] for k in ("scene", "override", "suppress")]
        scores.append((*ok, all(ok), row["suppress"] and not p["suppress"],
                       not row["suppress"] and p["suppress"]))
    print([sum(column) for column in zip(*scores)])
    results.append([s[3] for s in scores])
pairs = list(zip(results[0], results[2]))
print("fixed", pairs.count((False, True)), "regressed", pairs.count((True, False)))
```

## 仍可能失败的地方

- 分句及指代消解依赖规则。没有标点的长转述、倒装、反讽、混合时间、未覆盖的人名和朋友关系会误判。例如「大家告诉我别催他们」可能被当作用户自己要求免打扰。
- 「假装在河边散步，你先做一个动作」里的动作要求可能被漏掉。无法把规则覆盖视为完整的语义理解。
- 分类评测只证明这三项决策，不能证明最终回复、真实跟进、模型角色感或长期用户偏好。还需要整条应用链路的状态测试与真实模型盲评。
