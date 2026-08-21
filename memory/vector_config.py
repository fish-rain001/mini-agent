"""
向量存储配置 —— 照搬 my_agentic_rag 的 config.py（Milvus + embedding 部分）。

从 .env 读取 Milvus（Zilliz Cloud）和 embedding 模型配置。
"""

import os
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv

# 加载 .env（从项目根目录）
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# ================================================================
# Milvus 向量数据库配置（Zilliz Cloud 云端）
# ================================================================
MILVUS_HOST = os.getenv("MILVUS_HOST", "localhost")
MILVUS_PORT = os.getenv("MILVUS_PORT", "19530")
MILVUS_COLLECTION = os.getenv("MILVUS_COLLECTION", "mini_agent_memory")
MILVUS_USER = os.getenv("MILVUS_USER", "")
MILVUS_PASSWORD = os.getenv("MILVUS_PASSWORD", "")

# ================================================================
# Embedding 模型配置
# ================================================================
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3")

# BM25 状态持久化路径 —— 跟随 memory 目录（由 MemoryStore 初始化时设置）
_bm25_state_path: Optional[Path] = None


def set_bm25_state_dir(memory_dir) -> None:
    """由 MemoryStore 初始化时调用，让 BM25 状态跟随 memory 目录"""
    global _bm25_state_path
    _bm25_state_path = Path(memory_dir) / "bm25_state.json"


def get_bm25_state_path() -> Path:
    """获取 BM25 状态路径（未设置时用默认包目录）"""
    global _bm25_state_path
    if _bm25_state_path is None:
        return Path(__file__).resolve().parent / "bm25_state.json"
    return _bm25_state_path


# 向量维度（BGE-M3 稠密向量维度）
DENSE_DIM = 1024
