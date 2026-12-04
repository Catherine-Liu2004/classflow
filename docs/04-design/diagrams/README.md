# ClassFlow UML 源文件

| 文件 | 内容 |
|---|---|
| class-diagram.md | 核心领域类图，覆盖 UC-01—UC-20 所涉及的核心实体及关系 |
| state-diagrams.md | Submission、Activity、AIInteraction、ExportJob 四张状态图，含异常路径 |
| sequence-diagrams.md | UC-01—UC-20 共 20 张顺序图，每个用例一张 |

## 使用方式
这些文件使用 Mermaid 源码，GitHub 可直接渲染 Markdown 中的 Mermaid 代码块。也可复制代码到 https://mermaid.live/ 预览或导出 SVG/PNG。

## 约定
- 用例编号与 `docs/03-requirements/use-case-catalog-v1.0.md` 一致。
- 图示为需求分析阶段模型，服务/实体细节应在详细设计时结合 API、数据库和教师反馈校准。
- 修改需求或用例时，必须通过 Issue + PR 同步更新图、SRS 和追溯矩阵。
