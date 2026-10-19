"""
存储连接测试 —— 验证 Redis（短期记忆）和 Milvus（长期记忆）连通。

用法:
  python test_storage_connect.py

只测连接，不涉及 embedding 模型下载（embedding 模型大，单独测）。
"""

import sys
import os

# 脚本在 test/ 下，项目根是上一级
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_redis():
    """测试 Redis（Upstash）连接 + 基本读写"""
    print("=" * 60)
    print("  测试 Redis 连接")
    print("=" * 60)
    try:
        from session.redis_store import RedisStore
        store = RedisStore()
        if not store.connected:
            print("  [FAIL] Redis 连接失败")
            return False

        print(f"  [OK] Redis 连接成功")
        print(f"  [OK] connected = {store.connected}")

        # 基本读写测试
        store.save_transcript("test-sid", [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
        ], meta={"goal": "test"}, last_saved_count=0)

        messages, meta = store.load_transcript("test-sid")
        print(f"  [OK] 写入 2 条消息，读回 {len(messages)} 条")
        print(f"  [OK] meta.goal = {meta.get('goal', 'N/A')}")
        assert len(messages) == 2, f"期望 2 条，实际 {len(messages)}"
        return True
    except Exception as e:
        print(f"  [FAIL] {e}")
        return False


def test_milvus_connect():
    """测试 Milvus（Zilliz Cloud）连接（不含 embedding）"""
    print()
    print("=" * 60)
    print("  测试 Milvus 连接（Zilliz Cloud）")
    print("=" * 60)
    try:
        from pymilvus import connections, utility
        from memory import vector_config

        connections.connect(
            host=vector_config.MILVUS_HOST,
            port=vector_config.MILVUS_PORT,
            user=vector_config.MILVUS_USER,
            password=vector_config.MILVUS_PASSWORD,
            alias="test",
            secure=True,
            timeout=15,
        )

        collections = utility.list_collections(using="test")
        print(f"  [OK] Milvus 连接成功")
        print(f"  [OK] 现有集合: {collections}")

        has_target = vector_config.MILVUS_COLLECTION in collections
        print(f"  [OK] 目标集合 '{vector_config.MILVUS_COLLECTION}': "
              f"{'已存在' if has_target else '不存在（首次插入时会创建）'}")

        connections.disconnect("test")
        return True
    except Exception as e:
        print(f"  [FAIL] {e}")
        return False


if __name__ == "__main__":
    ok1 = test_redis()
    ok2 = test_milvus_connect()
    print()
    print("=" * 60)
    print(f"  Redis: {'PASS' if ok1 else 'FAIL'}")
    print(f"  Milvus: {'PASS' if ok2 else 'FAIL'}")
    print("=" * 60)
    sys.exit(0 if (ok1 and ok2) else 1)
