# ClassFlow 核心领域类图（V1.0）

> Mermaid 源文件。此图是需求阶段领域模型，不等同于最终数据库 ER 图或代码类图。核心用例覆盖课程/课时管理、资源管理、任务发布、学生作答、批改反馈、AI 交互、教师监控、过程查询、统计和 JSON 归档导出。

```mermaid
classDiagram
direction LR
class User { +UUID id; +string username; +Role role; +bool active; +login() }
class Enrollment { +UUID id; +UUID userId; +UUID courseId; +string status }
class Course { +UUID id; +string name; +string grade }
class Textbook { +UUID id; +string title; +string publisher }
class Unit { +UUID id; +string title; +int sortOrder }
class Lesson { +UUID id; +string title; +string status; +datetime startedAt; +datetime endedAt }
class Material { +UUID id; +string name; +string fileType; +string storagePath }
class KnowledgePoint { +UUID id; +string name; +string description }
class Activity { +UUID id; +string title; +string type; +int sortOrder; +string status }
class ActivityAssignment { +UUID id; +UUID activityId; +UUID studentId; +datetime publishedAt; +string status }
class Question { +UUID id; +string stem; +string questionType; +string status }
class QuestionVersion { +UUID id; +UUID questionId; +int version; +string content; +string reviewStatus }
class Submission { +UUID id; +UUID activityId; +UUID studentId; +int attemptNo; +string answer; +string status; +datetime submittedAt }
class GradingRecord { +UUID id; +UUID submissionId; +decimal score; +string feedback; +string errorTags; +string graderType }
class AIInteraction { +UUID id; +UUID studentId; +UUID lessonId; +UUID activityId; +UUID submissionId; +string prompt; +string response; +string status; +datetime createdAt }
class SelfAssessment { +UUID id; +UUID studentId; +UUID lessonId; +string content; +datetime submittedAt }
class LessonArchive { +UUID id; +UUID lessonId; +string archiveStatus; +datetime archivedAt }
class ExportJob { +UUID id; +UUID lessonId; +string schemaVersion; +string status; +string filePath }
class DataProvenance { +UUID id; +string sourceType; +string sourceRef }
class AIService { <<external>> +generateQuestion(); +gradeSubmission(); +answerQuestion() }
class NotificationGateway { <<external>> +publishEvent() }
User "1" --> "0..*" Enrollment : joins
Course "1" --> "0..*" Enrollment : contains
Course "1" --> "1" Textbook : uses
Textbook "1" --> "1..*" Unit : organizes
Unit "1" --> "1..*" Lesson : contains
Lesson "1" --> "0..*" KnowledgePoint : covers
Lesson "1" --> "0..*" Material : references
Lesson "1" --> "0..*" Activity : contains
Activity "1" --> "0..*" Question : uses
Question "1" --> "1..*" QuestionVersion : versions
Activity "1" --> "0..*" ActivityAssignment : publishes
User "1" --> "0..*" ActivityAssignment : receives
ActivityAssignment "1" --> "0..*" Submission : collects
User "1" --> "0..*" Submission : submits
Submission "1" --> "0..*" GradingRecord : gradedAs
User "1" --> "0..*" AIInteraction : asks
Lesson "1" --> "0..*" AIInteraction : records
Activity "1" --> "0..*" AIInteraction : context
Submission "0..1" --> "0..*" AIInteraction : relatedTo
User "1" --> "0..*" SelfAssessment : writes
Lesson "1" --> "0..*" SelfAssessment : collects
Lesson "1" --> "0..1" LessonArchive : archivedAs
Lesson "1" --> "0..*" ExportJob : exports
Lesson "1" --> "0..*" DataProvenance : tracks
AIService ..> AIInteraction : responds
AIService ..> GradingRecord : grades
NotificationGateway ..> ActivityAssignment : notifies
```

## 建模说明
- User 通过 Enrollment 加入 Course；Course 按 Textbook、Unit、Lesson 组织。
- Lesson 聚合 Material、KnowledgePoint、Activity；Activity 关联 Question 及 QuestionVersion。
- ActivityAssignment 面向学生发布任务；每次 Submission 独立留痕，并关联 GradingRecord。
- AIInteraction 可关联学生、课时、活动及可选的某次 Submission。
- SelfAssessment、LessonArchive、ExportJob 和 DataProvenance 支持过程记录与课后归档。
- AIService、NotificationGateway 为外部/适配服务，不是平台核心业务实体。
- 管理员角色、成绩数据导入格式、AI 交互与具体提交的强制关联等仍以 SRS 待确认事项为准。
