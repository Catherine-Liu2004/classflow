"""US-013: students see only their own published feedback and timestamps."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import src.app as m


class StudentFeedbackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = m.DB
        m.DB = str(Path(self.temp.name) / "student-feedback.db")
        self.client = TestClient(m.app)
        self.client.__enter__()
        self.teacher = self.login("teacher", "teacher-demo")
        self.student = self.login("student", "student-demo")
        self.other = self.login("student2", "student2-demo")
        self.course = self.post("/courses", {"name": "Algorithms"}, self.teacher).json()["id"]
        self.task = self.post(
            f"/courses/{self.course}/tasks", {"title": "Sorting reflection"}, self.teacher
        ).json()["id"]
        self.post(f"/courses/{self.course}/join", {}, self.student)
        self.post(f"/courses/{self.course}/join", {}, self.other)
        self.first = self.submit(self.student, "sf1", "first").json()
        self.second = self.submit(self.student, "sf2", "second").json()
        self.other_submission = self.submit(self.other, "sf3", "other").json()
        self.fb_first = self.feedback(
            self.first["id"], "先写出循环不变量。", 70, ["不变量"]
        ).json()
        self.fb_second = self.feedback(
            self.second["id"], "第二次边界分析更清楚了。", 90, ["边界"]
        ).json()
        self.fb_other = self.feedback(
            self.other_submission["id"], "这是给另一位学生的反馈。"
        ).json()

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

    def submit(self, token, key, answer):
        return self.post(
            f"/tasks/{self.task}/submissions", {"answer": answer, "idempotency_key": key}, token
        )

    def feedback(self, submission_id, text, score=None, tags=None):
        body = {"feedback": text, "error_tags": tags or []}
        if score is not None:
            body["score"] = score
        return self.post(f"/submissions/{submission_id}/feedback", body, self.teacher)

    def test_student_sees_only_own_feedback_newest_first_with_published_time(self):
        response = self.get("/student/feedback", self.student)
        self.assertEqual(response.status_code, 200)
        rows = response.json()
        self.assertEqual([row["id"] for row in rows], [self.fb_second["id"], self.fb_first["id"]])
        self.assertEqual([row["submission_id"] for row in rows], [self.second["id"], self.first["id"]])
        self.assertEqual([row["attempt"] for row in rows], [2, 1])
        self.assertEqual([row["feedback"] for row in rows], ["第二次边界分析更清楚了。", "先写出循环不变量。"])
        self.assertEqual([row["score"] for row in rows], [90, 70])
        self.assertEqual(rows[0]["error_tags"], ["边界"])
        self.assertEqual(rows[0]["task_id"], self.task)
        self.assertEqual(rows[0]["task_title"], "Sorting reflection")
        self.assertEqual(rows[0]["course_id"], self.course)
        self.assertEqual(rows[0]["course_name"], "Algorithms")
        self.assertEqual(rows[0]["published_at"], self.fb_second["published_at"])
        self.assertEqual(rows[1]["published_at"], self.fb_first["published_at"])
        # The other student's feedback text and identifiers never appear.
        self.assertNotIn("另一位学生", response.text)
        self.assertEqual(len(rows), 2)

        other_rows = self.get("/student/feedback", self.other).json()
        self.assertEqual(len(other_rows), 1)
        self.assertEqual(other_rows[0]["feedback"], "这是给另一位学生的反馈。")
        self.assertEqual(other_rows[0]["submission_id"], self.other_submission["id"])

    def test_filters_and_role_boundaries_do_not_leak(self):
        self.assertEqual(len(self.get(f"/student/feedback?task_id={self.task}", self.student).json()), 2)
        self.assertEqual(len(self.get(f"/student/feedback?course_id={self.course}", self.student).json()), 2)
        self.assertEqual(self.get("/student/feedback?task_id=99999", self.student).json(), [])
        self.assertEqual(self.get("/student/feedback?course_id=99999", self.student).json(), [])
        # Even filtering by another course/task cannot reveal someone else's feedback.
        self.assertEqual(self.get(f"/student/feedback?task_id={self.task}", self.teacher).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/student/feedback").status_code, 401)
        db = sqlite3.connect(m.DB)
        db.execute(
            "INSERT INTO users(name,salt,password,role) VALUES (?,?,?,?)",
            ("teacher2", "salt", m.password_hash("teacher2-demo", "salt"), "teacher"),
        )
        db.commit(); db.close()
        other_teacher = self.login("teacher2", "teacher2-demo")
        self.assertEqual(self.get("/student/feedback", other_teacher).status_code, 403)

    def test_no_feedback_is_an_empty_list_not_an_error(self):
        new_course = self.post("/courses", {"name": "Empty"}, self.teacher).json()["id"]
        self.post(f"/courses/{new_course}/join", {}, self.student)
        rows = self.get(f"/student/feedback?course_id={new_course}", self.student)
        self.assertEqual(rows.status_code, 200)
        self.assertEqual(rows.json(), [])


if __name__ == "__main__":
    unittest.main()
