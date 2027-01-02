"""US-010 / NFR-03: teacher progress snapshot and live WebSocket updates."""
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import src.app as m


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = m.DB
        m.DB = str(Path(self.temp.name) / "progress.db")
        self.client = TestClient(m.app)
        self.client.__enter__()
        self.teacher = self.login("teacher", "teacher-demo")
        self.student = self.login("student", "student-demo")
        self.other = self.login("student2", "student2-demo")
        self.course = self.post("/courses", {"name": "Algorithms"}, self.teacher).json()["id"]
        self.task = self.post(
            f"/courses/{self.course}/tasks", {"title": "Progress task"}, self.teacher
        ).json()["id"]
        self.assertEqual(self.post(f"/courses/{self.course}/join", {}, self.student).status_code, 200)
        self.assertEqual(self.post(f"/courses/{self.course}/join", {}, self.other).status_code, 200)

    def tearDown(self):
        self.client.__exit__(None, None, None)
        m.DB = self.old_db
        self.temp.cleanup()

    def login(self, username, password):
        response = self.client.post(
            "/api/v1/login", json={"username": username, "password": password}
        )
        self.assertEqual(response.status_code, 200)
        return response.json()["token"]

    def headers(self, token):
        return {"Authorization": "Bearer " + token}

    def post(self, url, data, token):
        return self.client.post("/api/v1" + url, json=data, headers=self.headers(token))

    def get(self, url, token):
        return self.client.get("/api/v1" + url, headers=self.headers(token))

    def submit(self, who, key, answer="answer"):
        response = self.post(
            f"/tasks/{self.task}/submissions",
            {"answer": answer, "idempotency_key": key},
            who,
        )
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_progress_counts_and_latest_record(self):
        zero = self.get(f"/tasks/{self.task}/progress", self.teacher)
        self.assertEqual(zero.status_code, 200)
        p0 = zero.json()
        self.assertEqual(p0["task_id"], self.task)
        self.assertEqual(p0["task_title"], "Progress task")
        self.assertEqual((p0["total"], p0["submitted"], p0["pending"]), (2, 0, 2))
        self.assertEqual(p0["completion_rate"], 0)
        self.assertIsNone(p0["last_submitted_at"])
        self.assertEqual(p0["latest_submissions"], [])
        self.assertRegex(p0["updated_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

        first = self.submit(self.student, "p1")
        p1 = self.get(f"/tasks/{self.task}/progress", self.teacher).json()
        self.assertEqual((p1["submitted"], p1["pending"]), (1, 1))
        self.assertEqual(p1["completion_rate"], 0.5)
        self.assertEqual(p1["last_submitted_at"], first["submitted_at"])
        self.assertEqual(len(p1["latest_submissions"]), 1)
        latest = p1["latest_submissions"][0]
        self.assertEqual(latest["id"], first["id"])
        self.assertEqual(latest["student_id"], first["student_id"])
        self.assertEqual(latest["student_name"], "student")
        self.assertEqual(latest["attempt"], 1)
        self.assertEqual(latest["submitted_at"], first["submitted_at"])

        self.submit(self.student, "p2", "second attempt")
        p2 = self.get(f"/tasks/{self.task}/progress", self.teacher).json()
        # More attempts by the same student do not increase the submitted headcount.
        self.assertEqual((p2["submitted"], p2["pending"]), (1, 1))
        self.assertEqual(len(p2["latest_submissions"]), 2)
        self.assertEqual(p2["latest_submissions"][0]["attempt"], 2)

        second = self.submit(self.other, "p3")
        p3 = self.get(f"/tasks/{self.task}/progress", self.teacher).json()
        self.assertEqual((p3["submitted"], p3["pending"]), (2, 0))
        self.assertEqual(p3["completion_rate"], 1)
        self.assertEqual(p3["latest_submissions"][0]["id"], second["id"])
        self.assertEqual(len(p3["latest_submissions"]), 3)
        self.assertEqual(self.get(f"/tasks/{self.task}/progress", self.student).status_code, 403)

    def test_latest_submissions_are_capped_at_five_newest(self):
        ids = [self.submit(self.student, f"limit-{n}")["id"] for n in range(6)]
        snapshot = self.get(f"/tasks/{self.task}/progress", self.teacher).json()
        self.assertEqual(len(snapshot["latest_submissions"]), 5)
        self.assertEqual([row["id"] for row in snapshot["latest_submissions"]], list(reversed(ids[1:])))
        self.assertEqual(snapshot["submitted"], 1)

    def test_progress_is_teacher_owner_only(self):
        self.assertEqual(self.get(f"/tasks/{self.task}/progress", self.student).status_code, 403)
        # A second teacher who does not own the course cannot read progress.
        other_teacher_course = self.post("/courses", {"name": "Mine"}, self.teacher).json()["id"]
        self.assertEqual(self.get(f"/courses/{other_teacher_course}/tasks", self.teacher).status_code, 200)
        c = m.sqlite3.connect(m.DB)
        c.execute(
            "INSERT INTO users(name,salt,password,role) VALUES (?,?,?,?)",
            ("teacher2", "salt", m.password_hash("teacher2-demo", "salt"), "teacher"),
        )
        c.commit(); c.close()
        other_teacher = self.login("teacher2", "teacher2-demo")
        self.assertEqual(self.get(f"/tasks/{self.task}/progress", other_teacher).status_code, 403)
        self.assertEqual(self.get("/tasks/999999/progress", self.teacher).status_code, 404)

    def test_websocket_pushes_progress_within_one_second(self):
        url = f"/api/v1/ws/tasks/{self.task}/progress?token={self.teacher}"
        with self.client.websocket_connect(url) as websocket:
            initial = websocket.receive_json()
            self.assertEqual(initial["type"], "progress")
            self.assertEqual(initial["data"]["submitted"], 0)
            started = time.monotonic()
            self.submit(self.student, "ws-1")
            deadline = started + 1.0
            latest = None
            while time.monotonic() < deadline:
                message = websocket.receive_json()
                if message["data"]["submitted"] == 1:
                    latest = message
                    break
            elapsed = time.monotonic() - started
            self.assertIsNotNone(latest, "no progress update arrived before the deadline")
            self.assertLess(elapsed, 1.0)
            self.assertEqual(latest["data"]["pending"], 1)
            self.assertEqual(latest["data"]["latest_submissions"][0]["student_name"], "student")

    def test_websocket_rejects_student_and_invalid_token(self):
        for token in (self.student, "not-a-session"):
            with self.assertRaises(WebSocketDisconnect):
                with self.client.websocket_connect(
                    f"/api/v1/ws/tasks/{self.task}/progress?token={token}"
                ) as websocket:
                    websocket.receive_json()


if __name__ == "__main__":
    unittest.main()
