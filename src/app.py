"""AI-assisted demonstration slice. Synthetic data only; no production authentication."""
import os, sqlite3, secrets, hashlib, hmac, asyncio, json
from contextlib import contextmanager, asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from fastapi import FastAPI, HTTPException, Header, Depends, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, field_validator

DB = os.environ.get("CLASSFLOW_DB", "classflow-demo.db")
DB_TIMEOUT = float(os.environ.get("CLASSFLOW_DB_TIMEOUT", "15"))

@contextmanager
def db():
    c = sqlite3.connect(DB, timeout=DB_TIMEOUT)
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

def get_or_create_default_lesson(c, course_id, created_by=None):
    """Compatibility bucket for tasks created before lessons were explicit."""
    lesson = c.execute(
        "SELECT * FROM lessons WHERE course_id=? AND title='默认课时' ORDER BY id LIMIT 1",
        (course_id,),
    ).fetchone()
    if lesson:
        return lesson
    if created_by is None:
        course = c.execute("SELECT teacher_id FROM courses WHERE id=?", (course_id,)).fetchone()
        created_by = course["teacher_id"] if course else None
    lesson_id = c.execute(
        "INSERT INTO lessons(course_id,title,created_by) VALUES (?,?,?)",
        (course_id, "默认课时", created_by),
    ).lastrowid
    return c.execute("SELECT * FROM lessons WHERE id=?", (lesson_id,)).fetchone()

def initialize():
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, salt TEXT NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id));
        CREATE TABLE IF NOT EXISTS courses(id INTEGER PRIMARY KEY, name TEXT NOT NULL, teacher_id INTEGER NOT NULL REFERENCES users(id));
        CREATE TABLE IF NOT EXISTS lessons(id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id), title TEXT NOT NULL, created_by INTEGER REFERENCES users(id), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS enrollments(course_id INTEGER REFERENCES courses(id), student_id INTEGER REFERENCES users(id), PRIMARY KEY(course_id,student_id));
        CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id), lesson_id INTEGER REFERENCES lessons(id), title TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Published', deadline TEXT);
        CREATE TABLE IF NOT EXISTS submissions(id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id), student_id INTEGER NOT NULL REFERENCES users(id), answer TEXT NOT NULL, idem TEXT NOT NULL, attempt INTEGER NOT NULL, submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(task_id,student_id,idem), UNIQUE(task_id,student_id,attempt));
        CREATE TABLE IF NOT EXISTS grading_records(id INTEGER PRIMARY KEY, submission_id INTEGER NOT NULL REFERENCES submissions(id), teacher_id INTEGER NOT NULL REFERENCES users(id), feedback TEXT NOT NULL, score REAL, error_tags TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE INDEX IF NOT EXISTS idx_grading_records_submission ON grading_records(submission_id);
        CREATE INDEX IF NOT EXISTS idx_tasks_course_status ON tasks(course_id,status);
        CREATE INDEX IF NOT EXISTS idx_submissions_task_student_time ON submissions(task_id,student_id,submitted_at);
        CREATE INDEX IF NOT EXISTS idx_enrollments_student ON enrollments(student_id);
        """)
        # Lightweight migrations keep a database created by the first slice usable.
        task_columns = {row["name"] for row in c.execute("PRAGMA table_info(tasks)")}
        if "deadline" not in task_columns:
            c.execute("ALTER TABLE tasks ADD COLUMN deadline TEXT")
        if "lesson_id" not in task_columns:
            c.execute("ALTER TABLE tasks ADD COLUMN lesson_id INTEGER REFERENCES lessons(id)")
        for task_course in c.execute(
            "SELECT DISTINCT course_id FROM tasks WHERE lesson_id IS NULL"
        ).fetchall():
            lesson = get_or_create_default_lesson(c, task_course["course_id"])
            c.execute(
                "UPDATE tasks SET lesson_id=? WHERE course_id=? AND lesson_id IS NULL",
                (lesson["id"], task_course["course_id"]),
            )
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
class LessonInput(BaseModel):
    title:str=Field(min_length=1,max_length=200)
class TaskInput(BaseModel):
    title:str=Field(min_length=1,max_length=200)
    deadline:str|None=Field(default=None,max_length=50)
    lesson_id:int|None=Field(default=None,ge=1)

    @field_validator("deadline")
    @classmethod
    def deadline_must_be_iso_datetime(cls, value):
        if value is None:
            return None
        candidate = value.strip()
        if not candidate:
            raise ValueError("deadline must be a valid ISO-8601 date or datetime")
        try:
            datetime.fromisoformat(candidate.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("deadline must be a valid ISO-8601 date or datetime") from exc
        return candidate
class SubmissionInput(BaseModel):
    answer:str=Field(min_length=1,max_length=10000)
    idempotency_key:str=Field(min_length=1,max_length=100)
class FeedbackInput(BaseModel):
    feedback:str=Field(min_length=1,max_length=2000)
    score:float|None=Field(default=None,ge=0,le=100)
    error_tags:list[str]=Field(default_factory=list,max_length=20)

    @field_validator("feedback")
    @classmethod
    def feedback_must_have_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("feedback must not be blank")
        return value

    @field_validator("error_tags")
    @classmethod
    def clean_error_tags(cls, value):
        cleaned = []
        for tag in value:
            tag = tag.strip()
            if not tag:
                raise ValueError("error tags must not be blank")
            if len(tag) > 50:
                raise ValueError("each error tag must be at most 50 characters")
            if tag not in cleaned:
                cleaned.append(tag)
        if len(cleaned) > 20:
            raise ValueError("at most 20 error tags are allowed")
        return cleaned

def user_for_token(token: str | None):
    if not token:
        return None
    with db() as c:
        user = c.execute(
            "SELECT u.id,u.name,u.role FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token=?",
            (token,),
        ).fetchone()
    return dict(user) if user else None

def auth(authorization: str | None=Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "): raise HTTPException(401,"Authentication required")
    user = user_for_token(authorization[7:])
    if not user: raise HTTPException(401,"Invalid session")
    return user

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

def lesson_payload(row):
    return {
        "id": row["id"],
        "course_id": row["course_id"],
        "title": row["title"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
    }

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

@app.get("/api/v1/student/tasks")
def student_tasks(user=Depends(auth)):
    """Published tasks in the courses the current student has joined."""
    role(user, "student")
    with db() as c:
        rows = c.execute(
            """
            SELECT t.id AS task_id, t.title, t.status, t.deadline,
                   t.lesson_id, l.title AS lesson_title,
                   c.id AS course_id, c.name AS course_name,
                   s.id AS latest_submission_id,
                   s.attempt AS latest_attempt,
                   s.submitted_at AS latest_submitted_at,
                   (SELECT COUNT(*) FROM submissions x
                    WHERE x.task_id=t.id AND x.student_id=e.student_id) AS submission_count
            FROM tasks t
            JOIN courses c ON c.id = t.course_id
            LEFT JOIN lessons l ON l.id = t.lesson_id
            JOIN enrollments e ON e.course_id = c.id
            LEFT JOIN submissions s ON s.id = (
                SELECT x.id FROM submissions x
                WHERE x.task_id=t.id AND x.student_id=e.student_id
                ORDER BY x.attempt DESC, x.id DESC LIMIT 1
            )
            WHERE e.student_id = ? AND t.status = 'Published'
            ORDER BY c.id, t.id
            """,
            (user["id"],),
        ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["submitted"] = item["latest_submission_id"] is not None
            items.append(item)
        return items

@app.post("/api/v1/courses/{course_id}/tasks",status_code=201)
def publish(course_id:int,x:TaskInput,user=Depends(auth)):
    role(user,"teacher")
    with db() as c:
        access(c,course_id,user)
        if x.lesson_id is not None:
            lesson = c.execute("SELECT * FROM lessons WHERE id=?", (x.lesson_id,)).fetchone()
            if not lesson or lesson["course_id"] != course_id:
                raise HTTPException(422, "Lesson does not belong to course")
        else:
            lesson = get_or_create_default_lesson(c, course_id, user["id"])
        n=c.execute(
            "INSERT INTO tasks(course_id,lesson_id,title,deadline) VALUES (?,?,?,?)",
            (course_id,lesson["id"],x.title,x.deadline),
        ).lastrowid
        return {
            "id": n,
            "title": x.title,
            "status": "Published",
            "deadline": x.deadline,
            "lesson_id": lesson["id"],
        }

@app.get("/api/v1/courses/{course_id}/tasks")
def tasks(course_id:int,user=Depends(auth)):
    with db() as c:
        access(c,course_id,user)
        return [dict(r) for r in c.execute("SELECT id,title,status,deadline,lesson_id FROM tasks WHERE course_id=? AND status='Published' ORDER BY id",(course_id,))]

@app.post("/api/v1/courses/{course_id}/lessons", status_code=201)
def create_lesson(course_id:int, x:LessonInput, user=Depends(auth)):
    role(user, "teacher")
    title = x.title.strip()
    if not title:
        raise HTTPException(422, "Lesson title is required")
    with db() as c:
        access(c, course_id, user)
        lesson_id = c.execute(
            "INSERT INTO lessons(course_id,title,created_by) VALUES (?,?,?)",
            (course_id, title, user["id"]),
        ).lastrowid
        row = c.execute("SELECT * FROM lessons WHERE id=?", (lesson_id,)).fetchone()
        return lesson_payload(row)

@app.get("/api/v1/courses/{course_id}/lessons")
def list_lessons(course_id:int, user=Depends(auth)):
    with db() as c:
        access(c, course_id, user)
        rows = c.execute(
            """
            SELECT l.*, (SELECT COUNT(*) FROM tasks t WHERE t.lesson_id=l.id) AS task_count
            FROM lessons l WHERE l.course_id=? ORDER BY l.id
            """,
            (course_id,),
        ).fetchall()
        items = []
        for row in rows:
            item = lesson_payload(row)
            item["task_count"] = row["task_count"]
            items.append(item)
        return items

@app.post("/api/v1/tasks/{task_id}/submissions")
def submit(task_id:int,x:SubmissionInput,user=Depends(auth)):
    role(user,"student")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        t=task_access(c,task_id,user)
        old=c.execute("SELECT * FROM submissions WHERE task_id=? AND student_id=? AND idem=?",(task_id,user["id"],x.idempotency_key)).fetchone()
        if old:
            if old["answer"]!=x.answer: raise HTTPException(409,"Key reused with different answer")
            return {
                "id": old["id"],
                "student_id": old["student_id"],
                "attempt": old["attempt"],
                "submitted_at": old["submitted_at"],
                "replayed": True,
            }
        if t["status"]!="Published": raise HTTPException(409,"Task closed")
        attempt=c.execute("SELECT COALESCE(MAX(attempt),0)+1 FROM submissions WHERE task_id=? AND student_id=?",(task_id,user["id"])).fetchone()[0]
        sid=c.execute("INSERT INTO submissions(task_id,student_id,answer,idem,attempt) VALUES (?,?,?,?,?)",(task_id,user["id"],x.answer,x.idempotency_key,attempt)).lastrowid
        row=c.execute(
            "SELECT id,student_id,attempt,submitted_at FROM submissions WHERE id=?", (sid,)
        ).fetchone()
        return {
            "id": row["id"],
            "student_id": row["student_id"],
            "attempt": row["attempt"],
            "submitted_at": row["submitted_at"],
            "replayed": False,
        }

@app.get("/api/v1/tasks/{task_id}/submissions")
def history(task_id:int,user=Depends(auth)):
    with db() as c:
        task_access(c,task_id,user)
        sql="SELECT id,student_id,answer,attempt,submitted_at FROM submissions WHERE task_id=?"
        params=[task_id]
        if user["role"]=="student":
            sql+=" AND student_id=?";params.append(user["id"])
        rows=c.execute(sql+" ORDER BY submitted_at, id",params).fetchall()
        if user["role"]=="student":
            # A student response has no student identifiers or other students' rows.
            return [
                {
                    "id": row["id"],
                    "answer": row["answer"],
                    "attempt": row["attempt"],
                    "submitted_at": row["submitted_at"],
                }
                for row in rows
            ]
        return [dict(row) for row in rows]

def progress_snapshot(task_id: int, user: dict) -> dict:
    """Consistent snapshot used by polling and WebSocket subscribers."""
    role(user,"teacher")
    with db() as c:
        t=task_access(c,task_id,user)
        total=c.execute("SELECT COUNT(*) FROM enrollments WHERE course_id=?",(t["course_id"],)).fetchone()[0]
        submitted=c.execute(
            """
            SELECT COUNT(DISTINCT s.student_id)
            FROM submissions s JOIN enrollments e
              ON e.course_id=? AND e.student_id=s.student_id
            WHERE s.task_id=?
            """,
            (t["course_id"], task_id),
        ).fetchone()[0]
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
            "task_title": t["title"],
            "total": total,
            "submitted": submitted,
            "pending": total - submitted,
            "completion_rate": submitted / total if total else 0,
            "last_submitted_at": last,
            "latest_submissions": [dict(r) for r in latest],
            "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }

def feedback_payload(row) -> dict:
    item = dict(row)
    item["error_tags"] = json.loads(item["error_tags"] or "[]")
    return item

@app.get("/api/v1/tasks/{task_id}/students/{student_id}/submissions")
def student_submission_detail(task_id:int, student_id:int, user=Depends(auth)):
    role(user, "teacher")
    with db() as c:
        task = task_access(c, task_id, user)
        student = c.execute(
            "SELECT id,name FROM users WHERE id=? AND role='student'", (student_id,)
        ).fetchone()
        if not student:
            raise HTTPException(404, "Student not found")
        enrolled = c.execute(
            "SELECT 1 FROM enrollments WHERE course_id=? AND student_id=?",
            (task["course_id"], student_id),
        ).fetchone()
        if not enrolled:
            raise HTTPException(404, "Student is not enrolled in this course")
        rows = c.execute(
            """
            SELECT id, answer, attempt, submitted_at
            FROM submissions WHERE task_id=? AND student_id=?
            ORDER BY submitted_at, id
            """,
            (task_id, student_id),
        ).fetchall()
        if not rows:
            raise HTTPException(404, "No submissions found for this student")
        submissions = []
        for row in rows:
            item = dict(row)
            feedback_rows = c.execute(
                """
                SELECT id, submission_id, teacher_id, feedback, score, error_tags,
                       created_at AS published_at
                FROM grading_records WHERE submission_id=? ORDER BY id
                """,
                (row["id"],),
            ).fetchall()
            item["feedback"] = [feedback_payload(feedback) for feedback in feedback_rows]
            submissions.append(item)
        return {
            "task_id": task["id"],
            "task_title": task["title"],
            "course_id": task["course_id"],
            "student_id": student["id"],
            "student_name": student["name"],
            "total_attempts": len(rows),
            "submissions": submissions,
        }

@app.post("/api/v1/submissions/{submission_id}/feedback", status_code=201)
def publish_feedback(submission_id:int, x:FeedbackInput, user=Depends(auth)):
    role(user, "teacher")
    with db() as c:
        submission = c.execute(
            """
            SELECT s.id, s.task_id, s.student_id, t.course_id
            FROM submissions s JOIN tasks t ON t.id=s.task_id WHERE s.id=?
            """,
            (submission_id,),
        ).fetchone()
        if not submission:
            raise HTTPException(404, "Submission not found")
        access(c, submission["course_id"], user)
        feedback_id = c.execute(
            """
            INSERT INTO grading_records(submission_id,teacher_id,feedback,score,error_tags)
            VALUES (?,?,?,?,?)
            """,
            (
                submission_id,
                user["id"],
                x.feedback,
                x.score,
                json.dumps(x.error_tags, ensure_ascii=False),
            ),
        ).lastrowid
        row = c.execute(
            """
            SELECT id, submission_id, teacher_id, feedback, score, error_tags,
                   created_at AS published_at
            FROM grading_records WHERE id=?
            """,
            (feedback_id,),
        ).fetchone()
        result = feedback_payload(row)
        result.update(
            {
                "task_id": submission["task_id"],
                "student_id": submission["student_id"],
            }
        )
        return result

@app.get("/api/v1/student/feedback")
def student_feedback(task_id:int|None=None, course_id:int|None=None, user=Depends(auth)):
    role(user, "student")
    with db() as c:
        rows = c.execute(
            """
            SELECT gr.id, gr.feedback, gr.score, gr.error_tags,
                   gr.created_at AS published_at,
                   s.id AS submission_id, s.attempt,
                   t.id AS task_id, t.title AS task_title,
                   c.id AS course_id, c.name AS course_name
            FROM grading_records gr
            JOIN submissions s ON s.id = gr.submission_id
            JOIN tasks t ON t.id = s.task_id
            JOIN courses c ON c.id = t.course_id
            WHERE s.student_id = ?
              AND (? IS NULL OR t.id = ?)
              AND (? IS NULL OR c.id = ?)
            ORDER BY gr.created_at DESC, gr.id DESC
            """,
            (user["id"], task_id, task_id, course_id, course_id),
        ).fetchall()
        return [feedback_payload(row) for row in rows]

@app.get("/api/v1/courses/{course_id}/statistics")
@app.get("/api/v1/courses/{course_id}/stats")
def course_statistics(course_id:int, user=Depends(auth)):
    """Class completion statistics with each (student, task) pair counted once."""
    role(user, "teacher")
    with db() as c:
        course = access(c, course_id, user)
        total = c.execute(
            "SELECT COUNT(*) FROM enrollments WHERE course_id=?", (course_id,)
        ).fetchone()[0]
        tasks = c.execute(
            """
            SELECT id,title,deadline FROM tasks
            WHERE course_id=? AND status='Published' ORDER BY id
            """,
            (course_id,),
        ).fetchall()
        submitted_students = set()
        task_items = []
        completed_pairs = 0
        feedback_count = 0
        for task in tasks:
            submitted_ids = {
                row["student_id"]
                for row in c.execute(
                    """
                    SELECT DISTINCT s.student_id FROM submissions s
                    JOIN enrollments e ON e.course_id=? AND e.student_id=s.student_id
                    WHERE s.task_id=?
                    """,
                    (course_id, task["id"]),
                )
            }
            submitted = len(submitted_ids)
            completed_pairs += submitted
            submitted_students |= submitted_ids
            last = c.execute(
                "SELECT MAX(submitted_at) FROM submissions WHERE task_id=?", (task["id"],)
            ).fetchone()[0]
            task_feedback = c.execute(
                """
                SELECT COUNT(*) FROM grading_records gr
                JOIN submissions s ON s.id=gr.submission_id
                WHERE s.task_id=?
                """,
                (task["id"],),
            ).fetchone()[0]
            feedback_count += task_feedback
            task_items.append(
                {
                    "task_id": task["id"],
                    "title": task["title"],
                    "deadline": task["deadline"],
                    "total": total,
                    "submitted": submitted,
                    "pending": total - submitted,
                    "completion_rate": submitted / total if total else 0,
                    "last_submitted_at": last,
                    "feedback_count": task_feedback,
                }
            )
        expected_pairs = total * len(tasks)
        submitted_total = len(submitted_students)
        return {
            "course_id": course["id"],
            "course_name": course["name"],
            "total_students": total,
            "total": total,
            "submitted_students": submitted_total,
            "submitted": submitted_total,
            "pending_students": total - submitted_total,
            "pending": total - submitted_total,
            "task_count": len(tasks),
            "completed_submissions": completed_pairs,
            "expected_submissions": expected_pairs,
            "completion_rate": completed_pairs / expected_pairs if expected_pairs else 0,
            "student_completion_rate": submitted_total / total if total else 0,
            "feedback_count": feedback_count,
            "tasks": task_items,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }

@app.get("/api/v1/tasks/{task_id}/progress")
def progress(task_id:int,user=Depends(auth)):
    return progress_snapshot(task_id, user)

@app.websocket("/api/v1/ws/tasks/{task_id}/progress")
async def progress_stream(websocket: WebSocket, task_id: int, token: str | None = None):
    """Teacher-only live snapshot; the token travels in the query string because
    browser WebSocket clients cannot set an Authorization header.
    """
    user = user_for_token(token)
    if not user:
        await websocket.close(code=4401)
        return
    try:
        await asyncio.to_thread(progress_snapshot, task_id, user)
    except HTTPException as exc:
        code = 4403 if exc.status_code == 403 else 4404 if exc.status_code == 404 else 4400
        await websocket.close(code=code)
        return
    await websocket.accept()
    previous = None
    try:
        while True:
            try:
                snapshot = await asyncio.to_thread(progress_snapshot, task_id, user)
            except HTTPException:
                await websocket.close(code=1011)
                break
            if snapshot != previous:
                await websocket.send_json({"type": "progress", "data": snapshot})
                previous = snapshot
            try:
                # Reading with a short timeout both notices disconnects and yields to the loop.
                await asyncio.wait_for(websocket.receive_text(), timeout=0.2)
            except asyncio.TimeoutError:
                pass
    except WebSocketDisconnect:
        pass

@app.get("/",response_class=HTMLResponse,include_in_schema=False)
def homepage(): return (Path(__file__).parent/"index.html").read_text(encoding="utf-8")
