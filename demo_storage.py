"""
存储演示 —— 展示短期记忆（session → Redis）+ 长期记忆（memory → Milvus）。

跑之前先 python clear_storage.py 清空，然后跑这个，数据库里就只有这个例子的数据。

用法:
  python demo_storage.py
"""

import sys
import os
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def demo_session_redis():
    """演示短期记忆：session 对话记录 → Redis"""
    print("=" * 60)
    print("  短期记忆：session → Redis")
    print("=" * 60)

    from session.transcript import TranscriptStore

    # 用临时目录模拟项目目录，避免污染 mini-agent 目录
    tmpdir = tempfile.mkdtemp(prefix="demo-project-")
    store = TranscriptStore(tmpdir)
    sid = store.new_session()
    print(f"  session id: {sid}")
    print(f"  项目目录（临时）: {tmpdir}")

    # 模拟一段对话
    messages = [
        {"role": "user", "content": "帮我看看 config.py 的端口配置"},
        {"role": "assistant", "content": "好的，我来读一下", "type": "text"},
        {"role": "assistant", "content": "端口是 3000", "type": "text"},
    ]
    store.save_transcript(messages, meta={"goal": "查端口配置", "message_count": 3})

    print(f"  已保存 {len(messages)} 条消息")
    print(f"  Redis 后端: {'已连接' if store._get_redis() else '未连接（降级文件）'}")

    # 读回验证
    loaded, meta = store.load_transcript(sid)
    print(f"  读回 {len(loaded)} 条消息，goal = {meta.get('goal', '')}")


def demo_memory_milvus():
    """演示长期记忆：memory → Milvus 向量检索"""
    print()
    print("=" * 60)
    print("  长期记忆：memory → Milvus")
    print("=" * 60)

    from memory.store import MemoryStore
    from memory.types import Memory

    # 用临时目录，避免污染 mini-agent/memory/ 目录
    tmpdir = tempfile.mkdtemp(prefix="demo-memory-")
    store = MemoryStore(tmpdir)

    # 保存几条真实记忆
    memories = [
        Memory(
            name="user-pref-language",
            description="用户用中文交流，代码注释也用中文",
            content="用户偏好中文沟通。**Why:** 中文母语者。**How to apply:** 回复用中文，代码注释写中文。",
            memory_type="user",
        ),
        Memory(
            name="project-port-config",
            description="项目端口号配置在 config.py 的 PORT 变量",
            content="端口当前是 3000，改动要同时更新部署脚本。",
            memory_type="project",
        ),
        Memory(
            name="feedback-no-overengineering",
            description="用户要求不过度设计，只做被要求的功能",
            content="用户明确反对过度设计。**Why:** 之前因为加多余抽象被批评。**How to apply:** 只实现被要求的功能，不做推测性功能。",
            memory_type="feedback",
        ),
    ]

    for m in memories:
        store.save(m)
        print(f"  保存记忆: {m.name}")

    print(f"  Milvus 后端: 已写入 {len(memories)} 条")

    # 向量检索演示
    print()
    print("  向量检索演示:")
    queries = ["端口号", "用户喜欢用什么语言", "写代码要注意什么"]
    for q in queries:
        results = store.search_vector(q, top_k=2)
        print(f"    查询 '{q}':")
        for r in results:
            print(f"      → {r.name}: {r.description[:40]}")
        if not results:
            print("      → （无结果）")


if __name__ == "__main__":
    demo_session_redis()
    demo_memory_milvus()
    print()
    print("=" * 60)
    print("  完成！现在 Redis 里只有 1 个 session，Milvus 里只有 3 条记忆。")
    print("=" * 60)
