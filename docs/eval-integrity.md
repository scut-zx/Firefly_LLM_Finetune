# 旧单轮模型评估的证据边界

`scripts/run_full_evaluation.py` 保留历史系统提示词和四个规则打分器，便于复核原项目。它不执行检索，不测任务完成或跨会话策略学习。报告里的 `rag_relevance` 只表示带有 `expected_facts` 的题目中，回答对预期文本的匹配程度。

- 基座组必须显式传 `--baseline`。适配器组传 `--lora <目录>`，省略时默认选择 `output/Firefly_LoRA_v3`。两者互斥。缺失适配器配置直接报错，加载失败不会回退到基座继续计分。
- 对比时固定 `--model`、用例、提示词、依赖和解码参数，为每组指定独立的 `--output`。温度为零时采用贪心解码，正温度会采样。当前未锁定采样随机种子，单次结果不可视为稳定增益。
- `model_info` 记录路径、基座及适配器配置摘要、常见单文件适配器权重摘要、解码方式、实际入选题目及提示词的 SHA-256。用例按 JSON 键排序后计算，保留题序和标签。配置摘要无法唯一标识完整基座权重。分片权重、远程仓库与 tokenizer 版本需要另记。
- 空列表会跳过模型加载，统计均值、极值及比率返回 null。没有对抗题时通过率为 null，核对 `adversarial_total` 和 `adversarial_passed`。仅在存在事实标注的题目上统计匹配度，分母见 `scored_cases`。

运行 `python -S -m unittest discover -s tests -p test_full_evaluation.py -v` 可在纯 CPU 环境核对执行路径。测试使用替身和临时文件，不能证明任何模型效果。
