"""US-012: a teacher publishes feedback attached to one submission."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import src.app as m


class TeacherFeedbackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = m.DB
        m.DB = str(Path(self.temp.name) / "feedback.db")
        self.client = TestClient(m.app)
        self.client.__enter__()
        self.teacher = self.login("teacher", "teacher-demo")
        self.student = self.login("student", "student-demo")
        self.course = self.post("/courses", {"name": "Feedback"}, self.teacher).json()["id"]
        self.task = self.post(
            f"/courses/{self.course}/tasks", {"title": "Explain a loop"}, self.teacher
        ).json()["id"]
        self.post(f"/courses/{self.course}/join", {}, self.student)
        first = self.post(
            f"/tasks/{self.task}/submissions",
            {"answer": "first", "idempotency_key": "f1"},
            self.student,
        )
        second = self.post(
            f"/tasks/{self.task}/submissions",
            {"answer": "second", "idempotency_key": "f2"},
            self.student,
        )
        self.first = first.json()
        self.second = second.json()
        db = sqlite3.connect(m.DB)
        self.teacher_id = db.execute("SELECT id FROM users WHERE name='teacher'").fetchone()[0]
        self.student_id = db.execute("SELECT id FROM users WHERE name='student'").fetchone()[0]
        db.close()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        m.DB = self.old_db
        self.temp.cleanup()

    def login(self, username, password):
        r = self.client.post("/api/v1/login", json={"username": username, "password": password})
        self.assertEqual(r.status_code, 200)
        return r.json()["token"]

    def headers(self, token):
        return {"Authorization": "Bearer " + token}

    def post(self, url, data, token):
        return self.client.post("/api/v1" + url, json=data, headers=self.headers(token))

    def get(self, url, token):
        return self.client.get("/api/v1" + url, headers=self.headers(token))

    def feedback(self, submission_id, body, token=None):
        return self.post(f"/submissions/{submission_id}/feedback", body, token or self.teacher)

    def detail(self):
        return self.get(
            f"/tasks/{self.task}/students/{self.student_id}/submissions", self.teacher
        ).json()

    def test_teacher_feedback_is_saved_on_exact_submission_and_visible_in_detail(self):
        response = self.feedback(
            self.first["id"],
            {"feedback": "推理过程清楚，注意边界条件。", "score": 85, "error_tags": [" 边界条件 ", "边界条件", "表达式"]},
        )
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data["submission_id"], self.first["id"])
        self.assertEqual(data["teacher_id"], self.teacher_id)
        self.assertEqual(data["student_id"], self.student_id)
        self.assertEqual(data["task_id"], self.task)
        self.assertEqual(data["feedback"], "推理过程清楚，注意边界条件。")
        self.assertEqual(data["score"], 85)
        self.assertEqual(data["error_tags"], ["边界条件", "表达式"])
        self.assertRegex(data["published_at"], r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}")

        detail = self.detail()
        first, second = detail["submissions"]
        self.assertEqual(first["id"], self.first["id"])
        self.assertEqual(len(first["feedback"]), 1)
        self.assertEqual(first["feedback"][0]["id"], data["id"])
        self.assertEqual(first["feedback"][0]["feedback"], "推理过程清楚，注意边界条件。")
        self.assertEqual(first["feedback"][0]["published_at"], data["published_at"])
        self.assertEqual(second["feedback"], [])

        # A publication is an append-only record; a later evaluation keeps the earlier one.
        second_response = self.feedback(
            self.second["id"], {"feedback": "第二次更完整，继续保持。"}
        )
        self.assertEqual(second_response.status_code, 201)
        self.assertIsNone(second_response.json()["score"])
        self.assertEqual(second_response.json()["error_tags"], [])
        detail = self.detail()
        self.assertEqual(detail["submissions"][0]["feedback"][0]["id"], data["id"])
        self.assertEqual(detail["submissions"][1]["feedback"][0]["feedback"], "第二次更完整，继续保持。")

    def test_feedback_rejects_students_other_teachers_and_bad_input(self):
        self.assertEqual(
            self.feedback(self.first["id"], {"feedback": "越权"}, self.student).status_code, 403
        )
        self.assertEqual(self.feedback(99999, {"feedback": "x"}).status_code, 404)
        self.assertEqual(self.feedback(self.first["id"], {"feedback": "   "}).status_code, 422)
        self.assertEqual(self.feedback(self.first["id"], {"feedback": "x", "score": 101}).status_code, 422)
        self.assertEqual(self.feedback(self.first["id"], {"feedback": "x", "score": -1}).status_code, 422)
        self.assertEqual(
            self.feedback(self.first["id"], {"feedback": "x", "error_tags": ["x"] * 21}).status_code,
            422,
        )

        db = sqlite3.connect(m.DB)
        db.execute(
            "INSERT INTO users(name,salt,password,role) VALUES (?,?,?,?)",
            ("teacher2", "salt", m.password_hash("teacher2-demo", "salt"), "teacher"),
        )
        db.commit(); db.close()
        other_teacher = self.login("teacher2", "teacher2-demo")
        count_db = sqlite3.connect(m.DB)
        count_before = count_db.execute("SELECT COUNT(*) FROM grading_records").fetchone()[0]
        count_db.close()
        self.assertEqual(
            self.feedback(self.first["id"], {"feedback": "other teacher"}, other_teacher).status_code,
            403,
        )
        count_db = sqlite3.connect(m.DB)
        count_after = count_db.execute("SELECT COUNT(*) FROM grading_records").fetchone()[0]
        count_db.close()
        self.assertEqual(count_before, count_after)


if __name__ == "__main__":
    unittest.main()
