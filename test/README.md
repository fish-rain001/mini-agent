# test/

测试、验收与演示脚本。全部从**项目根目录**运行：

```bash
python test/benchmark_framework.py
```

## 测试套件（不联网、不烧 token）

| 脚本 | 内容 |
|---|---|
| `benchmark_framework.py` | 框架核心逻辑 80 项：消息处理、压缩、权限、hook、工具注册等 |
| `benchmark_framework_extended.py` | 扩展 99 项：核心 benchmark 未覆盖的模块 |
| `test_resilience.py` | 容错兜底 15 组：重试退避、轮次上限、空响应、参数校验、中断、压缩失败、并发隔离、mailbox 并发、记忆生命周期、dream 回滚 |

三套加起来 194 项，改完代码跑这三个就够。

## 需要真实服务

| 脚本 | 依赖 | 内容 |
|---|---|---|
| `test_storage_connect.py` | Redis + Milvus | 连通性 + 基本读写 |
| `test_memory_e2e.py` | Milvus + BGE-M3 | 写记忆 → embed → 存 → 向量检索（首次会下载几百 MB 模型） |
| `clear_storage.py` | Redis + Milvus | 清空两边数据，跑演示前用 |

## 验收与演示（要 LLM API）

| 脚本 | 内容 |
|---|---|
| `verify_all.py` | 15 个功能模块逐项 PASS/FAIL/SKIP。**在目标项目目录里跑**：`cd <项目> && python <mini-agent>/test/verify_all.py` |

| `demo_showcase.py` | 综合演示，8 个阶段串起主要能力，输出即教学文档第 17 章的内容 |
| `demo_full_workflow.py` | 多 Agent 完整协作：worktree 隔离 + 任务队列自主认领 + mailbox 通信 + shutdown 协议 |

演示脚本默认写到 `E:\xqtd\demo-project-a`，用 `DEMO_PROJECT_DIR` 环境变量可以改。**不要让它们写进 mini-agent 源码树**——会在框架目录里留下 worktree 和运行时数据。

> ⚠️ `verify_all.py` 会往它所在的目录**写入测试数据**：一条 `verify-mem` 记忆（并改写 `memory/MEMORY.md`）、一个 `verify-agent` inbox、一份会话转录。所以**别在需要留档的项目里跑它**，找个临时目录：
>
> ```bash
> mkdir /tmp/verify && cd /tmp/verify && git init -q
> python <mini-agent>/test/verify_all.py
> ```
>
> 教学文档第 17 章记录的那份 demo 产物就被误跑一次 verify_all 污染过，事后按文件名清理才还原。

推荐顺序：

```bash
python test/clear_storage.py       # 清空存储
python test/demo_showcase.py       # 综合演示
```
