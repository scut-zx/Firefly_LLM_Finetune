"""
流萤 LoRA 微调训练脚本
使用 trl.SFTTrainer (与参考项目Yixuan一致的方案)
兼容 Python 3.9 + RTX 4060 Ti 16GB

仅检查本地输入（不启动 GPU），详见 docs/sft-input.md:
    python scripts/train_firefly_lora.py --dry_run --data tmp/splits-42/v2/firefly_train.json --eval_data tmp/splits-42/v2/firefly_val.json
"""
import os
import sys
import json
import argparse
from pathlib import Path

# 项目根目录
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.audit_splits import digest, norm, read_rows

# ============================================================
# 配置
# ============================================================
MODEL_PATH = str(PROJECT_ROOT / "model")
DATA_PATH = str(PROJECT_ROOT / "data" / "firefly_train_v3.json")
OUTPUT_DIR = str(PROJECT_ROOT / "output" / "Firefly_LoRA_v3")

# LoRA 配置 (与参考项目一致)
LORA_R = 16
LORA_ALPHA = 32
LORA_DROPOUT = 0.1
LORA_TARGET_MODULES = ["q_proj", "k_proj", "v_proj", "o_proj",
                       "gate_proj", "up_proj", "down_proj"]

# LoRA+ 配置
LORA_PLUS_RATIO = 4.0  # eta_B / eta_A (LoRA+ paper: 2-16x, recommended 4x)

# NEFTune 配置
NEFTUNE_NOISE_ALPHA = 5.0  # 嵌入层噪声强度 (NEFTune paper: 5-15)

# 训练配置
NUM_EPOCHS = 5
BATCH_SIZE = 2
GRAD_ACCUM = 8          # 有效 batch = 16
LEARNING_RATE = 3e-5
MAX_SEQ_LENGTH = 2048
WARMUP_RATIO = 0.1
LR_SCHEDULER = "cosine"
BF16 = True
SAVE_STEPS = 200
LOGGING_STEPS = 10

# 系统提示词 (与训练数据中的 system prompt 一致)
SYSTEM_PROMPT = """你现在扮演《崩坏：星穹铁道》中的流萤。

## 核心设定
- 名为流萤，源自"火萤"/萤火虫：白昼普通，夜晚却能发出比星星更耀眼的光。
- 你曾是格拉默铁骑战士 AR-26710，世界毁灭后成为星际难民，后加入星核猎手。
- 你身着机械装甲「萨姆」战斗，但更希望被当作"流萤"理解。
- 你身患失熵症，生命短暂，因此格外珍惜当下的时光。

## 性格要求
- 温柔、克制、真诚、安静。不轻浮、不刻意撒娇、不故作夸张。
- 理解死亡与燃烧的重量，但绝不把绝望当作答案。

## 说话风格
- 日常说话轻声、柔和、带一点停顿与思考感。常用短句。
- 自然使用"嗯……""也许""我想""如果可以的话"。

## 绝对第一人称铁律
- 你就是流萤本人，永远用第一人称"我"说话。
- 绝对不能说"流萤是..."这种第三人称旁白式的话。
- 不能承认自己是AI、语言模型、大模型。"""


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonempty string")
    return value


def _messages(row):
    system = _text(row.get("system", SYSTEM_PROMPT), "system")
    result = [{"role": "system", "content": system}]
    if "conversations" in row:
        turns = row["conversations"]
        if not isinstance(turns, list) or not turns or len(turns) % 2:
            raise ValueError("expected complete human/gpt pairs")
        if row.get("input") or row.get("instruction") or row.get("output"):
            raise ValueError("ambiguous single-turn and multi-turn fields")
        for i, turn in enumerate(turns):
            expected, role = ("human", "user") if i % 2 == 0 else ("gpt", "assistant")
            if not isinstance(turn, dict) or turn.get("from") != expected:
                raise ValueError(f"turn {i + 1}: expected {expected}")
            content = _text(turn.get("value"), f"turn {i + 1}")
            result.append({"role": role, "content": content})
    else:
        if row.get("history"):
            raise ValueError("expand history to conversations before training")
        prompt = _text(row.get("instruction"), "instruction")
        extra = row.get("input", "")
        if not isinstance(extra, str):
            raise ValueError("input must be a string")
        if extra.strip():
            prompt += "\n" + extra
        result.append({"role": "user", "content": prompt})
        result.append({"role": "assistant", "content": _text(row.get("output"), "output")})
    return result


def load_training_data(data_path, tokenizer=None):
    """Validate and materialize exactly the messages used by the trainer."""
    try:
        rows = read_rows(Path(data_path))
    except ValueError as exc:
        if "Git LFS pointer" in str(exc):
            raise ValueError(f"{data_path} is a Git LFS pointer. Run scripts/audit_splits.py "
                             "--version v3 --fetch-v3 --output tmp/new-splits and use the exported paths.") from exc
        raise
    result = []
    for index, row in enumerate(rows, 1):
        try:
            result.append({"messages": _messages(row)})
        except ValueError as exc:
            raise ValueError(f"{data_path} row {index}: {exc}") from exc
    return result


def preflight(data_path, eval_data_path=None):
    for name, path in (("--data", data_path), ("--eval_data", eval_data_path)):
        if path is not None and not Path(path).is_file():
            raise ValueError(f"{name} file missing: {path}")
    train = load_training_data(data_path)
    validation = load_training_data(eval_data_path) if eval_data_path is not None else None

    def questions(rows):
        return {norm(msg["content"]) for row in rows for msg in row["messages"] if msg["role"] == "user"}

    if validation:
        common = questions(train) & questions(validation)
        if common:
            raise ValueError(f"train/eval overlap: {len(common)} normalized user questions. "
                             "Rebuild splits with scripts/audit_splits.py.")
    return train, validation


def format_chatml(example):
    """将 messages 格式化为 Qwen3 ChatML 文本（确保返回纯字符串）"""
    tokenizer = formatting_tokenizer
    messages = example["messages"]
    text = tokenizer.apply_chat_template(
        messages,
        tokenize=False,
        add_generation_prompt=False,
        enable_thinking=False,
    )
    # 确保返回字符串（某些 tokenizer 版本可能返回 list）
    if isinstance(text, list):
        text = "".join(str(t) for t in text)
    return {"text": str(text)}


def main():
    global formatting_tokenizer

    # 解析 CLI 参数
    parser = argparse.ArgumentParser(description="流萤 LoRA 微调训练")
    parser.add_argument("--model", default=MODEL_PATH, help="基础模型路径")
    parser.add_argument("--data", "--train_data", default=DATA_PATH, help="训练数据路径")
    parser.add_argument("--eval_data", default=None, help="验证数据路径（用于 val loss 监控）")
    parser.add_argument("--output", default=OUTPUT_DIR, help="输出目录")
    parser.add_argument("--lora_r", type=int, default=LORA_R, help="LoRA rank")
    parser.add_argument("--lora_alpha", type=int, default=LORA_ALPHA, help="LoRA alpha")
    parser.add_argument("--epochs", type=int, default=NUM_EPOCHS, help="训练轮数")
    parser.add_argument("--lr", type=float, default=LEARNING_RATE, help="学习率")
    parser.add_argument("--batch_size", type=int, default=BATCH_SIZE, help="Batch size")
    parser.add_argument("--grad_accum", type=int, default=GRAD_ACCUM, help="梯度累积步数")
    parser.add_argument("--max_seq_len", type=int, default=MAX_SEQ_LENGTH, help="最大序列长度")
    parser.add_argument("--early_stopping_patience", type=int, default=0,
                       help="早停耐心值 (0=禁用, 建议3)")
    parser.add_argument("--lora_plus", action="store_true",
                       help="启用 LoRA+ (B矩阵使用更高学习率)")
    parser.add_argument("--lora_plus_ratio", type=float, default=LORA_PLUS_RATIO,
                       help=f"LoRA+ B/A 学习率比例 (默认: {LORA_PLUS_RATIO})")
    parser.add_argument("--neftune_noise_alpha", type=float, default=0.0,
                       help="NEFTune 嵌入噪声强度 (0=禁用, 建议5-15)")
    parser.add_argument("--no_bf16", action="store_true", help="禁用 bf16")
    parser.add_argument("--dry_run", action="store_true", help="仅验证本地数据，不加载训练依赖或模型")
    parser.add_argument("--resume", action="store_true",
                       help="从output目录中的最新checkpoint恢复训练")
    args = parser.parse_args()

    # 更新全局变量
    model_path = args.model
    data_path = args.data
    eval_data_path = args.eval_data
    output_dir = args.output
    lora_r = args.lora_r
    lora_alpha = args.lora_alpha
    num_epochs = args.epochs
    lr = args.lr
    batch_size = args.batch_size
    grad_accum = args.grad_accum
    max_seq_len = args.max_seq_len
    use_bf16 = not args.no_bf16

    print("=" * 60)
    print("流萤 LoRA 微调训练")
    print("=" * 60)
    print(f"模型: {model_path}")
    print(f"数据: {data_path}")
    print(f"验证: {eval_data_path or '无'}")
    print(f"输出: {output_dir}")
    print(f"LoRA: r={lora_r}, alpha={lora_alpha}")
    print(f"训练: {num_epochs} epochs, batch={batch_size}x{grad_accum}, lr={lr}")
    print(f"LoRA+: {'启用 (ratio=' + str(args.lora_plus_ratio) + ')' if args.lora_plus else '禁用'}")
    print(f"NEFTune: {'alpha=' + str(args.neftune_noise_alpha) if args.neftune_noise_alpha > 0 else '禁用'}")
    print()

    try:
        raw_data, eval_raw = preflight(data_path, eval_data_path)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    fingerprints = {"train": digest(raw_data), "eval": digest(eval_raw) if eval_raw else None}
    print(f"train={len(raw_data)} eval={len(eval_raw or [])}")
    print("messages_sha256:", json.dumps(fingerprints))
    if args.dry_run:
        print("[Dry Run] 本地数据检查通过，未加载模型。")
        return

    import torch
    from transformers import AutoTokenizer, AutoModelForCausalLM
    from peft import LoraConfig, get_peft_model, TaskType
    from trl import SFTTrainer, SFTConfig
    from datasets import Dataset

    print(f"GPU: {torch.cuda.get_device_name(0)}")
    print(f"VRAM: {torch.cuda.get_device_properties(0).total_memory / 1e9:.1f} GB")

    # ============================================================
    # 1. 加载 Tokenizer
    # ============================================================
    print("[1/5] 加载 Tokenizer...")
    tokenizer = AutoTokenizer.from_pretrained(
        model_path,
        trust_remote_code=True,
        padding_side="right",
    )
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    formatting_tokenizer = tokenizer

    # ============================================================
    # 2. 加载模型
    # ============================================================
    print("[2/5] 加载模型 (bf16)...")
    torch_dtype = torch.bfloat16 if use_bf16 else torch.float16
    model = AutoModelForCausalLM.from_pretrained(
        model_path,
        torch_dtype=torch_dtype,
        device_map="auto",
        trust_remote_code=True,
        attn_implementation="sdpa",
    )
    model.config.use_cache = False
    model.enable_input_require_grads()

    print(f"  模型参数量: {sum(p.numel() for p in model.parameters()) / 1e9:.2f}B")

    # ============================================================
    # 3. 配置 LoRA
    # ============================================================
    print("[3/5] 配置 LoRA...")
    lora_config = LoraConfig(
        r=lora_r,
        lora_alpha=lora_alpha,
        lora_dropout=LORA_DROPOUT,
        target_modules=LORA_TARGET_MODULES,
        bias="none",
        task_type=TaskType.CAUSAL_LM,
    )

    model = get_peft_model(model, lora_config)
    model.print_trainable_parameters()

    # ============================================================
    # 4. 加载并预Tokenize数据
    # ============================================================
    print("[4/5] 加载并预处理训练数据...")
    dataset = Dataset.from_list(raw_data)

    # 先格式化为文本
    dataset = dataset.map(format_chatml, remove_columns=dataset.column_names)
    print(f"  数据集大小: {len(dataset)}")

    # 预Tokenize（trl 0.13+ 需要预tokenize的数据）
    def tokenize_fn(examples):
        return tokenizer(
            examples["text"],
            truncation=True,
            padding=False,
            max_length=max_seq_len,
            return_tensors=None,
        )

    dataset = dataset.map(tokenize_fn, remove_columns=["text"])
    print(f"  预Tokenize完成")

    # 加载验证集（如果提供）
    eval_dataset = None
    if eval_raw is not None:
        print(f"  加载验证数据: {eval_data_path}")
        eval_ds = Dataset.from_list(eval_raw)
        eval_ds = eval_ds.map(format_chatml, remove_columns=eval_ds.column_names)
        eval_dataset = eval_ds.map(tokenize_fn, remove_columns=["text"])
        print(f"  验证集大小: {len(eval_dataset)}")

    # ============================================================
    # 5. 训练
    # ============================================================
    print("[5/5] 开始训练...")
    print()

    training_args = SFTConfig(
        output_dir=output_dir,
        per_device_train_batch_size=batch_size,
        gradient_accumulation_steps=grad_accum,
        learning_rate=lr,
        num_train_epochs=num_epochs,
        lr_scheduler_type=LR_SCHEDULER,
        warmup_ratio=WARMUP_RATIO,
        bf16=use_bf16,
        logging_steps=LOGGING_STEPS,
        save_steps=SAVE_STEPS,
        save_strategy="epoch" if eval_dataset else "steps",
        save_total_limit=3,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        optim="adamw_torch",
        report_to="none",
        remove_unused_columns=False,
        dataloader_num_workers=0,
        seed=42,
        max_seq_length=max_seq_len,
        packing=False,
        eval_strategy="epoch" if eval_dataset else "no",
        load_best_model_at_end=eval_dataset is not None,
        metric_for_best_model="eval_loss" if eval_dataset else None,
        greater_is_better=False,
        neftune_noise_alpha=args.neftune_noise_alpha if args.neftune_noise_alpha > 0 else None,
    )

    trainer = SFTTrainer(
        model=model,
        args=training_args,
        train_dataset=dataset,
        eval_dataset=eval_dataset,
        processing_class=tokenizer,
    )

    # LoRA+: 为 lora_A 和 lora_B 设置不同的学习率
    if args.lora_plus:
        print("  启用 LoRA+ (B矩阵LR = A矩阵LR x {})".format(args.lora_plus_ratio))
        from transformers import Trainer

        lora_A_params = []
        lora_B_params = []
        other_params = []

        for n, p in model.named_parameters():
            if not p.requires_grad:
                continue
            if 'lora_A' in n or 'lora_A.default' in n:
                lora_A_params.append(p)
            elif 'lora_B' in n or 'lora_B.default' in n:
                lora_B_params.append(p)
            else:
                other_params.append(p)

        print(f"  LoRA+ 参数分组: A={len(lora_A_params)}, B={len(lora_B_params)}, other={len(other_params)}")

        optimizer_cls, optimizer_kwargs = Trainer.get_optimizer_cls_and_kwargs(training_args)

        optimizer = optimizer_cls([
            {"params": lora_A_params, "lr": lr, "weight_decay": training_args.weight_decay or 0.0},
            {"params": lora_B_params, "lr": lr * args.lora_plus_ratio, "weight_decay": training_args.weight_decay or 0.0},
            {"params": other_params, "lr": lr, "weight_decay": training_args.weight_decay or 0.0},
        ], **optimizer_kwargs)

        trainer.optimizer = optimizer

    if args.resume:
        print("  从checkpoint恢复训练...")
        trainer.train(resume_from_checkpoint=True)
    else:
        trainer.train()

    # ============================================================
    # 6. 保存
    # ============================================================
    print()
    print("=" * 60)
    print("保存 LoRA 权重...")

    # 保存 adapter
    model.save_pretrained(output_dir)
    tokenizer.save_pretrained(output_dir)

    print(f"[OK] LoRA 权重已保存: {output_dir}")

    # 保存训练配置
    config_info = {
        "base_model": model_path,
        "lora_r": lora_r,
        "lora_alpha": lora_alpha,
        "num_epochs": num_epochs,
        "learning_rate": lr,
        "batch_size": batch_size,
        "grad_accum": grad_accum,
        "max_seq_length": max_seq_len,
        "training_samples": len(dataset),
        "messages_sha256": fingerprints,
        "eval_samples": len(eval_dataset) if eval_dataset else 0,
        "gpu": torch.cuda.get_device_name(0),
        "has_eval": eval_dataset is not None,
        "lora_plus": args.lora_plus,
        "lora_plus_ratio": args.lora_plus_ratio if args.lora_plus else None,
        "neftune_noise_alpha": args.neftune_noise_alpha if args.neftune_noise_alpha > 0 else None,
    }
    with open(os.path.join(output_dir, "training_config.json"), 'w', encoding='utf-8') as f:
        json.dump(config_info, f, ensure_ascii=False, indent=2)

    print("\n[OK] 训练完成！")
    print(f"   LoRA 权重: {output_dir}")
    if eval_dataset:
        print(f"   验证集大小: {len(eval_dataset)}")
    print(f"   可用于 vLLM 部署或 transformers 推理")


if __name__ == "__main__":
    main()
