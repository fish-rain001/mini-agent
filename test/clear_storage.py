"""
清空 Redis + Milvus 的测试数据。

用法:
  python clear_storage.py
"""

import sys
import os

# 脚本在 test/ 下，项目根是上一级
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def clear_redis():
    """清空 Redis（Upstash）所有数据"""
    print("=" * 60)
    print("  清空 Redis")
    print("=" * 60)
    try:
        from session.redis_store import RedisStore
        store = RedisStore()
        if not store.connected:
            print("  [FAIL] Redis 未连接")
            return False
        # flushdb 清空当前数据库（Upstash 单数据库，安全）
        store._client.flushdb()
        print("  [OK] Redis 已清空（flushdb）")
        return True
    except Exception as e:
        print(f"  [FAIL] {e}")
        return False


def clear_milvus():
    """清空 Milvus（Zilliz Cloud）集合里的所有数据（保留 schema 和索引）"""
    print()
    print("=" * 60)
    print("  清空 Milvus")
    print("=" * 60)
    try:
        from pymilvus import Collection, connections
        from memory import vector_config

        # 先建立连接
        connections.connect(
            host=vector_config.MILVUS_HOST,
            port=vector_config.MILVUS_PORT,
            user=vector_config.MILVUS_USER,
            password=vector_config.MILVUS_PASSWORD,
            alias="default",
            secure=True,
            timeout=15,
        )

        collection = Collection(name=vector_config.MILVUS_COLLECTION)
        collection.load()

        # 用 query 查实际数据量（num_entities 在 serverless 有最终一致性延迟，不可靠）
        before = collection.query(expr='memory_id != ""', output_fields=['memory_id'], limit=10000)
        print(f"  清空前数据量: {len(before)}")

        if len(before) > 0:
            # 删除所有行（memory_id 是主键，不等于空串就是有效数据）
            collection.delete('memory_id != ""')
            collection.flush()
            print(f"  [OK] 已删除 {len(before)} 条数据")

        after = collection.query(expr='memory_id != ""', output_fields=['memory_id'], limit=10000)
        print(f"  清空后数据量: {len(after)}")
        return len(after) == 0
    except Exception as e:
        print(f"  [FAIL] {e}")
        return False


if __name__ == "__main__":
    ok1 = clear_redis()
    ok2 = clear_milvus()
    print()
    print("=" * 60)
    print(f"  Redis: {'PASS' if ok1 else 'FAIL'}")
    print(f"  Milvus: {'PASS' if ok2 else 'FAIL'}")
    print("=" * 60)
    sys.exit(0 if (ok1 and ok2) else 1)
