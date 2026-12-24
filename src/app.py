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
        """)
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
        last=c.execute("SELECT MAX(submitted_at) AS last_submitted_at FROM submissions WHERE task_id=?",(task_id,)).fetchone()["last_submitted_at"]
        latest=c.execute(
            """
            SELECT s.id, s.student_id, u.name AS student_name, s.attempt, s.submitted_at
            FROM submissions s JOIN users u ON u.id = s.student_id
            WHERE s.task_id=?
            ORDER BY s.submitted_at DESC, s.id DESC
            LIMIT 5
            """,
            (task_id,),
        ).fetchall()
        return {
            "task_id": task_id,
            "total": total,
            "submitted": submitted,
            "pending": total - submitted,
            "completion_rate": submitted / total if total else 0,
            "last_submitted_at": last,
            "latest_submissions": [dict(r) for r in latest],
        }

@app.get("/",response_class=HTMLResponse,include_in_schema=False)
def homepage(): return (Path(__file__).parent/"index.html").read_text(encoding="utf-8")
