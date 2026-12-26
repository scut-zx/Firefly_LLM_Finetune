# 助手工坊如何和开源角色卡互通

在[助手工坊](http://localhost:8765/studio)输入「晚舟」，生成并采用后，可以分别点「导出角色卡 JSON」和「保存头像 SVG」。**JSON 分享人设和示例，SVG 分享画像。两份文件都不能恢复手账。** 在背景、习惯或开场白里自己写入的个人信息会跟着卡片走，分享前请检查这些文字。

## 为什么选这条路径

| 需求 | 可复核的上游实现或说明 | 工坊的选择 |
|---|---|---|
| 只给一个名字，得到完整角色 | [Character Factory](https://github.com/thijsi123/character-factory)（AGPL-3.0）介绍了用语言模型生成简介、性格、问候，再用扩散模型生成头像的流程。README 把示例图片标为 V1 | 借鉴拆分步骤。[本地别名表](../firefly/identity.py)命中才引用对应资料。未命中或选「同名原创」时，[按名字和版本创作](../firefly/persona.py)，无需下载模型或查询同名真人 |
| 修改角色而不必重写整张卡 | [SillyTavern 编辑入口](https://github.com/SillyTavern/SillyTavern/blob/release/public/script.js) 的 `createOrEditCharacter` 检查姓名。[角色设计说明](https://docs.sillytavern.app/usage/core-concepts/characterdesign/)解释了开场白、常驻设定和可能被挤出上下文的对话示例 | 可单独编辑简介、背景、语气、开场和习惯。习惯和价值观写进核心描述。示例演示怎样倾听、问意愿、给一步建议 |
| 头像与设定相符 | [SillyTavern 图像生成扩展](https://github.com/SillyTavern/SillyTavern/blob/release/public/scripts/extensions/stable-diffusion/index.js) 区分 `CHARACTER` 和 `FACE` 等模式，分别组织人物及肖像外观描述 | [本地绘图程序](../firefly/ui/portrait.js)读取角色类型、配色、种子及预置身份。例如「晚舟」是潮汐向导，卡里写了罗盘，画像也使用相应图案。修改文字不会自动重画 |
| 给别的前端使用 | [SillyTavern 的 JSON 导入](https://github.com/SillyTavern/SillyTavern/blob/release/src/endpoints/characters.js)有 `importFromJson` 分支。[卡片校验器](https://github.com/SillyTavern/SillyTavern/blob/release/src/validator/TavernCardValidator.js)单独检查版本及必填项 | [工坊导出](../firefly/ui/studio.js)按已保存的角色 ID 获取 V2 JSON。对方可以按字段读取，无法由种子自动还原工坊的 SVG 绘图程序 |
| 需要把头像和卡合成一个文件 | [RolePlaya Character Card Maker](https://github.com/RolePlayadotcom/character-card-maker)（MIT）说明了 V2 / V3 JSON 编辑与双版本 PNG 导出。[SillyTavern 的 PNG 解析器](https://github.com/SillyTavern/SillyTavern/blob/release/src/character-card-parser.js)展示实际读取顺序 | 单独下载 SVG 方便检查。便携 PNG 是后续选项，当前无需将角色或头像提交到外部编辑器 |
| 角色知识变多后按需检索 | [SillyTavern World Info](https://docs.sillytavern.app/usage/core-concepts/worldinfo/)按关键词触发条目。[扫描函数](https://github.com/SillyTavern/SillyTavern/blob/release/public/scripts/world-info.js) `checkWorldInfo` 按上下文比例和上限分配预算 | 当前先查活动角色的字段和示例。以后扩展世界书时，只检索该角色可分享的背景资料，避免把私人信息嵌进卡片 |

本表的生成器与编辑器功能依据其项目说明，未安装或运行这些工具。SillyTavern 的导入、校验、PNG 读取和世界书处理另核对了 `release` 分支源码，该分支会变化。其 [package.json](https://github.com/SillyTavern/SillyTavern/blob/release/package.json) 标注 AGPL-3.0。本仓库沿用 [MIT](../LICENSE)，这里独立实现文件格式，没有引入这些第三方程序作为依赖。若后续引入代码，先核对具体版本的许可与声明要求。角色原作、译文、图像和模型权重需要分别核对授权范围。

## V2 导出字段

按 [Character Card V2 规范](https://github.com/malfoyslastname/character-card-spec-v2/blob/main/spec_v2.md#new-fields)生成 UTF-8 JSON。顶层只有 `spec`、`spec_version` 和 `data`，前两项分别是字符串 `"chara_card_v2"` 与 `"2.0"`。下面列出 [export_v2](../firefly/persona.py) 写入 `data` 的 14 个必填字段。

| 字段 | 类型 | 工坊写入什么 |
|---|---|---|
| `name` | 字符串 | 角色的显示名 |
| `description` | 字符串 | 依次用换行连接 `tagline`、`background`、`habit`、`values` |
| `personality`、`scenario` | 字符串 | 前者取 `style`，后者说明在手账里以第一人称聊天，不预设共同经历 |
| `first_mes`、`mes_example` | 字符串 | 前者取 `greeting`。后者拼接卡片预写的示例，每段以 `<START>` 开头，接 `{{user}}:` 和 `{{char}}:` 两行，不拼接真人聊天 |
| `creator_notes` | 字符串 | 原创或资料来源说明，有改写时标明出处只对应原设定。供读者查看，不作为系统指令 |
| `system_prompt`、`post_history_instructions` | 字符串 | 两项均为 `""`，沿用目标客户端的设置 |
| `alternate_greetings`、`tags` | 字符串数组 | 前者为 `[]`，后者记录来源类别和角色类型 |
| `creator`、`character_version` | 字符串 | `Firefly · 约定手账` 与 `"1.0"`。后者是内容版本，和格式版本分开 |
| `extensions` | 对象 | `firefly` 下仅放 `kind`、`variant`、`seed`、`palette`、`archetype`、`customized`、`sources`。来源条目只取标题和 URL |

### 为什么不导出记忆

举例说，「晚舟负责给港口画退潮地图」可以共享。「我周五在某公司面试」属于这位用户和这位助手的手账。[工作区](../firefly/studio.py)按助手 ID 切换状态，导出时只把目标卡片传给转换函数。聊天、称呼、备忘、反馈、约定、计划和免打扰日期都没有导出字段。删除助手会删除对应的手账，即使之前已导出 JSON，这些记录也无法从卡片中找回。

V2 的可选 `character_book` 当前省略。SillyTavern 导出角色时会嵌入绑定的主世界书，所以不能把它当成私人存储。若后续加入可公开的长背景，可以把下面这个对象放到 `data.character_book`，关键词命中时再插入一条完整事实。数值只是试验起点，实际效果取决于客户端。

```json
{
  "scan_depth": 3,
  "token_budget": 160,
  "recursive_scanning": false,
  "extensions": {},
  "entries": [{
    "keys": ["退潮地图", "港口"],
    "content": "晚舟给港口画退潮地图，用动物的轮廓标记礁石。",
    "enabled": true,
    "insertion_order": 10,
    "extensions": {}
  }]
}
```

## 兼容性验证

在仓库根目录运行以下命令。第一条执行[生成和导出单测](../tests/test_persona.py)，第二条只在终端打印一张原创卡，可直接检查中文换行、空字符串、示例和来源。

```powershell
python -B -m unittest discover -s tests -p test_persona.py
python -B -c "import json; from firefly.persona import generate, export_v2; print(json.dumps(export_v2(generate('晚舟')), ensure_ascii=False, indent=2))"
```

本轮另做了 80 组内存导出检查。7 个预置名加「晚舟」、Luna、José，每个测试版本 0 和 1、默认和同名原创、编辑习惯前后。逐组核对 JSON 往返后的字段集合、类型、示例数量、开场和扩展字段，并确认手账里专设的备忘、聊天和昵称标记都没有进入导出。这些组合包含重复内容，不能据此推断生成了 80 位不同角色。尚未实测第三方客户端导入。

后续做端到端验证时，用虚构资料从工坊导出，记录接收端版本。检查中文姓名、开场和示例分段，再次导出后对比核心字段和 `extensions.firefly`。若客户端补入兼容字段或升级格式，应按字段语义比较。头像需要另行设置，手账应保持不可见。

## 后续支持 V3 或导入时

- [V3 规范](https://github.com/kwaroran/character-card-spec-v3/blob/main/SPEC_V3.md)要求 `spec="chara_card_v3"`、`spec_version="3.0"`，并增加必填的 `data.group_only_greetings`。单人角色可以填空数组。若带世界书，还要按 V3 检查条目的 `use_regex` 等字段。仅改版本号会遗漏这些要求。
- PNG 先渲染头像，再把 UTF-8 JSON 转为 Base64 放进 PNG 的 `tEXt` 块。V2 用 `chara`，V3 用 `ccv3`，双版本时分别序列化。SillyTavern 优先读取 `ccv3`。Base64 可逆，图和卡都要按公开文件检查。
- 导入外部卡片时，把指令、宏、链接、扩展和素材都视为外部输入。校验文件类型、大小、解压后体积及字段长度，默认不抓取外链，不执行宏或将卡内文本提升为系统指令。若提供无损编辑，应按规范保留未知扩展并在分享前提示，另设仅导出公开字段的选项。参见 OWASP 的[文件上传建议](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html)与[提示注入防护](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html)。
- 角色卡互通只覆盖静态资料。启用外部通用模型后，[自建角色的生成请求](../firefly/persona_chat.py)会包含角色资料、口吻示例和本轮用户输入。只想在本机使用时，以 `python -m firefly --offline` 启动。
