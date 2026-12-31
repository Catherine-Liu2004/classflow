import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import src.app as m


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "initialize_demo.py"


class DemoInitializationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = m.DB
        self.old_export_dir = m.EXPORT_DIR
        m.DB = str(Path(self.temp.name) / "test.db")
        m.EXPORT_DIR = str(Path(self.temp.name) / "exports")
        self.client = TestClient(m.app)
        self.client.__enter__()
        self.teacher = self.login("teacher", "teacher-demo")
        self.student = self.login("student", "student-demo")

    def tearDown(self):
        self.client.__exit__(None, None, None)
        m.DB = self.old_db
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

    def get(self, url, token):
        return self.client.get(
            "/api/v1" + url, headers={"Authorization": "Bearer " + token}
        )

    def initialize(self, token=None):
        headers = {"Authorization": "Bearer " + token} if token else {}
        return self.client.post("/api/v1/demo/initialize", headers=headers)

    def run_script(self, *arguments):
        env = dict(os.environ)
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = (
            str(REPO_ROOT)
            if not existing
            else str(REPO_ROOT) + os.pathsep + existing
        )
        return subprocess.run(
            [sys.executable, str(SCRIPT), *arguments],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=90,
        )

    def test_demo_runs_full_mock_loop_and_persists_verifiable_records(self):
        self.assertEqual(self.initialize().status_code, 401)
        self.assertEqual(self.initialize(self.student).status_code, 403)

        response = self.initialize(self.teacher)
        self.assertEqual(response.status_code, 201, response.text)
        report = response.json()
        self.assertEqual(report["status"], "Completed")
        self.assertEqual(report["demo_mode"], "independent_mock")
        self.assertEqual(report["source_type"], m.DEMO_SOURCE_TYPE)
        self.assertEqual(report["source_label"], m.DEMO_SOURCE_LABEL)
        self.assertIn("Mock", report["source_label"])
        self.assertIn("模拟", report["source_label"])
        self.assertTrue(report["simulated"])
        self.assertIn("不作为真实教学效果证据", report["evidence_notice"])
        self.assertTrue(report["completed_at"].endswith("Z"))
        self.assertEqual(report["time_limit_seconds"], 900)
        self.assertLessEqual(report["duration_seconds"], 900)
        self.assertTrue(report["completed_within_15_minutes"])
        self.assertEqual([item["name"] for item in report["students"]], ["student", "student2"])
        self.assertEqual(report["ai_config"]["version"], 1)
        self.assertTrue(report["ai_config"]["enabled"])

        self.assertEqual(report["hint"]["status"], "Responded")
        self.assertEqual(report["hint"]["source_type"], "mock")
        self.assertEqual(report["hint"]["source_label"], "Mock AI（模拟）")
        self.assertTrue(report["hint"]["ai_generated"])
        self.assertTrue(report["hint"]["response"])
        self.assertEqual(
            [(item["attempt"], item["replayed"]) for item in report["submissions"]],
            [(1, False), (2, False), (1, False)],
        )
        self.assertEqual(report["variants"]["draft_count"], 2)
        self.assertEqual(report["variants"]["source_type"], "mock")
        self.assertFalse(report["variants"]["auto_published"])
        self.assertTrue(report["variants"]["review_required"])
        self.assertEqual(report["variants"]["question_bank_count_before_review"], 0)
        self.assertEqual(report["variants"]["question_bank_count_after_review"], 1)
        self.assertEqual(report["review"]["decision"], "approve")
        self.assertEqual(report["review"]["reviewed_version"], 2)
        self.assertEqual(report["review"]["review_status"], "Approved")
        self.assertEqual(report["review"]["publishable_version"], 2)

        expected_process_summary = {
            "member_count": 2,
            "task_count": 1,
            "submission_count": 3,
            "ai_interaction_count": 1,
        }
        expected_export_summary = {
            **expected_process_summary,
            "ai_config_version_count": 1,
        }
        self.assertEqual(report["process_summary"], expected_process_summary)
        self.assertEqual(report["export"]["status"], "Completed")
        self.assertEqual(report["export"]["schema_version"], "1.0")
        self.assertTrue(report["export"]["schema_valid"])
        self.assertEqual(report["export"]["summary"], expected_export_summary)
        self.assertEqual(
            {item["component"]: item["source_type"] for item in report["sources"]},
            {
                "demo_initialization": "synthetic_demo",
                "ai_hint": "mock",
                "ai_variants": "mock",
                "export": "classflow_persisted",
            },
        )
        self.assertTrue(all(item["source_label"] for item in report["sources"]))

        lesson_id = report["lesson"]["id"]
        activity_id = report["activity"]["activity_id"]
        course_id = report["course"]["id"]
        process_response = self.get(f"/lessons/{lesson_id}/process", self.teacher)
        self.assertEqual(process_response.status_code, 200)
        process = process_response.json()
        self.assertEqual(process["summary"], expected_process_summary)
        self.assertEqual(len(process["tasks"]), 1)
        task = process["tasks"][0]
        self.assertEqual(task["id"], activity_id)
        self.assertEqual(task["source_type"], "teacher")
        self.assertEqual(len(task["submissions"]), 3)
        self.assertEqual(len(task["ai_interactions"]), 1)
        self.assertEqual(task["ai_interactions"][0]["status"], "Responded")
        self.assertEqual(task["ai_interactions"][0]["source_type"], "mock")
        self.assertEqual(task["ai_interactions"][0]["source_label"], "Mock AI（模拟）")

        interactions = self.get(f"/activities/{activity_id}/ai-interactions", self.student)
        self.assertEqual(interactions.status_code, 200)
        self.assertEqual(len(interactions.json()), 1)
        self.assertEqual(interactions.json()[0]["source_type"], "mock")

        variants = self.get(f"/activities/{activity_id}/variants", self.teacher)
        self.assertEqual(variants.status_code, 200)
        self.assertEqual(len(variants.json()), 1)
        self.assertEqual(variants.json()[0]["source_type"], "mock")
        self.assertEqual(len(variants.json()[0]["drafts"]), 2)

        bank_response = self.get(f"/courses/{course_id}/question-bank", self.teacher)
        self.assertEqual(bank_response.status_code, 200)
        bank = bank_response.json()
        self.assertEqual(len(bank), 1)
        self.assertEqual(bank[0]["question_id"], report["review"]["question_id"])
        self.assertEqual(bank[0]["version"], 2)
        self.assertEqual(bank[0]["review_status"], "Approved")
        self.assertTrue(bank[0]["publishable"])
        self.assertEqual(bank[0]["source_type"], "teacher_edited")
        self.assertIn("教师编辑", bank[0]["source_label"])
        question = self.get(
            f"/questions/{report['review']['question_id']}", self.teacher
        ).json()
        self.assertEqual(question["latest_version"], 2)
        self.assertEqual(question["versions"][0]["source_type"], "mock")
        self.assertEqual(question["versions"][1]["source_type"], "teacher_edited")
        self.assertEqual(question["publishable_version"]["version"], 2)

        download = self.client.get(
            f"/api/v1/exports/{report['export']['job_id']}/download",
            headers={"Authorization": "Bearer " + self.teacher},
        )
        self.assertEqual(download.status_code, 200)
        document = download.json()
        self.assertEqual(document["schema_version"], "1.0")
        self.assertEqual(document["job_id"], report["export"]["job_id"])
        self.assertEqual(document["lesson"]["id"], lesson_id)
        self.assertEqual(document["summary"], expected_export_summary)
        self.assertEqual(document["source_type"], "classflow_persisted")
        self.assertEqual(document["tasks"][0]["ai_config_versions"][0]["source_type"], "teacher")
        self.assertEqual(document["tasks"][0]["ai_interactions"][0]["source_type"], "mock")
        self.assertEqual(
            m.export_document_errors(
                document,
                expected_job_id=document["job_id"],
                expected_lesson_id=lesson_id,
                expected_schema_version="1.0",
            ),
            [],
        )

        repeated = self.initialize(self.teacher)
        self.assertEqual(repeated.status_code, 409)
        self.assertIn("empty test database", repeated.json()["detail"])
        self.assertIn("courses", repeated.json()["detail"])
        self.assertEqual(
            len(self.get(f"/lessons/{lesson_id}/process", self.teacher).json()["tasks"]), 1
        )

    def test_existing_data_is_never_deleted_and_blocks_initialization(self):
        created = self.post("/courses", {"name": "Existing real course"}, self.teacher)
        self.assertEqual(created.status_code, 201)
        existing_id = created.json()["id"]

        response = self.initialize(self.teacher)
        self.assertEqual(response.status_code, 409)
        detail = response.json()["detail"]
        self.assertIn("empty test database", detail)
        self.assertIn("courses", detail)

        courses = self.get("/courses", self.teacher)
        self.assertEqual(courses.status_code, 200)
        self.assertEqual([item["id"] for item in courses.json()], [existing_id])
        with m.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM export_jobs").fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 0)

    def test_failed_demo_removes_partial_rows_and_artifacts_then_retries(self):
        with patch.object(
            m, "download_export", side_effect=RuntimeError("simulated final verification crash")
        ):
            failed = self.initialize(self.teacher)
        self.assertEqual(failed.status_code, 503)
        self.assertIn("Demo initialization failed", failed.json()["detail"])
        self.assertIn("simulated final verification crash", failed.json()["detail"])
        self.assertEqual(m._occupied_demo_tables(), [])
        export_dir = Path(m.EXPORT_DIR)
        artifacts = [item for item in export_dir.rglob("*") if item.is_file()]
        self.assertEqual(artifacts, [])
        with m.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM users").fetchone()[0], 3)
            self.assertGreater(
                c.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0
            )

        retried = self.initialize(self.teacher)
        self.assertEqual(retried.status_code, 201, retried.text)
        self.assertEqual(retried.json()["status"], "Completed")
        self.assertEqual(retried.json()["export"]["status"], "Completed")
        self.assertTrue(list(export_dir.glob("*.json")))

    def test_standalone_script_uses_fresh_isolated_database_by_default(self):
        completed = self.run_script()
        self.assertEqual(completed.returncode, 0, completed.stderr or completed.stdout)
        report = json.loads(completed.stdout)
        self.assertEqual(report["status"], "Completed")
        self.assertTrue(report["completed_within_15_minutes"])
        self.assertEqual(report["verification"]["download_verified"], True)
        self.assertEqual(report["verification"]["export_schema_valid"], True)
        self.assertEqual(report["download_verification"]["http_status"], 200)
        self.assertEqual(report["download_verification"]["job_id"], report["export"]["job_id"])
        self.assertEqual(report["download_verification"]["schema_version"], "1.0")
        self.assertTrue(report["download_verification"]["schema_valid"])
        self.assertEqual(report["download_verification"]["summary"], report["export"]["summary"])
        self.assertEqual(report["source_type"], "synthetic_demo")
        self.assertFalse(report["storage"]["database_retained"])
        self.assertFalse(report["storage"]["export_artifacts_retained"])
        self.assertTrue(report["storage"]["temporary_workspace_removed"])
        self.assertFalse(Path(report["storage"]["database_path"]).exists())
        self.assertFalse(Path(report["storage"]["export_dir"]).exists())
        self.assertGreaterEqual(report["script_elapsed_seconds"], 0)

    def test_standalone_script_accepts_empty_persistent_db_and_writes_report(self):
        db_path = Path(self.temp.name) / "cli-demo.db"
        report_path = Path(self.temp.name) / "reports" / "demo-report.json"
        completed = self.run_script(
            "--db", str(db_path), "--report", str(report_path)
        )
        self.assertEqual(completed.returncode, 0, completed.stderr or completed.stdout)
        stdout_report = json.loads(completed.stdout)
        written_report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(stdout_report, written_report)
        self.assertEqual(written_report["status"], "Completed")
        self.assertTrue(written_report["verification"]["download_verified"])
        self.assertTrue(written_report["storage"]["database_retained"])
        self.assertTrue(written_report["storage"]["export_artifacts_retained"])
        self.assertFalse(written_report["storage"]["temporary_workspace_removed"])
        self.assertEqual(
            Path(written_report["storage"]["export_dir"]),
            db_path.parent / "classflow-demo-exports",
        )
        self.assertTrue(db_path.is_file())
        artifact = (
            Path(written_report["storage"]["export_dir"])
            / written_report["export"]["filename"]
        )
        self.assertTrue(artifact.is_file())
        exported = json.loads(artifact.read_text(encoding="utf-8"))
        self.assertEqual(exported["job_id"], written_report["export"]["job_id"])
        self.assertEqual(exported["summary"], written_report["export"]["summary"])

        repeated = self.run_script("--db", str(db_path))
        self.assertEqual(repeated.returncode, 1)
        failed_report = json.loads(repeated.stdout)
        self.assertEqual(failed_report["status"], "Failed")
        self.assertEqual(failed_report["http_status"], 409)
        self.assertIn("empty test database", failed_report["error"])
        self.assertTrue(db_path.is_file())

    def test_standalone_script_reports_environment_error_as_json(self):
        missing_parent = Path(self.temp.name) / "file-not-directory"
        missing_parent.write_text("this is a file", encoding="utf-8")
        db_path = missing_parent / "demo.db"
        completed = self.run_script("--db", str(db_path))
        self.assertEqual(completed.returncode, 1)
        report = json.loads(completed.stdout)
        self.assertEqual(report["status"], "Failed")
        self.assertIn("error", report)
        self.assertTrue(report["error"])


if __name__ == "__main__":
    unittest.main()
