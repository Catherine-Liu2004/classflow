"""NFR-01/NFR-02 correctness checks under concurrent classroom requests."""
import concurrent.futures
import tempfile
import threading
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import src.app as m


class ConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = m.DB
        m.DB = str(Path(self.temp.name) / "concurrency.db")
        self.client = TestClient(m.app)
        self.client.__enter__()
        self.teacher = self.login("teacher", "teacher-demo")
        self.student = self.login("student", "student-demo")
        course = self.post("/courses", {"name": "Concurrent classroom"}, self.teacher).json()
        self.course = course["id"]
        self.task = self.post(
            f"/courses/{self.course}/tasks", {"title": "Concurrent task"}, self.teacher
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

    def test_same_idempotency_key_from_many_concurrent_clients_creates_one_row(self):
        barrier = threading.Barrier(16)
        payload = {"answer": "same answer", "idempotency_key": "same-key"}

        def worker():
            barrier.wait(timeout=10)
            return self.post(f"/tasks/{self.task}/submissions", payload, self.student)

        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
            responses = list(pool.map(lambda _: worker(), range(16)))
        self.assertEqual([r.status_code for r in responses], [200] * 16)
        receipts = [r.json() for r in responses]
        self.assertEqual(len({item["id"] for item in receipts}), 1)
        self.assertEqual([item["replayed"] for item in receipts].count(False), 1)
        history = self.client.get(
            f"/api/v1/tasks/{self.task}/submissions", headers=self.headers(self.student)
        ).json()
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["attempt"], 1)

    def test_many_distinct_concurrent_submissions_get_unique_attempt_numbers(self):
        barrier = threading.Barrier(50)

        def worker(index):
            barrier.wait(timeout=10)
            return self.post(
                f"/tasks/{self.task}/submissions",
                {"answer": f"answer {index}", "idempotency_key": f"key-{index}"},
                self.student,
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=50) as pool:
            futures = [pool.submit(worker, i) for i in range(50)]
            responses = [future.result(timeout=30) for future in futures]
        self.assertEqual([r.status_code for r in responses], [200] * 50)
        attempts = sorted(r.json()["attempt"] for r in responses)
        self.assertEqual(attempts, list(range(1, 51)))
        self.assertEqual(len({r.json()["id"] for r in responses}), 50)
        history = self.client.get(
            f"/api/v1/tasks/{self.task}/submissions", headers=self.headers(self.student)
        ).json()
        self.assertEqual(len(history), 50)
        progress = self.client.get(
            f"/api/v1/tasks/{self.task}/progress", headers=self.headers(self.teacher)
        ).json()
        self.assertEqual(progress["submitted"], 1)
        self.assertEqual(progress["pending"], 0)
        self.assertEqual(progress["completion_rate"], 1)


if __name__ == "__main__":
    unittest.main()
