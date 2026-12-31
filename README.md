# classflow
人机协同课堂流程业务平台

## 独立初始化演示（UC-25）

在只安装 `requirements.txt` 依赖的环境中，可用 Mock AI 在空测试库上自动完成“建课与课时 → 配置 AI 规则 → 学生提交与 AI 提示 → AI 变式草稿 → 教师编辑审核 → 课时过程查询 → JSON 导出校验”的完整闭环。演示数据统一标记为合成/Mock 来源，仅用于独立验收，不作为真实教学效果证据。

```powershell
# 默认：使用自动清理的临时空库与临时导出目录
python scripts/initialize_demo.py

# 可选：指定空测试库、导出目录与报告文件（脚本不会删除已有业务数据）
python scripts/initialize_demo.py --db .\demo-empty.db --report .\demo-report.json
```

脚本向标准输出打印 UTF-8 JSON 报告：成功时退出码为 `0`，报告包含 `Completed`、耗时、15 分钟限制校验、各环节来源标注及导出下载/结构校验结果；数据库非空或运行环境异常时退出码为 `1`，并输出 `Failed` 报告与明确错误。仅当显式提供 `--db` 或 `--export-dir` 时保留对应数据库或导出产物。也可由教师账号调用 `POST /api/v1/demo/initialize` 触发同一闭环。
