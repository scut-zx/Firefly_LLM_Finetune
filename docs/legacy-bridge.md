# 旧模型服务如何接入新版

保留 `backend.app` 作为可选的生成服务。新版在本地管理任务和策略，只把生成所需的上下文送给模型。切换模型时，应用仍然控制写入、反馈和撤销。旧接口不会把点赞自动变成训练样本。

## 接入

在已有旧模型服务的前提下，给**新版进程**设置环境变量。示例为 PowerShell。

```powershell
$env:FIREFLY_BASE_URL = "http://127.0.0.1:7860/v1"
$env:FIREFLY_MODEL = "firefly-assistant"
```

未设置 `FIREFLY_BASE_URL` 时，新版默认离线。启用之后，当前输入、相关称呼、任务、历史和角色资料可能发给该服务。不要把含个人信息的输入发送给不可信的端点。移除环境变量并重启新版即可回到离线。

旧服务通过 `POST /v1/chat/completions` 接收非流式请求。新版不传 `session_id`，旧服务不会因此创建聊天数据库或复制历史。此模式可以使用只读数据挂载。调用方仍需传入所需历史，旧服务不会自动拼接数据库记录。旧服务另支持 direct 模式的 SSE，vLLM 模式只支持非流式。

### 选择正确的模型

历史训练脚本写出的 SFT v3 目录与旧后端默认目录不同。旧 Compose 的 LoRA 路径又可能指向 DPO 合并模型。现在 direct 模式按以下顺序判断，路径均取进程环境，服务不会自动读取 `.env`。

1. 显式指定 `FIREFLY_DPO_MERGED_PATH` 时，要求存在 `config.json`，按完整模型加载。
2. 显式指定 `FIREFLY_LORA_PATH` 时，优先识别 `adapter_config.json`。只有 `config.json` 时按完整模型加载，兼容旧 Compose。无有效配置文件则报错。空字符串表示不额外加载 LoRA。
3. 均未指定时，先寻找 `output/Firefly_LoRA_v3`，再寻找 `output/Firefly_LoRA` 中的适配器。找不到时仅加载基础模型。基础目录可用 `FIREFLY_MODEL_PATH` 覆盖，默认 `model/`。

选中配置文件只表示识别了目录类型，不能据此判断权重是否完整或训练是否有效。对照实验要显式锁定各组权重及版本。旧 vLLM 转发仍使用服务端模型别名 `firefly-assistant`。旧 RAG 目录可用 `FIREFLY_RAG_DB_PATH` 覆盖。

## 旧 API 的反馈语义

| 调用 | 约定 |
|---|---|
| `POST /v1/sessions` | 返回新会话的 `id`。需要持久化时才创建。 |
| `POST /v1/chat/completions` | 最后一条消息须为非空的 user。顶层 `id` 为请求标识。传入已有的 `session_id` 后，只将末尾的用户输入和完整回复一起写入，返回整数 `message_id`。无会话时该字段为 null。SSE 在末个正常结束事件中返回该值。 |
| `GET /v1/sessions/{id}/messages` | 按写入顺序查看最近 100 条消息。 |
| `POST /v1/feedback` | 传 `{"message_id":2,"rating":"like"}`，其中 2 必须换成实际的助手消息 ID。支持 like 和 dislike，可加 comment。无对应助手消息时返回 404。 |
| `GET /v1/feedback/stats` | 一条助手消息只按最新一票计入统计。连续重复提交同样的评分和备注不追加记录。改票保留历史。 |
| `DELETE /v1/sessions/{id}` | 级联删除旧库对应消息和评分。生成期间已删除的会话不能被迟到的结果重新创建。 |

旧接口不会对完整请求重试做去重。调用方若在持久化成功、回包丢失后重发同一轮，可能产生两条记录。客户端如需确认，应先检查最近消息。SSE 已输出部分文本后仍可能失败，应等收到正常结束事件后再显示反馈按钮。

旧 API 默认使用 `data/firefly_chat.db`，可在启动旧服务前设置 `FIREFLY_CHAT_DB` 指向独立可写文件。旧 Compose 的 `./data` 是只读挂载，使用旧会话端点时需另配可写目录。聊天库包含明文消息、可能由首条用户消息生成的标题和反馈备注。新版数据库与旧库独立，删除一边不会删除另一边。

## 验证范围

```powershell
python -m unittest discover -s tests -p test_legacy.py -v
```

在 Python 3.9 下以临时 SQLite、FastAPI TestClient 和替代生成器执行。覆盖了新版构造请求到旧端点返回回复、无会话零落库、写入失败回滚、消息真实 ID、改票、删除、流式中断、校验异常、日志脱敏和模型目录选择。缺少旧服务依赖时，API 测试会明确跳过，存储及日志测试仍可运行。

诊断分 `validation_score` 来自旧版启发式校验器。禁用或校验出错时为 null，出错另有告警。旧规则会误伤正常的身份说明等文本，分数不能替代人工盲评。请求日志记录长度等元数据，应用错误日志不打印输入和原始异常文本。其他进程、上游服务、代理和浏览器日志需单独核查。

旧 API 供个人本机使用，默认仅监听回环地址，无多用户认证或权限隔离。不要直接对公网开放。此处没有实测 GPU 权重、vLLM 服务、真实模型的生成质量、吞吐或远程服务的数据保留行为。
