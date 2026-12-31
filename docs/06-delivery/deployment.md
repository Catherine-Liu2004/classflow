# 部署方案
部署拓扑见 models/design/deployment.mmd。机房本地教师机（或小型服务器）运行 Uvicorn 与 FastAPI、SQLite 文件及资源/导出目录；学生机浏览器经教学内网 HTTP/HTTPS 访问；生产环境应加反向代理、HTTPS、访问日志及数据库备份。外部 AI 只由后端通过 HTTPS 访问，内网不可用时切换明确标记的 Mock。不可把真实数据/密钥提交公开仓库。
## v0.1.0 候选本地运行（须先合并并验证 #45/#46 或其后续替代实现）
在仓库根目录：
```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate; Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
uvicorn src.app:app --host 127.0.0.1 --port 8000
```
打开 http://127.0.0.1:8000；演示凭证仅本地合成数据，禁止公网部署 Demo 默认账号。先 teacher/teacher-demo 创建课程和发布任务；student/student-demo 按邀请码加入（课程 ID），提交两次；教师查看进度与历次记录。数据文件由 CLASSFLOW_DB 指定，默认 classflow-demo.db。首次启动初始化样例账号。使用独立文件可重置。
## 发布关卡
实际 CI 通过+独立人评审+验收演示，合并对应 PR 后才能打 v0.1.0。后续采用服务器部署，自动部署需获人工授权；目前不向真实机房/公网发布。回滚：停止服务，恢复前一 tag 和相应备份。
