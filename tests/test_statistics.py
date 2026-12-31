"""US-018: class completion statistics count students and pairs without double-counting."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import src.app as m


class ClassStatisticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = m.DB
        m.DB = str(Path(self.temp.name) / "statistics.db")
        self.client = TestClient(m.app)
        self.client.__enter__()
        self.teacher = self.login("teacher", "teacher-demo")
        self.student = self.login("student", "student-demo")
        self.other = self.login("student2", "student2-demo")
        self.course = self.post("/courses", {"name": "Statistics"}, self.teacher).json()["id"]
        self.task1 = self.post(
            f"/courses/{self.course}/tasks", {"title": "Task one"}, self.teacher
        ).json()["id"]
        self.task2 = self.post(
            f"/courses/{self.course}/tasks", {"title": "Task two"}, self.teacher
        ).json()["id"]
        self.post(f"/courses/{self.course}/join", {}, self.student)
        self.post(f"/courses/{self.course}/join", {}, self.other)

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

    def submit(self, task, token, key, answer):
        response = self.post(
            f"/tasks/{task}/submissions", {"answer": answer, "idempotency_key": key}, token
        )
        self.assertEqual(response.status_code, 200)
        return response.json()

    def stats(self, token=None):
        response = self.get(f"/courses/{self.course}/statistics", token or self.teacher)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_empty_course_statistics(self):
        data = self.stats()
        self.assertEqual(data["course_id"], self.course)
        self.assertEqual(data["course_name"], "Statistics")
        self.assertEqual(data["total_students"], 2)
        self.assertEqual(data["submitted_students"], 0)
        self.assertEqual(data["pending_students"], 2)
        self.assertEqual(data["task_count"], 2)
        self.assertEqual(data["completed_submissions"], 0)
        self.assertEqual(data["expected_submissions"], 4)
        self.assertEqual(data["completion_rate"], 0)
        self.assertEqual(data["student_completion_rate"], 0)
        self.assertEqual(data["feedback_count"], 0)
        self.assertEqual(len(data["tasks"]), 2)
        self.assertEqual([t["task_id"] for t in data["tasks"]], [self.task1, self.task2])
        for item in data["tasks"]:
            self.assertEqual((item["total"], item["submitted"], item["pending"]), (2, 0, 2))
            self.assertEqual(item["completion_rate"], 0)
            self.assertIsNone(item["last_submitted_at"])
        self.assertRegex(data["generated_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_counts_are_distinct_by_student_and_task_with_accurate_rates(self):
        first = self.submit(self.task1, self.student, "a1", "first")
        second = self.submit(self.task1, self.student, "a2", "second")
        self.submit(self.task2, self.other, "a3", "other task")
        data = self.stats()
        # Three submissions, but only two completed (student, task) pairs.
        self.assertEqual(data["completed_submissions"], 2)
        self.assertEqual(data["expected_submissions"], 4)
        self.assertEqual(data["completion_rate"], 0.5)
        self.assertEqual(data["total_students"], 2)
        self.assertEqual(data["submitted_students"], 2)
        self.assertEqual(data["pending_students"], 0)
        self.assertEqual(data["student_completion_rate"], 1)
        by_task = {item["task_id"]: item for item in data["tasks"]}
        self.assertEqual((by_task[self.task1]["submitted"], by_task[self.task1]["pending"]), (1, 1))
        self.assertEqual(by_task[self.task1]["completion_rate"], 0.5)
        self.assertEqual(by_task[self.task1]["last_submitted_at"], second["submitted_at"])
        self.assertEqual(by_task[self.task2]["submitted"], 1)
        self.assertEqual(by_task[self.task2]["completion_rate"], 0.5)
        self.assertEqual(by_task[self.task1]["last_submitted_at"], second["submitted_at"])
        # The first attempt is still present, but never counted as another student.
        self.assertNotEqual(first["id"], second["id"])

        feedback = self.post(
            f"/submissions/{first['id']}/feedback", {"feedback": "Keep going"}, self.teacher
        )
        self.assertEqual(feedback.status_code, 201)
        data = self.stats()
        self.assertEqual(data["feedback_count"], 1)
        by_task = {item["task_id"]: item for item in data["tasks"]}
        self.assertEqual(by_task[self.task1]["feedback_count"], 1)
        # The compatibility alias returns the same snapshot.
        alias = self.get(f"/courses/{self.course}/stats", self.teacher)
        self.assertEqual(alias.status_code, 200)
        self.assertEqual(alias.json()["completed_submissions"], 2)

    def test_course_without_tasks_has_zero_rate(self):
        empty = self.post("/courses", {"name": "No tasks"}, self.teacher).json()["id"]
        self.assertEqual(self.post(f"/courses/{empty}/join", {}, self.student).status_code, 200)
        response = self.get(f"/courses/{empty}/statistics", self.teacher)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["task_count"], 0)
        self.assertEqual(data["expected_submissions"], 0)
        self.assertEqual(data["completion_rate"], 0)
        self.assertEqual(data["student_completion_rate"], 0)
        self.assertEqual(data["tasks"], [])

    def test_statistics_are_limited_to_the_course_teacher(self):
        self.assertEqual(self.get(f"/courses/{self.course}/statistics", self.student).status_code, 403)
        self.assertEqual(self.get("/courses/99999/statistics", self.teacher).status_code, 404)
        db = sqlite3.connect(m.DB)
        db.execute(
            "INSERT INTO users(name,salt,password,role) VALUES (?,?,?,?)",
            ("teacher2", "salt", m.password_hash("teacher2-demo", "salt"), "teacher"),
        )
        db.commit(); db.close()
        other_teacher = self.login("teacher2", "teacher2-demo")
        self.assertEqual(self.get(f"/courses/{self.course}/statistics", other_teacher).status_code, 403)


if __name__ == "__main__":
    unittest.main()
