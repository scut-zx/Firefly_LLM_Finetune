# 流萤开发笔记

[首页](../README.md) · [使用指南](../README_zh.md) · [贡献说明](../CONTRIBUTING.md) · [截图复现](screenshots.md)

## 从一个改期请求读代码

发送“约好明天练自我介绍，完成后吃蛋糕卷”，再发“日期改成后天”。这个例子只需要看四处代码。

1. [浏览器](../firefly/ui/transport.js) 给每次操作分配请求编号，携带页面看到的版本。网络重试沿用同一编号。
2. [HTTP 服务](../firefly/__main__.py) 校验本机请求，用 Cookie 找到对应手账。[存储层](../firefly/store.py) 读取快照并核对版本。
3. [手账](../firefly/journal.py) 解析约定草稿，[改期逻辑](../firefly/draft_dates.py) 更新草稿的日期。第二次发消息后，草稿已经保存，已确认的任务列表仍为空。
4. 点「记下约定」会提交新的确认事件。存储层再次核对版本，提交任务和请求回执。如果另一个标签页已经改过手账，旧版写入会得到 409。[重试细节](idempotency.md) · [对应测试](../tests/test_draft_edits.py)

## 产品与实验分开看

| 想了解什么 | 产品实现 | 实验或已知问题 |
| --- | --- | --- |
| 同名助手怎么区分 | [角色工坊](studio.md) · [角色卡导出](persona-open-source.md) | [姓名与身份](persona-grounding.md) · [样式碰撞](persona-quality.md) |
| 用户说今天别催怎么办 | [分句与否定](intent.md) · [日期范围](field-date.md) | [跨日误判](harness-results.md) · [成对评测](frozen-pairs.md) |
| 反馈怎样变成下次的默认回复 | [投票与回退](../firefly/learning.py) · [生成接口](voice.md) | [反馈突变](drift.md) · [策略搜索](recursive-memory.md) |
| 目标中途改了怎么办 | [计划与确认](mission.md) · [约定奖励](field-rewards.md) | [计划修订](field-mission.md) · [规划复核](mission-bench.md) |
| 能否换掉当前策略 | [预先约定的判据](preregister.md) | [候选被拦下的原因](research.md) · [逐项结果](../reports/release.json) |

## 复现一次失败

[20 本模拟手账](field-trials.md)里有 500 条原始场景和另外 120 条针对性测试。新题第一次打开时通过 77 条，看到题目后修复再跑，通过 92 条。两者回答的问题不同。

启动手账后打开[退化案例 t05-03](http://127.0.0.1:8765/field#t05-03)。一次日期过滤改动让助手听不懂“到期的待办”，查询变成了闲聊。页面能看到四个版本分别怎么答。另见[未满足的预期](transfer-triage.md)、[并发写入](parallel-users.md)和[状态模型回放](state-properties.md)。

## 原来的微调代码在哪里

- [训练脚本](../scripts/) · [配置](../configs/) · [SFT 输入预检](sft-input.md) · [原推理服务接入](legacy-bridge.md)
- [训练数据切分](data-audit.md) · [偏好数据审计](preferences.md) · [模型评测口径](eval-integrity.md)
- [LongMemEval 检索](public-memory.md) · [PrefEval 偏好应用](public-prefeval.md) · [重排器和参数许可](reranker.md)

[早期项目复盘](archive/PROJECT_RETROSPECTIVE.md)保留了当时的实现思路和估计值。引用实验结果前，请先核对数据和评测口径。
