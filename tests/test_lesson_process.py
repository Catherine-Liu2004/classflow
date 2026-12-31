import secrets
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import src.app as m


class LessonProcessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        m.DB = str(Path(self.temp.name) / "test.db")
        self.client = TestClient(m.app)
        self.client.__enter__()
        self.teacher = self.login("teacher", "teacher-demo")
        self.student = self.login("student", "student-demo")
        self.student2 = self.login("student2", "student2-demo")
        self.course = self.post("/courses", {"name": "Data Structures"}, self.teacher).json()["id"]
        for token in (self.student, self.student2):
            self.assertEqual(self.post(f"/courses/{self.course}/join", {}, token).status_code, 200)

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def login(self, username, password):
        response = self.client.post(
            "/api/v1/login", json={"username": username, "password": password}
        )
        self.assertEqual(response.status_code, 200)
        return response.json()["token"]

    def post(self, url, data, token):
        return self.client.post(
            "/api/v1" + url, json=data, headers={"Authorization": "Bearer " + token}
        )

    def get(self, url, token):
        return self.client.get(
            "/api/v1" + url, headers={"Authorization": "Bearer " + token}
        )

    def make_lesson(self, title="Unit 1", course=None, token=None):
        response = self.post(
            f"/courses/{course or self.course}/lessons", {"title": title}, token or self.teacher
        )
        self.assertEqual(response.status_code, 201)
        return response.json()

    def make_activity(self, lesson_id, title):
        response = self.post(
            f"/lessons/{lesson_id}/activities", {"title": title}, self.teacher
        )
        self.assertEqual(response.status_code, 201)
        return response.json()

    def make_other_teacher(self):
        token = "other-teacher-lesson-session"
        with m.db() as c:
            salt = secrets.token_hex(16)
            uid = c.execute(
                "INSERT INTO users(name,salt,password,role) VALUES (?,?,?,?)",
                ("teacher2", salt, m.password_hash("teacher2-demo", salt), "teacher"),
            ).lastrowid
            c.execute("INSERT INTO sessions(token,user_id) VALUES (?,?)", (token, uid))
        return token

    def configure_ai(self, task_id, enabled=True):
        response = self.client.put(
            f"/api/v1/activities/{task_id}/ai-config",
            json={"enabled": enabled, "prompt": "引导思考，不直接给答案", "scoring_rule": "分步给分"},
            headers={"Authorization": "Bearer " + self.teacher},
        )
        self.assertEqual(response.status_code, 200)

    def test_selected_lesson_process_contains_all_attempts_and_ai_sources(self):
        lesson = self.make_lesson("  第一课时  ")
        self.assertEqual(lesson["title"], "第一课时")
        task = self.make_activity(lesson["id"], "排序练习")
        other_task = self.make_activity(lesson["id"], "查找练习")
        legacy = self.post(
            f"/courses/{self.course}/tasks", {"title": "未指定课时的任务"}, self.teacher
        )
        self.assertEqual(legacy.status_code, 201)
        legacy_body = legacy.json()
        self.assertNotEqual(legacy_body["lesson_id"], lesson["id"])

        self.configure_ai(task["id"])
        self.configure_ai(other_task["id"])
        for answer, key in [("冒泡排序思路一", "sub-1"), ("冒泡排序思路二", "sub-2")]:
            response = self.post(
                f"/tasks/{task['id']}/submissions",
                {"answer": answer, "idempotency_key": key},
                self.student,
            )
            self.assertEqual(response.status_code, 200)
        response = self.post(
            f"/tasks/{other_task['id']}/submissions",
            {"answer": "二分查找", "idempotency_key": "sub-3"},
            self.student,
        )
        self.assertEqual(response.status_code, 200)
        hint = self.post(
            f"/activities/{task['id']}/hints",
            {"prompt": "我该怎么开始？", "request_id": "hint-1"},
            self.student,
        )
        self.assertEqual(hint.status_code, 200)

        response = self.get(f"/lessons/{lesson['id']}/process", self.teacher)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["lesson"]["id"], lesson["id"])
        self.assertEqual(payload["lesson"]["title"], "第一课时")
        self.assertEqual(payload["course"]["id"], self.course)
        self.assertTrue(payload["generated_at"].endswith("Z"))
        self.assertEqual([item["id"] for item in payload["tasks"]], [task["id"], other_task["id"]])
        self.assertEqual(payload["summary"], {
            "member_count": 2,
            "task_count": 2,
            "submission_count": 3,
            "ai_interaction_count": 1,
        })

        first = payload["tasks"][0]
        self.assertEqual(first["source_type"], "teacher")
        self.assertEqual(first["source_label"], "教师创建")
        self.assertEqual([item["answer"] for item in first["submissions"]], ["冒泡排序思路一", "冒泡排序思路二"])
        self.assertEqual([item["attempt"] for item in first["submissions"]], [1, 2])
        self.assertTrue(all(item["student_ref"].startswith("stu_") for item in first["submissions"]))
        self.assertTrue(all("student_id" not in item for item in first["submissions"]))
        self.assertTrue(all(item["submitted_at"].endswith("Z") for item in first["submissions"]))
        self.assertEqual(len(first["ai_interactions"]), 1)
        interaction = first["ai_interactions"][0]
        self.assertEqual(interaction["status"], "Responded")
        self.assertEqual(interaction["source_type"], "mock")
        self.assertEqual(interaction["source_label"], "Mock AI（模拟）")
        self.assertEqual(interaction["ai_config_version"], 1)
        self.assertTrue(interaction["asked_at"].endswith("Z"))
        self.assertTrue(interaction["replied_at"].endswith("Z"))
        self.assertEqual(interaction["student_ref"], m.student_ref(self.course, 2))
        self.assertEqual(first["submissions"][0]["student_ref"], interaction["student_ref"])
        self.assertEqual(payload["tasks"][1]["ai_interactions"], [])
        self.assertNotIn(legacy_body["id"], [item["id"] for item in payload["tasks"]])
        self.assertIn(m.student_ref(self.course, 2), [item["student_ref"] for item in payload["members"]])
        self.assertIn(m.student_ref(self.course, 3), [item["student_ref"] for item in payload["members"]])

        default_process = self.get(f"/lessons/{legacy_body['lesson_id']}/process", self.teacher)
        self.assertEqual(default_process.status_code, 200)
        self.assertEqual([item["id"] for item in default_process.json()["tasks"]], [legacy_body["id"]])
        self.assertEqual(default_process.json()["summary"]["task_count"], 1)

        lessons = self.get(f"/courses/{self.course}/lessons", self.teacher)
        self.assertEqual(lessons.status_code, 200)
        by_id = {item["id"]: item for item in lessons.json()}
        self.assertEqual(by_id[lesson["id"]]["task_count"], 2)
        self.assertEqual(by_id[legacy_body["lesson_id"]]["task_count"], 1)
        self.assertEqual(by_id[legacy_body["lesson_id"]]["title"], "默认课时")
        student_lessons = self.get(f"/courses/{self.course}/lessons", self.student)
        self.assertEqual(student_lessons.status_code, 200)
        self.assertEqual(len(student_lessons.json()), 2)

    def test_task_lesson_validation_and_default_assignment(self):
        explicit = self.make_lesson("自定义课时")
        first = self.post(
            f"/courses/{self.course}/tasks",
            {"title": "使用自定义课时", "lesson_id": explicit["id"]},
            self.teacher,
        )
        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.json()["lesson_id"], explicit["id"])
        self.assertEqual(
            self.post(f"/courses/{self.course}/tasks", {"title": "空课时"}, self.teacher).json()["lesson_id"],
            self.post(f"/courses/{self.course}/tasks", {"title": "再建任务"}, self.teacher).json()["lesson_id"],
        )
        self.assertEqual(self.post(f"/courses/{self.course}/lessons", {"title": "   "}, self.teacher).status_code, 422)
        self.assertEqual(
            self.post(f"/courses/{self.course}/tasks", {"title": "坏课时", "lesson_id": 99999}, self.teacher).status_code,
            404,
        )

        other_course = self.post("/courses", {"name": "Other course"}, self.teacher).json()["id"]
        other_lesson = self.make_lesson("Other lesson", course=other_course)
        mismatch = self.post(
            f"/courses/{self.course}/tasks",
            {"title": "跨课程", "lesson_id": other_lesson["id"]},
            self.teacher,
        )
        self.assertEqual(mismatch.status_code, 422)
        self.assertEqual(self.get("/lessons/99999/process", self.teacher).status_code, 404)

    def test_lesson_permissions_and_role_checks(self):
        lesson = self.make_lesson("Permission lesson")
        task = self.make_activity(lesson["id"], "Protected activity")
        other_teacher = self.make_other_teacher()

        self.assertEqual(self.get(f"/lessons/{lesson['id']}/process", self.student).status_code, 403)
        self.assertEqual(self.get(f"/lessons/{lesson['id']}/process", other_teacher).status_code, 403)
        self.assertEqual(self.get(f"/courses/{self.course}/lessons", other_teacher).status_code, 403)
        self.assertEqual(self.post(f"/courses/{self.course}/lessons", {"title": "X"}, self.student).status_code, 403)
        self.assertEqual(self.post(f"/lessons/{lesson['id']}/activities", {"title": "X"}, self.student).status_code, 403)
        self.assertEqual(self.post(f"/lessons/{lesson['id']}/activities", {"title": "X"}, other_teacher).status_code, 403)
        self.assertEqual(self.post(f"/courses/{self.course}/lessons", {"title": "X"}, other_teacher).status_code, 403)
        self.assertEqual(self.get(f"/lessons/{lesson['id']}/process", self.teacher).status_code, 200)
        self.assertEqual(self.get(f"/lessons/99999/process", self.teacher).status_code, 404)
        self.assertEqual(task["lesson_id"], lesson["id"])

    def test_existing_tasks_are_backfilled_into_default_lesson(self):
        legacy_dir = tempfile.TemporaryDirectory()
        legacy_db = str(Path(legacy_dir.name) / "legacy.db")
        conn = sqlite3.connect(legacy_db)
        conn.executescript(
            """
            CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, salt TEXT NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL);
            CREATE TABLE courses(id INTEGER PRIMARY KEY, name TEXT NOT NULL, teacher_id INTEGER NOT NULL REFERENCES users(id));
            CREATE TABLE tasks(id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id), title TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Published');
            INSERT INTO users(id,name,salt,password,role) VALUES (1,'teacher-old','salt','hash','teacher');
            INSERT INTO courses(id,name,teacher_id) VALUES (1,'Legacy course',1);
            INSERT INTO tasks(id,course_id,title) VALUES (1,1,'Legacy task without lesson');
            """
        )
        conn.commit()
        conn.close()
        previous_db = m.DB
        m.DB = legacy_db
        try:
            m.initialize()
            with m.db() as c:
                task = c.execute("SELECT id,lesson_id FROM tasks WHERE id=1").fetchone()
                lesson = c.execute("SELECT * FROM lessons WHERE id=?", (task["lesson_id"],)).fetchone()
                self.assertIsNotNone(task["lesson_id"])
                self.assertEqual(lesson["course_id"], 1)
                self.assertEqual(lesson["title"], "默认课时")
                self.assertEqual(lesson["created_by"], 1)
            m.initialize()
            with m.db() as c:
                self.assertEqual(c.execute("SELECT COUNT(*) FROM lessons WHERE course_id=1").fetchone()[0], 1)
        finally:
            m.DB = previous_db
            legacy_dir.cleanup()


if __name__ == "__main__":
    unittest.main()
