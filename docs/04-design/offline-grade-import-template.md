# 线下成绩导入模板与校验约定（候选 v1）

关联 #90（UC-24、FR-DATA-04）。SRS Q08 的正式文件格式仍待教师/导师确认；本文件仅记录
当前实现采用的 `offline-grades-v1` 候选模板，不将候选约定声称为已确认基线。

## 权限与边界

- 仅课程所有者教师可导入或查看线下成绩；学生、其他教师均返回 403。
- 导入前必须在课程知识点登记中创建知识点：`POST /api/v1/courses/{course_id}/knowledge-points`。
- 线下成绩只写入 `offline_grades` 并保存来源（`offline_import` / `线下作业成绩（教师导入）`）；
  不创建任务或在线 Submission，不改变学生端在线作答记录。
- 任一数据行、成员或知识点不合法时，整批拒绝（HTTP 422），`detail.errors` 按 1 起算的
  **数据行号**报告问题，不产生部分导入；文件最大 2 MiB，最多 1000 行。

## JSON 模板

`POST /api/v1/courses/{course_id}/offline-grades/import`：

```json
{
  "template_version": "offline-grades-v1",
  "rows": [
    {"student_username": "student", "knowledge_point": "排序", "score": 85}
  ]
}
```

- `template_version` 必须为 `offline-grades-v1`，不允许多余字段。
- `student_username` 必须是本课程已加入的学生账号；`knowledge_point` 必须是本课程已登记
  的知识点名称；`score` 为 0–100 的数值（当前候选量表，正式量表待确认）。

## CSV / JSON 文件

`POST /api/v1/courses/{course_id}/offline-grades/import-file`（multipart 字段 `file`）。

CSV 表头必须严格为 `student_username,knowledge_point,score`，使用 UTF-8（可带 BOM）：

```csv
student_username,knowledge_point,score
student,排序,88
student2,二分查找,76.5
```

也可上传与 JSON 模板同结构的 `.json` 文件；其他扩展名返回 415。未知表头、非法数字、
缺列、未知成员/知识点或越界分数均拒绝整批并报告行号。

成功响应：HTTP 201，包含 `import_id`、`course_id`、`template_version`、`imported_rows`、
`filename`、`source_type`、`source_label`、`imported_at` 与写入后的 `records`。
`GET /api/v1/courses/{course_id}/offline-grades` 可查询该课程的导入记录。
