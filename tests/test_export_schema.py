import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import src.app as m


class ExportSchemaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_export_dir = m.EXPORT_DIR
        m.DB = str(Path(self.temp.name) / "test.db")
        m.EXPORT_DIR = str(Path(self.temp.name) / "exports")
        self.client = TestClient(m.app)
        self.client.__enter__()
        self.teacher = self.login("teacher", "teacher-demo")
        self.student = self.login("student", "student-demo")
        self.course = self.post("/courses", {"name": "Schema Course"}, self.teacher).json()["id"]
        self.assertEqual(self.post(f"/courses/{self.course}/join", {}, self.student).status_code, 200)
        self.lesson = self.post(
            f"/courses/{self.course}/lessons", {"title": "Schema Lesson"}, self.teacher
        ).json()
        self.task = self.post(
            f"/lessons/{self.lesson['id']}/activities", {"title": "Schema Task"}, self.teacher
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

    def create_export(self):
        self.assertEqual(
            self.put(
                f"/activities/{self.task['id']}/ai-config",
                {"enabled": True, "prompt": "校验规则", "scoring_rule": "按步骤给分"},
                self.teacher,
            ).status_code,
            200,
        )
        self.assertEqual(
            self.post(
                f"/tasks/{self.task['id']}/submissions",
                {"answer": "先来先服务", "idempotency_key": "schema-1"},
                self.student,
            ).status_code,
            200,
        )
        self.assertEqual(
            self.post(
                f"/activities/{self.task['id']}/hints",
                {"prompt": "如何调度？", "request_id": "schema-hint-1"},
                self.student,
            ).status_code,
            200,
        )
        response = self.post(f"/lessons/{self.lesson['id']}/exports", {}, self.teacher)
        self.assertEqual(response.status_code, 202)
        job = response.json()
        downloaded = self.get(f"/exports/{job['job_id']}/download", self.teacher)
        self.assertEqual(downloaded.status_code, 200)
        return job, downloaded

    def test_schema_endpoint_describes_versioned_source_contract(self):
        response = self.get("/exports/schema", self.teacher)
        self.assertEqual(response.status_code, 200)
        schema = response.json()
        self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertEqual(schema["schema_version"], "1.0")
        self.assertEqual(schema["type"], "object")
        self.assertEqual(
            set(schema["required"]),
            {
                "schema_version",
                "job_id",
                "generated_at",
                "source_type",
                "source_label",
                "lesson",
                "course",
                "members",
                "tasks",
                "summary",
            },
        )
        properties = schema["properties"]
        self.assertEqual(properties["schema_version"]["enum"], ["1.0"])
        self.assertEqual(properties["source_type"]["enum"], ["classflow_persisted"])
        self.assertTrue({"source_type", "source_label"} <= set(properties["lesson"]["required"]))
        self.assertTrue({"source_type", "source_label"} <= set(properties["course"]["required"]))
        task_schema = properties["tasks"]["items"]
        for key in ("submissions", "ai_interactions", "ai_config_versions", "source_type", "source_label"):
            self.assertIn(key, task_schema["required"])
        for key in ("submissions", "ai_interactions", "ai_config_versions"):
            item_required = set(task_schema["properties"][key]["items"]["required"])
            self.assertTrue({"source_type", "source_label"} <= item_required)
        self.assertEqual(
            set(properties["summary"]["required"]),
            {
                "member_count",
                "task_count",
                "submission_count",
                "ai_interaction_count",
                "ai_config_version_count",
            },
        )
        self.assertEqual(self.get("/exports/schema", self.student).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/exports/schema").status_code, 401)
        self.assertEqual(self.get("/exports/99999", self.teacher).status_code, 404)

    def test_generated_export_passes_schema_and_structural_mutations_fail(self):
        job, downloaded = self.create_export()
        document = downloaded.json()
        expected = {
            "expected_job_id": job["job_id"],
            "expected_lesson_id": self.lesson["id"],
            "expected_schema_version": "1.0",
        }
        self.assertEqual(m.export_document_errors(document, **expected), [])
        self.assertIs(m.validate_export_document(document, **expected), document)
        self.assertEqual(document["schema_version"], "1.0")
        self.assertEqual(document["source_type"], "classflow_persisted")
        self.assertTrue(document["source_label"])
        self.assertTrue(document["lesson"]["source_type"])
        self.assertTrue(document["lesson"]["source_label"])
        self.assertTrue(document["course"]["source_label"])
        self.assertTrue(document["tasks"][0]["submissions"][0]["source_label"])
        self.assertTrue(document["tasks"][0]["ai_interactions"][0]["source_label"])
        self.assertTrue(document["tasks"][0]["ai_config_versions"][0]["source_label"])

        def without(path):
            changed = copy.deepcopy(document)
            node = changed
            for key in path[:-1]:
                node = node[key]
            del node[path[-1]]
            return changed

        mutations = [
            without(["source_type"]),
            without(["lesson", "source_label"]),
            without(["course", "source_type"]),
            without(["tasks", 0, "source_label"]),
            without(["tasks", 0, "submissions", 0, "source_type"]),
            without(["tasks", 0, "ai_config_versions", 0, "source_label"]),
            without(["summary", "ai_config_version_count"]),
        ]
        changed = copy.deepcopy(document)
        changed["source_label"] = ""
        mutations.append(changed)
        changed = copy.deepcopy(document)
        changed["schema_version"] = "2.0"
        mutations.append(changed)
        changed = copy.deepcopy(document)
        changed["generated_at"] = "not-a-timestamp"
        mutations.append(changed)
        changed = copy.deepcopy(document)
        changed["tasks"] = {}
        mutations.append(changed)
        changed = copy.deepcopy(document)
        changed["unexpected"] = True
        mutations.append(changed)
        changed = copy.deepcopy(document)
        changed["job_id"] += 1
        mutations.append(changed)
        changed = copy.deepcopy(document)
        changed["lesson"]["id"] += 1
        mutations.append(changed)
        for index, changed in enumerate(mutations):
            with self.subTest(index=index):
                self.assertTrue(m.export_document_errors(changed, **expected))
                with self.assertRaises(ValueError):
                    m.validate_export_document(changed, **expected)

    def test_invalid_document_is_never_written_or_marked_completed(self):
        invalid = {"schema_version": "1.0", "job_id": 1}
        with self.assertRaises(ValueError):
            m.write_export_file("invalid.json", invalid)
        export_dir = Path(m.EXPORT_DIR)
        self.assertEqual(list(export_dir.glob("*")) if export_dir.exists() else [], [])

        with patch.object(m, "build_export_document", return_value=invalid):
            response = self.post(f"/lessons/{self.lesson['id']}/exports", {}, self.teacher)
        self.assertEqual(response.status_code, 503)
        with m.db() as c:
            row = c.execute("SELECT * FROM export_jobs ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(row["status"], "Failed")
        self.assertIsNone(row["filename"])
        self.assertIn("schema validation failed", row["error_message"])
        self.assertEqual(list(export_dir.glob("*")) if export_dir.exists() else [], [])

        retry = self.post(f"/lessons/{self.lesson['id']}/exports", {}, self.teacher)
        self.assertEqual(retry.status_code, 202)
        self.assertEqual(retry.json()["status"], "Completed")

    def test_download_revalidates_stored_document_against_full_schema(self):
        job, downloaded = self.create_export()
        document = downloaded.json()
        artifact = Path(m.EXPORT_DIR) / job["filename"]
        for key in ("tasks", "source_label", "course"):
            tampered = copy.deepcopy(document)
            tampered.pop(key)
            artifact.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
            response = self.get(f"/exports/{job['job_id']}/download", self.teacher)
            self.assertEqual(response.status_code, 409)
            self.assertNotIn("tasks", response.json())
        tampered = copy.deepcopy(document)
        del tampered["tasks"][0]["submissions"][0]["source_label"]
        artifact.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(self.get(f"/exports/{job['job_id']}/download", self.teacher).status_code, 409)


if __name__ == "__main__":
    unittest.main()
