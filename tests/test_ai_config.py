import secrets
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import src.app as m


class AIConfigTests(unittest.TestCase):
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

    def put(self, url, data, token):
        return self.client.put(
            "/api/v1" + url, json=data, headers={"Authorization": "Bearer " + token}
        )

    def get(self, url, token):
        return self.client.get(
            "/api/v1" + url, headers={"Authorization": "Bearer " + token}
        )

    def make_other_teacher(self):
        token = "other-teacher-session"
        with m.db() as c:
            salt = secrets.token_hex(16)
            uid = c.execute(
                "INSERT INTO users(name,salt,password,role) VALUES (?,?,?,?)",
                ("teacher2", salt, m.password_hash("teacher2-demo", salt), "teacher"),
            ).lastrowid
            c.execute("INSERT INTO sessions(token,user_id) VALUES (?,?)", (token, uid))
        return token

    def test_default_and_versioned_config_history_and_permissions(self):
        path = f"/activities/{self.task}/ai-config"
        versions_path = path + "/versions"
        default = self.get(path, self.teacher)
        self.assertEqual(default.status_code, 200)
        self.assertEqual(default.json()["version"], 0)
        self.assertFalse(default.json()["enabled"])
        self.assertEqual(default.json()["prompt"], "")
        self.assertEqual(default.json()["scoring_rule"], "")
        self.assertEqual(self.get(versions_path, self.teacher).json(), [])

        first = self.put(
            path,
            {"enabled": True, "prompt": "  只给思路提示  ", "scoring_rule": " 步骤完整 +2 分 ", "expected_version": 0},
            self.teacher,
        )
        self.assertEqual(first.status_code, 200)
        body = first.json()
        self.assertEqual(body["version"], 1)
        self.assertTrue(body["enabled"])
        self.assertEqual(body["prompt"], "只给思路提示")
        self.assertEqual(body["scoring_rule"], "步骤完整 +2 分")
        self.assertEqual(body["task_id"], self.task)
        self.assertEqual(body["activity_id"], self.task)
        self.assertEqual(body["source_type"], "teacher")

        current = self.get(path, self.teacher).json()
        self.assertEqual(current["version"], 1)
        self.assertEqual(current["scoring_rule"], "步骤完整 +2 分")

        stale = self.put(
            path,
            {"enabled": False, "prompt": "stale", "expected_version": 0},
            self.teacher,
        )
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(self.get(path, self.teacher).json()["version"], 1)

        second = self.put(
            path,
            {"enabled": False, "prompt": "新版提示", "scoring_rule": "", "expected_version": 1},
            self.teacher,
        )
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["version"], 2)
        self.assertFalse(second.json()["enabled"])

        history = self.get(versions_path, self.teacher).json()
        self.assertEqual([item["version"] for item in history], [2, 1])
        self.assertEqual([item["enabled"] for item in history], [False, True])
        self.assertEqual(history[0]["prompt"], "新版提示")
        self.assertEqual(history[1]["prompt"], "只给思路提示")
        self.assertEqual(history[1]["scoring_rule"], "步骤完整 +2 分")

        self.assertEqual(self.get(path, self.student).status_code, 403)
        self.assertEqual(self.get(versions_path, self.student).status_code, 403)
        self.assertEqual(
            self.put(path, {"enabled": True, "prompt": "student edit"}, self.student).status_code,
            403,
        )
        other_teacher = self.make_other_teacher()
        self.assertEqual(self.get(path, other_teacher).status_code, 403)
        self.assertEqual(self.get(versions_path, other_teacher).status_code, 403)
        self.assertEqual(
            self.put(path, {"enabled": False, "prompt": "other"}, other_teacher).status_code,
            403,
        )
        self.assertEqual(self.get(path, self.teacher).json()["version"], 2)

    def test_invalid_rules_and_stale_version_are_rejected_without_side_effects(self):
        path = f"/activities/{self.task}/ai-config"
        versions_path = path + "/versions"

        blank = self.put(
            path, {"enabled": True, "prompt": "   ", "scoring_rule": "  "}, self.teacher
        )
        self.assertEqual(blank.status_code, 422)
        missing = self.put(path, {"enabled": True}, self.teacher)
        self.assertEqual(missing.status_code, 422)
        too_long = self.put(
            path, {"enabled": True, "prompt": "x" * 2001}, self.teacher
        )
        self.assertEqual(too_long.status_code, 422)
        self.assertEqual(self.get(versions_path, self.teacher).json(), [])
        self.assertEqual(self.get(path, self.teacher).json()["version"], 0)

        disabled = self.put(
            path, {"enabled": False, "prompt": "", "scoring_rule": ""}, self.teacher
        )
        self.assertEqual(disabled.status_code, 200)
        self.assertEqual(disabled.json()["version"], 1)

        scoring_only = self.put(
            path, {"enabled": True, "scoring_rule": "按步骤给分", "expected_version": 1}, self.teacher
        )
        self.assertEqual(scoring_only.status_code, 200)
        self.assertEqual(scoring_only.json()["version"], 2)
        current = self.get(path, self.teacher).json()
        self.assertTrue(current["enabled"])
        self.assertEqual(current["prompt"], "")
        self.assertEqual(current["scoring_rule"], "按步骤给分")

        conflict = self.put(
            path, {"enabled": False, "prompt": "old", "expected_version": 1}, self.teacher
        )
        self.assertEqual(conflict.status_code, 409)
        history = self.get(versions_path, self.teacher).json()
        self.assertEqual([item["version"] for item in history], [2, 1])
        self.assertEqual(self.get(path, self.teacher).json()["version"], 2)

    def test_hints_use_effective_config_version_and_keep_immutable_history(self):
        config_path = f"/activities/{self.task}/ai-config"
        hint_path = f"/activities/{self.task}/hints"
        ledger_path = f"/activities/{self.task}/ai-interactions"

        denied = self.post(hint_path, {"prompt": "怎么开始", "request_id": "r1"}, self.student)
        self.assertEqual(denied.status_code, 403)
        rows = self.get(ledger_path, self.teacher).json()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "Rejected")
        self.assertIsNone(rows[0]["ai_config_version"])
        self.assertEqual(rows[0]["source_label"], "Mock AI（模拟）")

        self.assertEqual(
            self.put(
                config_path, {"enabled": False, "prompt": "v1 rule", "scoring_rule": "s1"}, self.teacher
            ).json()["version"],
            1,
        )
        denied = self.post(hint_path, {"prompt": "还是不行", "request_id": "r2"}, self.student)
        self.assertEqual(denied.status_code, 403)
        rows = self.get(ledger_path, self.teacher).json()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[-1]["status"], "Rejected")
        self.assertEqual(rows[-1]["ai_config_version"], 1)

        self.assertEqual(
            self.put(
                config_path, {"enabled": True, "prompt": "v2 rule", "scoring_rule": "s2"}, self.teacher
            ).json()["version"],
            2,
        )
        answered = self.post(hint_path, {"prompt": "怎么开始", "request_id": "r3"}, self.student)
        self.assertEqual(answered.status_code, 200)
        payload = answered.json()
        self.assertEqual(payload["status"], "Responded")
        self.assertEqual(payload["ai_config_version"], 2)
        self.assertIn("[AI-MOCK]", payload["response"])
        self.assertIn("v2 rule", payload["response"])
        rows = self.get(ledger_path, self.teacher).json()
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[-1]["status"], "Responded")
        self.assertEqual(rows[-1]["ai_config_version"], 2)
        self.assertTrue(rows[-1]["asked_at"])
        self.assertTrue(rows[-1]["replied_at"])

        self.assertEqual(
            self.put(
                config_path, {"enabled": False, "prompt": "v3 rule", "scoring_rule": ""}, self.teacher
            ).json()["version"],
            3,
        )
        denied = self.post(hint_path, {"prompt": "再看一次", "request_id": "r4"}, self.student)
        self.assertEqual(denied.status_code, 403)
        rows = self.get(ledger_path, self.teacher).json()
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[-1]["status"], "Rejected")
        self.assertEqual(rows[-1]["ai_config_version"], 3)
        # Historical records retain the effective version that was used at the time.
        self.assertEqual(rows[2]["status"], "Responded")
        self.assertEqual(rows[2]["ai_config_version"], 2)
        self.assertEqual(rows[2]["response"], payload["response"])

    def test_legacy_ai_config_is_migrated_as_version_one(self):
        old_db = str(Path(self.temp.name) / "legacy.db")
        original = m.DB
        try:
            old = sqlite3.connect(old_db)
            try:
                old.executescript(
                    """
                    CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, salt TEXT NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL);
                    CREATE TABLE sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id));
                    CREATE TABLE courses(id INTEGER PRIMARY KEY, name TEXT NOT NULL, teacher_id INTEGER NOT NULL REFERENCES users(id));
                    CREATE TABLE enrollments(course_id INTEGER REFERENCES courses(id), student_id INTEGER REFERENCES users(id), PRIMARY KEY(course_id,student_id));
                    CREATE TABLE tasks(id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id), title TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Published');
                    CREATE TABLE ai_configs(task_id INTEGER PRIMARY KEY REFERENCES tasks(id), enabled INTEGER NOT NULL DEFAULT 0, prompt TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                    CREATE TABLE ai_interactions(id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL, student_id INTEGER NOT NULL, prompt TEXT NOT NULL, response TEXT, status TEXT NOT NULL, source_type TEXT NOT NULL DEFAULT 'mock', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                    INSERT INTO users(id,name,salt,password,role) VALUES (1,'legacy_teacher','s','p','teacher');
                    INSERT INTO courses(id,name,teacher_id) VALUES (1,'Legacy course',1);
                    INSERT INTO tasks(id,course_id,title,status) VALUES (1,1,'Legacy task','Published');
                    INSERT INTO ai_configs(task_id,enabled,prompt,updated_at) VALUES (1,1,'legacy prompt','2026-01-01 08:00:00');
                    """
                )
                old.commit()
            finally:
                old.close()
            m.DB = old_db
            m.initialize()
            m.initialize()
            with m.db() as c:
                columns = {row["name"] for row in c.execute("PRAGMA table_info(ai_configs)")}
                self.assertTrue({"scoring_rule", "version", "updated_by"} <= columns)
                interaction_columns = {
                    row["name"] for row in c.execute("PRAGMA table_info(ai_interactions)")
                }
                self.assertIn("ai_config_version", interaction_columns)
                config = c.execute("SELECT * FROM ai_configs WHERE task_id=1").fetchone()
                self.assertEqual(config["version"], 1)
                self.assertEqual(config["prompt"], "legacy prompt")
                self.assertEqual(config["scoring_rule"], "")
                versions = [
                    dict(row)
                    for row in c.execute(
                        "SELECT * FROM ai_config_versions WHERE task_id=1 ORDER BY version"
                    )
                ]
                self.assertEqual(len(versions), 1)
                self.assertEqual(versions[0]["version"], 1)
                self.assertEqual(versions[0]["enabled"], 1)
                self.assertEqual(versions[0]["prompt"], "legacy prompt")
                self.assertEqual(versions[0]["updated_at"], "2026-01-01 08:00:00")
        finally:
            m.DB = original


if __name__ == "__main__":
    unittest.main()
