# NFR-01/02/03 本地性能验证记录

日期：2026-12-31；关联 #26。以下仅为本次本机实测结果，不等同于生产容量承诺或人工验收结论。

## 环境与口径

- Windows 11 Home China（10.0.26300）、Intel Core Ultra 5 125H（14 核 18 线程）、约 32 GB 内存。
- Python 3.12.10、SQLite 3.49.1、FastAPI 0.115.6、Uvicorn 0.34.0、httpx 0.28.1、websockets 15.0.1。
- 单个 Uvicorn 进程、独立临时 SQLite WAL 数据库；仅合成账号。百分位采用 nearest-rank。
- HTTP 负载是 50 个并发模拟学生客户端、60 秒闭环请求，每请求后 0.25–0.75 秒思考间隔；
  读写混合为 student/tasks 30%、course/tasks 18%、本人提交历史 22%、本人反馈 10%、提交 20%。

## NFR-01 / NFR-02 结果

命令：

```text
python scripts/benchmark_classroom.py --duration 60 --users 50 \
  --report docs/05-testing/nfr-26-local-benchmark.json
```

实际运行 60.56 秒，共 5,568 次请求，全部 2xx，失败 0，吞吐 91.94 请求/秒。

| 对象 | 请求数 | p50 (ms) | p95 (ms) | p99 (ms) | 最大 (ms) |
|---|---:|---:|---:|---:|---:|
| 全部 | 5568 | 14.01 | 52.78 | 83.64 | 207.05 |
| GET /student/tasks | 1641 | 11.37 | 49.37 | 79.80 | 124.29 |
| GET /courses/{id}/tasks | 976 | 11.93 | 48.07 | 78.81 | 125.78 |
| GET /tasks/{id}/submissions | 1252 | 11.23 | 52.57 | 80.74 | 127.21 |
| GET /student/feedback | 557 | 11.67 | 51.93 | 83.03 | 156.24 |
| POST /tasks/{id}/submissions | 1142 | 20.08 | 59.93 | 104.53 | 207.05 |

本次样本中 p95 为 52.78 ms，低于 800 ms 目标。1,142 个成功提交响应与数据库中的
1,142 条 Submission 一致，尝试序号键全部唯一。脚本遇到非 2xx 会记录并让目标判定失败。

## NFR-03 WebSocket 推送

命令：

```text
python scripts/verify_websocket_latency.py --clients 50 \
  --report docs/05-testing/nfr-26-websocket-benchmark.json
```

同一教师任务建立 50 条真实 WebSocket 连接后，学生提交一次。50 条连接全部收到
`submitted=1` 的更新；从提交请求发出计时 p50 183.01 ms、p95 251.24 ms、最大 296.64 ms；
从提交响应返回后计时 p95 121.56 ms。低于 1 秒目标；服务端快照轮询间隔为 200 ms。
运行依赖已固定 `websockets==15.0.1`。

## 边界

测试未覆盖 54 课时完整数据量、外部 AI 延迟、真实机房网络、跨进程部署、长期稳定性或
真实学生数据；这些需按测试计划和人工验收单独执行。机器负载不同结果可能变化。
