# ClassFlow｜人机协同课堂全流程业务平台

面向高中信息科技机房，支持课前备课、任务发布、学生作答、AI辅助、过程归档及标准化 JSON 导出。课程设计采用三增量、两轮以上迭代的敏捷增量模型；先规格、后实现、再验证，不把演示数据当作真实教学数据。

## 文档入口
- [九次增量提交与实现分工](docs/01-project/implementation-ownership.md)
- [项目章程](docs/01-project/project-proposal.md)、[调研计划](docs/02-research/research-plan.md)、[调研报告](docs/02-research/research-report.md)
- [SRS v1.0](docs/03-requirements/SRS-v1.0.md)（候选基线，人工评审后发布）、[需求分析规约](docs/03-requirements/analysis-spec.md)、[追溯矩阵](docs/03-requirements/traceability-v1.md)
- [模型索引](models/README.md)、[概要设计](docs/04-design/architecture.md)、[详细设计](docs/04-design/detailed-design.md)、[接口契约](api/openapi.yaml)
- [迭代计划](docs/07-management/iteration-plan.md)、[测试计划](docs/05-testing/test-plan.md)、[部署说明](docs/06-delivery/deployment.md)
- [评审状态](docs/07-management/review-register.md)、[AI 使用记录](docs/07-management/ai-use-report.md)

## 独立初始化演示（UC-25）

在只安装 `requirements.txt` 依赖的环境中，可用 Mock AI 在空测试库上自动完成“建课与课时 → 配置 AI 规则 → 学生提交与 AI 提示 → AI 变式草稿 → 教师编辑审核 → 课时过程查询 → JSON 导出校验”的完整闭环。演示数据统一标记为合成/Mock 来源，仅用于独立验收，不作为真实教学效果证据。

```powershell
# 默认：使用自动清理的临时空库与临时导出目录
python scripts/initialize_demo.py

# 可选：指定空测试库、导出目录与报告文件（脚本不会删除已有业务数据）
python scripts/initialize_demo.py --db .\demo-empty.db --report .\demo-report.json
```

脚本向标准输出打印 UTF-8 JSON 报告：成功时退出码为 `0`，报告包含 `Completed`、耗时、15 分钟限制校验、各环节来源标注及导出下载/结构校验结果；数据库非空或运行环境异常时退出码为 `1`，并输出 `Failed` 报告与明确错误。仅当显式提供 `--db` 或 `--export-dir` 时保留对应数据库或导出产物。也可由教师账号调用 `POST /api/v1/demo/initialize` 触发同一闭环。
