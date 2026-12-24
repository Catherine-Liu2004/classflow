# 概要设计规约 v1.0 候选
关联 #34。依据 SRS v1.0、分析规约、追溯矩阵。不是已评审定稿。
## 体系结构
采用浏览器/HTTP API/应用服务/仓储/数据库的模块化单体，教师和学生共用Web应用，不同路由和资源级授权；机房教师机（或本地服务器）提供服务。后端 FastAPI、Python 3.11+、SQLite（WAL/短事务，单机初版），前端轻量 HTML/JS；后续可迁移 PostgreSQL，避免提前微服务化。外部 AI 经 adapter，由服务器调用，Mock 与真实服务可替换；WebSocket 仅在第二增量实现，先轮询验证。
## 模块设计
|模块/设计ID|职责|需求|
|---|---|---|
|D01 Identity|登录、会话、角色、课程成员权限检查；管理员候选|FR-AUTH-01、NFR-08、CR-40|
|D02 Resource|教材/课时/知识点、资料、初始化|FR-RES-01~03、NFR-09/10|
|D03 Classroom|编排、发布、待办、追加提交、进度、评价|FR-PREP-01、FR-TEA-01/02、FR-STU-01/02|
|D04 AI|授权/配置、提示、变式候选、审核、日志；超时和脱敏|FR-AUTH-02、FR-PREP-02/03、FR-STU-03、FR-TEA-03|
|D05 Archive|自评、线下成绩、归档、导出与来源|FR-STU-04、FR-DATA-01~04、NFR-04/05/06/10|
|D06 Operations|初始化/Mock、健康检查、CI、异常恢复及性能|FR-DEMO-01、NFR-01~03/07|
## 实现分工
|设计模块|主要实现责任|增量|
|---|---|---|
|D01 Identity|@Catherine-Liu2004|A1、A3|
|D02 Resource|@Catherine-Liu2004|A1、A2|
|D03 Classroom|@2454304hzy|B1、B2、B3|
|D04 AI|@tongsir-9527|C1、C2|
|D05 Archive|@2454304hzy（自评/线下成绩）；@tongsir-9527（归档/导出）|B3、C3|
|D06 Operations|@Catherine-Liu2004（基础设施/部署）；@2454304hzy（课堂实时与性能）；@tongsir-9527（完整演示与 AI 异常）|A1、A3、B2、B3、C3|
分工不改变模块接口、SRS 范围或待审批状态。详见 [九次提交分工](../01-project/implementation-ownership.md)。
## 数据库概要
采用 ER 图 models/design/er.mmd；用户、课程、成员关系、课时、知识点、任务、分配、题目版本、作答、批改、AI交互、归档、来源、线下成绩等拆表。每表独立主键；非键字段依赖本表主键，成员(课程,学生)唯一，提交(活动,学生,attemptNo)唯一，幂等键按学生及活动唯一；批改依赖具体 submission_id，不重复维护学生/课程字段。可按数据库需要使用外键和索引(activity_id, student_id, submitted_at)，AI日志(lesson_id, student_id, created_at)，导出使用一致读事务。AI结果原始结构可保存JSON但关键关联必须列式。课程归属和教师所有权在服务端校验，不信任浏览器入参角色。
## API 契约
详见 api/openapi.yaml。错误格式统一 {detail: string}，401未认证、403越权、404不存在、409状态冲突/幂等键冲突、422参数无效、503外部服务失败；成功状态按契约。v0.1仅实现健康、登录、课程/任务、提交、统计切片；其余为后续约定，不宣称已实现。
## 安全与质量
会话凭证必须随机，密码散列；真实部署HTTPS，不将秘密/个人信息发给外部AI；严格资源范围隔离。重复请求通过唯一键及事务恢复。AI错误不影响提交；失败日志可追溯。归档文件包含 schema_version、exported_at、来源等字段，最终schema待下游确认。性能按测试计划验证而非宣称达标。
## 架构评审
备选与风险见 ADR；架构/接口签字待团队人工确认。
