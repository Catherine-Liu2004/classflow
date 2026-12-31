import json
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import src.app as m


class LearningExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_export_dir = m.EXPORT_DIR
        m.DB = str(Path(self.temp.name) / "test.db")
        m.EXPORT_DIR = str(Path(self.temp.name) / "exports")
        self.client = TestClient(m.app)
        self.client.__enter__()
        self.teacher = self.login("teacher", "teacher-demo")
        self.student = self.login("student", "student-demo")
        self.student2 = self.login("student2", "student2-demo")
        self.course = self.post("/courses", {"name": "Operating Systems"}, self.teacher).json()["id"]
        for token in (self.student, self.student2):
            self.assertEqual(self.post(f"/courses/{self.course}/join", {}, token).status_code, 200)
        self.lesson = self.post(
            f"/courses/{self.course}/lessons", {"title": "Process scheduling"}, self.teacher
        ).json()
        self.task = self.post(
            f"/lessons/{self.lesson['id']}/activities", {"title": "Scheduling exercise"}, self.teacher
        ).json()
        self.other_lesson = self.post(
            f"/courses/{self.course}/lessons", {"title": "Other lesson"}, self.teacher
        ).json()
        self.other_task = self.post(
            f"/lessons/{self.other_lesson['id']}/activities", {"title": "Not exported"}, self.teacher
        ).json()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        m.EXPORT_DIR = self.old_export_dir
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

    def put(self, url, data, token):
        return self.client.put(
            "/api/v1" + url, json=data, headers={"Authorization": "Bearer " + token}
        )

    def get(self, url, token):
        return self.client.get(
            "/api/v1" + url, headers={"Authorization": "Bearer " + token}
        )

    def configure_ai(self, prompt):
        response = self.put(
            f"/activities/{self.task['id']}/ai-config",
            {"enabled": True, "prompt": prompt, "scoring_rule": "按步骤给分"},
            self.teacher,
        )
        self.assertEqual(response.status_code, 200)

    def submit(self, token, answer, key):
        response = self.post(
            f"/tasks/{self.task['id']}/submissions",
            {"answer": answer, "idempotency_key": key},
            token,
        )
        self.assertEqual(response.status_code, 200)

    def make_other_teacher(self):
        token = "other-teacher-export-session"
        with m.db() as c:
            salt = secrets.token_hex(16)
            uid = c.execute(
                "INSERT INTO users(name,salt,password,role) VALUES (?,?,?,?)",
                ("teacher2", salt, m.password_hash("teacher2-demo", salt), "teacher"),
            ).lastrowid
            c.execute("INSERT INTO sessions(token,user_id) VALUES (?,?)", (token, uid))
        return token

    def test_export_job_and_download_contain_full_persisted_process(self):
        self.configure_ai("第一版提示规则")
        self.configure_ai("第二版提示规则")
        self.submit(self.student, "先来先服务", "export-1")
        self.submit(self.student, "短作业优先", "export-2")
        self.submit(self.student2, "时间片轮转", "export-3")
        hint = self.post(
            f"/activities/{self.task['id']}/hints",
            {"prompt": "调度算法怎么选？", "request_id": "export-hint-1"},
            self.student,
        )
        self.assertEqual(hint.status_code, 200)
        self.assertEqual(hint.json()["ai_config_version"], 2)

        response = self.post(f"/lessons/{self.lesson['id']}/exports", {}, self.teacher)
        self.assertEqual(response.status_code, 202)
        job = response.json()
        self.assertEqual(job["status"], "Completed")
        self.assertEqual(job["schema_version"], "1.0")
        self.assertEqual(job["lesson_id"], self.lesson["id"])
        self.assertEqual(job["download_url"], f"/api/v1/exports/{job['job_id']}/download")
        self.assertTrue(job["created_at"].endswith("Z"))
        self.assertTrue(job["completed_at"].endswith("Z"))

        fetched = self.get(f"/exports/{job['job_id']}", self.teacher)
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json()["status"], "Completed")
        self.assertEqual(fetched.json()["filename"], job["filename"])

        downloaded = self.get(f"/exports/{job['job_id']}/download", self.teacher)
        self.assertEqual(downloaded.status_code, 200)
        self.assertTrue(downloaded.headers["content-type"].startswith("application/json"))
        self.assertIn("attachment; filename=", downloaded.headers["content-disposition"])
        document = downloaded.json()
        self.assertEqual(document["schema_version"], "1.0")
        self.assertEqual(document["job_id"], job["job_id"])
        self.assertTrue(document["generated_at"].endswith("Z"))
        self.assertEqual(document["source_type"], "classflow_persisted")
        self.assertEqual(document["source_label"], "ClassFlow 已持久化学习数据")
        self.assertEqual(document["lesson"]["id"], self.lesson["id"])
        self.assertEqual(document["lesson"]["source_label"], "教师创建课时")
        self.assertEqual(document["course"]["id"], self.course)
        self.assertEqual(len(document["tasks"]), 1)
        task = document["tasks"][0]
        self.assertEqual(task["id"], self.task["id"])
        self.assertEqual(task["source_type"], "teacher")
        self.assertEqual([item["answer"] for item in task["submissions"]], ["先来先服务", "短作业优先", "时间片轮转"])
        self.assertEqual([item["attempt"] for item in task["submissions"]], [1, 2, 1])
        self.assertTrue(all(item["source_type"] == "student" for item in task["submissions"]))
        self.assertEqual(len(task["ai_interactions"]), 1)
        interaction = task["ai_interactions"][0]
        self.assertEqual(interaction["source_type"], "mock")
        self.assertEqual(interaction["source_label"], "Mock AI（模拟）")
        self.assertEqual(interaction["ai_config_version"], 2)
        self.assertEqual(interaction["prompt"], "调度算法怎么选？")
        self.assertIn("第二版提示规则", interaction["response"])
        self.assertEqual([version["version"] for version in task["ai_config_versions"]], [1, 2])
        self.assertEqual(task["ai_config_versions"][0]["prompt"], "第一版提示规则")
        self.assertEqual(task["ai_config_versions"][1]["prompt"], "第二版提示规则")
        self.assertTrue(all(version["source_type"] == "teacher" for version in task["ai_config_versions"]))
        self.assertEqual(document["summary"], {
            "member_count": 2,
            "task_count": 1,
            "submission_count": 3,
            "ai_interaction_count": 1,
            "ai_config_version_count": 2,
        })
        self.assertIn(m.student_ref(self.course, 2), [item["student_ref"] for item in document["members"]])
        self.assertIn(m.student_ref(self.course, 3), [item["student_ref"] for item in document["members"]])
        self.assertNotIn(self.other_task["id"], [item["id"] for item in document["tasks"]])

        artifact = Path(m.EXPORT_DIR) / job["filename"]
        self.assertTrue(artifact.is_file())
        self.assertEqual(json.loads(artifact.read_text(encoding="utf-8")), document)
        self.assertEqual(list(Path(m.EXPORT_DIR).glob("*.tmp")), [])

        artifact.write_text("{not valid json", encoding="utf-8")
        self.assertEqual(self.get(f"/exports/{job['job_id']}/download", self.teacher).status_code, 409)
        artifact.unlink()
        self.assertEqual(self.get(f"/exports/{job['job_id']}/download", self.teacher).status_code, 409)

    def test_failed_export_records_error_and_leaves_no_partial_artifact(self):
        with patch.object(m, "write_export_file", side_effect=OSError("disk full")):
            response = self.post(f"/lessons/{self.lesson['id']}/exports", {}, self.teacher)
        self.assertEqual(response.status_code, 503)
        with m.db() as c:
            row = c.execute("SELECT * FROM export_jobs ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(row["status"], "Failed")
        self.assertIsNone(row["filename"])
        self.assertIn("OSError: disk full", row["error_message"])
        self.assertIsNotNone(row["completed_at"])
        failed = self.get(f"/exports/{row['id']}", self.teacher)
        self.assertEqual(failed.status_code, 200)
        self.assertEqual(failed.json()["status"], "Failed")
        self.assertIsNone(failed.json()["download_url"])
        self.assertIn("OSError: disk full", failed.json()["error_message"])
        self.assertEqual(self.get(f"/exports/{row['id']}/download", self.teacher).status_code, 409)
        export_dir = Path(m.EXPORT_DIR)
        self.assertEqual(list(export_dir.glob("*")) if export_dir.exists() else [], [])

        retry = self.post(f"/lessons/{self.lesson['id']}/exports", {}, self.teacher)
        self.assertEqual(retry.status_code, 202)
        self.assertEqual(retry.json()["status"], "Completed")
        self.assertEqual(self.get(f"/exports/{retry.json()['job_id']}/download", self.teacher).status_code, 200)

    def test_atomic_replace_failure_removes_temporary_file(self):
        job = self.post(f"/lessons/{self.lesson['id']}/exports", {}, self.teacher).json()
        export_dir = Path(m.EXPORT_DIR)
        document = json.loads((export_dir / job["filename"]).read_text(encoding="utf-8"))
        existing_files = {path.name for path in export_dir.iterdir()}
        with patch.object(m.os, "replace", side_effect=OSError("replace failed")):
            with self.assertRaises(OSError):
                m.write_export_file("atomic-test.json", document)
        self.assertEqual({path.name for path in export_dir.iterdir()}, existing_files)
        self.assertNotIn("atomic-test.json", existing_files)

    def test_export_permissions_and_missing_resources(self):
        other_teacher = self.make_other_teacher()
        self.assertEqual(self.post(f"/lessons/{self.lesson['id']}/exports", {}, self.student).status_code, 403)
        self.assertEqual(self.post(f"/lessons/{self.lesson['id']}/exports", {}, other_teacher).status_code, 403)
        self.assertEqual(self.post("/lessons/99999/exports", {}, self.teacher).status_code, 404)
        job = self.post(f"/lessons/{self.lesson['id']}/exports", {}, self.teacher)
        self.assertEqual(job.status_code, 202)
        job_id = job.json()["job_id"]
        self.assertEqual(self.get(f"/exports/{job_id}", self.student).status_code, 403)
        self.assertEqual(self.get(f"/exports/{job_id}", other_teacher).status_code, 403)
        self.assertEqual(self.get(f"/exports/{job_id}/download", self.student).status_code, 403)
        self.assertEqual(self.get(f"/exports/{job_id}/download", other_teacher).status_code, 403)
        self.assertEqual(self.get("/exports/99999", self.teacher).status_code, 404)
        self.assertEqual(self.get("/exports/99999/download", self.teacher).status_code, 404)
        self.assertEqual(self.client.get("/api/v1/exports").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/exports/{job_id}").status_code, 401)
        self.assertEqual(self.get(f"/exports/{job_id}", self.teacher).status_code, 200)


if __name__ == "__main__":
    unittest.main()
