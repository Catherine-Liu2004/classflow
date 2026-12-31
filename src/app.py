"""AI-assisted demonstration slice. Synthetic data only; no production authentication."""
import os, sqlite3, secrets, hashlib, hmac
from contextlib import contextmanager, asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Header, Depends
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

DB = os.environ.get("CLASSFLOW_DB", "classflow-demo.db")

@contextmanager
def db():
    c = sqlite3.connect(DB, timeout=5)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()

def password_hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120000).hex()

def initialize():
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, salt TEXT NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id));
        CREATE TABLE IF NOT EXISTS courses(id INTEGER PRIMARY KEY, name TEXT NOT NULL, teacher_id INTEGER NOT NULL REFERENCES users(id));
        CREATE TABLE IF NOT EXISTS enrollments(course_id INTEGER REFERENCES courses(id), student_id INTEGER REFERENCES users(id), PRIMARY KEY(course_id,student_id));
        CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id), title TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Published');
        CREATE TABLE IF NOT EXISTS submissions(id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id), student_id INTEGER NOT NULL REFERENCES users(id), answer TEXT NOT NULL, idem TEXT NOT NULL, attempt INTEGER NOT NULL, submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(task_id,student_id,idem), UNIQUE(task_id,student_id,attempt));
        CREATE TABLE IF NOT EXISTS ai_configs(task_id INTEGER PRIMARY KEY REFERENCES tasks(id), enabled INTEGER NOT NULL DEFAULT 0, prompt TEXT NOT NULL DEFAULT '', scoring_rule TEXT NOT NULL DEFAULT '', version INTEGER NOT NULL DEFAULT 1, updated_by INTEGER REFERENCES users(id), updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS ai_config_versions(id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id), version INTEGER NOT NULL, enabled INTEGER NOT NULL, prompt TEXT NOT NULL DEFAULT '', scoring_rule TEXT NOT NULL DEFAULT '', updated_by INTEGER REFERENCES users(id), updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(task_id, version));
        CREATE TABLE IF NOT EXISTS ai_interactions(id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id), student_id INTEGER NOT NULL REFERENCES users(id), prompt TEXT NOT NULL, response TEXT, status TEXT NOT NULL, source_type TEXT NOT NULL DEFAULT 'mock', ai_config_version INTEGER, asked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, replied_at TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        """)
        # Lightweight migration for databases created before US-088 added versioned AI rules.
        config_columns = {row["name"] for row in c.execute("PRAGMA table_info(ai_configs)")}
        if "scoring_rule" not in config_columns:
            c.execute("ALTER TABLE ai_configs ADD COLUMN scoring_rule TEXT NOT NULL DEFAULT ''")
        if "version" not in config_columns:
            c.execute("ALTER TABLE ai_configs ADD COLUMN version INTEGER NOT NULL DEFAULT 1")
        if "updated_by" not in config_columns:
            c.execute("ALTER TABLE ai_configs ADD COLUMN updated_by INTEGER")
        # Preserve legacy config rows as version 1 of their history.
        c.execute(
            """
            INSERT INTO ai_config_versions(task_id, version, enabled, prompt, scoring_rule, updated_by, updated_at)
            SELECT c.task_id, c.version, c.enabled, c.prompt, c.scoring_rule, c.updated_by, c.updated_at
            FROM ai_configs c
            WHERE NOT EXISTS (
                SELECT 1 FROM ai_config_versions v WHERE v.task_id=c.task_id AND v.version=c.version
            )
            """
        )
        # Lightweight migration for databases created before US-015 added timing columns.
        columns = {row["name"] for row in c.execute("PRAGMA table_info(ai_interactions)")}
        if "asked_at" not in columns:
            c.execute("ALTER TABLE ai_interactions ADD COLUMN asked_at TEXT")
        if "replied_at" not in columns:
            c.execute("ALTER TABLE ai_interactions ADD COLUMN replied_at TEXT")
        if "ai_config_version" not in columns:
            c.execute("ALTER TABLE ai_interactions ADD COLUMN ai_config_version INTEGER")
        c.execute("UPDATE ai_interactions SET asked_at=created_at WHERE asked_at IS NULL")
        c.execute("UPDATE ai_interactions SET replied_at=created_at WHERE replied_at IS NULL AND status='Responded'")
        for name, pwd, role in [("teacher","teacher-demo","teacher"),("student","student-demo","student"),("student2","student2-demo","student")]:
            salt=secrets.token_hex(16)
            c.execute("INSERT OR IGNORE INTO users(name,salt,password,role) VALUES (?,?,?,?)",(name,salt,password_hash(pwd,salt),role))

@asynccontextmanager
async def lifespan(app):
    initialize()
    yield

app=FastAPI(title="ClassFlow first slice (synthetic demo)",version="0.1.0",lifespan=lifespan)

class Login(BaseModel):
    username:str
    password:str
class CourseInput(BaseModel):
    name:str=Field(min_length=1,max_length=100)
class TaskInput(BaseModel):
    title:str=Field(min_length=1,max_length=200)
class SubmissionInput(BaseModel):
    answer:str=Field(min_length=1,max_length=10000)
    idempotency_key:str=Field(min_length=1,max_length=100)
class AIConfigInput(BaseModel):
    enabled: bool
    prompt: str = Field(default="", max_length=2000)
    scoring_rule: str = Field(default="", max_length=2000)
    expected_version: int | None = Field(default=None, ge=0)
class HintInput(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)
    request_id: str = Field(min_length=1, max_length=100)

def auth(authorization: str | None=Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "): raise HTTPException(401,"Authentication required")
    with db() as c:
        user=c.execute("SELECT u.id,u.name,u.role FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token=?",(authorization[7:],)).fetchone()
    if not user: raise HTTPException(401,"Invalid session")
    return dict(user)

def role(user, expected):
    if user["role"]!=expected: raise HTTPException(403,"Role forbidden")

def access(c, course_id, user):
    course=c.execute("SELECT * FROM courses WHERE id=?",(course_id,)).fetchone()
    if not course: raise HTTPException(404,"Course not found")
    if user["role"]=="teacher" and course["teacher_id"]==user["id"]: return course
    if user["role"]=="student" and c.execute("SELECT 1 FROM enrollments WHERE course_id=? AND student_id=?",(course_id,user["id"])).fetchone(): return course
    raise HTTPException(403,"Course forbidden")

def task_access(c, task_id, user):
    task=c.execute("SELECT * FROM tasks WHERE id=?",(task_id,)).fetchone()
    if not task: raise HTTPException(404,"Task not found")
    access(c,task["course_id"],user)
    return task

def mock_ai_hint(prompt: str, teacher_prompt: str = "") -> str:
    """Mock AI adapter. Clearly marked as simulated; not a real model call."""
    if teacher_prompt:
        return f"[AI-MOCK] 提示（教师规则：{teacher_prompt}）：请先回顾任务要求，再分步检查你的思路。你的问题：{prompt}"
    return f"[AI-MOCK] 提示：请先回顾任务要求，再分步检查你的思路。你的问题：{prompt}"

AI_SOURCE_LABELS = {"mock": "Mock AI（模拟）"}

def ai_source_label(source_type: str | None) -> str:
    """Return a display-safe source label without exposing raw provider details."""
    return AI_SOURCE_LABELS.get(source_type or "", source_type or "未知来源")

def ai_config_payload(row) -> dict:
    return {
        "task_id": row["task_id"],
        "activity_id": row["task_id"],
        "enabled": bool(row["enabled"]),
        "prompt": row["prompt"],
        "scoring_rule": row["scoring_rule"],
        "version": row["version"],
        "updated_by": row["updated_by"],
        "updated_at": row["updated_at"],
        "source_type": "teacher",
        "source_label": "教师配置",
    }

def ai_interaction_rows(c, activity_id: int, student_id: int | None = None):
    sql = """
        SELECT id, task_id, student_id, prompt, response, status, source_type,
               ai_config_version, COALESCE(asked_at, created_at) AS asked_at, replied_at, created_at
        FROM ai_interactions WHERE task_id=?
    """
    params = [activity_id]
    if student_id is not None:
        sql += " AND student_id=?"
        params.append(student_id)
    rows = []
    for row in c.execute(sql + " ORDER BY id", params):
        item = dict(row)
        item["source_label"] = ai_source_label(item["source_type"])
        rows.append(item)
    return rows

@app.get("/health")
def health(): return {"status":"ok","mode":"synthetic-demo"}

@app.post("/api/v1/login")
def login(x:Login):
    with db() as c:
        u=c.execute("SELECT * FROM users WHERE name=?",(x.username,)).fetchone()
        if not u or not hmac.compare_digest(u["password"],password_hash(x.password,u["salt"])): raise HTTPException(401,"Invalid credentials")
        token=secrets.token_urlsafe(32)
        c.execute("INSERT INTO sessions VALUES (?,?)",(token,u["id"]))
        return {"token":token,"role":u["role"]}

@app.post("/api/v1/courses",status_code=201)
def create_course(x:CourseInput,user=Depends(auth)):
    role(user,"teacher")
    with db() as c:
        n=c.execute("INSERT INTO courses(name,teacher_id) VALUES (?,?)",(x.name,user["id"])).lastrowid
        return {"id":n,"name":x.name}

@app.post("/api/v1/courses/{course_id}/join")
def join(course_id:int,user=Depends(auth)):
    role(user,"student")
    with db() as c:
        if not c.execute("SELECT 1 FROM courses WHERE id=?",(course_id,)).fetchone(): raise HTTPException(404,"Course not found")
        c.execute("INSERT OR IGNORE INTO enrollments VALUES (?,?)",(course_id,user["id"]))
        return {"course_id":course_id,"joined":True}

@app.get("/api/v1/courses")
def list_courses(user=Depends(auth)):
    with db() as c:
        if user["role"]=="teacher":
            rows=c.execute("SELECT id,name FROM courses WHERE teacher_id=?",(user["id"],))
        else:
            rows=c.execute("SELECT c.id,c.name FROM courses c JOIN enrollments e ON c.id=e.course_id WHERE e.student_id=?",(user["id"],))
        return [dict(r) for r in rows]

@app.post("/api/v1/courses/{course_id}/tasks",status_code=201)
def publish(course_id:int,x:TaskInput,user=Depends(auth)):
    role(user,"teacher")
    with db() as c:
        access(c,course_id,user)
        n=c.execute("INSERT INTO tasks(course_id,title) VALUES (?,?)",(course_id,x.title)).lastrowid
        return {"id":n,"title":x.title,"status":"Published"}

@app.get("/api/v1/courses/{course_id}/tasks")
def tasks(course_id:int,user=Depends(auth)):
    with db() as c:
        access(c,course_id,user)
        return [dict(r) for r in c.execute("SELECT id,title,status FROM tasks WHERE course_id=? AND status='Published'",(course_id,))]

@app.post("/api/v1/tasks/{task_id}/submissions")
def submit(task_id:int,x:SubmissionInput,user=Depends(auth)):
    role(user,"student")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        t=task_access(c,task_id,user)
        old=c.execute("SELECT * FROM submissions WHERE task_id=? AND student_id=? AND idem=?",(task_id,user["id"],x.idempotency_key)).fetchone()
        if old:
            if old["answer"]!=x.answer: raise HTTPException(409,"Key reused with different answer")
            return {"id":old["id"],"attempt":old["attempt"],"replayed":True}
        if t["status"]!="Published": raise HTTPException(409,"Task closed")
        attempt=c.execute("SELECT COALESCE(MAX(attempt),0)+1 FROM submissions WHERE task_id=? AND student_id=?",(task_id,user["id"])).fetchone()[0]
        sid=c.execute("INSERT INTO submissions(task_id,student_id,answer,idem,attempt) VALUES (?,?,?,?,?)",(task_id,user["id"],x.answer,x.idempotency_key,attempt)).lastrowid
        return {"id":sid,"attempt":attempt,"replayed":False}

@app.get("/api/v1/tasks/{task_id}/submissions")
def history(task_id:int,user=Depends(auth)):
    with db() as c:
        task_access(c,task_id,user)
        sql="SELECT id,student_id,answer,attempt,submitted_at FROM submissions WHERE task_id=?"
        params=[task_id]
        if user["role"]=="student":
            sql+=" AND student_id=?";params.append(user["id"])
        return [dict(r) for r in c.execute(sql+" ORDER BY id",params)]

@app.get("/api/v1/tasks/{task_id}/progress")
def progress(task_id:int,user=Depends(auth)):
    role(user,"teacher")
    with db() as c:
        t=task_access(c,task_id,user)
        total=c.execute("SELECT COUNT(*) FROM enrollments WHERE course_id=?",(t["course_id"],)).fetchone()[0]
        submitted=c.execute("SELECT COUNT(DISTINCT student_id) FROM submissions WHERE task_id=?",(task_id,)).fetchone()[0]
        return {"total":total,"submitted":submitted,"pending":total-submitted,"completion_rate":submitted/total if total else 0}

@app.put("/api/v1/activities/{activity_id}/ai-config")
def configure_ai(activity_id:int, x:AIConfigInput, user=Depends(auth)):
    role(user,"teacher")
    prompt = x.prompt.strip()
    scoring_rule = x.scoring_rule.strip()
    if x.enabled and not (prompt or scoring_rule):
        raise HTTPException(422, "AI rules are required when AI is enabled")
    with db() as c:
        task_access(c, activity_id, user)
        c.execute("BEGIN IMMEDIATE")
        current = c.execute("SELECT * FROM ai_configs WHERE task_id=?", (activity_id,)).fetchone()
        current_version = current["version"] if current else 0
        if x.expected_version is not None and x.expected_version != current_version:
            raise HTTPException(409, f"AI config version conflict: current version is {current_version}")
        new_version = current_version + 1
        if current:
            c.execute(
                """
                UPDATE ai_configs
                SET enabled=?, prompt=?, scoring_rule=?, version=?, updated_by=?, updated_at=CURRENT_TIMESTAMP
                WHERE task_id=?
                """,
                (1 if x.enabled else 0, prompt, scoring_rule, new_version, user["id"], activity_id),
            )
        else:
            c.execute(
                """
                INSERT INTO ai_configs(task_id, enabled, prompt, scoring_rule, version, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (activity_id, 1 if x.enabled else 0, prompt, scoring_rule, new_version, user["id"]),
            )
        c.execute(
            """
            INSERT INTO ai_config_versions(task_id, version, enabled, prompt, scoring_rule, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (activity_id, new_version, 1 if x.enabled else 0, prompt, scoring_rule, user["id"]),
        )
        row = c.execute("SELECT * FROM ai_configs WHERE task_id=?", (activity_id,)).fetchone()
        return ai_config_payload(row)

@app.get("/api/v1/activities/{activity_id}/ai-config")
def get_ai_config(activity_id:int, user=Depends(auth)):
    role(user,"teacher")
    with db() as c:
        task_access(c, activity_id, user)
        row = c.execute("SELECT * FROM ai_configs WHERE task_id=?", (activity_id,)).fetchone()
        if row:
            return ai_config_payload(row)
        return {
            "task_id": activity_id,
            "activity_id": activity_id,
            "enabled": False,
            "prompt": "",
            "scoring_rule": "",
            "version": 0,
            "updated_by": None,
            "updated_at": None,
            "source_type": "default",
            "source_label": "默认禁用（未配置）",
        }

@app.get("/api/v1/activities/{activity_id}/ai-config/versions")
def list_ai_config_versions(activity_id:int, user=Depends(auth)):
    role(user,"teacher")
    with db() as c:
        task_access(c, activity_id, user)
        rows = c.execute(
            "SELECT * FROM ai_config_versions WHERE task_id=? ORDER BY version DESC",
            (activity_id,),
        )
        return [ai_config_payload(row) for row in rows]

@app.post("/api/v1/activities/{activity_id}/hints")
def request_hint(activity_id:int, x:HintInput, user=Depends(auth)):
    role(user,"student")
    with db() as c:
        task_access(c, activity_id, user)
        cfg = c.execute("SELECT * FROM ai_configs WHERE task_id=?", (activity_id,)).fetchone()
        cfg_version = cfg["version"] if cfg else None
        if not cfg or not cfg["enabled"]:
            # 记录被拒绝的交互，但不调用外部 AI
            c.execute(
                "INSERT INTO ai_interactions(task_id, student_id, prompt, response, status, source_type, ai_config_version, asked_at) VALUES (?,?,?,?,?,?,?,CURRENT_TIMESTAMP)",
                (activity_id, user["id"], x.prompt, None, "Rejected", "mock", cfg_version),
            )
            c.commit()  # Persist the audit row even though the request returns 403.
            raise HTTPException(403, "AI is disabled for this activity")
        # Pending
        cur = c.execute(
            "INSERT INTO ai_interactions(task_id, student_id, prompt, response, status, source_type, ai_config_version, asked_at) VALUES (?,?,?,?,?,?,?,CURRENT_TIMESTAMP)",
            (activity_id, user["id"], x.prompt, None, "Pending", "mock", cfg_version),
        )
        interaction_id = cur.lastrowid
        c.commit()
        try:
            response = mock_ai_hint(x.prompt, cfg["prompt"])
            c.execute(
                "UPDATE ai_interactions SET response=?, status=?, source_type=?, replied_at=CURRENT_TIMESTAMP WHERE id=?",
                (response, "Responded", "mock", interaction_id),
            )
            c.commit()
            return {
                "interaction_id": interaction_id,
                "status": "Responded",
                "source_type": "mock",
                "ai_generated": True,
                "response": response,
                "ai_config_version": cfg_version,
            }
        except Exception:
            c.execute("UPDATE ai_interactions SET status=? WHERE id=?", ("Failed", interaction_id))
            c.commit()
            raise HTTPException(503, "AI service unavailable")

@app.get("/api/v1/activities/{activity_id}/ai-interactions")
def list_ai_interactions(activity_id:int, student_id:int|None=None, user=Depends(auth)):
    with db() as c:
        task = task_access(c, activity_id, user)
        if user["role"] == "student":
            if student_id is not None and student_id != user["id"]:
                raise HTTPException(403, "Role forbidden")
            return ai_interaction_rows(c, activity_id, user["id"])
        if student_id is not None:
            student = c.execute("SELECT id, role FROM users WHERE id=?", (student_id,)).fetchone()
            if not student or student["role"] != "student":
                raise HTTPException(404, "Student not found")
            enrolled = c.execute(
                "SELECT 1 FROM enrollments WHERE course_id=? AND student_id=?",
                (task["course_id"], student_id),
            ).fetchone()
            if not enrolled:
                raise HTTPException(403, "Student forbidden")
            return ai_interaction_rows(c, activity_id, student_id)
        return ai_interaction_rows(c, activity_id)

@app.get("/",response_class=HTMLResponse,include_in_schema=False)
def homepage(): return (Path(__file__).parent/"index.html").read_text(encoding="utf-8")
