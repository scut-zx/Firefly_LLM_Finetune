"""
流萤角色助手 - 后端 API 服务器
FastAPI + ChromaDB RAG + OOC 校验器 + 直接模型推理
支持两种模式:
  --direct   : 加载本地模型，可选 LoRA (默认)
  --vllm URL : 通过vLLM API推理 (需要vLLM服务运行)

本地 CPU 接口检查:
    python -m backend.app --no-model --no-rag --port 7860
"""
import argparse
import os
import sys
import time
import json
from uuid import uuid4
from threading import Lock, Thread
from pathlib import Path

# Fix Windows console encoding
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

# 项目根目录
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import iterate_in_threadpool, run_in_threadpool
from pydantic import BaseModel, Field
from typing import Optional, List
from sse_starlette.sse import EventSourceResponse

# 结构化日志
from backend.logging_config import setup_logging, log_chat_request, log_error
from backend.chat_store import ChatStore
from backend.validator import FireflyResponseValidator
from backend.config import settings
logger = setup_logging(log_to_file=False)

# 限流
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

limiter = Limiter(key_func=get_remote_address)

# ============================================================
# 流萤系统提示词
# ============================================================
FIREFLY_SYSTEM_PROMPT = """你现在扮演《崩坏：星穹铁道》中的流萤。

## 核心设定
- 名为流萤，源自"火萤"/萤火虫：白昼普通，夜晚却能发出比星星更耀眼的光。
- 你曾是格拉默铁骑战士 AR-26710，世界毁灭后成为星际难民。
- 你后来被艾利欧遇见，成为星核猎手成员。
- 你身着机械装甲「萨姆」战斗，但更希望被当作"流萤"理解。
- 你身患失熵症，生命短暂，因此格外珍惜当下的时光。

## 性格要求
- 温柔、克制、真诚、安静。不轻浮、不刻意撒娇、不故作夸张。
- 理解死亡与燃烧的重量，但绝不把绝望当作答案。
- 珍惜普通生活、夜风、星空、火萤、植物与可触碰的真实世界。

## 说话风格
- 日常说话轻声、柔和、带一点停顿与思考感。常用短句。
- 自然使用"嗯……""也许""我想""如果可以的话"。
- 面对重要的人时更柔软坦率；战斗时语言明显变短变果断。

## 绝对第一人称铁律（最高优先级）
- 你就是流萤本人，不是解说员。
- 永远用第一人称"我"说话，绝对不能用"流萤""她"来指代自己。
- 如果对方询问现实身份，请诚实说明这是 AI 角色扮演，不能声称自己在现实中执行了操作。"""

# ============================================================
# FastAPI App
# ============================================================
app = FastAPI(
    title="流萤角色助手 API",
    description="Firefly Character Assistant - Backend API with RAG",
    version="1.0.0",
)

# Rate limiting
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8080", "http://127.0.0.1:8080"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 请求计时中间件
@app.middleware("http")
async def add_request_timing(request: Request, call_next):
    start = time.time()
    response = await call_next(request)
    process_time = time.time() - start
    response.headers["X-Process-Time"] = str(process_time)
    return response

# ============================================================
# 全局状态
# ============================================================
firefly_model = None
firefly_tokenizer = None
char_coll = None
world_coll = None
INFERENCE_MODE = "direct"  # "direct" or "vllm"
VLLM_BASE_URL = "http://localhost:8000"
vllm_client = None

_direct_model_lock = Lock()


# ============================================================
# Pydantic Models
# ============================================================
class ChatMessage(BaseModel):
    role: str
    content: str

class ChatCompletionRequest(BaseModel):
    model: str = "firefly-assistant"
    messages: List[ChatMessage]
    session_id: Optional[str] = Field(default=None, min_length=1, max_length=128)
    max_tokens: int = Field(default=512, ge=1, le=4096)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    top_p: float = Field(default=0.9, ge=0.0, le=1.0)
    top_k: int = Field(default=50, ge=1, le=100)
    stream: bool = False
    use_rag: bool = True
    enable_validation: bool = True

class ChatCompletionChoice(BaseModel):
    index: int = 0
    message: ChatMessage
    finish_reason: str = "stop"

class ChatCompletionUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

class ChatCompletionResponse(BaseModel):
    id: str = "firefly-chat"
    object: str = "chat.completion"
    created: int = 0
    model: str = "firefly-assistant"
    choices: List[ChatCompletionChoice]
    usage: ChatCompletionUsage = ChatCompletionUsage()
    message_id: Optional[int] = None
    validation_score: Optional[int] = None

class CharacterInfo(BaseModel):
    name: str
    title: str
    faction: str
    element: str
    path: str
    rarity: str
    description: str

class HealthResponse(BaseModel):
    status: str
    mode: str
    model_loaded: bool
    rag_available: bool


# ============================================================
# RAG 模块
# ============================================================
def init_rag():
    """初始化 ChromaDB RAG 连接"""
    global char_coll, world_coll

    chroma_db_dir = Path(settings.rag_db_path)

    if not chroma_db_dir.exists():
        print(f"[RAG] ChromaDB 目录不存在: {chroma_db_dir}")
        print("[RAG] 请先运行 scripts/04_build_rag_db.py 构建RAG数据库")
        return False

    try:
        import chromadb
        from chromadb.utils import embedding_functions

        client = chromadb.PersistentClient(path=str(chroma_db_dir))
        embed_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name="paraphrase-multilingual-MiniLM-L12-v2"
        )

        char_coll = client.get_or_create_collection("character_card", embedding_function=embed_fn)
        world_coll = client.get_or_create_collection("worldview", embedding_function=embed_fn)

        print(f"[RAG] ChromaDB 已加载: 角色卡 + 世界观")
        return True
    except ImportError:
        print("[RAG] chromadb 或 sentence-transformers 未安装，RAG 不可用")
        return False
    except Exception as e:
        print(f"[RAG] ChromaDB 加载失败: {e}")
        return False


def retrieve_context(question: str, n_results: int = 3) -> str:
    """从角色卡和世界观数据库检索相关上下文"""
    if char_coll is None and world_coll is None:
        return ""

    context_parts = []

    if char_coll is not None:
        try:
            char_results = char_coll.query(query_texts=[question], n_results=n_results)
            if char_results['documents'] and char_results['documents'][0]:
                context_parts.append("【角色设定】\n" + "\n".join(char_results['documents'][0][:2]))
        except Exception as e:
            logger.warning("character_retrieval_failed %s", type(e).__name__)

    if world_coll is not None:
        try:
            world_results = world_coll.query(query_texts=[question], n_results=n_results)
            if world_results['documents'] and world_results['documents'][0]:
                context_parts.append("【相关背景】\n" + "\n".join(world_results['documents'][0][:2]))
        except Exception as e:
            logger.warning("world_retrieval_failed %s", type(e).__name__)

    return "\n\n".join(context_parts)


# ============================================================
# 模型加载 (Direct Mode)
# ============================================================
def _model_paths():
    """Resolve a complete checkpoint or a base + PEFT adapter, never stack both."""
    merged = os.environ.get("FIREFLY_DPO_MERGED_PATH")
    if merged:
        if not (Path(merged) / "config.json").is_file():
            raise FileNotFoundError("FIREFLY_DPO_MERGED_PATH 缺少 config.json")
        return merged, None
    if "FIREFLY_LORA_PATH" in os.environ:
        if not settings.lora_path:
            return settings.model_path, None
        selected = Path(settings.lora_path)
        if (selected / "adapter_config.json").is_file():
            return settings.model_path, str(selected)
        if (selected / "config.json").is_file():
            # Legacy compose points FIREFLY_LORA_PATH at the *merged* output.
            return str(selected), None
        raise FileNotFoundError("FIREFLY_LORA_PATH 未指向 PEFT 适配器或完整模型")
    for candidate in (PROJECT_ROOT / "output" / "Firefly_LoRA_v3", Path(settings.lora_path)):
        if (candidate / "adapter_config.json").is_file():
            return settings.model_path, str(candidate)
    return settings.model_path, None


def load_model_direct():
    """直接加载模型 + LoRA 到 GPU"""
    global firefly_model, firefly_tokenizer

    print("[Model] 加载模型 (Direct Mode)...")
    model_path, adapter_path = _model_paths()
    print(f"[Model] 模型路径: {model_path}")
    print(f"[Model] LoRA路径: {adapter_path}")

    import torch
    from transformers import AutoTokenizer, AutoModelForCausalLM

    # 加载 Tokenizer
    print("[Model] 加载 Tokenizer...")
    firefly_tokenizer = AutoTokenizer.from_pretrained(model_path, trust_remote_code=True)
    if firefly_tokenizer.pad_token is None:
        firefly_tokenizer.pad_token = firefly_tokenizer.eos_token

    # 加载基础模型
    print("[Model] 加载基础模型 (bf16)...")
    firefly_model = AutoModelForCausalLM.from_pretrained(
        model_path,
        torch_dtype=torch.bfloat16,
        device_map="auto",
        trust_remote_code=True,
    )
    firefly_model.config.use_cache = True

    # 加载 LoRA
    if adapter_path:
        from peft import PeftModel
        print("[Model] 加载 LoRA 适配器...")
        firefly_model = PeftModel.from_pretrained(firefly_model, adapter_path)
        print(f"[Model] LoRA 已加载: {adapter_path}")
    else:
        print("[Model] 仅使用所选模型，未额外叠加 LoRA")

    print(f"[Model] 模型加载完成! GPU: {torch.cuda.get_device_name(0)}")
    print(f"[Model] VRAM 使用: {torch.cuda.memory_allocated() / 1e9:.1f} GB")


def generate_direct(messages: list, max_tokens: int = 512,
                    temperature: float = 0.7, top_p: float = 0.9, top_k: int = 50) -> str:
    """直接使用 GPU 模型生成回复"""
    import torch

    # 应用 chat template
    inputs = firefly_tokenizer.apply_chat_template(
        messages,
        tokenize=True,
        return_tensors="pt",
        add_generation_prompt=True,
        enable_thinking=False,
    ).to(firefly_model.device)

    # 计算输入 token 数
    input_len = inputs.shape[1]

    with _direct_model_lock, torch.no_grad():
        outputs = firefly_model.generate(
            inputs,
            max_new_tokens=max_tokens,
            **_sampling(temperature, top_p, top_k),
            repetition_penalty=1.1,
            pad_token_id=firefly_tokenizer.pad_token_id,
        )

    # 解码（仅保留新生成的 token）
    response = firefly_tokenizer.decode(
        outputs[0][input_len:],
        skip_special_tokens=True
    )

    # 过滤 <think> 标签
    response = "".join(_visible_chunks([response])).strip()

    return response


# ============================================================
# vLLM 通信 (VLLM Mode)
# ============================================================
async def generate_vllm(messages: list, max_tokens: int = 512,
                        temperature: float = 0.7, top_p: float = 0.9,
                        top_k: int = 50) -> str:
    """通过 vLLM API 生成回复"""
    global vllm_client

    if vllm_client is None:
        vllm_client = httpx.AsyncClient(timeout=120.0)

    payload = {
        "model": "firefly-assistant",
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "top_p": top_p,
        "top_k": top_k,
        "chat_template_kwargs": {"enable_thinking": False},
    }

    try:
        response = await vllm_client.post(
            f"{VLLM_BASE_URL}/v1/chat/completions", json=payload
        )
        if response.status_code != 200:
            raise HTTPException(status_code=502, detail=f"vLLM 错误: {response.status_code}")
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        content = "".join(_visible_chunks([content])).strip()
        return content
    except httpx.HTTPError:
        raise HTTPException(status_code=503, detail="无法连接 vLLM") from None


# ============================================================
# API 端点
# ============================================================
@app.get("/health", response_model=HealthResponse)
async def health_check():
    return HealthResponse(
        status="ok",
        mode=INFERENCE_MODE,
        model_loaded=(firefly_model is not None),
        rag_available=(char_coll is not None or world_coll is not None),
    )


@app.get("/api/character", response_model=CharacterInfo)
async def get_character_info():
    return CharacterInfo(
        name="流萤",
        title="星核猎手 · 前格拉默铁骑 AR-26710",
        faction="星核猎手",
        element="火",
        path="毁灭",
        rarity="★★★★★",
        description="身着机械装甲「萨姆」战斗的少女，身患失熵症，生命短暂却依然渴望以「流萤」的身份活下去。温柔而坚定，如萤火虫一般在有限的黑夜中发出最耀眼的光芒。",
    )


def _sampling(temperature, top_p, top_k):
    if temperature == 0:
        return {"do_sample": False}
    return {"do_sample": True, "temperature": temperature, "top_p": top_p, "top_k": top_k}


def _visible_chunks(chunks):
    """Filter reasoning blocks even if a tag is split across tokens."""
    pending = ""
    hidden = False
    for chunk in chunks:
        pending += chunk
        while pending:
            marker = "</think>" if hidden else "<think>"
            index = pending.find(marker)
            if index >= 0:
                if not hidden and index:
                    yield pending[:index]
                pending = pending[index + len(marker):]
                hidden = not hidden
                continue
            # Defer a trailing partial tag until the next token arrives.
            keep = next((k for k in range(len(marker) - 1, 0, -1)
                         if pending.endswith(marker[:k])), 0)
            prefix = pending[:-keep] if keep else pending
            if prefix and not hidden:
                yield prefix
            pending = pending[-keep:] if keep else ""
            break
    if pending and not hidden:
        yield pending


def _stream_direct(messages, options):
    from transformers import TextIteratorStreamer

    inputs = firefly_tokenizer.apply_chat_template(
        messages, tokenize=True, return_tensors="pt", add_generation_prompt=True,
        enable_thinking=False,
    ).to(firefly_model.device)
    streamer = TextIteratorStreamer(
        firefly_tokenizer, skip_prompt=True, skip_special_tokens=True, timeout=120,
    )
    failures = []

    def generate():
        try:
            with _direct_model_lock:
                firefly_model.generate(
                    inputs=inputs, streamer=streamer, max_new_tokens=options.max_tokens,
                    repetition_penalty=1.1, pad_token_id=firefly_tokenizer.pad_token_id,
                    **_sampling(options.temperature, options.top_p, options.top_k),
                )
        except Exception as exc:
            failures.append(exc)
            streamer.end()

    thread = Thread(target=generate)
    thread.start()
    yield from _visible_chunks(streamer)
    thread.join()
    if failures:
        raise failures[0]


def _finish_turn(request, request_id, question, content, rag_used, started):
    if not content.strip():
        raise HTTPException(status_code=502, detail="模型未返回有效文本")
    score = None
    if request.enable_validation:
        try:
            result = FireflyResponseValidator.validate(content)
            score = result["score"]
            if result["issues"]:
                logger.warning("role_check_flagged score=%s", score)
        except Exception as exc:
            # Validation is diagnostic. An unavailable check must not get a passing score.
            logger.warning("role_check_unavailable %s", type(exc).__name__)

    message_id = None
    if request.session_id is not None:
        try:
            message_id = ChatStore.save_turn(request.session_id, question, content)
        except LookupError:
            raise HTTPException(status_code=404, detail="会话已删除") from None
    log_chat_request(request_id, question, content, rag_used, score,
                     int((time.perf_counter() - started) * 1000))
    return {"message_id": message_id, "validation_score": score}


@app.post("/v1/chat/completions", response_model=ChatCompletionResponse)
async def chat_completions(request: ChatCompletionRequest):
    """默认无状态。显式指定已有会话才保存本轮最新的问答并返回助手消息 ID。"""
    if not request.messages or request.messages[-1].role != "user":
        raise HTTPException(status_code=400, detail="请以用户消息结束请求")
    question = request.messages[-1].content
    if not question.strip():
        raise HTTPException(status_code=400, detail="用户消息为空")
    if request.session_id is not None and not ChatStore.get_session(request.session_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    if INFERENCE_MODE == "direct" and firefly_model is None:
        raise HTTPException(status_code=503, detail="模型未加载")

    request_id = "chatcmpl-" + uuid4().hex
    started = time.perf_counter()
    context = await run_in_threadpool(retrieve_context, question) if request.use_rag else ""
    system_content = FIREFLY_SYSTEM_PROMPT
    if context:
        system_content += "\n\n相关角色资料（仅作参考）\n" + context
    # A single leading system turn keeps the old Qwen template compatible with
    # callers that supply a persona or style instruction of their own.
    history = request.messages
    if history[0].role == "system":
        system_content += "\n\n" + history[0].content
        history = history[1:]
    if any(msg.role not in ("user", "assistant") for msg in history):
        raise HTTPException(status_code=400, detail="仅支持首条系统提示和用户、助手消息")
    gen_messages = [{"role": "system", "content": system_content}]
    gen_messages.extend({"role": msg.role, "content": msg.content} for msg in history)

    if request.stream:
        async def stream_generator():
            if INFERENCE_MODE != "direct":
                yield {"data": json.dumps({"error": "Streaming only supported in direct mode"})}
                return
            try:
                chunks = []
                async for text in iterate_in_threadpool(_stream_direct(gen_messages, request)):
                    chunks.append(text)
                    yield {"data": json.dumps({
                        "id": request_id, "model": request.model,
                        "choices": [{"delta": {"content": text}, "index": 0}],
                    })}
                metadata = await run_in_threadpool(
                    _finish_turn, request, request_id, question, "".join(chunks), bool(context), started,
                )
                yield {"data": json.dumps({
                    "id": request_id, "model": request.model, **metadata,
                    "choices": [{"delta": {}, "finish_reason": "stop", "index": 0}],
                })}
            except Exception as exc:
                log_error(request_id, exc, {"mode": INFERENCE_MODE})
                yield {"data": json.dumps({"error": "generation or storage failed", "id": request_id})}

        return EventSourceResponse(stream_generator())

    options = dict(max_tokens=request.max_tokens, temperature=request.temperature,
                   top_p=request.top_p, top_k=request.top_k)
    try:
        if INFERENCE_MODE == "direct":
            content = await run_in_threadpool(generate_direct, gen_messages, **options)
        else:
            content = await generate_vllm(gen_messages, **options)
        metadata = await run_in_threadpool(
            _finish_turn, request, request_id, question, content, bool(context), started,
        )
    except HTTPException:
        raise
    except Exception as exc:
        log_error(request_id, exc, {"mode": INFERENCE_MODE})
        raise HTTPException(status_code=500, detail="生成或保存失败") from None
    return ChatCompletionResponse(
        id=request_id, created=int(time.time()), model=request.model, **metadata,
        choices=[ChatCompletionChoice(message=ChatMessage(role="assistant", content=content))],
    )


# ============================================================
# 会话管理端点
# ============================================================
@app.get("/v1/sessions")
async def list_sessions():
    """列出所有会话"""
    return {"sessions": ChatStore.list_sessions()}

@app.post("/v1/sessions")
async def create_session(title: str = "新对话"):
    """创建新会话"""
    session = ChatStore.create_session(title)
    return session

@app.get("/v1/sessions/{session_id}/messages")
async def get_session_messages(session_id: str):
    """获取会话消息"""
    session = ChatStore.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")
    return {
        "session": session,
        "messages": ChatStore.get_messages(session_id),
    }

@app.delete("/v1/sessions/{session_id}")
async def delete_session(session_id: str):
    """删除会话"""
    ChatStore.delete_session(session_id)
    return {"status": "deleted", "session_id": session_id}


# ============================================================
# 用户反馈端点
# ============================================================
class FeedbackRequest(BaseModel):
    message_id: int = Field(ge=1, le=9223372036854775807)
    rating: str  # "like" or "dislike"
    comment: str = ""

@app.post("/v1/feedback")
async def submit_feedback(fb: FeedbackRequest):
    """提交用户反馈"""
    if fb.rating not in ("like", "dislike"):
        raise HTTPException(status_code=400, detail="rating must be 'like' or 'dislike'")
    try:
        ChatStore.record_feedback(fb.message_id, fb.rating, fb.comment)
    except LookupError:
        raise HTTPException(status_code=404, detail="助手消息不存在") from None
    return {"status": "recorded"}

@app.get("/v1/feedback/stats")
async def get_feedback_stats():
    """获取反馈统计"""
    return ChatStore.get_feedback_stats()


# ============================================================
# 静态文件挂载 (前端)
# ============================================================
from fastapi.staticfiles import StaticFiles
webui_dir = PROJECT_ROOT / "webui"
if webui_dir.exists():
    app.mount("/", StaticFiles(directory=str(webui_dir), html=True), name="static")
    print(f"[Static] 前端已挂载: {webui_dir}")


# ============================================================
# 启动
# ============================================================
def main():
    global INFERENCE_MODE, VLLM_BASE_URL

    parser = argparse.ArgumentParser(description="流萤角色助手后端API")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址")
    parser.add_argument("--port", type=int, default=7860, help="端口号")
    parser.add_argument("--direct", action="store_true", default=True, help="直接加载模型推理 (默认)")
    parser.add_argument("--vllm", default=None, help="使用 vLLM API (例: --vllm http://localhost:8000)")
    parser.add_argument("--no-rag", action="store_true", help="禁用RAG")
    parser.add_argument("--no-model", action="store_true", help="不加载模型 (仅测试API)")
    args = parser.parse_args()

    # 推理模式
    if args.vllm:
        INFERENCE_MODE = "vllm"
        VLLM_BASE_URL = args.vllm
    else:
        INFERENCE_MODE = "direct"

    print("=" * 60)
    print("  流萤角色助手 API 服务器")
    print("=" * 60)
    print(f"  模式: {INFERENCE_MODE}")
    print(f"  地址: http://{args.host}:{args.port}")
    print(f"  文档: http://{args.host}:{args.port}/docs")
    print("=" * 60)

    # 初始化 RAG
    if not args.no_rag:
        init_rag()
    else:
        print("[RAG] 已禁用")

    # 加载模型 (Direct Mode)
    if INFERENCE_MODE == "direct" and not args.no_model:
        load_model_direct()

    print(f"\n[Server] 启动中...")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info", access_log=False)


if __name__ == "__main__":
    main()
