"""US-011: a teacher can inspect one student's answer history for a task."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import src.app as m


class SubmissionDetailTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = m.DB
        m.DB = str(Path(self.temp.name) / "detail.db")
        self.client = TestClient(m.app)
        self.client.__enter__()
        self.teacher = self.login("teacher", "teacher-demo")
        self.student = self.login("student", "student-demo")
        self.other = self.login("student2", "student2-demo")
        self.course = self.post("/courses", {"name": "Detail"}, self.teacher).json()["id"]
        self.task = self.post(
            f"/courses/{self.course}/tasks", {"title": "Explain sorting"}, self.teacher
        ).json()["id"]
        self.post(f"/courses/{self.course}/join", {}, self.student)
        self.post(f"/courses/{self.course}/join", {}, self.other)
        c = sqlite3.connect(m.DB)
        self.student_id = c.execute("SELECT id FROM users WHERE name='student'").fetchone()[0]
        self.other_id = c.execute("SELECT id FROM users WHERE name='student2'").fetchone()[0]
        c.close()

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

    def detail_url(self, student_id=None):
        return f"/tasks/{self.task}/students/{student_id or self.student_id}/submissions"

    def submit(self, token, key, answer):
        return self.post(
            f"/tasks/{self.task}/submissions", {"answer": answer, "idempotency_key": key}, token
        )

    def test_teacher_sees_single_student_ordered_answer_history(self):
        first = self.submit(self.student, "d1", "first answer").json()
        second = self.submit(self.student, "d2", "second answer").json()
        # Another student's answer and another task's answer must not leak into this detail.
        self.submit(self.other, "d3", "classmate answer")
        another_task = self.post(
            f"/courses/{self.course}/tasks", {"title": "Other task"}, self.teacher
        ).json()["id"]
        self.assertEqual(
            self.post(
                f"/tasks/{another_task}/submissions",
                {"answer": "other task answer", "idempotency_key": "d4"},
                self.student,
            ).status_code,
            200,
        )
        response = self.get(self.detail_url(), self.teacher)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["task_id"], self.task)
        self.assertEqual(data["task_title"], "Explain sorting")
        self.assertEqual(data["course_id"], self.course)
        self.assertEqual(data["student_id"], self.student_id)
        self.assertEqual(data["student_name"], "student")
        self.assertEqual(data["total_attempts"], 2)
        self.assertEqual([row["answer"] for row in data["submissions"]], ["first answer", "second answer"])
        self.assertEqual([row["attempt"] for row in data["submissions"]], [1, 2])
        self.assertEqual([row["id"] for row in data["submissions"]], [first["id"], second["id"]])
        self.assertEqual(data["submissions"][0]["submitted_at"], first["submitted_at"])
        self.assertEqual(data["submissions"][1]["submitted_at"], second["submitted_at"])

    def test_other_student_detail_is_distinct(self):
        self.submit(self.student, "s1", "mine")
        self.submit(self.other, "s2", "theirs")
        data = self.get(self.detail_url(self.other_id), self.teacher).json()
        self.assertEqual(data["student_name"], "student2")
        self.assertEqual([row["answer"] for row in data["submissions"]], ["theirs"])
        self.assertEqual(self.get(self.detail_url(99999), self.teacher).status_code, 404)

    def test_detail_is_teacher_only_and_requires_enrolled_answer(self):
        self.assertEqual(self.get(self.detail_url(), self.student).status_code, 403)
        self.assertEqual(self.get(self.detail_url(), self.teacher).status_code, 404)
        self.submit(self.student, "s1", "mine")
        # outsider has no submission; unknown task is 404; a second teacher is forbidden.
        self.assertEqual(self.get(self.detail_url(self.other_id), self.teacher).status_code, 404)
        self.assertEqual(self.get(f"/tasks/999999/students/{self.student_id}/submissions", self.teacher).status_code, 404)
        c = sqlite3.connect(m.DB)
        c.execute(
            "INSERT INTO users(name,salt,password,role) VALUES (?,?,?,?)",
            ("teacher2", "salt", m.password_hash("teacher2-demo", "salt"), "teacher"),
        )
        c.commit(); c.close()
        other_teacher = self.login("teacher2", "teacher2-demo")
        self.assertEqual(self.get(self.detail_url(), other_teacher).status_code, 403)


if __name__ == "__main__":
    unittest.main()
