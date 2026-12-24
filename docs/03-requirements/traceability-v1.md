# ClassFlow 需求—用例—模型—设计—测试追溯矩阵 v1

|SRS需求|用例|Issue|类/模型元素|顺序/行为模型|设计|验收测试| 提交批次 | 主要负责人 |
|---|---|---|---|---|---|---|---|---|
|FR-AUTH-01|UC-01|#5|User|models/analysis/sequence/UC-01-用户登录-角色识别.mmd|D01|AT-UC-01| A1 | @Catherine-Liu2004 |
|FR-RES-02|UC-02|#6|Course, Enrollment|models/analysis/sequence/UC-02-创建-管理课程.mmd|D02|AT-UC-02| A1 | @Catherine-Liu2004 |
|FR-AUTH-01|UC-03|#7|Enrollment, Course|models/analysis/sequence/UC-03-学生加入班级.mmd|D01|AT-UC-03| A1 | @Catherine-Liu2004 |
|FR-RES-02|UC-04|#8|Lesson, KnowledgePoint, Unit, Textbook|models/analysis/sequence/UC-04-管理课时-知识点.mmd|D02|AT-UC-04| A2 | @Catherine-Liu2004 |
|FR-RES-01|UC-05|#9|Material, Lesson|models/analysis/sequence/UC-05-管理教学资料.mmd|D02|AT-UC-05| A2 | @Catherine-Liu2004 |
|FR-PREP-01、FR-TEA-01|UC-06|#10|Activity, ActivityAssignment, QuestionVersion|models/analysis/sequence/UC-06-发布学习任务.mmd; models/analysis/activity-UC-06.mmd|D03|AT-UC-06| B1 | @2454304hzy |
|FR-STU-01|UC-07|#11|Activity, ActivityAssignment|models/analysis/sequence/UC-07-查看待办任务.mmd|D03|AT-UC-07| B1 | @2454304hzy |
|FR-STU-02、FR-DATA-01|UC-08|#12|Submission, ActivityAssignment|models/analysis/sequence/UC-08-在线提交答案.mmd; models/analysis/activity-UC-08.mmd|D03|AT-UC-08| B1 | @2454304hzy |
|FR-TEA-02、FR-DATA-01|UC-09|#13|Submission|models/analysis/sequence/UC-09-查看提交历史.mmd|D03|AT-UC-09| B1 | @2454304hzy |
|FR-TEA-02|UC-10|#18|Submission, ActivityAssignment|models/analysis/sequence/UC-10-实时课堂监控.mmd|D03|AT-UC-10| B2 | @2454304hzy |
|FR-TEA-02|UC-11|#19|Submission, GradingRecord|models/analysis/sequence/UC-11-查看作答详情.mmd|D03|AT-UC-11| B2 | @2454304hzy |
|FR-TEA-02|UC-12|#20|GradingRecord|models/analysis/sequence/UC-12-发布教师评价.mmd|D03|AT-UC-12| B2 | @2454304hzy |
|FR-TEA-02|UC-13|#21|GradingRecord, User|models/analysis/sequence/UC-13-查看学习反馈.mmd|D03|AT-UC-13| B2 | @2454304hzy |
|FR-STU-03、FR-AUTH-02|UC-14|#14|AIInteraction, AIService|models/analysis/sequence/UC-14-请求AI提示.mmd; models/analysis/activity-UC-14.mmd|D04|AT-UC-14| C1 | @tongsir-9527 |
|FR-TEA-03、FR-DATA-01|UC-15|#15|AIInteraction|models/analysis/sequence/UC-15-查看AI交互记录.mmd|D04|AT-UC-15| C1 | @tongsir-9527 |
|FR-PREP-02|UC-16|#16|Question, QuestionVersion, AIService|models/analysis/sequence/UC-16-生成AI变式题.mmd|D04|AT-UC-16| C2 | @tongsir-9527 |
|FR-PREP-02|UC-17|#17|QuestionVersion|models/analysis/sequence/UC-17-审核AI生成题目.mmd|D04|AT-UC-17| C2 | @tongsir-9527 |
|FR-TEA-02|UC-18|#22|ActivityAssignment, Submission|models/analysis/sequence/UC-18-查看班级统计.mmd|D03|AT-UC-18| B3 | @2454304hzy |
|FR-TEA-02、FR-TEA-03、FR-DATA-01|UC-19|#23|LessonArchive, AIInteraction, Submission|models/analysis/sequence/UC-19-查询学习过程.mmd|D05|AT-UC-19| C3 | @tongsir-9527 |
|FR-DATA-02、FR-DATA-03|UC-20|#24|ExportJob, LessonArchive, DataProvenance|models/analysis/sequence/UC-20-导出学情JSON.mmd|D05|AT-UC-20| C3 | @tongsir-9527 |
|FR-RES-03|UC-21|#87|Source package, DataProvenance|models/analysis/sequence/UC-21.mmd|D02|AT-UC-21| A2 | @Catherine-Liu2004 |
|FR-PREP-03、FR-AUTH-02|UC-22|#88|Activity, AIConfig|models/analysis/sequence/UC-22.mmd|D04|AT-UC-22| C2 | @tongsir-9527 |
|FR-STU-04|UC-23|#91|SelfAssessment, Lesson, User|models/analysis/sequence/UC-23.mmd|D05|AT-UC-23| B3 | @2454304hzy |
|FR-DATA-04|UC-24|#90|OfflineGrade, KnowledgePoint, User|models/analysis/sequence/UC-24.mmd|D05|AT-UC-24| B3 | @2454304hzy |
|FR-DEMO-01|UC-25|#89|Lesson, Activity, Submission, ExportJob, DataProvenance|models/analysis/sequence/UC-25.mmd|D06|AT-UC-25| C3 | @tongsir-9527 |
|CR-40（候选）|UC-26|#40|User|models/analysis/use-cases.puml|D01|AT-UC-26，待审批| A3 | @Catherine-Liu2004 |

## 非功能需求
主要负责人承担跨模块验证协调；NFR-07 由 B 验证提交恢复，C2 验证 AI 异常恢复，A3 提供事务与数据库约束支持。
|SRS|验证用例|旧Issue/新细化|模型/设计|测试| 提交批次 | 主要负责人 |
|---|---|---|---|---|---|---|
|NFR-01|NUC-01|#26、#36|Classroom / D06|AT-NUC-01| B3 | @2454304hzy |
|NFR-02|NUC-02|#26、#36|Classroom / D06|AT-NUC-02| B3 | @2454304hzy |
|NFR-03|NUC-03|#26、#36|NotificationGateway / D06|AT-NUC-03| B2 | @2454304hzy |
|NFR-04|NUC-04|#36、#36|AIInteraction / D04|AT-NUC-04| C2 | @tongsir-9527 |
|NFR-05|NUC-05|#36、#36|AIInteraction / D04|AT-NUC-05| C2 | @tongsir-9527 |
|NFR-06|NUC-06|#28、#36|ExportJob / D05|AT-NUC-06| C3 | @tongsir-9527 |
|NFR-07|NUC-07|#27、#36|Submission / AIInteraction 状态图 / D03/D04|AT-NUC-07| B1 | @2454304hzy |
|NFR-08|NUC-08|#25、#36|User / Enrollment / D01|AT-NUC-08| A3 | @Catherine-Liu2004 |
|NFR-09|NUC-09|#36、#36|Material / D02|AT-NUC-09| A2 | @Catherine-Liu2004 |
|NFR-10|NUC-10|#28、#36|DataProvenance / D05|AT-NUC-10| C3 | @tongsir-9527 |
