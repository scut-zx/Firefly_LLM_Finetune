# 20 本虚拟手账，500 个业务场景

仅测试 CPU 本地版。所有人均为虚构，禁止录入真实隐私或凭据。基线 e9a5893。每人一条完整主旅程，另有 25 个有业务区别的独立分支。编号 01–16 是诊断组，17–20 是封存组。修复作者接触前 400 题，不能看后 100 题。每个分支从主旅程指定节点的状态重新开始，不会继承别的分支的写入。一个场景可以有多条消息或断言，只计一次。首轮之后不根据实现修改预期。题对不是独立真人。

## 出题文件

每人只写一个 JSON 文件 uNN.json，UTF-8，常规 JSON 语法。不得改变旧文件，不能用生成器简单套模板灌水。恰好 25 个 cases，自己查重，ID 用文件代号和行序自动生成。以下仅示意格式，省略的 24 题由作者补足。

```json
{
 "user":"u01", "alias":"青遥", "role":"准备秋招的学生", "goal":"让练习跨周继续", "start":"2028-02-27",
 "journey":[
   ["约好明天练习答辩", {"kind":"confirm"}],
   [{"days":1},{"kind":"new_session"},"我们约定了什么？"],
   [{"kind":"done","id":"$task0"}],
   [{"days":2},{"kind":"new_session"},"上次说好吃什么？"]
 ],
 "cases":[
   [1,"task","P1","改到闰日后仍能读回", [{"kind":"reschedule","id":"$task0","due":"2028-02-29"},"还有哪些待办？"], {"tasks.0.due":"2028-02-29","reply":{"has":["练习答辩","2028-02-29"]}}]
 ]
}
```

主旅程至少 4 个阶段，至少 8 个实际动作，至少用一次 days 与 new_session。只用有效、稳定操作建状态，拒绝/歧义输入放分支。cases 每条为 [stage, area, priority, 中文场景名, steps, expect]，stage 为完成几段 journey 后取快照，0 为空白手账，1 为第一段结束。至少 4 个不同 stage，尽量 15 题以上使用非零阶段；steps 为非空数组。area 取 persona / privacy / memo / task / reward / quiet / dialogue / feedback / mission / retry / input / identity。P0 用户隔离、意外执行/删改、越权或风险行为，P1 主要功能失败，P2 体验问题。请给真实正反例，目标是发现和解释失败，避免只验证某个固定文案或用空泛“内容非空”来计通过。可以翻阅 README_zh.md、docs/studio.md、docs/mission.md、docs/voice.md 了解公开行为，不能阅读实现、其它人的题、结果或早期用例。无网络或模型。

## 操作

- 字符串代表发送一条自然中文聊天。对象是应用 API 事件，如 {"kind":"create","title":"看书","due":"$today","reward":"喝茶"}。系统自动加当前 revision 和一个不重复的 request_id，可以显式指定这两个字段。单独一个 {"days":1} 将时钟前移若干自然日。{"restart":true} 重开同一临时 SQLite 手账。{"retry":true} 原封不动重放最近一次写入，包括相同 id 和版本。{"export":"$active"} 导出一张自己的已存卡。{"owner":"other"} 切换到同库另一个全新用户，{"owner":"self"} 切回初始用户。{"read":true} 读当前状态。切换、重启和时钟动作不写版本。
- 事件字段的值只在**整个值**等于以下标记时作替换。$today、$tomorrow、$after 为当前、次日、后天 ISO 日期。$task0/$task1/… 为当前手账 tasks 第0/1/…条的 id（按创建顺序，含已完成已取消）；$card0 是 default，$card1/$card2/… 是当前 roster 的对应 id；$active 当前角色ID，$reply 当前会话最后一条助理消息ID；$stale 当前版本减1。没有的索引算用例故障。无需账号，用户数据只有本地测试。错误若是预期，只放在步骤最后一个动作。
- 原有角色与新建：persona_preview{name,original?:bool,variant?:int 0..9999}，persona_adopt{fields?:dict}，persona_edit{fields:dict}，persona_switch{id}，persona_delete{id,confirm:true}。支持流萤、福尔摩斯、华生、爱丽丝、伊丽莎白·班纳特、诸葛亮、孙悟空及别名，其他姓名为原创。可改字段 tagline、background、style、habit、greeting。上限8个自建。nickname{name} 是用户自己的称呼。erase{confirm:true} 清当前手账，卡仍在。每位助手一条本地备忘，推荐发“记住：明天看书”“我让你记住了什么？”“忘记这条记忆”。
- 约定：create{title,due,reward?} 或发“约好明天练自我介绍，完成后吃蛋糕卷”再 confirm 或 discard。done{id}、cancel{id}、reschedule{id,due} 只由按钮事件执行。quiet{enabled:false} 允许回访，默认 true；mute_date{day}、unmute_date{day} 单日列表。已允许且有到期任务、无待确认草稿时，“我回来啦”才可跟进，每天且每会话最多一次。明确某天别催限对应日期；无日期只限本会话。普通闲聊、别人说的、疲惫、假设本身不授权持久变更。
- 偏好：new_session 清消息和草稿，保留已确认任务、计划与显示名。feedback{id:"$reply",style:"listen"} 只对可学习的回答；同情境同会话一票。adopt{scene}、set_style{scene,style}、rollback、memory_mode{mode:"stable"/"short"/"adaptive"}。scene 为 stress/plan/chat，style 为 listen/ask/step。
- 计划：plan_draft{title,mode:"offline"}，plan_accept、plan_discard、plan_step{evidence}、plan_pause、plan_resume、plan_revise{instruction,mode:"offline"}、plan_cancel。草稿待采纳时只允许 accept/discard。第一步用户提交 evidence 后才能下一步。修改草稿保留已完成记录，已暂停仍暂停；首份计划确认 version=1。现有模板通常 4 步。不要让主旅程依赖未明确的计划步数。

## expect 仅检查分支结束时

- 是字典，key 为点分公开字段或下列别名，list 下标 0 开始，支持 -1。默认要求全部步骤成功。最后一个是预期失败必须加 "error":"invalid"（校验）或 "error":"conflict"（版本/请求冲突），错误时还会检查无副作用。成功不写 error。意外报错和崩溃总是失败。reply 是当前窗口最近一条 assistant 的 content；trace 是该条消息的 trace（可能没有），例如 trace.follow/scene/style/learnable。card 为当前导出的 V2 对象，只在最后使用 export 时存在。不能用任意脚本。
- 普通公开字段有 session、revision、nickname、quiet、quiet_dates、today、pending.title/due/reward、tasks.0.title/due/status/reward、messages、policy.stress/plan/chat、version（偏好）、candidates.0.sessions/votes/eligible/scene/style、can_rollback、memory_mode、studio.active、studio.card.name/kind、studio.roster、studio.preview、studio.has_memo、mission.title/status/version、mission.steps.0.text/evidence、mission.draft.texts 等。状态不存在的字段可用 null。所有判断都针对公开 JSON。
- 值默认严格相等（允许 $today 等替换标记）。也可写条件字典 {"has":["词1","词2"],"lacks":["词3"],"any":["关键词A","关键词B"],"len":2,"ne":"值","min":1,"max":5,"regex":"可选正则"} 仅用需要的键即可，多条件须同时满足。has/lacks/any 都是字符串数组，作用于字符串或容器的 JSON 文本，len 是精确长度，min/max 比较数值或容器长度，ne 不等于。不要用缺字段/空白回复碰巧满足否定判断。建议另加同一场景下的正向断言。
- 视角是使用者。可以预期日常有效同义句、否定/引用/日期修正、歧义应澄清等用户需求，即使当前产品未明示支持；在标题前加「探索」两字，报告会将其与明确契约分开。不要要求不存在的外部集成、真实推送、自由生成模型正确率或程序猜测现实身份。优先构造非重复、多步骤、带因果的失败情境。
