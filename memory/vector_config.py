"""
向量存储配置 —— 照搬 my_agentic_rag 的 config.py（Milvus + embedding 部分）。

从 .env 读取 Milvus（Zilliz Cloud）和 embedding 模型配置。
"""

import os
from pathlib import Path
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

# BM25 状态持久化路径（跟着 memory 目录走）
BM25_STATE_PATH = Path(__file__).resolve().parent / "bm25_state.json"

# 向量维度（BGE-M3 稠密向量维度）
DENSE_DIM = 1024
