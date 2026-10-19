"""
端到端测试 —— 写记忆 → embed → 存 Milvus → 向量检索。

会触发 BGE-M3 模型加载（首次可能下载，几百 MB，较慢）。

用法:
  python test_memory_e2e.py
"""

import sys
import os

# 脚本在 test/ 下，项目根是上一级
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    print("=" * 60)
    print("  端到端测试：记忆写入 Milvus + 向量检索")
    print("=" * 60)

    # 1. 测试 embedding 模型加载
    print("\n[1] 加载 BGE-M3 embedding 模型...")
    from memory.embedding import get_embedding_service
    embed_service = get_embedding_service()
    print("  [OK] embedding 模型加载完成")

    # 2. 测试稠密向量
    print("\n[2] 测试稠密向量...")
    dense = embed_service.get_dense_embedding("用户偏好简洁回复")
    print(f"  [OK] 稠密向量维度: {len(dense)}")
    assert len(dense) == 1024, f"期望 1024 维，实际 {len(dense)}"

    # 3. 写入几条记忆到 Milvus
    print("\n[3] 写入记忆到 Milvus...")
    from memory.milvus_store import get_milvus_store
    store = get_milvus_store()
    print(f"  Milvus connected = {store.connected}")

    memories = [
        {"memory_id": "user-pref-concise", "description": "用户偏好简洁回复，不要啰嗦",
         "content": "用户明确要求回复简洁，直接给答案。**Why:** 节省时间。**How to apply:** 避免冗长解释。", "memory_type": "user"},
        {"memory_id": "project-port", "description": "项目的端口号配置在 config.py 的 PORT 变量",
         "content": "端口是 3000，配置在 config.py。", "memory_type": "project"},
        {"memory_id": "deploy-guide", "description": "部署到生产环境的步骤",
         "content": "先跑测试，再 push 到 main，自动触发 CI 部署。", "memory_type": "project"},
    ]

    ok = store.insert_memories(memories)
    print(f"  [OK] 批量插入 {len(memories)} 条记忆: {'成功' if ok else '失败'}")

    # 4. 向量检索
    print("\n[4] 向量检索测试...")
    query = "端口号是多少"
    results = store.hybrid_retrieve(query, top_k=2)
    print(f"  查询: '{query}'")
    for r in results:
        print(f"    - [{r['memory_id']}] {r['description']} (score={r.get('score', 0):.4f})")

    # 期望命中 project-port
    hit = any(r["memory_id"] == "project-port" for r in results)
    print(f"\n  [{'OK' if hit else 'FAIL'}] 检索命中 'project-port': {hit}")

    print("\n" + "=" * 60)
    print(f"  端到端测试: {'PASS' if ok and hit else 'FAIL'}")
    print("=" * 60)


if __name__ == "__main__":
    main()
