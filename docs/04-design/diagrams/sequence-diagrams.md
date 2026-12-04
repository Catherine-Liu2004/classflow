# ClassFlow 顺序图源文件（UC-01—UC-20）

> 每个片段与 `use-case-catalog-v1.0.md` 中同编号用例一一对应。所有图均展示主成功路径和关键异常路径。参与者和服务名称按 SRS V1.0 的角色与业务边界抽象。

## UC-01 用户登录与角色识别

```mermaid
sequenceDiagram
autonumber
actor A as 用户
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 身份服务
participant DB as 数据库
A->>UI: 输入账号密码
UI->>API: 提交 用户登录与角色识别 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 账号不存在、密码错误或账号停用时拒绝登录
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验凭证并读取角色
    API-->>UI: 返回会话与角色信息
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 账号不存在、密码错误或账号停用时拒绝登录
  end
end
```

## UC-02 创建与管理课程

```mermaid
sequenceDiagram
autonumber
actor A as 教师
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 课程服务
participant DB as 数据库
A->>UI: 提交课程基本信息
UI->>API: 提交 创建与管理课程 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 字段不合法或保存失败时提示
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验权限与必填字段并保存课程
    API-->>UI: 返回课程详情
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 字段不合法或保存失败时提示
  end
end
```

## UC-03 学生加入班级

```mermaid
sequenceDiagram
autonumber
actor A as 学生
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 班级服务
participant DB as 数据库
A->>UI: 输入班级邀请码
UI->>API: 提交 学生加入班级 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 邀请码无效、班级关闭或已加入时拒绝
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验邀请码、班级状态及重复加入
    API-->>UI: 创建 Enrollment 并返回结果
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 邀请码无效、班级关闭或已加入时拒绝
  end
end
```

## UC-04 管理课时与知识点

```mermaid
sequenceDiagram
autonumber
actor A as 教师
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 课时服务
participant DB as 数据库
A->>UI: 新增/编辑课时或知识点
UI->>API: 提交 管理课时与知识点 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 父级不存在、重复数据或保存失败时提示
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验权限、层级关系和字段
    API-->>UI: 保存并返回课时结构
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 父级不存在、重复数据或保存失败时提示
  end
end
```

## UC-05 管理教学资料

```mermaid
sequenceDiagram
autonumber
actor A as 教师
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 文件服务
participant DB as 数据库
A->>UI: 上传 PDF/文本并关联课时
UI->>API: 提交 管理教学资料 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 文件非法、超限或存储失败时拒绝
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验权限、文件类型/大小并存储
    API-->>UI: 保存 Material 及关联关系
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 文件非法、超限或存储失败时拒绝
  end
end
```

## UC-06 发布学习任务

```mermaid
sequenceDiagram
autonumber
actor A as 教师
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 课堂服务
participant DB as 数据库
A->>UI: 配置活动、资料、题目并发布
UI->>API: 提交 发布学习任务 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 配置缺失或通知失败时提示并允许重试
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验活动配置与发布权限
    API-->>UI: 更新活动状态并通知学生
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 配置缺失或通知失败时提示并允许重试
  end
end
```

## UC-07 查看待办任务

```mermaid
sequenceDiagram
autonumber
actor A as 学生
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 任务服务
participant DB as 数据库
A->>UI: 打开任务列表
UI->>API: 提交 查看待办任务 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 未加入课程、无任务或查询失败时显示空态/错误
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 按学生身份查询已发布任务
    API-->>UI: 返回任务及状态列表
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 未加入课程、无任务或查询失败时显示空态/错误
  end
end
```

## UC-08 在线提交答案

```mermaid
sequenceDiagram
autonumber
actor A as 学生
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 提交服务
participant DB as 数据库
A->>UI: 填写答案并点击提交
UI->>API: 提交 在线提交答案 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 重复请求幂等处理；任务关闭或保存失败时提示
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验任务状态、权限和答案格式
    API-->>UI: 创建独立 Submission 并返回凭证
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 重复请求幂等处理；任务关闭或保存失败时提示
  end
end
```

## UC-09 查看提交历史

```mermaid
sequenceDiagram
autonumber
actor A as 教师/学生
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 学情服务
participant DB as 数据库
A->>UI: 选择学生、课时或活动
UI->>API: 提交 查看提交历史 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 无记录返回空列表；越权时拒绝
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验访问权限并查询提交记录
    API-->>UI: 按时间返回提交及批改历史
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 无记录返回空列表；越权时拒绝
  end
end
```

## UC-10 实时课堂监控

```mermaid
sequenceDiagram
autonumber
actor A as 教师
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 实时消息服务
participant DB as 数据库
A->>UI: 打开课堂监控页
UI->>API: 提交 实时课堂监控 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 连接断开提示重连；重连后补拉状态
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验教师权限并订阅课时事件
    API-->>UI: 推送活动状态和学生进度
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 连接断开提示重连；重连后补拉状态
  end
end
```

## UC-11 查看作答详情

```mermaid
sequenceDiagram
autonumber
actor A as 教师
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 学情服务
participant DB as 数据库
A->>UI: 选择某学生某次提交
UI->>API: 提交 查看作答详情 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 提交不存在或无权限时返回错误
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验课程权限并读取提交及批改
    API-->>UI: 返回答案、时间、评分和错误标签
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 提交不存在或无权限时返回错误
  end
end
```

## UC-12 发布教师评价

```mermaid
sequenceDiagram
autonumber
actor A as 教师
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 评价服务
participant DB as 数据库
A->>UI: 填写评价并选择对应提交
UI->>API: 提交 发布教师评价 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 提交失效、内容非法或通知失败时提示
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验教师权限、提交归属和评价内容
    API-->>UI: 保存评价并通知学生
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 提交失效、内容非法或通知失败时提示
  end
end
```

## UC-13 查看学习反馈

```mermaid
sequenceDiagram
autonumber
actor A as 学生
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 反馈服务
participant DB as 数据库
A->>UI: 打开个人反馈页
UI->>API: 提交 查看学习反馈 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 无反馈显示空态；不得读取他人反馈
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 按当前用户查询本人评价与批改反馈
    API-->>UI: 返回反馈及关联任务
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 无反馈显示空态；不得读取他人反馈
  end
end
```

## UC-14 请求 AI 提示

```mermaid
sequenceDiagram
autonumber
actor A as 学生
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as AI 网关
participant DB as 数据库
A->>UI: 输入问题并提交
UI->>API: 提交 请求 AI 提示 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 权限关闭不调用外部服务；超时/错误记录失败
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 检查教师 AI 开关、学生权限和上下文
    API-->>UI: 调用 AI、保存交互并返回回答
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 权限关闭不调用外部服务；超时/错误记录失败
  end
end
```

## UC-15 查看 AI 交互记录

```mermaid
sequenceDiagram
autonumber
actor A as 教师
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 学情服务
participant DB as 数据库
A->>UI: 选择课时/学生/活动筛选条件
UI->>API: 提交 查看 AI 交互记录 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 无记录返回空列表；查询失败提示
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验教师权限并查询 AIInteraction
    API-->>UI: 返回请求、响应、时间及关联信息
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 无记录返回空列表；查询失败提示
  end
end
```

## UC-16 生成 AI 变式题

```mermaid
sequenceDiagram
autonumber
actor A as 教师
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as AI 网关
participant DB as 数据库
A->>UI: 选择原题、知识点、层次和数量
UI->>API: 提交 生成 AI 变式题 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 参数非法、超时或服务不可用时提示
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验参数与权限后调用 AI
    API-->>UI: 保存候选 QuestionVersion，状态待审核
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 参数非法、超时或服务不可用时提示
  end
end
```

## UC-17 审核 AI 生成题目

```mermaid
sequenceDiagram
autonumber
actor A as 教师
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 题库服务
participant DB as 数据库
A->>UI: 选择候选题通过/修改/驳回
UI->>API: 提交 审核 AI 生成题目 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 已处理或保存失败时提示冲突并刷新
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验审核权限及候选题状态
    API-->>UI: 通过则定稿；修改则新建版本；驳回则标记
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 已处理或保存失败时提示冲突并刷新
  end
end
```

## UC-18 查看班级统计

```mermaid
sequenceDiagram
autonumber
actor A as 教师
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 统计服务
participant DB as 数据库
A->>UI: 选择课程、课时和统计范围
UI->>API: 提交 查看班级统计 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 数据不足显示样本提示；聚合失败显示错误
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验权限并聚合提交/完成/反馈数据
    API-->>UI: 返回统计指标及更新时间
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 数据不足显示样本提示；聚合失败显示错误
  end
end
```

## UC-19 查询学习过程

```mermaid
sequenceDiagram
autonumber
actor A as 教师
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 学情服务
participant DB as 数据库
A->>UI: 选择学生、课时或活动范围
UI->>API: 提交 查询学习过程 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 部分数据缺失标注缺项；查询失败提示
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验权限并关联提交/批改/AI/自评事件
    API-->>UI: 按时间线返回过程记录
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 部分数据缺失标注缺项；查询失败提示
  end
end
```

## UC-20 导出学情 JSON

```mermaid
sequenceDiagram
autonumber
actor A as 教师
participant UI as ClassFlow 前端
participant API as 业务 API
participant S as 导出服务
participant DB as 数据库
A->>UI: 选择课时并发起导出
UI->>API: 提交 导出学情 JSON 请求
API->>API: 身份认证与权限校验
alt 权限或参数校验失败
  API-->>UI: 返回校验错误
  UI-->>A: 无权/参数错误拒绝；生成或存储失败允许重试
else 校验通过
  API->>S: 执行业务操作
  S->>DB: 读取/写入业务数据
  DB-->>S: 返回数据结果
  alt 业务处理成功
    S-->>API: 校验权限、数据范围和 Schema 版本
    API-->>UI: 生成并校验 JSON，返回下载地址
    UI-->>A: 展示处理结果
  else 业务或依赖异常
    S-->>API: 返回异常及错误码
    API-->>UI: 返回错误/重试状态
    UI-->>A: 无权/参数错误拒绝；生成或存储失败允许重试
  end
end
```
