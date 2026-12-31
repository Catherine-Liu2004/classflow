"""NFR-07: confirmed classroom state survives reconnect and idempotent retry."""
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import src.app as m


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = m.DB
        m.DB = str(Path(self.temp.name) / "recovery.db")
        self.client = TestClient(m.app)
        self.client.__enter__()
        self.teacher = self.login("teacher", "teacher-demo")
        self.student = self.login("student", "student-demo")
        self.course = self.post("/courses", {"name": "Recovery"}, self.teacher).json()["id"]
        self.task = self.post(
            f"/courses/{self.course}/tasks", {"title": "Keep my answer"}, self.teacher
        ).json()["id"]
        self.assertEqual(self.post(f"/courses/{self.course}/join", {}, self.student).status_code, 200)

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

    def reopen_client(self):
        self.client.__exit__(None, None, None)
        self.client = TestClient(m.app)
        self.client.__enter__()

    def test_confirmed_submission_survives_reconnect_and_restores_task_state(self):
        path = f"/tasks/{self.task}/submissions"
        payload = {"answer": "persisted answer", "idempotency_key": "offline-key-1"}
        first = self.post(path, payload, self.student)
        self.assertEqual(first.status_code, 200)
        receipt = first.json()

        # A fresh application client represents reconnecting after the network dropped.
        self.reopen_client()
        # Stored session remains valid; no in-memory state is needed to recover the work.
        history = self.get(path, self.student)
        self.assertEqual(history.status_code, 200)
        self.assertEqual([row["answer"] for row in history.json()], ["persisted answer"])
        self.assertEqual(history.json()[0]["id"], receipt["id"])

        tasks = self.get("/student/tasks", self.student).json()
        self.assertEqual(len(tasks), 1)
        self.assertTrue(tasks[0]["submitted"])
        self.assertEqual(tasks[0]["submission_count"], 1)
        self.assertEqual(tasks[0]["latest_submission_id"], receipt["id"])
        self.assertEqual(tasks[0]["latest_attempt"], 1)
        self.assertEqual(tasks[0]["latest_submitted_at"], receipt["submitted_at"])

        progress = self.get(f"/tasks/{self.task}/progress", self.teacher).json()
        self.assertEqual((progress["total"], progress["submitted"], progress["pending"]), (1, 1, 0))
        self.assertEqual(self.post(path, payload, self.student).json()["id"], receipt["id"])

    def test_retry_after_lost_response_returns_original_and_creates_no_duplicate(self):
        path = f"/tasks/{self.task}/submissions"
        payload = {"answer": "delivered once", "idempotency_key": "lost-response-key"}
        original = self.post(path, payload, self.student).json()
        self.reopen_client()

        retry = self.post(path, payload, self.student)
        self.assertEqual(retry.status_code, 200)
        body = retry.json()
        self.assertTrue(body["replayed"])
        self.assertEqual(body["id"], original["id"])
        self.assertEqual(body["attempt"], original["attempt"])
        self.assertEqual(body["student_id"], original["student_id"])
        self.assertEqual(body["submitted_at"], original["submitted_at"])
        self.assertEqual(len(self.get(path, self.student).json()), 1)
        self.assertEqual(self.get(f"/tasks/{self.task}/progress", self.teacher).json()["submitted"], 1)

    def test_conflicting_or_invalid_retry_does_not_corrupt_confirmed_data(self):
        path = f"/tasks/{self.task}/submissions"
        original = self.post(
            path, {"answer": "confirmed", "idempotency_key": "stable-key"}, self.student
        ).json()
        self.reopen_client()
        self.assertEqual(
            self.post(
                path, {"answer": "different", "idempotency_key": "stable-key"}, self.student
            ).status_code,
            409,
        )
        self.assertEqual(
            self.post(path, {"answer": "", "idempotency_key": "new-key"}, self.student).status_code,
            422,
        )
        rows = self.get(path, self.student).json()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], original["id"])
        self.assertEqual(rows[0]["answer"], "confirmed")
        self.assertEqual(rows[0]["attempt"], 1)

    def test_latest_attempt_is_exposed_after_second_submission(self):
        path = f"/tasks/{self.task}/submissions"
        self.post(path, {"answer": "v1", "idempotency_key": "k1"}, self.student)
        second = self.post(path, {"answer": "v2", "idempotency_key": "k2"}, self.student).json()
        self.reopen_client()
        task = self.get("/student/tasks", self.student).json()[0]
        self.assertEqual(task["latest_submission_id"], second["id"])
        self.assertEqual(task["latest_attempt"], 2)
        self.assertEqual(task["submission_count"], 2)
        self.assertEqual(len(self.get(path, self.student).json()), 2)


if __name__ == "__main__":
    unittest.main()
