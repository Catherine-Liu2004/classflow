"""AI-assisted demonstration slice. Synthetic data only; no production authentication."""
import os, re, sqlite3, secrets, hashlib, hmac, asyncio, json, csv, io, tempfile, time
from contextlib import contextmanager, asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from fastapi import FastAPI, HTTPException, Header, Depends, WebSocket, WebSocketDisconnect, File, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field, field_validator, ConfigDict, ValidationError

DB = os.environ.get("CLASSFLOW_DB", "classflow-demo.db")
DB_TIMEOUT = float(os.environ.get("CLASSFLOW_DB_TIMEOUT", "15"))
OFFLINE_GRADE_TEMPLATE_VERSION = "offline-grades-v1"
OFFLINE_GRADE_COLUMNS = ["student_username", "knowledge_point", "score"]
OFFLINE_GRADE_MAX_FILE_BYTES = 2 * 1024 * 1024
EXPORT_DIR = os.environ.get("CLASSFLOW_EXPORT_DIR", "classflow-exports")
EXPORT_SCHEMA_VERSION = "1.0"

_TIMESTAMP_PATTERN = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"
_SOURCE_REQUIRED = ["source_type", "source_label"]
_SOURCE_PROPERTIES = {
    "source_type": {"type": "string", "minLength": 1},
    "source_label": {"type": "string", "minLength": 1},
}
_NULLABLE_INTEGER = {"type": ["integer", "null"], "minimum": 1}
_TIMESTAMP = {"type": "string", "format": "date-time", "pattern": _TIMESTAMP_PATTERN}
_NULLABLE_TIMESTAMP = {
    "type": ["string", "null"],
    "format": "date-time",
    "pattern": _TIMESTAMP_PATTERN,
}

EXPORT_DOCUMENT_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": f"https://classflow.local/schemas/export-{EXPORT_SCHEMA_VERSION}.json",
    "title": "ClassFlow lesson learning-process export",
    "description": "Versioned lesson snapshot with task attempts, AI interactions and source labels.",
    "schema_version": EXPORT_SCHEMA_VERSION,
    "type": "object",
    "additionalProperties": False,
    "required": [
        "schema_version",
        "job_id",
        "generated_at",
        "source_type",
        "source_label",
        "lesson",
        "course",
        "members",
        "tasks",
        "summary",
    ],
    "properties": {
        "schema_version": {"type": "string", "enum": [EXPORT_SCHEMA_VERSION]},
        "job_id": {"type": "integer", "minimum": 1},
        "generated_at": _TIMESTAMP,
        "source_type": {"type": "string", "enum": ["classflow_persisted"]},
        "source_label": {"type": "string", "minLength": 1},
        "lesson": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "id",
                "course_id",
                "title",
                "created_by",
                "created_at",
                *_SOURCE_REQUIRED,
            ],
            "properties": {
                "id": {"type": "integer", "minimum": 1},
                "course_id": {"type": "integer", "minimum": 1},
                "title": {"type": "string", "minLength": 1},
                "created_by": _NULLABLE_INTEGER,
                "created_at": _TIMESTAMP,
                **_SOURCE_PROPERTIES,
            },
        },
        "course": {
            "type": "object",
            "additionalProperties": False,
            "required": ["id", "name", *_SOURCE_REQUIRED],
            "properties": {
                "id": {"type": "integer", "minimum": 1},
                "name": {"type": "string", "minLength": 1},
                **_SOURCE_PROPERTIES,
            },
        },
        "members": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["student_ref", "enrolled"],
                "properties": {
                    "student_ref": {"type": "string", "minLength": 1},
                    "enrolled": {"type": "boolean"},
                },
            },
        },
        "tasks": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "id",
                    "title",
                    "status",
                    "submissions",
                    "ai_interactions",
                    "ai_config_versions",
                    *_SOURCE_REQUIRED,
                ],
                "properties": {
                    "id": {"type": "integer", "minimum": 1},
                    "title": {"type": "string", "minLength": 1},
                    "status": {"type": "string", "minLength": 1},
                    **_SOURCE_PROPERTIES,
                    "submissions": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": [
                                "id",
                                "student_ref",
                                "answer",
                                "attempt",
                                "submitted_at",
                                *_SOURCE_REQUIRED,
                            ],
                            "properties": {
                                "id": {"type": "integer", "minimum": 1},
                                "student_ref": {"type": "string", "minLength": 1},
                                "answer": {"type": "string", "minLength": 1},
                                "attempt": {"type": "integer", "minimum": 1},
                                "submitted_at": _TIMESTAMP,
                                **_SOURCE_PROPERTIES,
                            },
                        },
                    },
                    "ai_interactions": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": [
                                "id",
                                "task_id",
                                "student_ref",
                                "prompt",
                                "response",
                                "status",
                                "source_type",
                                "ai_config_version",
                                "asked_at",
                                "replied_at",
                                "created_at",
                                "source_label",
                            ],
                            "properties": {
                                "id": {"type": "integer", "minimum": 1},
                                "task_id": {"type": "integer", "minimum": 1},
                                "student_ref": {"type": "string", "minLength": 1},
                                "prompt": {"type": "string", "minLength": 1},
                                "response": {"type": ["string", "null"]},
                                "status": {"type": "string", "minLength": 1},
                                **_SOURCE_PROPERTIES,
                                "ai_config_version": _NULLABLE_INTEGER,
                                "asked_at": _TIMESTAMP,
                                "replied_at": _NULLABLE_TIMESTAMP,
                                "created_at": _TIMESTAMP,
                            },
                        },
                    },
                    "ai_config_versions": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": [
                                "version",
                                "enabled",
                                "prompt",
                                "scoring_rule",
                                "updated_by",
                                "updated_at",
                                *_SOURCE_REQUIRED,
                            ],
                            "properties": {
                                "version": {"type": "integer", "minimum": 1},
                                "enabled": {"type": "boolean"},
                                "prompt": {"type": "string"},
                                "scoring_rule": {"type": "string"},
                                "updated_by": _NULLABLE_INTEGER,
                                "updated_at": _TIMESTAMP,
                                **_SOURCE_PROPERTIES,
                            },
                        },
                    },
                },
            },
        },
        "summary": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "member_count",
                "task_count",
                "submission_count",
                "ai_interaction_count",
                "ai_config_version_count",
            ],
            "properties": {
                "member_count": {"type": "integer", "minimum": 0},
                "task_count": {"type": "integer", "minimum": 0},
                "submission_count": {"type": "integer", "minimum": 0},
                "ai_interaction_count": {"type": "integer", "minimum": 0},
                "ai_config_version_count": {"type": "integer", "minimum": 0},
            },
        },
    },
}

def _json_type_matches(value, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return False

def _schema_errors(value, schema: dict, path: str = "$") -> list[str]:
    """Validate the JSON-Schema subset used by EXPORT_DOCUMENT_SCHEMA."""
    errors = []
    expected = schema.get("type")
    if expected is not None:
        names = expected if isinstance(expected, list) else [expected]
        if not any(_json_type_matches(value, name) for name in names):
            return [f"{path}: expected {'/'.join(names)}"]
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: must be one of {schema['enum']}")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{path}: shorter than {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path}: longer than {schema['maxLength']}")
        if "pattern" in schema and re.fullmatch(schema["pattern"], value) is None:
            errors.append(f"{path}: does not match required format")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: below minimum {schema['minimum']}")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}.{key}: is required")
        properties = schema.get("properties", {})
        for key, item in value.items():
            if key in properties:
                errors.extend(_schema_errors(item, properties[key], f"{path}.{key}"))
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}.{key}: is not allowed")
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            errors.extend(_schema_errors(item, schema["items"], f"{path}[{index}]"))
    return errors

def export_document_errors(
    document: Any,
    *,
    expected_job_id: int | None = None,
    expected_lesson_id: int | None = None,
    expected_schema_version: str | None = None,
) -> list[str]:
    errors = _schema_errors(document, EXPORT_DOCUMENT_SCHEMA)
    if not isinstance(document, dict):
        return errors
    if expected_job_id is not None and document.get("job_id") != expected_job_id:
        errors.append("$.job_id: does not match export job")
    if expected_lesson_id is not None and not (
        isinstance(document.get("lesson"), dict)
        and document["lesson"].get("id") == expected_lesson_id
    ):
        errors.append("$.lesson.id: does not match export lesson")
    if expected_schema_version is not None and document.get("schema_version") != expected_schema_version:
        errors.append("$.schema_version: does not match export job")
    return errors

def validate_export_document(document: Any, **expected) -> Any:
    errors = export_document_errors(document, **expected)
    if errors:
        raise ValueError("Export schema validation failed: " + "; ".join(errors[:5]))
    return document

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

def iso_timestamp(value):
    """Normalize SQLite timestamps to explicit UTC ISO-8601 for archives."""
    if not value:
        return value
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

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
        CREATE TABLE IF NOT EXISTS knowledge_points(id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id), name TEXT NOT NULL, created_by INTEGER REFERENCES users(id), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(course_id,name));
        CREATE TABLE IF NOT EXISTS offline_grade_imports(id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id), teacher_id INTEGER NOT NULL REFERENCES users(id), template_version TEXT NOT NULL, row_count INTEGER NOT NULL, filename TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS offline_grades(id INTEGER PRIMARY KEY, import_id INTEGER NOT NULL REFERENCES offline_grade_imports(id), course_id INTEGER NOT NULL REFERENCES courses(id), student_id INTEGER NOT NULL REFERENCES users(id), knowledge_point_id INTEGER NOT NULL REFERENCES knowledge_points(id), score REAL NOT NULL, source_type TEXT NOT NULL DEFAULT 'offline_import', source_label TEXT NOT NULL DEFAULT '线下作业成绩（教师导入）', imported_by INTEGER NOT NULL REFERENCES users(id), imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE INDEX IF NOT EXISTS idx_offline_grades_course_student ON offline_grades(course_id,student_id,knowledge_point_id);
        CREATE TABLE IF NOT EXISTS self_assessments(id INTEGER PRIMARY KEY, lesson_id INTEGER NOT NULL REFERENCES lessons(id), student_id INTEGER NOT NULL REFERENCES users(id), content TEXT NOT NULL, submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE INDEX IF NOT EXISTS idx_self_assessments_lesson_student ON self_assessments(lesson_id,student_id,submitted_at);
        CREATE TABLE IF NOT EXISTS ai_configs(task_id INTEGER PRIMARY KEY REFERENCES tasks(id), enabled INTEGER NOT NULL DEFAULT 0, prompt TEXT NOT NULL DEFAULT '', scoring_rule TEXT NOT NULL DEFAULT '', version INTEGER NOT NULL DEFAULT 1, updated_by INTEGER REFERENCES users(id), updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS ai_config_versions(id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id), version INTEGER NOT NULL, enabled INTEGER NOT NULL, prompt TEXT NOT NULL DEFAULT '', scoring_rule TEXT NOT NULL DEFAULT '', updated_by INTEGER REFERENCES users(id), updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(task_id, version));
        CREATE TABLE IF NOT EXISTS ai_interactions(id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id), student_id INTEGER NOT NULL REFERENCES users(id), prompt TEXT NOT NULL, response TEXT, status TEXT NOT NULL, source_type TEXT NOT NULL DEFAULT 'mock', ai_config_version INTEGER, asked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, replied_at TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS export_jobs(id INTEGER PRIMARY KEY, lesson_id INTEGER NOT NULL REFERENCES lessons(id), teacher_id INTEGER NOT NULL REFERENCES users(id), status TEXT NOT NULL DEFAULT 'Pending', schema_version TEXT NOT NULL, filename TEXT, error_message TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, completed_at TEXT);
        CREATE INDEX IF NOT EXISTS idx_export_jobs_lesson ON export_jobs(lesson_id);
        CREATE TABLE IF NOT EXISTS questions(id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id), created_by INTEGER NOT NULL REFERENCES users(id), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS ai_generation_batches(id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id), course_id INTEGER NOT NULL REFERENCES courses(id), teacher_id INTEGER NOT NULL REFERENCES users(id), knowledge_point TEXT NOT NULL, level TEXT NOT NULL, count INTEGER NOT NULL, question_type TEXT NOT NULL, source_question_id INTEGER REFERENCES questions(id), request_id TEXT, status TEXT NOT NULL, error_message TEXT, source_type TEXT NOT NULL DEFAULT 'mock', source_label TEXT NOT NULL DEFAULT 'Mock AI（模拟）', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, completed_at TEXT, UNIQUE(task_id, teacher_id, request_id));
        CREATE TABLE IF NOT EXISTS question_versions(id INTEGER PRIMARY KEY, question_id INTEGER NOT NULL REFERENCES questions(id), version INTEGER NOT NULL, content_json TEXT NOT NULL, knowledge_point TEXT NOT NULL, level TEXT NOT NULL, question_type TEXT NOT NULL, review_status TEXT NOT NULL DEFAULT 'Draft', publishable INTEGER NOT NULL DEFAULT 0, source_type TEXT NOT NULL DEFAULT 'mock', source_label TEXT NOT NULL DEFAULT 'Mock AI（模拟）', generation_batch_id INTEGER REFERENCES ai_generation_batches(id), source_question_id INTEGER REFERENCES questions(id), created_by INTEGER NOT NULL REFERENCES users(id), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, reviewed_by INTEGER REFERENCES users(id), reviewed_at TEXT, review_comment TEXT, UNIQUE(question_id, version));
        CREATE INDEX IF NOT EXISTS idx_question_versions_batch ON question_versions(generation_batch_id);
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
        # Lightweight migration for databases created before US-017 added version lineage.
        question_version_columns = {row["name"] for row in c.execute("PRAGMA table_info(question_versions)")}
        if "parent_version_id" not in question_version_columns:
            c.execute("ALTER TABLE question_versions ADD COLUMN parent_version_id INTEGER REFERENCES question_versions(id)")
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
class KnowledgePointInput(BaseModel):
    name:str=Field(min_length=1,max_length=200)

    @field_validator("name")
    @classmethod
    def name_must_have_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("knowledge point name must not be blank")
        return value
class OfflineGradeRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    student_username:str=Field(min_length=1,max_length=100)
    knowledge_point:str=Field(min_length=1,max_length=200)
    score:float=Field(ge=0,le=100)

    @field_validator("student_username", "knowledge_point")
    @classmethod
    def strip_required_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("value must not be blank")
        return value
class OfflineGradeImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template_version:Literal["offline-grades-v1"]
    rows:list[OfflineGradeRow]=Field(min_length=1,max_length=1000)
class SelfAssessmentInput(BaseModel):
    content:str=Field(min_length=1,max_length=5000)

    @field_validator("content")
    @classmethod
    def content_must_have_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("self-assessment content must not be blank")
        return value

def user_for_token(token: str | None):
    if not token:
        return None
    with db() as c:
        user = c.execute(
            "SELECT u.id,u.name,u.role FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token=?",
            (token,),
        ).fetchone()
    return dict(user) if user else None
class AIConfigInput(BaseModel):
    enabled: bool
    prompt: str = Field(default="", max_length=2000)
    scoring_rule: str = Field(default="", max_length=2000)
    expected_version: int | None = Field(default=None, ge=0)
class HintInput(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)
    request_id: str = Field(min_length=1, max_length=100)
class VariantInput(BaseModel):
    knowledge_point: str = Field(min_length=1, max_length=200)
    level: Literal["easy", "medium", "hard"] = "medium"
    count: int = Field(ge=1, le=10)
    question_type: Literal["single_choice", "short_answer"] = "single_choice"
    source_question_id: int | None = None
    request_id: str | None = Field(default=None, min_length=1, max_length=100)
class QuestionEditInput(BaseModel):
    base_version: int = Field(ge=1)
    content: dict[str, Any]
    knowledge_point: str | None = Field(default=None, min_length=1, max_length=200)
    level: Literal["easy", "medium", "hard"] | None = None
    question_type: Literal["single_choice", "short_answer"] | None = None
class QuestionReviewInput(BaseModel):
    version: int = Field(ge=1)
    decision: Literal["approve", "reject"]
    comment: str | None = Field(default=None, max_length=1000)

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

def lesson_access(c, lesson_id, user):
    lesson = c.execute("SELECT * FROM lessons WHERE id=?", (lesson_id,)).fetchone()
    if not lesson:
        raise HTTPException(404, "Lesson not found")
    course = c.execute("SELECT * FROM courses WHERE id=?", (lesson["course_id"],)).fetchone()
    if not course:
        raise HTTPException(404, "Course not found")
    if user["role"] != "teacher" or course["teacher_id"] != user["id"]:
        raise HTTPException(403, "Lesson forbidden")
    return lesson

def lesson_payload(row) -> dict:
    return {
        "id": row["id"],
        "course_id": row["course_id"],
        "title": row["title"],
        "created_by": row["created_by"],
        "created_at": iso_timestamp(row["created_at"]),
    }

def student_ref(course_id: int, student_id: int) -> str:
    """Stable pseudonymous student reference scoped to one course."""
    salt = os.environ.get("CLASSFLOW_EXPORT_SALT", "classflow-synthetic-demo-salt")
    digest = hmac.new(salt.encode(), f"{course_id}:{student_id}".encode(), hashlib.sha256).hexdigest()
    return "stu_" + digest[:16]

def build_lesson_process(c, lesson) -> dict:
    course = c.execute(
        "SELECT id,name,teacher_id FROM courses WHERE id=?", (lesson["course_id"],)
    ).fetchone()
    enrolled_ids = {
        row["student_id"]
        for row in c.execute(
            "SELECT student_id FROM enrollments WHERE course_id=?", (course["id"],)
        )
    }
    member_ids = set(enrolled_ids)
    task_items = []
    submission_count = 0
    interaction_count = 0
    for task in c.execute(
        "SELECT id,title,status FROM tasks WHERE lesson_id=? ORDER BY id", (lesson["id"],)
    ).fetchall():
        submissions = []
        for row in c.execute(
            """
            SELECT id,student_id,answer,attempt,submitted_at
            FROM submissions WHERE task_id=? ORDER BY id
            """,
            (task["id"],),
        ):
            member_ids.add(row["student_id"])
            submissions.append(
                {
                    "id": row["id"],
                    "student_ref": student_ref(course["id"], row["student_id"]),
                    "answer": row["answer"],
                    "attempt": row["attempt"],
                    "submitted_at": iso_timestamp(row["submitted_at"]),
                    "source_type": "student",
                    "source_label": "学生作答",
                }
            )
        interactions = []
        for row in ai_interaction_rows(c, task["id"]):
            member_ids.add(row["student_id"])
            item = dict(row)
            item["student_ref"] = student_ref(course["id"], item.pop("student_id"))
            for key in ("asked_at", "replied_at", "created_at"):
                item[key] = iso_timestamp(item[key])
            interactions.append(item)
        submission_count += len(submissions)
        interaction_count += len(interactions)
        task_items.append(
            {
                "id": task["id"],
                "title": task["title"],
                "status": task["status"],
                "source_type": "teacher",
                "source_label": "教师创建",
                "submissions": submissions,
                "ai_interactions": interactions,
            }
        )
    members = [
        {
            "student_ref": student_ref(course["id"], student_id),
            "enrolled": student_id in enrolled_ids,
        }
        for student_id in member_ids
    ]
    members.sort(key=lambda item: item["student_ref"])
    return {
        "lesson": lesson_payload(lesson),
        "course": {"id": course["id"], "name": course["name"]},
        "generated_at": iso_timestamp(datetime.now(timezone.utc)),
        "members": members,
        "tasks": task_items,
        "summary": {
            "member_count": len(members),
            "task_count": len(task_items),
            "submission_count": submission_count,
            "ai_interaction_count": interaction_count,
        },
    }

def build_export_document(c, lesson, job_id: int) -> dict:
    base = build_lesson_process(c, lesson)
    config_count = 0
    for task in base["tasks"]:
        versions = []
        for row in c.execute(
            "SELECT * FROM ai_config_versions WHERE task_id=? ORDER BY version",
            (task["id"],),
        ):
            versions.append(
                {
                    "version": row["version"],
                    "enabled": bool(row["enabled"]),
                    "prompt": row["prompt"],
                    "scoring_rule": row["scoring_rule"],
                    "updated_by": row["updated_by"],
                    "updated_at": iso_timestamp(row["updated_at"]),
                    "source_type": "teacher",
                    "source_label": "教师配置",
                }
            )
        task["ai_config_versions"] = versions
        config_count += len(versions)
    base["lesson"].update({"source_type": "teacher", "source_label": "教师创建课时"})
    base["course"].update({"source_type": "teacher", "source_label": "教师创建课程"})
    base["summary"]["ai_config_version_count"] = config_count
    return {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "job_id": job_id,
        "generated_at": base["generated_at"],
        "source_type": "classflow_persisted",
        "source_label": "ClassFlow 已持久化学习数据",
        "lesson": base["lesson"],
        "course": base["course"],
        "members": base["members"],
        "tasks": base["tasks"],
        "summary": base["summary"],
    }

def export_filename(lesson_id: int, job_id: int) -> str:
    return f"lesson-{lesson_id}-export-{job_id}-v{EXPORT_SCHEMA_VERSION}.json"

def export_job_payload(row) -> dict:
    completed = row["status"] == "Completed"
    return {
        "job_id": row["id"],
        "id": row["id"],
        "lesson_id": row["lesson_id"],
        "status": row["status"],
        "schema_version": row["schema_version"],
        "filename": row["filename"],
        "error_message": row["error_message"],
        "created_at": iso_timestamp(row["created_at"]),
        "completed_at": iso_timestamp(row["completed_at"]),
        "download_url": f"/api/v1/exports/{row['id']}/download" if completed else None,
    }

def write_export_file(filename: str, document: dict) -> Path:
    validate_export_document(document)
    export_dir = Path(EXPORT_DIR)
    export_dir.mkdir(parents=True, exist_ok=True)
    target = export_dir / Path(filename).name
    payload = json.dumps(document, ensure_ascii=False, indent=2)
    fd, temp_name = tempfile.mkstemp(
        dir=str(export_dir), prefix=target.name + ".", suffix=".tmp"
    )
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(payload)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        with temp_path.open("r", encoding="utf-8") as stream:
            reparsed = json.load(stream)
        validate_export_document(
            reparsed,
            expected_job_id=document["job_id"],
            expected_lesson_id=document["lesson"]["id"],
            expected_schema_version=document["schema_version"],
        )
        os.replace(temp_path, target)
        return target
    except Exception:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

def remove_export_artifact(path) -> None:
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass

def fail_export_job(job_id: int, message: str) -> None:
    try:
        with db() as c:
            c.execute(
                """
                UPDATE export_jobs
                SET status='Failed', filename=NULL, error_message=?, completed_at=CURRENT_TIMESTAMP
                WHERE id=? AND status IN ('Pending','Running')
                """,
                (str(message)[:500], job_id),
            )
    except Exception:
        pass

def run_export_job(job_id: int, lesson_id: int, user):
    filename = export_filename(lesson_id, job_id)
    written_path = None
    try:
        with db() as c:
            c.execute(
                "UPDATE export_jobs SET status='Running' WHERE id=? AND status='Pending'",
                (job_id,),
            )
        with db() as c:
            c.execute("BEGIN")
            lesson = lesson_access(c, lesson_id, user)
            document = build_export_document(c, lesson, job_id)
            written_path = write_export_file(filename, document)
        with db() as c:
            c.execute(
                """
                UPDATE export_jobs
                SET status='Completed', filename=?, error_message=NULL, completed_at=CURRENT_TIMESTAMP
                WHERE id=? AND status='Running'
                """,
                (filename, job_id),
            )
            row = c.execute("SELECT * FROM export_jobs WHERE id=?", (job_id,)).fetchone()
            if not row or row["status"] != "Completed":
                raise RuntimeError("Export job could not be completed")
            return export_job_payload(row)
    except HTTPException as exc:
        if written_path is not None:
            remove_export_artifact(written_path)
        fail_export_job(job_id, f"HTTP {exc.status_code}: {exc.detail}")
        raise
    except Exception as exc:
        if written_path is not None:
            remove_export_artifact(written_path)
        fail_export_job(job_id, f"{type(exc).__name__}: {exc}")
        raise HTTPException(503, "Export failed")

def authorized_export_job(c, job_id: int, user):
    job = c.execute("SELECT * FROM export_jobs WHERE id=?", (job_id,)).fetchone()
    if not job:
        raise HTTPException(404, "Export job not found")
    if user["role"] != "teacher" or job["teacher_id"] != user["id"]:
        raise HTTPException(403, "Export job forbidden")
    lesson_access(c, job["lesson_id"], user)
    return job

def mock_ai_hint(prompt: str, teacher_prompt: str = "") -> str:
    """Mock AI adapter. Clearly marked as simulated; not a real model call."""
    if teacher_prompt:
        return f"[AI-MOCK] 提示（教师规则：{teacher_prompt}）：请先回顾任务要求，再分步检查你的思路。你的问题：{prompt}"
    return f"[AI-MOCK] 提示：请先回顾任务要求，再分步检查你的思路。你的问题：{prompt}"

LEVEL_LABELS = {"easy": "基础", "medium": "进阶", "hard": "挑战"}

def mock_ai_variants(knowledge_point: str, level: str, count: int, question_type: str, source_question_id: int | None = None) -> list[dict]:
    """Mock AI adapter for variant generation. Returns unpersisted draft contents."""
    variants = []
    reference = f"（参考原题 #{source_question_id}）" if source_question_id is not None else ""
    level_label = LEVEL_LABELS[level]
    for index in range(1, count + 1):
        label = f"[Mock 变式 {index}]"
        if question_type == "single_choice":
            correct_index = (index - 1) % 4
            correct_text = f"结合「{knowledge_point}」的条件逐步推导"
            distractors = [
                "只记忆结论，不分析题目条件",
                "忽略题目约束，直接猜测答案",
                "只写出结果，不说明任何理由",
            ]
            options = []
            distractor_index = 0
            for position in range(4):
                if position == correct_index:
                    text = correct_text
                else:
                    text = distractors[distractor_index]
                    distractor_index += 1
                options.append(f"{'ABCD'[position]}. {text}")
            variants.append(
                {
                    "generated_label": label,
                    "stem": f"{label} 在「{knowledge_point}」（{level_label}）学习中，哪种做法最合适？{reference}",
                    "options": options,
                    "answer": "ABCD"[correct_index],
                    "explanation": f"应结合「{knowledge_point}」的条件逐步推导，而不是死记或猜测。",
                }
            )
        else:
            variants.append(
                {
                    "generated_label": label,
                    "stem": f"{label} 请解释「{knowledge_point}」（{level_label}）的关键条件，并给出一个应用例子。{reference}",
                    "reference_answer": f"能准确说明「{knowledge_point}」的关键条件，并结合一个具体例子进行分析。",
                    "explanation": "参考评分要点：概念准确、条件完整、例子贴合。",
                }
            )
    return variants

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

def question_version_payload(row) -> dict:
    return {
        "version_id": row["id"],
        "question_id": row["question_id"],
        "version": row["version"],
        "parent_version_id": row["parent_version_id"],
        "content": json.loads(row["content_json"]),
        "knowledge_point": row["knowledge_point"],
        "level": row["level"],
        "question_type": row["question_type"],
        "review_status": row["review_status"],
        "publishable": bool(row["publishable"]),
        "source_type": row["source_type"],
        "source_label": row["source_label"],
        "ai_generated": row["source_type"] == "mock",
        "generation_batch_id": row["generation_batch_id"],
        "source_question_id": row["source_question_id"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "reviewed_by": row["reviewed_by"],
        "reviewed_at": row["reviewed_at"],
        "review_comment": row["review_comment"],
    }

def variant_batch_payload(c, batch, replayed: bool = False) -> dict:
    drafts = [
        question_version_payload(row)
        for row in c.execute(
            "SELECT * FROM question_versions WHERE generation_batch_id=? ORDER BY id",
            (batch["id"],),
        )
    ]
    return {
        "batch_id": batch["id"],
        "task_id": batch["task_id"],
        "activity_id": batch["task_id"],
        "status": batch["status"],
        "params": {
            "knowledge_point": batch["knowledge_point"],
            "level": batch["level"],
            "count": batch["count"],
            "question_type": batch["question_type"],
            "source_question_id": batch["source_question_id"],
        },
        "request_id": batch["request_id"],
        "source_type": batch["source_type"],
        "source_label": batch["source_label"],
        "review_required": True,
        "auto_published": False,
        "error": batch["error_message"],
        "created_at": batch["created_at"],
        "completed_at": batch["completed_at"],
        "drafts": drafts,
        "replayed": replayed,
    }

def question_access(c, question_id: int, user):
    question = c.execute(
        """
        SELECT q.*, c.teacher_id FROM questions q
        JOIN courses c ON c.id=q.course_id WHERE q.id=?
        """,
        (question_id,),
    ).fetchone()
    if not question:
        raise HTTPException(404, "Question not found")
    if user["role"] != "teacher" or question["teacher_id"] != user["id"]:
        raise HTTPException(403, "Role forbidden")
    return question

def validate_question_content(content: dict, question_type: str) -> dict:
    if not isinstance(content, dict):
        raise HTTPException(422, "content must be an object")

    def required_text(key: str, max_length: int) -> str:
        value = content.get(key)
        if not isinstance(value, str) or not value.strip():
            raise HTTPException(422, f"content.{key} is required")
        value = value.strip()
        if len(value) > max_length:
            raise HTTPException(422, f"content.{key} is too long")
        return value

    def optional_text(key: str, max_length: int) -> str:
        value = content.get(key, "")
        if value is None:
            return ""
        if not isinstance(value, str):
            raise HTTPException(422, f"content.{key} must be a string")
        value = value.strip()
        if len(value) > max_length:
            raise HTTPException(422, f"content.{key} is too long")
        return value

    normalized: dict[str, Any] = {}
    if question_type == "single_choice":
        normalized["stem"] = required_text("stem", 5000)
        options = content.get("options")
        if not isinstance(options, list) or not 2 <= len(options) <= 8:
            raise HTTPException(422, "content.options must contain 2 to 8 choices")
        cleaned_options = []
        for option in options:
            if not isinstance(option, str) or not option.strip():
                raise HTTPException(422, "each option must be a non-empty string")
            option = option.strip()
            if len(option) > 1000:
                raise HTTPException(422, "each option must be at most 1000 characters")
            cleaned_options.append(option)
        normalized["options"] = cleaned_options
        answer = content.get("answer")
        if not isinstance(answer, str) or len(answer.strip()) != 1:
            raise HTTPException(422, "content.answer must be a single option letter")
        answer = answer.strip().upper()
        if answer not in "ABCDEFGH"[: len(cleaned_options)]:
            raise HTTPException(422, "content.answer is outside the available options")
        normalized["answer"] = answer
        normalized["explanation"] = optional_text("explanation", 2000)
    elif question_type == "short_answer":
        normalized["stem"] = required_text("stem", 5000)
        normalized["reference_answer"] = required_text("reference_answer", 2000)
        normalized["explanation"] = optional_text("explanation", 2000)
    else:
        raise HTTPException(422, "Unsupported question type")
    label = optional_text("generated_label", 100)
    if label:
        normalized["generated_label"] = label
    return normalized

def published_version_payload(c, question_id: int):
    row = c.execute(
        """
        SELECT * FROM question_versions
        WHERE question_id=? AND publishable=1 AND review_status='Approved'
        ORDER BY version DESC LIMIT 1
        """,
        (question_id,),
    ).fetchone()
    return question_version_payload(row) if row else None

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

@app.post("/api/v1/courses/{course_id}/lessons", status_code=201)
def create_lesson(course_id:int, x:LessonInput, user=Depends(auth)):
    role(user,"teacher")
    title = x.title.strip()
    if not title:
        raise HTTPException(422, "Lesson title is required")
    with db() as c:
        access(c, course_id, user)
        n = c.execute(
            "INSERT INTO lessons(course_id,title,created_by) VALUES (?,?,?)",
            (course_id, title, user["id"]),
        ).lastrowid
        row = c.execute("SELECT * FROM lessons WHERE id=?", (n,)).fetchone()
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
        )
        items = []
        for row in rows:
            item = lesson_payload(row)
            item["task_count"] = row["task_count"]
            items.append(item)
        return items

@app.post("/api/v1/lessons/{lesson_id}/activities", status_code=201)
def create_activity(lesson_id:int, x:TaskInput, user=Depends(auth)):
    role(user,"teacher")
    with db() as c:
        lesson = lesson_access(c, lesson_id, user)
        n = c.execute(
            "INSERT INTO tasks(course_id,lesson_id,title) VALUES (?,?,?)",
            (lesson["course_id"], lesson["id"], x.title),
        ).lastrowid
        return {
            "id": n,
            "activity_id": n,
            "course_id": lesson["course_id"],
            "lesson_id": lesson["id"],
            "title": x.title,
            "status": "Published",
        }

@app.post("/api/v1/courses/{course_id}/tasks",status_code=201)
def publish(course_id:int,x:TaskInput,user=Depends(auth)):
    role(user,"teacher")
    with db() as c:
        access(c,course_id,user)
        if x.lesson_id is not None:
            lesson = lesson_access(c, x.lesson_id, user)
            if lesson["course_id"] != course_id:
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

@app.post("/api/v1/lessons/{lesson_id}/self-assessments", status_code=201)
def submit_self_assessment(lesson_id:int, x:SelfAssessmentInput, user=Depends(auth)):
    role(user, "student")
    with db() as c:
        lesson = c.execute("SELECT * FROM lessons WHERE id=?", (lesson_id,)).fetchone()
        if not lesson:
            raise HTTPException(404, "Lesson not found")
        access(c, lesson["course_id"], user)
        assessment_id = c.execute(
            "INSERT INTO self_assessments(lesson_id,student_id,content) VALUES (?,?,?)",
            (lesson_id, user["id"], x.content),
        ).lastrowid
        row = c.execute(
            "SELECT id,lesson_id,student_id,content,submitted_at FROM self_assessments WHERE id=?",
            (assessment_id,),
        ).fetchone()
        result = dict(row)
        result["course_id"] = lesson["course_id"]
        return result

@app.get("/api/v1/lessons/{lesson_id}/self-assessments")
def list_self_assessments(lesson_id:int, user=Depends(auth)):
    with db() as c:
        lesson = c.execute("SELECT * FROM lessons WHERE id=?", (lesson_id,)).fetchone()
        if not lesson:
            raise HTTPException(404, "Lesson not found")
        access(c, lesson["course_id"], user)
        sql = """
            SELECT sa.id, sa.lesson_id, sa.student_id, sa.content, sa.submitted_at
            FROM self_assessments sa WHERE sa.lesson_id=?
        """
        params = [lesson_id]
        if user["role"] == "student":
            sql += " AND sa.student_id=?"
            params.append(user["id"])
        sql += " ORDER BY sa.submitted_at DESC, sa.id DESC"
        rows = c.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

@app.get("/api/v1/lessons/{lesson_id}/process")
def lesson_process(lesson_id:int, user=Depends(auth)):
    role(user,"teacher")
    with db() as c:
        c.execute("BEGIN")
        lesson = lesson_access(c, lesson_id, user)
        return build_lesson_process(c, lesson)

@app.post("/api/v1/lessons/{lesson_id}/exports", status_code=202)
def create_lesson_export(lesson_id:int, user=Depends(auth)):
    role(user,"teacher")
    with db() as c:
        lesson_access(c, lesson_id, user)
        job_id = c.execute(
            "INSERT INTO export_jobs(lesson_id,teacher_id,status,schema_version) VALUES (?,?,?,?)",
            (lesson_id, user["id"], "Pending", EXPORT_SCHEMA_VERSION),
        ).lastrowid
    return run_export_job(job_id, lesson_id, user)

@app.get("/api/v1/exports/schema")
def get_export_schema(user=Depends(auth)):
    return EXPORT_DOCUMENT_SCHEMA

@app.get("/api/v1/exports/{job_id}")
def get_export_job(job_id:int, user=Depends(auth)):
    role(user,"teacher")
    with db() as c:
        job = authorized_export_job(c, job_id, user)
        return export_job_payload(job)

@app.get("/api/v1/exports/{job_id}/download")
def download_export(job_id:int, user=Depends(auth)):
    role(user,"teacher")
    with db() as c:
        job = authorized_export_job(c, job_id, user)
        if job["status"] != "Completed" or not job["filename"]:
            raise HTTPException(409, "Export is not completed")
        filename = Path(job["filename"]).name
        artifact = Path(EXPORT_DIR) / filename
        if not artifact.is_file():
            raise HTTPException(409, "Export artifact unavailable")
        try:
            content = artifact.read_text(encoding="utf-8")
            document = json.loads(content)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            raise HTTPException(409, "Export artifact invalid")
        if not isinstance(document, dict) or document.get("job_id") != job["id"]:
            raise HTTPException(409, "Export artifact invalid")
        if document.get("schema_version") != job["schema_version"]:
            raise HTTPException(409, "Export artifact version mismatch")
        try:
            validate_export_document(
                document,
                expected_job_id=job["id"],
                expected_lesson_id=job["lesson_id"],
                expected_schema_version=job["schema_version"],
            )
        except ValueError:
            raise HTTPException(409, "Export artifact failed schema validation")
        return Response(
            content=content,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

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

def knowledge_point_payload(row) -> dict:
    return {
        "id": row["id"],
        "course_id": row["course_id"],
        "name": row["name"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
    }

@app.post("/api/v1/courses/{course_id}/knowledge-points", status_code=201)
def create_knowledge_point(course_id:int, x:KnowledgePointInput, user=Depends(auth)):
    role(user, "teacher")
    with db() as c:
        access(c, course_id, user)
        if c.execute(
            "SELECT 1 FROM knowledge_points WHERE course_id=? AND name=?",
            (course_id, x.name),
        ).fetchone():
            raise HTTPException(409, "Knowledge point already exists")
        point_id = c.execute(
            "INSERT INTO knowledge_points(course_id,name,created_by) VALUES (?,?,?)",
            (course_id, x.name, user["id"]),
        ).lastrowid
        row = c.execute("SELECT * FROM knowledge_points WHERE id=?", (point_id,)).fetchone()
        return knowledge_point_payload(row)

@app.get("/api/v1/courses/{course_id}/knowledge-points")
def list_knowledge_points(course_id:int, user=Depends(auth)):
    with db() as c:
        access(c, course_id, user)
        rows = c.execute(
            "SELECT * FROM knowledge_points WHERE course_id=? ORDER BY id", (course_id,)
        ).fetchall()
        return [knowledge_point_payload(row) for row in rows]

def _offline_issues_from_validation(exc: ValidationError) -> list[dict]:
    issues = []
    for error in exc.errors():
        location = list(error.get("loc", ()))
        row_number = None
        if len(location) >= 2 and location[0] == "rows" and isinstance(location[1], int):
            row_number = location[1] + 1
            location = location[2:]
        issues.append(
            {
                "row": row_number,
                "field": ".".join(str(part) for part in location) or "request",
                "message": error["msg"],
            }
        )
    return issues

def _reject_offline_import(issues: list[dict], message: str = "线下成绩导入校验失败，整批拒绝，未写入记录"):
    raise HTTPException(422, detail={"message": message, "errors": issues})

def _parse_offline_grade_csv(raw: bytes) -> OfflineGradeImport:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        _reject_offline_import(
            [{"row": None, "field": "file", "message": "CSV must be UTF-8 encoded"}],
            "无法读取 CSV 模板，整批拒绝，未写入记录",
        )
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames != OFFLINE_GRADE_COLUMNS:
        _reject_offline_import(
            [
                {
                    "row": None,
                    "field": "header",
                    "message": "expected columns: " + ",".join(OFFLINE_GRADE_COLUMNS),
                }
            ],
            "未知的线下成绩模板，整批拒绝，未写入记录",
        )
    issues = []
    parsed_rows = []
    for line_number, raw_row in enumerate(reader, start=2):
        try:
            parsed_rows.append(OfflineGradeRow.model_validate(raw_row))
        except ValidationError as exc:
            for issue in _offline_issues_from_validation(exc):
                # Expose the 1-based data row number, consistently with the JSON template.
                issue["row"] = line_number - 1
                issues.append(issue)
    if len(parsed_rows) > 1000:
        issues.append({"row": None, "field": "rows", "message": "at most 1000 rows are allowed"})
    if issues:
        _reject_offline_import(issues)
    if not parsed_rows:
        _reject_offline_import(
            [{"row": None, "field": "rows", "message": "at least one data row is required"}]
        )
    return OfflineGradeImport(
        template_version=OFFLINE_GRADE_TEMPLATE_VERSION, rows=parsed_rows
    )

def _import_offline_grade_rows(course_id:int, payload:OfflineGradeImport, user:dict, filename:str|None=None):
    role(user, "teacher")
    with db() as c:
        access(c, course_id, user)
        c.execute("BEGIN IMMEDIATE")
        issues = []
        resolved = []
        for row_number, row in enumerate(payload.rows, start=1):
            student = c.execute(
                """
                SELECT u.id FROM users u JOIN enrollments e ON e.student_id=u.id
                WHERE e.course_id=? AND u.name=? AND u.role='student'
                """,
                (course_id, row.student_username),
            ).fetchone()
            point = c.execute(
                "SELECT id FROM knowledge_points WHERE course_id=? AND name=?",
                (course_id, row.knowledge_point),
            ).fetchone()
            messages = []
            if not student:
                messages.append("student_username is not an enrolled student of this course")
            if not point:
                messages.append("knowledge_point is not registered for this course")
            if messages:
                issues.append(
                    {
                        "row": row_number,
                        "student_username": row.student_username,
                        "knowledge_point": row.knowledge_point,
                        "message": "; ".join(messages),
                    }
                )
            else:
                resolved.append((row, student["id"], point["id"]))
        if issues:
            _reject_offline_import(issues)
        safe_filename = Path(filename).name[:255] if filename else None
        import_id = c.execute(
            """
            INSERT INTO offline_grade_imports(course_id,teacher_id,template_version,row_count,filename)
            VALUES (?,?,?,?,?)
            """,
            (
                course_id,
                user["id"],
                payload.template_version,
                len(payload.rows),
                safe_filename,
            ),
        ).lastrowid
        for row, student_id, point_id in resolved:
            c.execute(
                """
                INSERT INTO offline_grades(import_id,course_id,student_id,knowledge_point_id,score,imported_by)
                VALUES (?,?,?,?,?,?)
                """,
                (import_id, course_id, student_id, point_id, row.score, user["id"]),
            )
        imported = c.execute(
            """
            SELECT g.id, g.student_id, u.name AS student_username,
                   g.knowledge_point_id, k.name AS knowledge_point, g.score,
                   g.source_type, g.source_label, g.imported_at
            FROM offline_grades g
            JOIN users u ON u.id=g.student_id
            JOIN knowledge_points k ON k.id=g.knowledge_point_id
            WHERE g.import_id=? ORDER BY g.id
            """,
            (import_id,),
        ).fetchall()
        batch = c.execute(
            "SELECT id,created_at FROM offline_grade_imports WHERE id=?", (import_id,)
        ).fetchone()
        return {
            "import_id": import_id,
            "course_id": course_id,
            "template_version": payload.template_version,
            "imported_rows": len(imported),
            "filename": safe_filename,
            "source_type": "offline_import",
            "source_label": "线下作业成绩（教师导入）",
            "imported_at": batch["created_at"],
            "records": [dict(row) for row in imported],
        }

@app.post("/api/v1/courses/{course_id}/offline-grades/import", status_code=201)
def import_offline_grades(course_id:int, payload:OfflineGradeImport, user=Depends(auth)):
    return _import_offline_grade_rows(course_id, payload, user)

@app.post("/api/v1/courses/{course_id}/offline-grades/import-file", status_code=201)
async def import_offline_grades_file(course_id:int, file:UploadFile=File(...), user=Depends(auth)):
    role(user, "teacher")
    filename = file.filename or ""
    raw = await file.read(OFFLINE_GRADE_MAX_FILE_BYTES + 1)
    await file.close()
    if len(raw) > OFFLINE_GRADE_MAX_FILE_BYTES:
        raise HTTPException(413, "Offline grade file exceeds 2 MiB")
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        payload = _parse_offline_grade_csv(raw)
    elif suffix == ".json":
        try:
            obj = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            _reject_offline_import(
                [{"row": None, "field": "file", "message": "invalid JSON file"}],
                "无法读取 JSON 模板，整批拒绝，未写入记录",
            )
        try:
            payload = OfflineGradeImport.model_validate(obj)
        except ValidationError as exc:
            _reject_offline_import(_offline_issues_from_validation(exc))
    else:
        raise HTTPException(415, "Only offline-grades-v1 .csv or .json files are accepted")
    return _import_offline_grade_rows(course_id, payload, user, filename=filename)

@app.get("/api/v1/courses/{course_id}/offline-grades")
def list_offline_grades(course_id:int, user=Depends(auth)):
    role(user, "teacher")
    with db() as c:
        access(c, course_id, user)
        rows = c.execute(
            """
            SELECT g.id, g.import_id, g.student_id, u.name AS student_username,
                   g.knowledge_point_id, k.name AS knowledge_point, g.score,
                   g.source_type, g.source_label, g.imported_by, g.imported_at
            FROM offline_grades g
            JOIN users u ON u.id=g.student_id
            JOIN knowledge_points k ON k.id=g.knowledge_point_id
            WHERE g.course_id=? ORDER BY g.id
            """,
            (course_id,),
        ).fetchall()
        return [dict(row) for row in rows]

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

@app.post("/api/v1/activities/{activity_id}/variants", status_code=201)
def generate_variants(activity_id:int, x:VariantInput, user=Depends(auth)):
    role(user,"teacher")
    knowledge_point = x.knowledge_point.strip()
    if not knowledge_point:
        raise HTTPException(422, "Knowledge point is required")
    with db() as c:
        task = task_access(c, activity_id, user)
        if x.source_question_id is not None:
            source = c.execute(
                "SELECT id FROM questions WHERE id=? AND course_id=?",
                (x.source_question_id, task["course_id"]),
            ).fetchone()
            if not source:
                raise HTTPException(404, "Source question not found")
        if x.request_id:
            existing = c.execute(
                "SELECT * FROM ai_generation_batches WHERE task_id=? AND teacher_id=? AND request_id=?",
                (activity_id, user["id"], x.request_id),
            ).fetchone()
            if existing:
                same_params = (
                    existing["knowledge_point"] == knowledge_point
                    and existing["level"] == x.level
                    and existing["count"] == x.count
                    and existing["question_type"] == x.question_type
                    and existing["source_question_id"] == x.source_question_id
                )
                if not same_params:
                    raise HTTPException(409, "request_id reused with different parameters")
                if existing["status"] == "Completed":
                    return variant_batch_payload(c, existing, replayed=True)
                if existing["status"] == "Failed":
                    raise HTTPException(503, "AI generation previously failed; use a new request_id to retry")
                raise HTTPException(409, "Generation is already in progress")
        try:
            batch_id = c.execute(
                """
                INSERT INTO ai_generation_batches(
                    task_id, course_id, teacher_id, knowledge_point, level, count,
                    question_type, source_question_id, request_id, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    activity_id, task["course_id"], user["id"], knowledge_point, x.level,
                    x.count, x.question_type, x.source_question_id, x.request_id, "Pending",
                ),
            ).lastrowid
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Duplicate generation request")
    try:
        drafts = mock_ai_variants(
            knowledge_point, x.level, x.count, x.question_type, x.source_question_id
        )
        if not isinstance(drafts, list) or len(drafts) < x.count:
            raise ValueError("AI adapter returned insufficient variants")
        drafts = drafts[: x.count]
        with db() as c:
            for content in drafts:
                if not isinstance(content, dict) or not content.get("stem"):
                    raise ValueError("AI adapter returned malformed question content")
                question_id = c.execute(
                    "INSERT INTO questions(course_id, created_by) VALUES (?, ?)",
                    (task["course_id"], user["id"]),
                ).lastrowid
                c.execute(
                    """
                    INSERT INTO question_versions(
                        question_id, version, content_json, knowledge_point, level, question_type,
                        review_status, publishable, source_type, source_label, generation_batch_id,
                        source_question_id, created_by
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        question_id, 1, json.dumps(content, ensure_ascii=False), knowledge_point,
                        x.level, x.question_type, "Draft", 0, "mock", ai_source_label("mock"),
                        batch_id, x.source_question_id, user["id"],
                    ),
                )
            c.execute(
                "UPDATE ai_generation_batches SET status='Completed', completed_at=CURRENT_TIMESTAMP WHERE id=?",
                (batch_id,),
            )
            batch = c.execute(
                "SELECT * FROM ai_generation_batches WHERE id=?", (batch_id,)
            ).fetchone()
            return variant_batch_payload(c, batch)
    except Exception as exc:
        with db() as c:
            c.execute(
                "UPDATE ai_generation_batches SET status='Failed', error_message=?, completed_at=CURRENT_TIMESTAMP WHERE id=?",
                (f"{type(exc).__name__}: {exc}"[:500], batch_id),
            )
        raise HTTPException(503, "AI variant generation unavailable")

@app.get("/api/v1/activities/{activity_id}/variants")
def list_variant_batches(activity_id:int, user=Depends(auth)):
    role(user,"teacher")
    with db() as c:
        task_access(c, activity_id, user)
        rows = c.execute(
            "SELECT * FROM ai_generation_batches WHERE task_id=? ORDER BY id DESC",
            (activity_id,),
        ).fetchall()
        return [variant_batch_payload(c, row) for row in rows]

@app.get("/api/v1/activities/{activity_id}/variants/{batch_id}")
def get_variant_batch(activity_id:int, batch_id:int, user=Depends(auth)):
    role(user,"teacher")
    with db() as c:
        task_access(c, activity_id, user)
        row = c.execute(
            "SELECT * FROM ai_generation_batches WHERE id=? AND task_id=?",
            (batch_id, activity_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Generation batch not found")
        return variant_batch_payload(c, row)

@app.get("/api/v1/courses/{course_id}/question-bank")
def question_bank(course_id:int, user=Depends(auth)):
    role(user,"teacher")
    with db() as c:
        access(c, course_id, user)
        rows = c.execute(
            """
            SELECT qv.* FROM question_versions qv
            JOIN questions q ON q.id=qv.question_id
            WHERE q.course_id=? AND qv.publishable=1 AND qv.review_status='Approved'
            ORDER BY qv.id
            """,
            (course_id,),
        ).fetchall()
        return [question_version_payload(row) for row in rows]

@app.get("/api/v1/courses/{course_id}/questions")
def list_course_questions(course_id:int, review_status:str|None=None, user=Depends(auth)):
    role(user,"teacher")
    allowed_statuses = {"Draft", "Approved", "Rejected", "Superseded"}
    if review_status is not None and review_status not in allowed_statuses:
        raise HTTPException(422, "Invalid review_status")
    with db() as c:
        access(c, course_id, user)
        rows = c.execute(
            """
            SELECT qv.* FROM question_versions qv
            JOIN questions q ON q.id=qv.question_id
            WHERE q.course_id=?
              AND qv.version=(SELECT MAX(version) FROM question_versions WHERE question_id=qv.question_id)
            ORDER BY qv.id
            """,
            (course_id,),
        ).fetchall()
        items = [question_version_payload(row) for row in rows]
        if review_status is not None:
            items = [item for item in items if item["review_status"] == review_status]
        return items

@app.get("/api/v1/questions/{question_id}")
def get_question(question_id:int, user=Depends(auth)):
    with db() as c:
        question = question_access(c, question_id, user)
        versions = [
            question_version_payload(row)
            for row in c.execute(
                "SELECT * FROM question_versions WHERE question_id=? ORDER BY version",
                (question_id,),
            )
        ]
        return {
            "question_id": question_id,
            "course_id": question["course_id"],
            "latest_version": versions[-1]["version"] if versions else None,
            "publishable_version": published_version_payload(c, question_id),
            "versions": versions,
        }

@app.post("/api/v1/questions/{question_id}/versions", status_code=201)
def edit_question(question_id:int, x:QuestionEditInput, user=Depends(auth)):
    with db() as c:
        question_access(c, question_id, user)
        c.execute("BEGIN IMMEDIATE")
        latest = c.execute(
            "SELECT * FROM question_versions WHERE question_id=? ORDER BY version DESC LIMIT 1",
            (question_id,),
        ).fetchone()
        if not latest:
            raise HTTPException(404, "Question version not found")
        if x.base_version != latest["version"]:
            raise HTTPException(409, f"Question version conflict: latest version is {latest['version']}")
        knowledge_point = (
            x.knowledge_point.strip() if x.knowledge_point is not None else latest["knowledge_point"]
        )
        if not knowledge_point:
            raise HTTPException(422, "Knowledge point is required")
        question_type = x.question_type or latest["question_type"]
        level = x.level or latest["level"]
        content = validate_question_content(x.content, question_type)
        source_label = (
            "教师编辑（基于 Mock 草稿）"
            if latest["source_type"] in ("mock", "teacher_edited")
            else "教师编辑"
        )
        new_version = latest["version"] + 1
        version_id = c.execute(
            """
            INSERT INTO question_versions(
                question_id, version, parent_version_id, content_json, knowledge_point, level,
                question_type, review_status, publishable, source_type, source_label,
                generation_batch_id, source_question_id, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                question_id, new_version, latest["id"], json.dumps(content, ensure_ascii=False),
                knowledge_point, level, question_type, "Draft", 0, "teacher_edited",
                source_label, None, latest["source_question_id"], user["id"],
            ),
        ).lastrowid
        row = c.execute("SELECT * FROM question_versions WHERE id=?", (version_id,)).fetchone()
        return question_version_payload(row)

@app.post("/api/v1/questions/{question_id}/review")
def review_question(question_id:int, x:QuestionReviewInput, user=Depends(auth)):
    with db() as c:
        question_access(c, question_id, user)
        c.execute("BEGIN IMMEDIATE")
        latest = c.execute(
            "SELECT * FROM question_versions WHERE question_id=? ORDER BY version DESC LIMIT 1",
            (question_id,),
        ).fetchone()
        if not latest:
            raise HTTPException(404, "Question version not found")
        row = c.execute(
            "SELECT * FROM question_versions WHERE question_id=? AND version=?",
            (question_id, x.version),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Question version not found")
        if x.version != latest["version"]:
            raise HTTPException(409, f"Question version conflict: latest version is {latest['version']}")
        comment = x.comment.strip() if x.comment else None
        if comment == "":
            comment = None
        if x.decision == "approve":
            if row["review_status"] != "Draft":
                raise HTTPException(
                    409, f"Only draft versions can be approved (current status: {row['review_status']})"
                )
            c.execute(
                """
                UPDATE question_versions
                SET publishable=0,
                    review_status=CASE WHEN review_status='Approved' THEN 'Superseded' ELSE review_status END
                WHERE question_id=? AND id<>? AND publishable=1
                """,
                (question_id, row["id"]),
            )
            c.execute(
                """
                UPDATE question_versions
                SET review_status='Approved', publishable=1, reviewed_by=?, reviewed_at=CURRENT_TIMESTAMP,
                    review_comment=?
                WHERE id=?
                """,
                (user["id"], comment, row["id"]),
            )
        else:
            if row["review_status"] != "Draft":
                raise HTTPException(
                    409, f"Only draft versions can be rejected (current status: {row['review_status']})"
                )
            c.execute(
                """
                UPDATE question_versions
                SET review_status='Rejected', publishable=0, reviewed_by=?, reviewed_at=CURRENT_TIMESTAMP,
                    review_comment=?
                WHERE id=?
                """,
                (user["id"], comment, row["id"]),
            )
        updated = c.execute("SELECT * FROM question_versions WHERE id=?", (row["id"],)).fetchone()
        return {
            "question_id": question_id,
            "decision": x.decision,
            "reviewed_version": question_version_payload(updated),
            "publishable_version": published_version_payload(c, question_id),
        }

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
            # The request is rejected, but its audit record must still survive the
            # rollback performed by the db() context manager for HTTPException.
            c.commit()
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

DEMO_TIME_LIMIT_SECONDS = 15 * 60
DEMO_SOURCE_TYPE = "synthetic_demo"
DEMO_SOURCE_LABEL = "独立初始化演示（Mock 模拟数据）"
DEMO_EVIDENCE_NOTICE = "本演示仅使用合成账号与 Mock AI，用于独立验收，不作为真实教学效果证据。"
_DEMO_BUSINESS_TABLES = (
    "courses",
    "lessons",
    "enrollments",
    "tasks",
    "submissions",
    "ai_configs",
    "ai_config_versions",
    "ai_interactions",
    "export_jobs",
    "questions",
    "ai_generation_batches",
    "question_versions",
)

def _occupied_demo_tables() -> list[str]:
    with db() as c:
        return [
            table
            for table in _DEMO_BUSINESS_TABLES
            if c.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
        ]

def _cleanup_demo_run(course_id: int) -> None:
    """Remove only the business rows and artifacts created by one failed demo run."""
    artifact_names = []
    with db() as c:
        artifact_names = [
            row["filename"]
            for row in c.execute(
                """
                SELECT filename FROM export_jobs
                WHERE lesson_id IN (SELECT id FROM lessons WHERE course_id=?)
                  AND filename IS NOT NULL
                """,
                (course_id,),
            )
        ]
        c.execute(
            """
            DELETE FROM question_versions
            WHERE question_id IN (SELECT id FROM questions WHERE course_id=?)
               OR generation_batch_id IN (
                   SELECT id FROM ai_generation_batches WHERE course_id=?
               )
            """,
            (course_id, course_id),
        )
        c.execute("DELETE FROM ai_generation_batches WHERE course_id=?", (course_id,))
        c.execute("DELETE FROM questions WHERE course_id=?", (course_id,))
        for table in ("ai_interactions", "ai_config_versions", "ai_configs", "submissions"):
            c.execute(
                f"DELETE FROM {table} WHERE task_id IN "
                "(SELECT id FROM tasks WHERE course_id=?)",
                (course_id,),
            )
        c.execute("DELETE FROM tasks WHERE course_id=?", (course_id,))
        c.execute(
            "DELETE FROM export_jobs WHERE lesson_id IN "
            "(SELECT id FROM lessons WHERE course_id=?)",
            (course_id,),
        )
        c.execute("DELETE FROM lessons WHERE course_id=?", (course_id,))
        c.execute("DELETE FROM enrollments WHERE course_id=?", (course_id,))
        c.execute("DELETE FROM courses WHERE id=?", (course_id,))
    for filename in artifact_names:
        remove_export_artifact(Path(EXPORT_DIR) / Path(filename).name)

def run_independent_demo(user):
    """Run the full teacher/student/AI/export loop on an empty database using Mock AI only."""
    started = time.monotonic()
    occupied = _occupied_demo_tables()
    if occupied:
        raise HTTPException(
            409,
            "Demo initialization requires an empty test database; existing data found in: "
            + ", ".join(occupied),
        )
    with db() as c:
        rows = c.execute(
            "SELECT id,name FROM users WHERE role='student' AND name IN ('student','student2') ORDER BY id"
        ).fetchall()
    if len(rows) != 2:
        raise HTTPException(
            503,
            "Demo initialization failed: seeded synthetic student accounts are unavailable",
        )
    student1 = {"id": rows[0]["id"], "name": rows[0]["name"], "role": "student"}
    student2 = {"id": rows[1]["id"], "name": rows[1]["name"], "role": "student"}
    course_id = None
    try:
        course = create_course(CourseInput(name="[演示] 人机协同课堂闭环"), user=user)
        course_id = course["id"]
        for student in (student1, student2):
            join(course_id, user=student)
        lesson = create_lesson(
            course_id, LessonInput(title="演示课时：从任务到学习记录"), user=user
        )
        activity = create_activity(
            lesson["id"],
            TaskInput(title="演示任务：说明核心概念并请求 AI 提示"),
            user=user,
        )
        activity_id = activity["id"]
        config = configure_ai(
            activity_id,
            AIConfigInput(
                enabled=True,
                prompt="先追问学生的思路，只给提示，不直接给出答案。",
                scoring_rule="按步骤完整性评价，标注模拟反馈。",
            ),
            user=user,
        )
        hint = request_hint(
            activity_id,
            HintInput(
                prompt="我应该如何开始分析这个问题？",
                request_id="independent-demo-hint-1",
            ),
            user=student1,
        )
        submissions = [
            submit(
                activity_id,
                SubmissionInput(
                    answer="第一步先梳理题目条件，第二步分步推导并检查结果。",
                    idempotency_key="independent-demo-submission-1",
                ),
                user=student1,
            ),
            submit(
                activity_id,
                SubmissionInput(
                    answer="补充：还需要验证边界条件，并说明每一步依据。",
                    idempotency_key="independent-demo-submission-2",
                ),
                user=student1,
            ),
            submit(
                activity_id,
                SubmissionInput(
                    answer="先回顾任务要求，再按步骤检查自己的思路。",
                    idempotency_key="independent-demo-submission-3",
                ),
                user=student2,
            ),
        ]
        batch = generate_variants(
            activity_id,
            VariantInput(
                knowledge_point="演示知识点：分步推理",
                level="easy",
                count=2,
                question_type="single_choice",
                request_id="independent-demo-variants-1",
            ),
            user=user,
        )
        drafts = batch.get("drafts", [])
        if len(drafts) != 2:
            raise RuntimeError("Mock AI did not create the expected draft variants")
        bank_before = question_bank(course_id, user=user)
        if bank_before:
            raise RuntimeError("Mock AI drafts were auto-published before teacher review")
        edited_content = dict(drafts[0]["content"])
        edited_content["stem"] = str(edited_content.get("stem", "")) + "（教师已审核确认）"
        edited = edit_question(
            drafts[0]["question_id"],
            QuestionEditInput(
                base_version=drafts[0]["version"],
                content=edited_content,
            ),
            user=user,
        )
        review = review_question(
            drafts[0]["question_id"],
            QuestionReviewInput(
                version=edited["version"],
                decision="approve",
                comment="演示流程：教师编辑并确认后入库",
            ),
            user=user,
        )
        bank_after = question_bank(course_id, user=user)
        if len(bank_after) != 1:
            raise RuntimeError("Teacher review did not publish exactly one approved question")
        process = lesson_process(lesson["id"], user=user)
        export_job = create_lesson_export(lesson["id"], user=user)
        if export_job.get("status") != "Completed":
            raise RuntimeError("Mock demo export did not complete")
        download = download_export(export_job["job_id"], user=user)
        document = json.loads(download.body)
        validate_export_document(
            document,
            expected_job_id=export_job["job_id"],
            expected_lesson_id=lesson["id"],
            expected_schema_version=export_job["schema_version"],
        )
        duration = round(time.monotonic() - started, 3)
        sources = [
            {
                "component": "demo_initialization",
                "source_type": DEMO_SOURCE_TYPE,
                "source_label": DEMO_SOURCE_LABEL,
            },
            {
                "component": "ai_hint",
                "source_type": hint["source_type"],
                "source_label": ai_source_label(hint["source_type"]),
            },
            {
                "component": "ai_variants",
                "source_type": batch["source_type"],
                "source_label": batch["source_label"],
            },
            {
                "component": "export",
                "source_type": document["source_type"],
                "source_label": document["source_label"],
            },
        ]
        return {
            "status": "Completed",
            "demo_mode": "independent_mock",
            "source_type": DEMO_SOURCE_TYPE,
            "source_label": DEMO_SOURCE_LABEL,
            "simulated": True,
            "evidence_notice": DEMO_EVIDENCE_NOTICE,
            "completed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "duration_seconds": duration,
            "time_limit_seconds": DEMO_TIME_LIMIT_SECONDS,
            "completed_within_15_minutes": duration <= DEMO_TIME_LIMIT_SECONDS,
            "course": course,
            "lesson": lesson,
            "activity": {
                "id": activity_id,
                "activity_id": activity_id,
                "title": activity["title"],
                "status": activity["status"],
                "source_type": "teacher",
                "source_label": "教师创建活动",
            },
            "ai_config": config,
            "students": [dict(row) for row in rows],
            "hint": {
                "interaction_id": hint["interaction_id"],
                "status": hint["status"],
                "ai_config_version": hint["ai_config_version"],
                "ai_generated": hint["ai_generated"],
                "response": hint["response"],
                "source_type": hint["source_type"],
                "source_label": ai_source_label(hint["source_type"]),
            },
            "submissions": submissions,
            "variants": {
                "batch_id": batch["batch_id"],
                "status": batch["status"],
                "draft_count": len(drafts),
                "request_id": batch["request_id"],
                "source_type": batch["source_type"],
                "source_label": batch["source_label"],
                "auto_published": batch["auto_published"],
                "review_required": batch["review_required"],
                "draft_question_ids": [draft["question_id"] for draft in drafts],
                "question_bank_count_before_review": len(bank_before),
                "question_bank_count_after_review": len(bank_after),
            },
            "review": {
                "question_id": review["question_id"],
                "decision": review["decision"],
                "reviewed_version": review["reviewed_version"]["version"],
                "review_status": review["reviewed_version"]["review_status"],
                "source_type": review["reviewed_version"]["source_type"],
                "source_label": review["reviewed_version"]["source_label"],
                "publishable_version": (
                    review["publishable_version"]["version"]
                    if review["publishable_version"]
                    else None
                ),
            },
            "process_summary": process["summary"],
            "export": {
                "job_id": export_job["job_id"],
                "status": export_job["status"],
                "schema_version": export_job["schema_version"],
                "filename": export_job["filename"],
                "download_url": export_job["download_url"],
                "schema_valid": True,
                "source_type": document["source_type"],
                "source_label": document["source_label"],
                "summary": document["summary"],
            },
            "sources": sources,
        }
    except HTTPException as exc:
        if course_id is not None:
            try:
                _cleanup_demo_run(course_id)
            except Exception:
                pass
        raise HTTPException(503, f"Demo initialization failed: {exc.detail}")
    except Exception as exc:
        if course_id is not None:
            try:
                _cleanup_demo_run(course_id)
            except Exception:
                pass
        raise HTTPException(
            503, f"Demo initialization failed: {type(exc).__name__}: {exc}"[:500]
        )

@app.post("/api/v1/demo/initialize", status_code=201)
def initialize_demo(user=Depends(auth)):
    role(user, "teacher")
    return run_independent_demo(user)

@app.get("/",response_class=HTMLResponse,include_in_schema=False)
def homepage(): return (Path(__file__).parent/"index.html").read_text(encoding="utf-8")
