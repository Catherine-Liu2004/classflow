import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import src.app as m


class AIVariantTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        m.DB = str(Path(self.temp.name) / "test.db")
        self.client = TestClient(m.app)
        self.client.__enter__()
        self.teacher = self.login("teacher", "teacher-demo")
        self.student = self.login("student", "student-demo")
        self.course = self.post("/courses", {"name": "Algorithms"}, self.teacher).json()["id"]
        self.task = self.post(
            f"/courses/{self.course}/tasks", {"title": "Sorting practice"}, self.teacher
        ).json()["id"]
        self.assertEqual(self.post(f"/courses/{self.course}/join", {}, self.student).status_code, 200)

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

    def make_other_teacher(self):
        token = "other-teacher-variant-session"
        with m.db() as c:
            salt = secrets.token_hex(16)
            uid = c.execute(
                "INSERT INTO users(name,salt,password,role) VALUES (?,?,?,?)",
                ("teacher2", salt, m.password_hash("teacher2-demo", salt), "teacher"),
            ).lastrowid
            c.execute("INSERT INTO sessions(token,user_id) VALUES (?,?)", (token, uid))
        return token

    def generate(self, **overrides):
        payload = {
            "knowledge_point": "快速排序",
            "level": "medium",
            "count": 3,
            "question_type": "single_choice",
            "request_id": "gen-1",
        }
        payload.update(overrides)
        return self.post(f"/activities/{self.task}/variants", payload, self.teacher)

    def test_generate_single_choice_drafts_not_published(self):
        response = self.generate(knowledge_point="  快速排序  ")
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["status"], "Completed")
        self.assertEqual(body["task_id"], self.task)
        self.assertTrue(body["review_required"])
        self.assertFalse(body["auto_published"])
        self.assertEqual(body["source_type"], "mock")
        self.assertEqual(body["source_label"], "Mock AI（模拟）")
        self.assertEqual(body["params"]["knowledge_point"], "快速排序")
        self.assertEqual(body["params"]["level"], "medium")
        self.assertEqual(body["params"]["count"], 3)
        self.assertEqual(body["params"]["question_type"], "single_choice")
        self.assertFalse(body["replayed"])
        self.assertEqual(len(body["drafts"]), 3)
        self.assertEqual(len({draft["question_id"] for draft in body["drafts"]}), 3)

        for draft in body["drafts"]:
            self.assertEqual(draft["version"], 1)
            self.assertEqual(draft["review_status"], "Draft")
            self.assertFalse(draft["publishable"])
            self.assertEqual(draft["source_type"], "mock")
            self.assertEqual(draft["source_label"], "Mock AI（模拟）")
            self.assertTrue(draft["ai_generated"])
            self.assertEqual(draft["knowledge_point"], "快速排序")
            self.assertEqual(draft["level"], "medium")
            self.assertEqual(draft["question_type"], "single_choice")
            self.assertEqual(draft["generation_batch_id"], body["batch_id"])
            content = draft["content"]
            self.assertIn("快速排序", content["stem"])
            self.assertIn("[Mock 变式", content["stem"])
            self.assertEqual(len(content["options"]), 4)
            self.assertIn(content["answer"], {"A", "B", "C", "D"})
            self.assertTrue(content["explanation"])

        listed = self.get(f"/activities/{self.task}/variants", self.teacher)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()), 1)
        self.assertEqual(listed.json()[0]["batch_id"], body["batch_id"])
        self.assertEqual(len(listed.json()[0]["drafts"]), 3)
        detail = self.get(
            f"/activities/{self.task}/variants/{body['batch_id']}", self.teacher
        )
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["batch_id"], body["batch_id"])

        bank = self.get(f"/courses/{self.course}/question-bank", self.teacher)
        self.assertEqual(bank.status_code, 200)
        self.assertEqual(bank.json(), [])
        with m.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM questions").fetchone()[0], 3)
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM question_versions WHERE publishable=1").fetchone()[0],
                0,
            )

    def test_short_answer_source_question_and_parameter_validation(self):
        first = self.generate(request_id="source-gen", count=1)
        self.assertEqual(first.status_code, 201)
        source_question_id = first.json()["drafts"][0]["question_id"]

        short = self.generate(
            knowledge_point="递归",
            level="hard",
            count=2,
            question_type="short_answer",
            source_question_id=source_question_id,
            request_id="gen-short",
        )
        self.assertEqual(short.status_code, 201)
        body = short.json()
        self.assertEqual(body["params"]["source_question_id"], source_question_id)
        self.assertEqual(len(body["drafts"]), 2)
        for draft in body["drafts"]:
            self.assertEqual(draft["question_type"], "short_answer")
            self.assertEqual(draft["source_question_id"], source_question_id)
            self.assertIn(f"参考原题 #{source_question_id}", draft["content"]["stem"])
            self.assertIn("reference_answer", draft["content"])
            self.assertNotIn("options", draft["content"])

        missing_source = self.generate(request_id="bad-source", source_question_id=999999)
        self.assertEqual(missing_source.status_code, 404)
        for overrides in (
            {"count": 0},
            {"count": 11},
            {"level": "expert"},
            {"knowledge_point": "   "},
            {"question_type": "essay"},
        ):
            response = self.generate(request_id="invalid", **overrides)
            self.assertEqual(response.status_code, 422, overrides)
        batches = self.get(f"/activities/{self.task}/variants", self.teacher).json()
        self.assertEqual(len(batches), 2)
        bank = self.get(f"/courses/{self.course}/question-bank", self.teacher).json()
        self.assertEqual(bank, [])

    def test_permissions(self):
        other_teacher = self.make_other_teacher()
        self.assertEqual(
            self.post(
                f"/activities/{self.task}/variants",
                {"knowledge_point": "图论", "level": "easy", "count": 1},
                self.student,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.post(
                f"/activities/{self.task}/variants",
                {"knowledge_point": "图论", "level": "easy", "count": 1},
                other_teacher,
            ).status_code,
            403,
        )
        self.assertEqual(self.get(f"/activities/{self.task}/variants", self.student).status_code, 403)
        self.assertEqual(
            self.get(f"/activities/{self.task}/variants", other_teacher).status_code, 403
        )
        self.assertEqual(
            self.get(f"/courses/{self.course}/question-bank", self.student).status_code, 403
        )
        self.assertEqual(
            self.get(f"/courses/{self.course}/question-bank", other_teacher).status_code, 403
        )
        self.assertEqual(self.get(f"/activities/{self.task}/variants", self.teacher).json(), [])

    def test_idempotent_request_id_and_conflict(self):
        first = self.generate(request_id="same-request", count=2)
        self.assertEqual(first.status_code, 201)
        body = first.json()
        self.assertFalse(body["replayed"])

        replay = self.generate(request_id="same-request", count=2)
        self.assertEqual(replay.status_code, 201)
        replay_body = replay.json()
        self.assertTrue(replay_body["replayed"])
        self.assertEqual(replay_body["batch_id"], body["batch_id"])
        self.assertEqual(
            [draft["question_id"] for draft in replay_body["drafts"]],
            [draft["question_id"] for draft in body["drafts"]],
        )
        with m.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM questions").fetchone()[0], 2)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM ai_generation_batches").fetchone()[0], 1)

        conflict = self.generate(request_id="same-request", count=2, knowledge_point="二分查找")
        self.assertEqual(conflict.status_code, 409)
        with m.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM questions").fetchone()[0], 2)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM ai_generation_batches").fetchone()[0], 1)

        second = self.generate(request_id="another-request", count=1)
        self.assertEqual(second.status_code, 201)
        self.assertNotEqual(second.json()["batch_id"], body["batch_id"])
        with m.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM questions").fetchone()[0], 3)

    def test_generation_failure_logs_params_and_never_creates_drafts(self):
        with patch.object(m, "mock_ai_variants", side_effect=RuntimeError("upstream timeout")):
            failed = self.generate(request_id="fail-1", count=2, knowledge_point="图论")
        self.assertEqual(failed.status_code, 503)
        batches = self.get(f"/activities/{self.task}/variants", self.teacher).json()
        self.assertEqual(len(batches), 1)
        batch = batches[0]
        self.assertEqual(batch["status"], "Failed")
        self.assertEqual(batch["drafts"], [])
        self.assertFalse(batch["auto_published"])
        self.assertEqual(batch["params"]["knowledge_point"], "图论")
        self.assertEqual(batch["params"]["count"], 2)
        self.assertIn("RuntimeError: upstream timeout", batch["error"])
        self.assertEqual(self.get(f"/courses/{self.course}/question-bank", self.teacher).json(), [])
        with m.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM questions").fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM question_versions").fetchone()[0], 0)

        # A failed idempotency key is not silently executed twice.
        with patch.object(m, "mock_ai_variants", side_effect=RuntimeError("should not run")):
            replay = self.generate(request_id="fail-1", count=2, knowledge_point="图论")
        self.assertEqual(replay.status_code, 503)
        self.assertEqual(
            len(self.get(f"/activities/{self.task}/variants", self.teacher).json()), 1
        )

        with patch.object(m, "mock_ai_variants", return_value=[]):
            malformed = self.generate(request_id="fail-2", count=1)
        self.assertEqual(malformed.status_code, 503)
        self.assertEqual(
            len(self.get(f"/activities/{self.task}/variants", self.teacher).json()), 2
        )

        retried = self.generate(request_id="retry-1", count=2, knowledge_point="图论")
        self.assertEqual(retried.status_code, 201)
        self.assertEqual(len(retried.json()["drafts"]), 2)
        self.assertEqual(self.get(f"/courses/{self.course}/question-bank", self.teacher).json(), [])
        statuses = [
            item["status"]
            for item in self.get(f"/activities/{self.task}/variants", self.teacher).json()
        ]
        self.assertEqual(statuses.count("Failed"), 2)
        self.assertEqual(statuses.count("Completed"), 1)


if __name__ == "__main__":
    unittest.main()
