"""UC-23 / #91: students submit append-only self-assessments for a joined lesson."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import src.app as m


class SelfAssessmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = m.DB
        m.DB = str(Path(self.temp.name) / "self-assessments.db")
        self.client = TestClient(m.app)
        self.client.__enter__()
        self.teacher = self.login("teacher", "teacher-demo")
        self.student = self.login("student", "student-demo")
        self.other = self.login("student2", "student2-demo")
        self.course = self.post("/courses", {"name": "Self assessment"}, self.teacher).json()["id"]
        self.lesson = self.post(
            f"/courses/{self.course}/lessons", {"title": "排序与查找"}, self.teacher
        ).json()["id"]
        self.assertEqual(self.post(f"/courses/{self.course}/join", {}, self.student).status_code, 200)
        self.assertEqual(self.post(f"/courses/{self.course}/join", {}, self.other).status_code, 200)
        db = sqlite3.connect(m.DB)
        self.student_id = db.execute("SELECT id FROM users WHERE name='student'").fetchone()[0]
        self.other_id = db.execute("SELECT id FROM users WHERE name='student2'").fetchone()[0]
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

    def assessment_url(self, lesson=None):
        return f"/lessons/{lesson or self.lesson}/self-assessments"

    def test_student_submits_content_time_and_own_id_as_independent_rows(self):
        first = self.post(
            self.assessment_url(),
            {"content": "  我理解了排序的基本过程，但还不确定稳定性。  ", "student_id": 99999},
            self.student,
        )
        self.assertEqual(first.status_code, 201)
        one = first.json()
        self.assertEqual(one["lesson_id"], self.lesson)
        self.assertEqual(one["student_id"], self.student_id)
        self.assertNotEqual(one["student_id"], 99999)
        self.assertEqual(one["content"], "我理解了排序的基本过程，但还不确定稳定性。")
        self.assertEqual(one["course_id"], self.course)
        self.assertRegex(one["submitted_at"], r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}")
        second = self.post(
            self.assessment_url(), {"content": "再次自评：我能解释稳定性。"}, self.student
        )
        self.assertEqual(second.status_code, 201)
        two = second.json()
        self.assertNotEqual(two["id"], one["id"])
        self.assertEqual(two["student_id"], self.student_id)
        self.assertEqual(two["content"], "再次自评：我能解释稳定性。")

        mine = self.get(self.assessment_url(), self.student)
        self.assertEqual(mine.status_code, 200)
        self.assertEqual([row["id"] for row in mine.json()], [two["id"], one["id"]])
        self.assertTrue(all(row["student_id"] == self.student_id for row in mine.json()))
        db = sqlite3.connect(m.DB)
        rows = db.execute("SELECT lesson_id,student_id,content FROM self_assessments ORDER BY id").fetchall()
        submissions = db.execute("SELECT COUNT(*) FROM submissions").fetchone()[0]
        tasks = db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        db.close()
        self.assertEqual(
            rows,
            [
                (self.lesson, self.student_id, "我理解了排序的基本过程，但还不确定稳定性。"),
                (self.lesson, self.student_id, "再次自评：我能解释稳定性。"),
            ],
        )
        # No online task or online submission is fabricated by the self-assessment.
        self.assertEqual((submissions, tasks), (0, 0))
        self.assertEqual(self.get(f"/courses/{self.course}/tasks", self.teacher).json(), [])

    def test_student_only_reads_own_and_teachers_read_all(self):
        one = self.post(self.assessment_url(), {"content": "这是我的自评"}, self.student).json()
        self.assertEqual(self.post(self.assessment_url(), {"content": "同学的自评"}, self.other).status_code, 201)
        mine = self.get(self.assessment_url(), self.student).json()
        self.assertEqual([row["content"] for row in mine], ["这是我的自评"])
        others = self.get(self.assessment_url(), self.other).json()
        self.assertEqual([row["content"] for row in others], ["同学的自评"])
        teachers = self.get(self.assessment_url(), self.teacher)
        self.assertEqual(teachers.status_code, 200)
        self.assertEqual({row["student_id"] for row in teachers.json()}, {self.student_id, self.other_id})
        self.assertEqual({row["content"] for row in teachers.json()}, {"这是我的自评", "同学的自评"})
        self.assertEqual(self.post(self.assessment_url(), {"content": "x"}, self.teacher).status_code, 403)

    def test_membership_validation_and_input_limits(self):
        other_course = self.post("/courses", {"name": "Not joined"}, self.teacher).json()["id"]
        other_lesson = self.post(
            f"/courses/{other_course}/lessons", {"title": "Closed lesson"}, self.teacher
        ).json()["id"]
        self.assertEqual(
            self.post(self.assessment_url(other_lesson), {"content": "越权自评"}, self.student).status_code,
            403,
        )
        self.assertEqual(self.get(self.assessment_url(other_lesson), self.student).status_code, 403)
        self.assertEqual(self.post(self.assessment_url(99999), {"content": "x"}, self.student).status_code, 404)
        self.assertEqual(self.get(self.assessment_url(99999), self.teacher).status_code, 404)
        self.assertEqual(self.post(self.assessment_url(), {"content": "   "}, self.student).status_code, 422)
        self.assertEqual(self.post(self.assessment_url(), {"content": "x" * 5001}, self.student).status_code, 422)
        self.assertEqual(self.post(self.assessment_url(), {}, self.student).status_code, 422)
        self.assertEqual(self.post(self.assessment_url(), {"content": "x"}, self.other).status_code, 201)
        self.assertEqual(self.client.get(f"/api/v1{self.assessment_url()}").status_code, 401)


if __name__ == "__main__":
    unittest.main()
