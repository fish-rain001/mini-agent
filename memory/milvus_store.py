"""
Milvus 记忆存储 —— 照搬 my_agentic_rag 的 milvus_client.py，简化字段。

照搬内容：
- 连接 Zilliz Cloud（云端）
- 创建集合（稠密向量 + 稀疏向量）
- 插入
- 混合检索（稠密 + 稀疏 RRF 融合）

简化内容（记忆 vs 文档）：
- 去掉 parent_chunk_id / chunk_level（三级分块是文档检索特有，记忆是单条记录）
- 去掉 Auto-merging（拉取父块是文档分块特有）
- 去掉 clear_collection（记忆不需要清空重建）

字段映射：
  chunk_id  → memory_id（= 记忆的 name，主键）
  text      → description（一行摘要，用于相关性检索）
  source    → content（完整正文，检索命中后返回）
"""

from typing import List, Dict, Any, Optional

from pymilvus import (
    connections,
    Collection,
    FieldSchema,
    CollectionSchema,
    DataType,
    AnnSearchRequest,
    RRFRanker,
)

from . import vector_config
from .embedding import get_embedding_service


class MilvusStore:
    """
    Milvus 记忆向量存储客户端

    支持：
    - 连接 Zilliz Cloud
    - 创建集合（稠密向量 + 稀疏向量）
    - 插入记忆
    - 混合检索（稠密 + 稀疏 RRF 融合）
    """

    def __init__(self):
        self._collection: Optional[Collection] = None
        self._embedding_service = get_embedding_service()
        self._connected = False
        self._connect()

    def _connect(self) -> None:
        """连接到 Milvus（Zilliz Cloud 云端）"""
        try:
            if vector_config.MILVUS_USER and vector_config.MILVUS_PASSWORD:
                connections.connect(
                    host=vector_config.MILVUS_HOST,
                    port=vector_config.MILVUS_PORT,
                    user=vector_config.MILVUS_USER,
                    password=vector_config.MILVUS_PASSWORD,
                    alias="default",
                    secure=True,
                )
            else:
                connections.connect(
                    host=vector_config.MILVUS_HOST,
                    port=vector_config.MILVUS_PORT,
                    alias="default",
                )
            self._connected = True
        except Exception:
            self._connected = False

    @property
    def connected(self) -> bool:
        return self._connected

    def _create_collection(self) -> Collection:
        """创建集合"""
        fields = [
            FieldSchema(name="memory_id", dtype=DataType.VARCHAR, max_length=256, is_primary=True),
            FieldSchema(name="description", dtype=DataType.VARCHAR, max_length=2048),
            FieldSchema(name="content", dtype=DataType.VARCHAR, max_length=65535),
            FieldSchema(name="memory_type", dtype=DataType.VARCHAR, max_length=32),
            # 稠密向量字段
            FieldSchema(name="dense_embedding", dtype=DataType.FLOAT_VECTOR, dim=vector_config.DENSE_DIM),
            # 稀疏向量字段
            FieldSchema(name="sparse_embedding", dtype=DataType.SPARSE_FLOAT_VECTOR),
        ]

        schema = CollectionSchema(fields=fields, description="Mini-Agent Memory")

        collection = Collection(name=vector_config.MILVUS_COLLECTION, schema=schema)

        # 稠密向量索引 (HNSW)
        dense_index_params = {
            "metric_type": "IP",
            "index_type": "HNSW",
            "params": {"M": 16, "efConstruction": 256}
        }
        collection.create_index(
            field_name="dense_embedding",
            index_params=dense_index_params
        )

        # 稀疏向量索引
        sparse_index_params = {
            "metric_type": "IP",
            "index_type": "SPARSE_INVERTED_INDEX",
            "params": {"drop_ratio_build": 0.2}
        }
        collection.create_index(
            field_name="sparse_embedding",
            index_params=sparse_index_params
        )

        return collection

    def get_collection(self) -> Collection:
        """获取集合，不存在则创建"""
        try:
            collection = Collection(name=vector_config.MILVUS_COLLECTION)
            collection.load()
            self._collection = collection
            return collection
        except Exception:
            self._collection = self._create_collection()
            self._collection.load()
            return self._collection

    def insert_memory(self, memory_id: str, description: str,
                      content: str, memory_type: str = "project") -> bool:
        """
        插入一条记忆。

        返回是否成功。
        """
        if not self._connected:
            return False
        try:
            collection = self.get_collection()
            dense = self._embedding_service.get_dense_embedding(description)
            sparse = self._embedding_service.get_sparse_embedding(description)

            entities = [
                [memory_id],
                [description],
                [content],
                [memory_type],
                [dense],
                [sparse],
            ]
            collection.insert(entities)
            collection.flush()
            return True
        except Exception:
            return False

    def insert_memories(self, memories: List[Dict[str, Any]]) -> bool:
        """
        批量插入记忆。

        memories 格式：[{"memory_id": str, "description": str,
                         "content": str, "memory_type": str}, ...]
        """
        if not self._connected:
            return False
        if not memories:
            return True
        try:
            collection = self.get_collection()

            # 先构建 BM25 索引（照搬 my_agentic_rag 的 build_index）
            descriptions = [m["description"] for m in memories]
            self._embedding_service.build_index(descriptions)

            dense_list, sparse_list = self._embedding_service.get_all_embeddings(descriptions)

            entities = [
                [m["memory_id"] for m in memories],
                [m["description"] for m in memories],
                [m["content"] for m in memories],
                [m.get("memory_type", "project") for m in memories],
                dense_list,
                sparse_list,
            ]
            collection.insert(entities)
            collection.flush()
            return True
        except Exception:
            return False

    def hybrid_retrieve(self, query: str, top_k: int = 5, rrf_k: int = 60) -> List[Dict[str, Any]]:
        """
        混合检索：稠密 + 稀疏 RRF 融合

        返回相关记忆列表。
        """
        if not self._connected:
            return []
        try:
            collection = self.get_collection()

            dense = self._embedding_service.get_dense_embedding(query)
            sparse = self._embedding_service.get_sparse_embedding(query)

            candidate_k = top_k * 3

            # 注意：pymilvus 2.6+ 的 AnnSearchRequest 不再接受 output_fields，
            # output_fields 只在 hybrid_search 里指定。
            dense_search = AnnSearchRequest(
                data=[dense],
                anns_field="dense_embedding",
                param={"metric_type": "IP", "params": {"ef": 64}},
                limit=candidate_k,
            )

            sparse_search = AnnSearchRequest(
                data=[sparse],
                anns_field="sparse_embedding",
                param={"metric_type": "IP", "params": {"drop_ratio_search": 0.2}},
                limit=candidate_k,
            )

            ranker = RRFRanker(k=rrf_k)

            # 注意：pymilvus 2.6+ 用 rerank 位置参数（旧版是 ranker 关键字）
            results = collection.hybrid_search(
                reqs=[dense_search, sparse_search],
                rerank=ranker,
                limit=top_k,
                output_fields=["memory_id", "description", "content", "memory_type"]
            )

            docs = []
            for hits in results:
                for hit in hits:
                    docs.append({
                        "memory_id": hit.entity.get("memory_id"),
                        "description": hit.entity.get("description"),
                        "content": hit.entity.get("content"),
                        "memory_type": hit.entity.get("memory_type"),
                        "score": hit.score
                    })

            return docs
        except Exception:
            return []

    def delete_memory(self, memory_id: str) -> bool:
        """删除一条记忆"""
        if not self._connected:
            return False
        try:
            collection = self.get_collection()
            collection.delete(f'memory_id == "{memory_id}"')
            collection.flush()
            return True
        except Exception:
            return False


# 全局单例
_milvus_store: Optional[MilvusStore] = None


def get_milvus_store() -> MilvusStore:
    """获取 MilvusStore 单例"""
    global _milvus_store
    if _milvus_store is None:
        _milvus_store = MilvusStore()
    return _milvus_store
