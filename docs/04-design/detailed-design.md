# 详细设计规约 v1.0 候选
关联 #38；设计ID对应概要设计，接口以 OpenAPI 为准。实现范围仅教师、学生登录（#40 已关闭）；C01 由 B1/B2/B3 主责，C02 由 C1/C2 主责，C03 的自评/线下成绩由 B3、归档与导出由 C3 主责。基础设施及资源依赖 A1/A2/A3。
## C01 ClassroomService (D03, UC-06/07/08/09/10)
接口 publish(course, title)、listTasks(course)、submit(task, answer, key)、progress(task)。输入经 Pydantic 类型验证；服务层鉴权（角色、课程所有者/成员）、仓储事务；请求不得携带可信学生 ID，从会话派生。发布先检查课程归属，插入任务；待办依据成员查询。提交检查当前任务状态及成员，开启短写事务；同键同内容返回已有 ID，同键内容不同 409，不同键生成 attemptNo=max+1、写入、提交。数据库唯一约束防止并发重复；失败回滚；统计按已提交 DISTINCT 学生与成员总人数，避免按提交次数重复计数。响应返回真实 submission ID；没有收到响应可用同键重试。首个切片候选使用浏览器刷新/轮询，实时 WebSocket 后续实现。
测试：AT-UC-06/07/08/09/10，TC-IDEMP-01、TC-AUTH-01。
## C02 AIInteractionService (D04, UC-14/15/16/17/22)
接口 requestHint(activity, prompt, requestId)、configure(activity, rule, aiEnabled)、generateVariants(params)、reviewQuestion(id, version, decision)。调用前做授权及成员判定，写入 Pending 和上下文；超时控制(建议5s)；脱敏后发给 AIAdapter；成功/失败状态、模型来源、时间入库；重复请求用 requestId 去重，失败可新请求。候选题以草稿 QuestionVersion 写入，教师确认后才成为可用版本；生成失败不产生已审核题。提示非直接答案，外部服务无法保证内容正确，教师复核。Mock 标记 simulated。真实服务密钥仅环境变量。测试 AT-UC-14/15/16/17/22、AT-NUC-07/08。
## C03 ExportService (D05, UC-19/20/23/24)
createExport(lesson), runJob, download(job)；先检查课时所有权，读取一致快照；聚合活动、成员、历次作答、批改、自评、AI与来源，保留ID与schema_version；临时文件校验后原子替换；失败保留错误状态，不返回半成品；下载再次鉴权。线下成绩导入先校验列、知识点、成员，未知模板拒绝，格式待接口评审。测试 AT-UC-19/20/23/24、AT-NUC-06/10。
## 部署
见 models/design/deployment.mmd 与部署说明。组件图见 models/design/component-classroom.mmd、component-ai.mmd。评审单在 review-register.md；人工签字未完成。

## B 系列实现落点（2026-12-31 候选实现）
本节记录 #10–#13、#18–#22、#26、#27、#90、#91 的代码落点，供 #38 评审；不改变
SRS v1.0 的待确认事项，也不表示人工评审或签字已完成。接口明细以 `api/openapi.yaml`
和 `docs/04-design/offline-grade-import-template.md` 为准。

### 数据与迁移
- `lessons(id, course_id, title, created_by, created_at)`：B1 为“课时”提供最小落点；
  `tasks.lesson_id` 为可空外键，`tasks.deadline` 为可空 ISO-8601 文本。旧库用
  `ALTER TABLE` 补列，既有任务归入课程“默认课时”；发布时可显式指定本校课时。
- `grading_records(id, submission_id, teacher_id, feedback, score, error_tags, created_at)`：
  每次教师确认发布追加一条，不覆盖旧评价；`submission_id` 必须存在，`error_tags` 存 JSON 文本。
- `knowledge_points(id, course_id, name, …)` 与 `offline_grade_imports`、`offline_grades`：
  导入先校验模板、课程成员和已登记知识点，再用一个事务写入 import 批次与成绩；
  任一错误行整批回滚并向 `detail.errors` 报告数据行号。来源固定标注为教师导入的线下成绩。
- `self_assessments(id, lesson_id, student_id, content, submitted_at)`：每次学生提交保存
  独立记录；学生 ID 只从会话派生，不与在线 Submission 混表。
- 提交、历史、评价、自评、成绩与导入等查询路径增加索引；SQLite WAL 和短写事务保持不变。

### 服务与接口
- **C01/D03（B1，UC-06–09、NUC-07）**：`POST/GET /api/v1/courses/{id}/lessons`、
  `POST/GET /api/v1/courses/{id}/tasks`（期限校验、课时归属）、`GET /api/v1/student/tasks`
  （仅已加入课程的 Published 任务，并带最新提交状态）、
  `POST/GET /api/v1/tasks/{id}/submissions`（幂等回执含 student_id/submitted_at；
  学生历史仅本人且不返回 student_id）、`GET /api/v1/student/feedback`。
- **C01/D03（B2，UC-10–13、NUC-03）**：`GET /api/v1/tasks/{id}/progress` 返回 distinct
  已交/未交人数、准确完成率、最近 5 条记录与更新时间；
  `GET /api/v1/tasks/{id}/students/{student_id}/submissions` 供教师看单人历次作答及评价；
  `POST /api/v1/submissions/{id}/feedback` 发布评价；WebSocket
  `/api/v1/ws/tasks/{id}/progress?token=…` 仅教师可连，连接先发快照，之后每 200 ms
  检查变化并推送（会话变化/断开时结束；token 仅经查询参数因浏览器 WS 限制）。
- **C01/D03/D05（B3，UC-18、UC-23、UC-24、NUC-01/02）**：
  `GET /api/v1/courses/{id}/statistics`（`/stats` 兼容别名）按 distinct 学生计数并给出
  每任务与整体 (学生,任务) 完成率；`POST/GET /api/v1/lessons/{id}/self-assessments`；
  知识点登记及线下成绩 JSON/CSV 导入接口见 OpenAPI 和候选模板文档。
- **权限与验证**：所有教师接口校验课程所有者，所有学生接口校验角色与会话并从
  enrollments 限定范围；`401/403/404/409/422/413/415` 均有回归测试。
  `GET /api/v1/tasks/{id}/progress` 和 WebSocket 只允许课程教师；学生访问或提交
  其他学生记录不返回受保护内容。

### 验证与已知边界
- 测试实现与结果：`tests/test_app.py`、`test_recovery.py`、`test_progress.py`、
  `test_submission_detail.py`、`test_feedback.py`、`test_student_feedback.py`、
  `test_statistics.py`、`test_concurrency.py`、`test_offline_grades.py`、
  `test_self_assessments.py`，共 42 个测试（2026-12-31 本机 pytest/unittest 通过）。
- 性能证据：`docs/05-testing/nfr-26-performance-evidence.md` 及两份 JSON 报告；
  是单机临时 SQLite 的实测样本，不替代机房/正式环境验收。
- `deadline` 只做格式与发布归属校验，不擅自规定 Q03 的截止提交策略；
  线下成绩 0–100 模板、自评量表和评分规则属 Q07/Q08 候选约定，待教师确认；
  当前 WebSocket 为单进程快照轮询推送，不宣称多进程扩展或人工验收通过。
