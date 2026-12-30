# SFT 入口的数据预检

在仓库根目录用 Python 3.9+ 执行。下面的 v2 路径全程离线，`-S` 禁用 site-packages。导出目录须尚未存在，重复验证时直接复用已导出的文件。

```sh
python scripts/audit_splits.py --output tmp/sft-check
python -S scripts/train_firefly_lora.py --dry_run --data tmp/sft-check/v2/firefly_train.json --eval_data tmp/sft-check/v2/firefly_val.json
python -m unittest discover -s tests -p test_sft_data.py -v
```

v3 的原仓库可能只提供 LFS 指针。以下第一条命令允许[切分工具](data-audit.md)从固定提交读取并校验四个公开数据对象。第二条只读本地文件。若已有实体文件可省略 `--fetch-v3`。

```sh
python scripts/audit_splits.py --version v3 --fetch-v3 --output tmp/sft-check-v3
python -S scripts/train_firefly_lora.py --dry_run --data tmp/sft-check-v3/v3/firefly_train.json --eval_data tmp/sft-check-v3/v3/firefly_val.json
```

两条预检均已在 Python 3.9 的 CPU 环境实际执行。默认种子 42 下，v2 输出 `train=513 eval=34`，v3 输出 `train=1085 eval=75`。命令还打印转换后 messages 的 SHA-256，便于和实际训练配置核对。这个摘要针对进入聊天模板前的消息，区别于切分报告里的原始行摘要。

## 失败会发生在哪里

[训练入口](../scripts/train_firefly_lora.py)在导入 PyTorch、查询 GPU 或加载 tokenizer 之前读取一次数据，后续训练直接使用经过验证的同一批消息。

- 只传 `--data` 时不启用验证集。显式传入 `--eval_data` 而文件缺失时退出并给出错误。兼容旧帮助中的 `--train_data` 别名。
- 拒绝 LFS 指针、空数组、非字符串或空白正文、单轮多轮字段混用、未展开的 history，以及缺少完整 human / gpt 配对的对话。逐行错误使用从 1 开始的序号。
- 单轮非空 input 用换行追加至 instruction。多轮逐轮保留原顺序。比较最终用户消息，统一字符宽度和大小写并忽略空白、标点。训练与验证命中同一问题即终止。更严格的答案、线程、模板、评估题和 DPO 关联检查由切分工具完成。

`--dry_run` 不接触权重，不检查分词截断、训练依赖版本、显存或真实损失，不能证明模型完成微调。历史默认输入不会自动替换，直接用旧数据触发预检失败时应先检查原因，切勿通过去掉验证集规避数据重叠。
