# 流萤 · 约定手账

![使用助手工坊实际生成的晚舟、福尔摩斯、伊丽莎白、爱丽丝、诸葛亮和孙悟空](docs/portrait-gallery.svg)

**只填一个名字，就可以试用一位有自己形象、说话习惯和手账的助手。** 运行 `python -m firefly --offline`，打开[助手工坊](http://localhost:8765/studio)，试试输入「晚舟」或「福尔摩斯」。原创形象和设定在本机生成，确认后才切换。七位已收录角色有可查出处，其他姓名默认按原创处理。

[使用与数据边界](docs/studio.md) · [产品实验](docs/persona-product.md) · [竞品对照](docs/persona-market.md) · [角色卡兼容](docs/persona-open-source.md) · [同名处理](docs/persona-grounding.md) · [角色质量](docs/persona-quality.md)

**[20 位模拟用户的 620 个场景](docs/field-trials.md)** · [打开本机复盘台](http://127.0.0.1:8765/field) · [并发压测](docs/parallel-users.md) · [状态回放](docs/state-properties.md)

试着说“约好明天校对简历，完成后喝茶”，再说“日期改到后天，奖励换成喝咖啡”。遇到无法自动完成的修改，先点「编辑草稿」核对原稿，最后确认才会加入手账。主集从 439/500 提升到 479/500。首次封存组仍为 86/100。另出 120 题，冻结版首次测试通过 77 条，公开后修复再回放通过 92 条。[逐例查看退化和未解决问题](http://127.0.0.1:8765/field#transfer)。

[最新研究与发布决定](docs/research.md) · [长程目标](docs/mission.md) · [公开评测集](docs/benchmark-atlas.md) · [为什么 192 个时点只有 24 对题](docs/inside-192.md)

**研究分支的候选未获准替换线上逻辑。** 在另一组研究用的 120 对语言题上，候选完整命中从 54 对提高到 60 对，100 对跨会话题从 37 对提高到 49 对。但它同时引入了 5 个旧版没有的误追问。读完[事先冻结的判据](docs/preregister.md)后，可以打开[研究台](http://localhost:8765/research#gate)逐条定位。CI 会检查这次候选是否仍被拦下。

本版还修复了按任务名读取奖励时串到其它事项的问题，并新增[长程目标计划](http://localhost:8765/plans)。可先记录第一步，再暂停和修订剩余步骤。新对话里问“计划的下一步”，只读取已确认的进度。规划员和复核员可以接入同一端点的不同模型，默认仅在本地拆解。

一个本地角色助手，面向有长期目标、偶尔受挫、又不希望总被催促的人。这里最重要的区别是“这次听我说”和“以后我受挫时，先听我说”。前一句只管这一轮。后一句可以通过直接设置或多次反馈改变默认方式。

[本机体验](http://localhost:8765/) · [离线实验台](reports/explorer.html) · [验收记录](reports/journal_replay.json) · [原版说明](https://github.com/scut-zx/Firefly_LLM_Finetune/blob/c4612578d220f165256de094626009a5dcbb0a5c/README_zh.md)

## 先跑一次

前一轮手账见[PR #1 的对照与失败分析](docs/harness-results.md)。用户说“今天别催我，明天照常”和“明天别催我，今天照常”时，关键词几乎不变，正确的回访日期却相反。可以在[原实验台](http://localhost:8765/lab)查看旧题与请求耗时。

Windows 可以双击根目录的 **启动手账.cmd**，也可以在项目根目录运行以下命令。Python 3.9 及以上，带 SQLite 即可。无需安装训练依赖，也不会启动 GPU。

```powershell
python -m firefly --offline
```

打开 [http://localhost:8765/](http://localhost:8765/)，关服务按 Ctrl+C。可用 `python -m firefly --offline --port 8770 --db local/demo.sqlite3` 分开演示。浏览器 Cookie 区分手账，换主机名、端口、浏览器或清除 Cookie 会进入另一本手账。旧数据仍可能留在数据库，请在原页面主动清除。

**离线版的回复来自规则和角色资料。** 已有原项目推理服务或其他兼容接口时，按[生成接入](docs/voice.md)配置环境变量，去掉 `--offline` 后重启。聊天界面标明离线、模型或降级。当前交付没有模型权重，未重训 Qwen3，未向外部服务上传聊天记录。

## 三分钟演示

| 做什么 | 看什么 |
|---|---|
| 输入“约好明天练自我介绍，完成后吃蛋糕卷” | 草稿要点“记下约定”才写入。也可直接点“记一笔”。 |
| 改期后问“我们约定了什么？” | 按日期列出前五条有效约定。文字声明已完成不会改动状态。点“完成”再问“说好吃什么？”，读出最近完成且设置了奖励的约定。 |
| 发“今天面试没过，有点难过”，在回复下选“只倾听” | 当前默认先问意愿。一次选择仅产生证据，不会立即改变策略。 |
| 开新对话，发“又失败了，真沮丧”，再次选“只倾听” | 查看候选的历史命中和边界检查。点采纳后再发“收到拒信，我很难过”。 |
| 再问“面试失败了，直接说第一步” | 本轮允许给具体行动。点击“回退上一次调整”，已完成的约定仍然保留。 |
| 明确改主意时，点相处方式右边的铅笔 | 直接调整并清空该情境的旧票。回退只恢复策略，不恢复已清空的票。 |

“免打扰”默认开启。关闭后，仅当用户主动回来打招呼，例如“我回来啦”“早上好”，才可能提起最早到期的一件未完成约定。每天和每段对话分别至多一次，日期以服务器本地时间为准。说“今天别催我”当天跨会话生效，未指定日期的已识别拒绝在本段对话内有效。没有后台定时通知。改期、完成和取消通过具体卡片操作。

可以直接指定免打扰日期，在右侧核对、移除。压缩日期和间接转述容易误判，请以界面列出的日期为准。用户可以在“偏好 v… · 说明”里切换最近 8 票、最近 3 票或实验性的变化检测。切换只重算候选，采纳仍需确认。[八种模拟条件](docs/drift.md)里，变化检测没有胜过固定三票，默认保留八票。

## 哪一部分会随反馈改变

1. [分句路由](firefly/intent.py)结合说话者、时间、局部否定和临时指令判断情境，在弱信号下复用[首版](firefly/routing.py)的 288 条中文合成句和字符 TF-IDF 近邻。明确的当轮要求优先。分类可能出错。
2. [约定状态机](firefly/journal.py)处理草稿、确认、改期、取消、完成和奖励。用户状态与角色知识分开。模型没有写权限。只有一般对话轮进入后续生成上下文，已识别的手账查询、草稿和自动问候留在本地。
3. [反馈学习](firefly/learning.py)按手账和情境收集明确投票。同一情境在一段对话里只保留最后一票，最多看最近八段有票的对话。候选至少获得两个会话、四分之三支持，旧决策回放须改善。再枚举 3 情境 × 4 当轮要求 × 2 抑制状态 × 2 免打扰状态，检查其它情境、明示要求和跟进权限未被破坏。用户确认后发布，可回退最近 20 次调整。回放重复使用候选生成依据，只用于一致性检查。
4. [生成层](firefly/voice.py)复用旧知识卡和角色校验器。网络出错、回复不合格时降级。选择规则可能误伤角色表达，真实回复是否尊重意图仍要盲评。
5. [存储](firefly/store.py)以 SQLite 保存每本手账的快照和不含对话原文的操作摘要。生成前后核对版本，并发过期写入返回 409。开启新会话会清除上次消息和未确认草稿，保留约定、称呼和偏好。最近 100 条消息可见。清空手账会重置状态并删除其审计摘要，不提供磁盘取证级擦除。

这是**用户确认的行为策略更新**，学习范围只有三个场景的默认陪伴方式。没有自动写代码、后台修改提示词、在线强化学习或自动训练私人数据。

## PR #1 的数据怎么解读

| 问题 | 当前证据 | 不能推断什么 |
|---|---|---|
| 改期、拒绝、奖励、回退能否一起工作 | [31 个事件、17 项脚本验收](reports/journal_replay.json) | 功能通过率不能代替真实用户完成率 |
| 路由听懂了吗 | [64 对新题](reports/pairs.json)两侧全对从 16 到 31，旧 84 条已用于开发 | 漏抑制从 14/64 升至 17/64 |
| 状态会影响未来吗 | [独立跨日验收](reports/acceptance.json)八次探针全对从 6/24 到 17/24 | 仍有 19/59 个应安静的时点误追问 |
| 重发会多次调用模型吗 | [本机 HTTP 测量](docs/transport.md)12 轮八并发重试，替身调用 96 → 12 | 独立用户的写入更慢。租约过期不能承诺第三方仅计费一次 |
| 为什么不直接跟随最后一次反馈 | [时序实验](docs/policy-stream.md)中，零散误按有利于累计投票，连续误按和偏好突变则更差 | 理想的用户确认行为是假设。没有证明自动建议比直接设置好 |
| 原模型结果可靠程度 | [数据切分](docs/data-audit.md)、[偏好审计](docs/preferences.md)、[评估入口](docs/eval-integrity.md) | 原模拟报告无法支持真实模型准确率、人工胜率或在线 RL 成效 |

```powershell
python -m unittest discover -s tests
python -m evaluation.journal_replay
python -m evaluation.run_companion
python -m evaluation.policy_stream
python -m evaluation.pairs
python -m evaluation.return_replay
node --test tests/transport.test.cjs
python scripts/build_explorer.py
python scripts/build_research.py
python scripts/audit_splits.py
python scripts/audit_preferences.py --output tmp/preferences.json
```

没有旧 FastAPI 依赖时，相关联调测试会明确跳过。旧模型服务按[接入说明](docs/legacy-bridge.md)使用。历史 SFT 入口已增加[无模型数据预检](docs/sft-input.md)，部分 V3 数据需要另取原提交的 Git LFS 对象。历史偏好优化脚本仍保留，数据工具不会自动阻止旧 DPO 训练。旧 README 和项目复盘只作历史参考。

## 使用边界

这是本机单人原型，数据库默认位于 `local/journal.sqlite3`，未加密，不提供账号鉴权、跨设备同步或公网服务。在同一浏览器使用同一站点即共用一份手账。端点一经配置，部分输入、昵称、角色资料和最近对话可能发送到该端点。请勿输入第三方隐私或工作机密。

[MIT](LICENSE) 适用于项目代码。研究用[重排参数包](reports/reranker_weights.json)基于 Amazon Science 发布的 [PrefEval](https://github.com/amazon-science/PrefEval) 经过筛选、特征抽取与成对训练得到，单独标注为 [CC BY-NC 4.0](https://github.com/amazon-science/PrefEval/blob/50795054b5ff5f418d2b768a331d71e480f93331/LICENSE)，仅作非商业研究用途，未默认启用。原始基准数据与编码器权重不入库。项目为非官方同人研究，角色、第三方语料、模型和素材的使用范围需分别核对。
