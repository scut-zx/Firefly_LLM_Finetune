# 流萤训练数据复核与重切分

旧版测试集存在同题异答。按完整问答去重，69 条测试题与训练集的重复数是 **0**。只看用户提问，同一批测试题却有 **26 条**在训练集中原样出现过。增强脚本给同一提问加了不同的回答开场白，完整问答去重漏过了这些变体。

以下结果取自原仓库 [c4612578](https://github.com/scut-zx/Firefly_LLM_Finetune/tree/c4612578d220f165256de094626009a5dcbb0a5c) 的实际文件。只用 CPU 读取数据和执行规则，未训练模型。可核对[机器可读报告](../reports/splits.json)、[切分脚本](../scripts/audit_splits.py)和[单元测试](../tests/test_splits.py)。

新版已修复[训练输入预检](sft-input.md)和[评估入口](eval-integrity.md)，并修正原训练历史 JSON 的语法。文中的旧加载器及指标问题均指向原提交。

## 复现

在项目根目录使用 Python 3.9 或更新版本，无须安装训练依赖。默认离线审计 v2，打印到终端，不落盘。

```sh
python scripts/audit_splits.py
python -m unittest discover -s tests -p test_splits.py -v
```

原始检出中的四个 v3 文件可能只有 Git LFS 指针。下列命令显式允许脚本从该公开提交读取这四个对象，在内存中逐一核对原指针的字节数和 SHA-256。已有实体文件时直接读取本地内容。不改写 data 目录。输出路径必须尚未存在，避免覆盖旧实验。

```sh
python scripts/audit_splits.py --version both --fetch-v3 --seed 42 --report tmp/splits-42.json --output tmp/splits-42
```

若机器无法联网且手头只有指针，使用默认命令仍可完成 v2 核验。提供完整 v3 文件后，可省略 `--fetch-v3`。本次已核对 v3 的 train、val、test 和 training 四个对象。报告中输入与输出的摘要采用键排序、无额外空白、保留 Unicode 的 UTF-8 JSON，数组顺序有意义。它们与 LFS 原始字节摘要的用途不同。

## 原切分的问题

本文用 v2 指 `firefly_training_v2.json` 与不带版本后缀的三份划分，用 v3 指所有带 `_v3` 后缀的对应文件。数据文件版本不等于某次训练使用的模型版本。

| 原始数据 | v2 | v3 |
|---|---:|---:|
| 完整池行数 | 643 | 1,371 |
| train / val / test | 512 / 62 / 69 | 581 / 60 / 70 |
| 测试行中有提问逐字见于训练 | 26 / 69 | 2 / 70 |
| 测试行中有回答逐字见于训练 | 6 / 69 | 0 / 70 |
| 测试行命中训练集任一关联规则 | 44 / 69 | 4 / 70 |
| 验证行命中训练集任一关联规则 | 41 / 62 | 4 / 60 |
| 测试行与旧 135 对 DPO 的问题或答案有关联 | 14 / 69 | 16 / 70 |
| 旧评估 55 题与 SFT 训练提问归一化后重合 | 5 | 4 |
| 训练 / 验证 / 测试中的完整多轮记录 | 0 / 0 / 0 | 73 / 0 / 0 |

**计数单位是右侧划分的记录行。** 每行只计一次，各项可能重叠。逐字提问采用历史训练入口实际读取的 instruction 或每条 human 的内容，不比较系统提示。对 v3 空白开头的异常对话，历史比较只使用剩余完整问答。DPO 检查同时看 ChatML 中的用户提问、chosen 和 rejected，因此数值会比[偏好数据复核](preferences.md)里只看逐字问题的结果高。v3 与旧 DPO 的比较用于说明复用这份数据的风险，不能证明 v3 训练用过这些偏好对。

- v2 的 643 条恰好对应三份划分的并集，包含 48 条从 15 个对话拆出的单轮样本。原训练集和测试集共享 3 个场景名。标成 `back_translation` 的 160 条样本使用[句首和标点改写](../scripts/02b_data_augmentation.py#L131)，脚本没有调用翻译模型。难度升级也会沿用原回复。
- v3 的 1,371 条池包含全部 711 条原始划分记录，按完整 JSON 内容与出现次数核验。不能把 1,371 条全部训练后沿用原测试集。[默认 SFT 入口](https://github.com/scut-zx/Firefly_LLM_Finetune/blob/c4612578d220f165256de094626009a5dcbb0a5c/scripts/train_firefly_lora.py#L35)指向 581 条的 train 文件，无法据此断言过去某次命令实际用了哪个文件。
- [整合脚本](../scripts/00_integrate_modelscope_data.py#L559)把 73 条多轮全部放进 train，其中 13 条带一个或多个空白 GPT 开头，无法还原缺失历史。另有 train、val、test 各 15、3、3 条单轮的 input 非空，[旧加载器](https://github.com/scut-zx/Firefly_LLM_Finetune/blob/c4612578d220f165256de094626009a5dcbb0a5c/scripts/train_firefly_lora.py#L111)只消费 instruction。增强后池内共有 29 条带 input。

## 改法与结果

1. 每个问题、回答分别做 Unicode NFKC 和大小写折叠，忽略空白和标点。对多轮检查所有回合。带 input 的记录同时考虑裸问题和拼接后问题。完整对话与拆散的同名场景、共同 id 与 parent_id、共同 family_id、共同 thread_id、现有三种问答模板共享的事实都会建立关联。取传递闭包，避免 A 与 B 同问、B 与 C 同答时把 A 与 C 分开。
2. 隔离带空 GPT 前缀的记录和命中历史 55 题的整个关联组。先分组，再按组内非增强样本的主要类别和各划分缺口，向 80/10/10 分配。组不可拆分，按组大小、种子和内容摘要稳定排序。纯增强组只进训练，留出组的增强变体不进入任何划分。
3. 对输出的单轮记录将非空 input 换行追加进 instruction，适配旧加载器。保留多轮的 ShareGPT 结构。新划分完成后重新核对跨集关联。DPO 另行过滤命中留出组、评估题、未生成和两答相同的记录。

| seed 42 的输出 | v2 | v3 |
|---|---:|---:|
| 有效关联组数 / 最大组行数 | 351 / 6 | 704 / 15 |
| 隔离空前缀 / 评估题关联 / 留出组增强 | 0 / 11 / 52 | 13 / 17 / 111 |
| train / val / test | 513 / 34 / 33 | 1,085 / 75 / 70 |
| 其中完整多轮记录 | 0 / 0 / 0 | 44 / 10 / 6 |
| 三组两两重叠、55 题命中训练、留出行命中 DPO | 均 0 | 均 0 |
| 只按上述规则筛后剩余 DPO 对 | 104 | 106 |

生成的 `tmp/splits-42/v3/` 下，`firefly_train.json` 和 `firefly_val.json` 分别对应历史 SFT 入口的 `--data` 和 `--eval_data`，测试集单独保留。v2 同理。脚本不会替换历史默认路径。训练前还需复核旧人设中拒绝承认 AI 身份的指令是否符合当前产品要求。

导出的 `dpo_preference_pairs_ready.json` 沿用历史文件名供对照。**这份文件只处理切分关联和无效对，没有通过偏好质量审查。** 135 对中有 120 对通过[规则劣化](../scripts/prepare_dpo_data.py#L235)构造、15 对为手工对照，2 对正负文本完全相同。长度就能预测绝大多数偏好。详见[独立偏好审计](preferences.md)。下一轮应在相同对话前缀、用户约定和候选长度受控的条件下重新采对。

零命中只覆盖已实现规则。短回复可能把无关样本连在一起，意译、未标注的共同来源和预训练污染可能漏检。v3 留出的完整多轮仅 6 条，无法支持长期一致性结论。**旧权重可能已经看过新留出题**，重切不能消除已有污染。评估新划分时应从同一未接触历史样本的基座重新训练对照组。若要直接比较旧权重，需要另采未曝光的跨会话题，按用户、场景及时间隔离，另留不参与规则调试的最终测试集。

## 审计结论的适用范围

| 可回查证据 | 合理表述与边界 |
|---|---|
| [SFTTrainer](https://github.com/scut-zx/Firefly_LLM_Finetune/blob/c4612578d220f165256de094626009a5dcbb0a5c/scripts/train_firefly_lora.py#L321)、[DPOTrainer](../scripts/train_firefly_dpo.py#L239)、[ORPOTrainer](../scripts/train_firefly_simpo.py#L333) | 仓库实现了 LoRA 监督微调和离线偏好优化入口。没有足以支持在线奖励采样、PPO 或 GRPO 训练完成的证据。 |
| [标为 SimPO 的分支](../scripts/train_firefly_simpo.py#L363) | 使用 DPOTrainer、sigmoid 和 reference_free。gamma 仅见于打印与保存，未看到接入损失的长度归一化和奖励间隔，不能仅凭脚本名宣称复现完整 SimPO。 |
| [历史报告](../evaluation/report_dpo_v2.json#L1) | model_loaded 和 rag_enabled 均为 false，lora_path 是 simulated。55 题只有 4 种不同回复，不能拿这里的通过率说明实际模型质量。 |
| [训练记录原快照](https://github.com/scut-zx/Firefly_LLM_Finetune/blob/c4612578d220f165256de094626009a5dcbb0a5c/training_history.json#L61)与[评估脚本](https://github.com/scut-zx/Firefly_LLM_Finetune/blob/c4612578d220f165256de094626009a5dcbb0a5c/scripts/run_full_evaluation.py#L50) | 原 JSON 在第 61 行前缺逗号。评估脚本找不到 adapter 时可退回基座，报告仍可能记录请求路径。要复核结果，需保存实际加载状态、权重标识、输入指纹、逐题输出和盲评记录。 |
