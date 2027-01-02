# v0.1.0 候选本地测试执行记录

2026-12-18，独立临时 SQLite 测试库，Python 3.12，当前执行环境预装 FastAPI、httpx。命令 `python -m unittest discover -s tests -v`：5 tests in 1.152s，OK；`python -m compileall -q src tests` Exit 0。

|测试|结果|
|---|---|
|test_course_visibility_and_roles|PASS|
|test_health_and_ui|PASS|
|test_login_invalid|PASS|
|test_student_isolation|PASS|
|test_submissions_idempotency_and_history|PASS|

仅证明本次本地集成检查；依赖锁定版本在 CI 尚待验证；没有实测覆盖率、并发、真实AI、WebSocket、完整数据导出、教师验收。GitHub Actions 和发布待下一关卡。首个演示仅使用合成账户，课程ID用作简化邀请码，不适合生产，需真实邀请码与会话失效机制后续完善。
