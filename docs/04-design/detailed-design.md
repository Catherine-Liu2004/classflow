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
