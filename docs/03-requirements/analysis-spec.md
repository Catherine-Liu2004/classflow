# 需求分析规约 v1.0 候选
状态：待人工评审（#35、#39、#40）；基于 #31 的 SRS v1.0，保留原需求编号。模型以 models/ 下每张图独立 PR 为准；旧 #32 保留草稿历史。需求变更依原流程。
## 分析范围
教师、学生、受控外部 AI 及下游分析系统。建议增设独立管理员（#40，需人工批准）：管理账号启停、不直接阅读学生记录。测试人员是非功能验证参与者，不是业务角色。
## 三个细化用例
### UC-06 发布学习任务（FR-PREP-01、FR-TEA-01）
参与者教师、学生、消息服务；前置：教师拥有课程及课时、已编排活动且待发布。主流程：选择课时→填写内容/顺序→校验教师权限、课时、题目审核→事务更新活动与分配→提交后通知→学生待办可见。异常：未审核题目/非法截止时间：拒绝；越权：403；通知失败：持久记录保留并允许刷新，通知可重试。后置：只有已提交事务的任务可见；重复发布不重复分配。验收 Given 合法草稿 When 教师发布 Then 授权学生看到任务，非成员看不到。
### UC-08 在线提交答案（FR-STU-02、FR-DATA-01）
参与者学生、任务服务、存储；前置：加入课程、活动已发布且未关闭。主流程：选择任务→填写答案→生成一次操作的幂等键→鉴权校验→数据库事务追加 Submission/attemptNo→返回 ID 和时间→刷新监控。异常：无权限或已关闭拒绝；网络超时重试同键返原结果，内容不同冲突；新的键保存第二次尝试；失败不覆盖历史。后置：每次真实提交独立记录。
### UC-14 请求 AI 提示（FR-STU-03、FR-AUTH-02）
参与者学生、教师授权、AI服务；前置：授权活动、学生属于课程。主流程：提交问题→检查授权→创建 Pending 交互（脱敏）→调用适配器→成功保存提示与时间→回显。异常：权限关停拒绝且不调用；超时保存 Failed 状态并提示重试；模型返回不当内容不自动评分或发布。后置：真实/模拟来源明确；已保存作答不受影响。
## 补充用例（SRS 已有需求的澄清，不新增业务承诺）
|编号|需求|主参与者|Given|When|Then|
|---|---|---|---|---|---|
|UC-21|FR-RES-03|教师/管理员候选|有标注来源的初始化包|执行导入|54课时目标数据可检索，失败回滚并说明|
|UC-22|FR-PREP-03、FR-AUTH-02|教师|管理活动|保存提示词、评分规则、AI开关|保存版本且学生请求按生效授权校验|
|UC-23|FR-STU-04|学生|本人已加入该课时|提交自评|独立记录内容、时间和本人ID|
|UC-24|FR-DATA-04|教师|有符合待确认模板的线下成绩文件|导入|校验知识点与成员后保存；错误行拒绝并报告；无课后在线作答|
|UC-25|FR-DEMO-01|教师/测试人员|空测试库及Mock|运行初始化演示|完整课堂闭环在15分钟内可演示；标明模拟|
|UC-26（候选）|CR-40|管理员|管理员已登录|启停学生账号|更新状态，非管理员403；管理员无学情阅读权限|
## CRC 职责协作
|类|职责|协作|
|---|---|---|
|User|身份与角色|Enrollment|
|Enrollment|课程成员授权|User、Course|
|Course|课程组织与拥有关系|Textbook、Enrollment|
|Textbook|教材层级|Unit|
|Unit|课时组织|Lesson|
|Lesson|封装教学课时|KnowledgePoint、Activity、LessonArchive|
|Material|教学资源元数据|Lesson|
|KnowledgePoint|教学目标关联|Lesson、Question|
|Activity|编排与发布状态|ActivityAssignment、Question|
|ActivityAssignment|学生任务分配|Activity、User、Submission|
|Question|题目与审核状态|QuestionVersion|
|QuestionVersion|不可变题目版本|Question|
|Submission|独立历次作答|ActivityAssignment、GradingRecord|
|GradingRecord|批改/评价历史|Submission|
|AIInteraction|AI问答上下文与来源|User、Activity、AIService|
|SelfAssessment|学生课时自评|Lesson、User|
|LessonArchive|课时封存|Lesson、ExportJob|
|ExportJob|生成与校验导出|LessonArchive、DataProvenance|
|DataProvenance|来源追溯|Lesson、ExportJob|
|AIService|外部生成/提示适配|AIInteraction、QuestionVersion|
|NotificationGateway|提交后通知|ActivityAssignment|
|AIConfig（补充）|授权及提示词版本|Activity、AIInteraction|
|OfflineGrade（补充）|线下成绩与知识点关联|User、KnowledgePoint|
## 评审自检（非人工签字）
- 既有20条功能、10条非功能验证，补充5条映射缺项，管理员独立候选。
- 4张状态图含异常，20张既有顺序图加5张补充顺序图；UC-26仅候选。
- 3个活动图描述上述主流程及异常；人工需按实际业务核对 UML 和需求。
- 未确认的导入格式、AI授权粒度、关闭/重试、最终schema停留候选。
