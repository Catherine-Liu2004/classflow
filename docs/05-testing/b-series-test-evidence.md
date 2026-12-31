# B 系列候选实现测试证据

日期：2026-12-31。基线为 #45 首个运行切片与 main 最新文档；本节记录本地真实执行结果，
不声称 GitHub Actions 已运行，也不替代非作者人工评审或教师签字。

## 执行命令与环境

- `D:\classflow-venv`（Python 3.12.10，Windows 11，SQLite 3.49.1，FastAPI 0.115.6，
  Uvicorn 0.34.0，httpx 0.28.1，pydantic 2.14.4，pytest 9.2.0）。
- `python -m pytest -q`：**42 passed**（1 个 TestClient 弃用警告，不影响结果）。
- `python -m unittest discover -s tests -q`：**Ran 42 tests, OK**。
- `python -m compileall -q src tests`：退出码 0。
- 所有测试使用独立临时 SQLite 库和合成账号；测试不访问真实学生数据或外部 AI。

## 逐文件覆盖

| Issue | 测试文件 | 用例数 | 关键验证 |
|---|---|---:|---|
| #10 | `tests/test_app.py`（含迁移用例） | 11（累计） | 期限校验、课时归属、已加入学生可见、旧库 ALTER 迁移 |
| #11 | `tests/test_app.py` | 含上 | 仅已加入课程的 Published 任务；跨课程、角色、未加入均隔离 |
| #12 | `tests/test_app.py` | 含上 | 新提交/重放均返回原 student_id、submitted_at；客户端伪造 owner 被忽略 |
| #13 | `tests/test_app.py` | 含上 | 按 submitted_at,id 排序；学生只见本人且无 student_id |
| #27 | `tests/test_recovery.py` | 4 | 关闭重开客户端后已确认数据不丢；同键重试不重复；冲突/无效不污染；任务状态恢复字段 |
| #18 | `tests/test_progress.py` | 5 | 已交/未交去重计数、完成率、最近 5 条与时间；教师所有者隔离；TestClient WebSocket；50 连接实测另见性能报告 |
| #19 | `tests/test_submission_detail.py` | 3 | 教师可看指定学生历次答案/时间；他人与另一任务不混入；未作答/其他教师/学生拒绝 |
| #20 | `tests/test_feedback.py` | 2 | 评价追加到具体 submission；评分/标签/发布时间入库；越权/范围/空白输入拒绝 |
| #21 | `tests/test_student_feedback.py` | 3 | 学生仅见本人反馈（含他人文本不出现）、按发布时间倒序、筛选、角色边界、空态 |
| #22 | `tests/test_statistics.py` | 4 | total/submitted/pending、distinct (student,task) 完成率、每任务拆分、无任务零除保护、所有者隔离 |
| #26 | `tests/test_concurrency.py` | 2 | 16 同键并发只生成 1 行且仅 1 个 replayed=false；50 不同键并发 attempt 1..50 唯一且全部落库 |
| #90 | `tests/test_offline_grades.py` | 5 | JSON/CSV/文件上传、成员+知识点+分数校验、错误整批原子回滚及行号、模板/大小/权限、来源、不生成在线 submission |
| #91 | `tests/test_self_assessments.py` | 3 | 独立追加自评内容/时间/会话学生ID；学生只见本人、教师可看全部；加入课时校验；不混入在线提交 |

## 非功能实测

- `docs/05-testing/nfr-26-performance-evidence.md`：50 并发学生 60 秒 HTTP 混合负载共 5,568 请求、
  0 失败、p95 52.78 ms，1,142 个提交与落库行数一致；50 个真实 WebSocket 连接 p95 251.24 ms
  （从请求发出计），全部收到推送。均为本机临时库实测样本，不是生产容量保证。
- `docs/05-testing/nfr-07-recovery-evidence.md`：重连/重启模拟与边界说明。

## 未验证/未宣称

- 不代表 GitHub Actions 已执行或已通过；当前分支没有修改工作流文件。
- 不代表非作者人工评审、签字、正式打 Tag 或机房真实网络/数据验收。
- 未实测真实外部 AI、54 课时全量数据、长时间稳定性、断电故障注入及正式覆盖率；
  `deadline` 截止策略、评分量表、自评量表、正式线下成绩模板仍是待确认项。
