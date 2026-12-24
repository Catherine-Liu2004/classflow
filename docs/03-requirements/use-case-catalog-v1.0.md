# ClassFlow 用例目录 V1.0


| 用例编号 | 用例名称 | 主要参与者 | 关联需求 | 提交批次 | 主要负责人 |
|---|---|---|---|---|---|
| UC-01 | 用户登录与角色识别 | 教师、学生 | FR-AUTH-01 | A1 | @Catherine-Liu2004 |
| UC-02 | 创建与管理课程 | 教师 | FR-RES-02 | A1 | @Catherine-Liu2004 |
| UC-03 | 学生加入班级 | 学生、教师 | FR-AUTH-01 | A1 | @Catherine-Liu2004 |
| UC-04 | 管理课时与知识点 | 教师 | FR-RES-02 | A2 | @Catherine-Liu2004 |
| UC-05 | 管理教学资料 | 教师 | FR-RES-01 | A2 | @Catherine-Liu2004 |
| UC-06 | 发布学习任务 | 教师 | FR-PREP-01、FR-TEA-01 | B1 | @2454304hzy |
| UC-07 | 查看待办任务 | 学生 | FR-STU-01 | B1 | @2454304hzy |
| UC-08 | 在线提交答案 | 学生 | FR-STU-02、FR-DATA-01 | B1 | @2454304hzy |
| UC-09 | 查看提交历史 | 教师、学生 | FR-TEA-02、FR-DATA-01 | B1 | @2454304hzy |
| UC-10 | 实时课堂监控 | 教师 | FR-TEA-02 | B2 | @2454304hzy |
| UC-11 | 查看作答详情 | 教师 | FR-TEA-02 | B2 | @2454304hzy |
| UC-12 | 发布教师评价 | 教师 | FR-TEA-02 | B2 | @2454304hzy |
| UC-13 | 查看学习反馈 | 学生 | FR-TEA-02 | B2 | @2454304hzy |
| UC-14 | 请求 AI 提示 | 学生、AI 外部服务 | FR-STU-03、FR-AUTH-02 | C1 | @tongsir-9527 |
| UC-15 | 查看 AI 交互记录 | 教师 | FR-TEA-03、FR-DATA-01 | C1 | @tongsir-9527 |
| UC-16 | 生成 AI 变式题 | 教师、AI 外部服务 | FR-PREP-02 | C2 | @tongsir-9527 |
| UC-17 | 审核 AI 生成题目 | 教师 | FR-PREP-02 | C2 | @tongsir-9527 |
| UC-18 | 查看班级统计 | 教师 | FR-TEA-02 | B3 | @2454304hzy |
| UC-19 | 查询学习过程 | 教师 | FR-TEA-02、FR-TEA-03、FR-DATA-01 | C3 | @tongsir-9527 |
| UC-20 | 导出学情 JSON | 教师、下游分析系统 | FR-DATA-02、FR-DATA-03 | C3 | @tongsir-9527 |
| NUC-01 | 并发容量验证 | 测试人员 | NFR-01 | B3 | @2454304hzy |
| NUC-02 | 页面响应验证 | 测试人员 | NFR-02 | B3 | @2454304hzy |
| NUC-03 | 实时消息延迟验证 | 测试人员 | NFR-03 | B2 | @2454304hzy |
| NUC-04 | AI 交互日志容量验证 | 测试人员 | NFR-04 | C2 | @tongsir-9527 |
| NUC-05 | 日志查询性能验证 | 测试人员 | NFR-05 | C2 | @tongsir-9527 |
| NUC-06 | 数据导出性能验证 | 测试人员 | NFR-06 | C3 | @tongsir-9527 |
| NUC-07 | 异常恢复与数据完整性验证 | 测试人员 | NFR-07 | B1 | @2454304hzy |
| NUC-08 | 角色权限与数据隔离验证 | 测试人员 | NFR-08 | A3 | @Catherine-Liu2004 |
| NUC-09 | 文件及接口异常验证 | 测试人员 | NFR-09 | A2 | @Catherine-Liu2004 |
| NUC-10 | 数据来源追溯验证 | 测试人员 | NFR-10 | C3 | @tongsir-9527 |

> 2026-12-24：补充开发分工，UC-21 至 UC-25 见完整追溯矩阵（UC-26 已排除本期，保留历史编号）。
