# ClassFlow 核心状态图（V1.0）

> 本文件含 4 张状态图。异常路径包含保存失败、权限拒绝、外部服务超时/失败、重试耗尽、人工处理和导出失败。

## 提交记录 Submission

```mermaid
stateDiagram-v2
[*] --> Draft
Draft --> Submitted : 学生提交
Draft --> Cancelled : 放弃/任务撤销
Submitted --> Grading : 创建批改任务
Submitted --> SubmissionError : 保存失败
SubmissionError --> Submitted : 重试成功/幂等校验
SubmissionError --> Draft : 恢复草稿
Grading --> Graded : 批改成功
Grading --> GradingFailed : AI/批改服务异常
GradingFailed --> Grading : 重试
GradingFailed --> PendingManualReview : 超过重试阈值
PendingManualReview --> Graded : 教师补录评价
Graded --> [*]
Cancelled --> [*]
note right of Submitted : 每次提交生成独立 ID，不覆盖历史
```

## 课堂活动 Activity

```mermaid
stateDiagram-v2
[*] --> Draft
Draft --> Configured : 关联资料/题目
Configured --> Published : 教师发布
Configured --> Draft : 校验失败/退回修改
Published --> InProgress : 课堂开始/学生作答
Published --> Suspended : 教师暂停
InProgress --> Suspended : 暂停/课堂中断
Suspended --> InProgress : 恢复
InProgress --> Completed : 教师结束
Published --> Cancelled : 教师撤销
Suspended --> Cancelled : 教师撤销
Completed --> Archived : 课时归档
Archived --> [*]
Cancelled --> [*]
```

## AI 交互 AIInteraction

```mermaid
stateDiagram-v2
[*] --> Requested
Requested --> PermissionChecked : 收到请求
PermissionChecked --> Rejected : 权限关闭/角色无权
PermissionChecked --> Processing : 权限通过
Processing --> Responded : AI 返回成功
Processing --> Timeout : 请求超时
Processing --> ServiceFailed : 服务不可用/错误
Timeout --> Processing : 策略允许时重试
ServiceFailed --> Processing : 重试
Timeout --> Failed : 超过重试阈值
ServiceFailed --> Failed : 超过重试阈值
Responded --> Persisted : 保存请求/响应/上下文
Failed --> Persisted : 保存失败状态和错误
Persisted --> [*]
Rejected --> [*]
note right of Rejected : 权限失败不得转发外部 AI
```

## 导出任务 ExportJob

```mermaid
stateDiagram-v2
[*] --> Created
Created --> Validating : 发起导出
Validating --> Rejected : 参数非法/无权访问
Validating --> Queued : 校验通过
Queued --> Exporting : 开始生成
Exporting --> Completed : JSON 生成并校验成功
Exporting --> Failed : 数据库/序列化/存储异常
Failed --> Queued : 修复后重试
Failed --> PermanentlyFailed : 超过重试阈值
Completed --> Downloaded : 用户下载
Downloaded --> [*]
Rejected --> [*]
PermanentlyFailed --> [*]
```
