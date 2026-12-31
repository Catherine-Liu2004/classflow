# NFR-07 提交恢复验证记录

日期：2026-12-31；关联 #27（NFR-003）。

## 验证方式

使用独立临时 SQLite 数据库和 FastAPI `TestClient`。提交成功后关闭客户端及
lifespan，再以同一数据库启动新的客户端，模拟断网重连后丢失的内存状态。
测试只使用合成账号，不涉及真实课堂数据或真实网络链路。

执行命令：

```text
python -m pytest -q tests/test_recovery.py tests/test_app.py
```

结果：`15 passed`。

## 覆盖点

- 已确认提交在关闭并重开客户端后仍可按本人提交历史读取，数据库记录 ID 不变。
- `GET /api/v1/student/tasks` 返回 `submitted`、`submission_count`、
  `latest_submission_id`、`latest_attempt` 和 `latest_submitted_at`，刷新即可恢复任务状态。
- 响应丢失后用相同幂等键重试返回原提交的 ID、提交人和时间（`replayed=true`），
  历史与进度不会重复计数。
- 相同幂等键提交不同内容返回 409，非法请求返回 422，均不覆盖或新增确认数据。
- 浏览器端把未确认提交的答案与幂等键保存在标签页本地；刷新或 `online` 事件后
  使用同一幂等键重试，成功或收到明确 4xx 响应后清理待重试记录。

## 边界

这是应用重启/客户端重连层面的自动化验证，不等同于真实网络断连、浏览器兼容性、
SQLite 故障注入或正式性能验收。真实网络与机房环境仍需按要求人工验收。
