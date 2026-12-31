"""UC-24 / #90: teacher imports offline grades against a validated member/knowledge-point template."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import src.app as m


class OfflineGradeImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = m.DB
        m.DB = str(Path(self.temp.name) / "offline-grades.db")
        self.client = TestClient(m.app)
        self.client.__enter__()
        self.teacher = self.login("teacher", "teacher-demo")
        self.student = self.login("student", "student-demo")
        self.other = self.login("student2", "student2-demo")
        self.course = self.post("/courses", {"name": "Offline grades"}, self.teacher).json()["id"]
        self.post(f"/courses/{self.course}/join", {}, self.student)
        self.post(f"/courses/{self.course}/join", {}, self.other)
        first = self.post(
            f"/courses/{self.course}/knowledge-points", {"name": " 排序 "}, self.teacher
        )
        second = self.post(
            f"/courses/{self.course}/knowledge-points", {"name": "二分查找"}, self.teacher
        )
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(first.json()["name"], "排序")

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

    def payload(self, rows, version="offline-grades-v1"):
        return {"template_version": version, "rows": rows}

    def import_json(self, rows, token=None, version="offline-grades-v1"):
        return self.post(
            f"/courses/{self.course}/offline-grades/import",
            self.payload(rows, version),
            token or self.teacher,
        )

    def upload(self, filename, content, token=None):
        return self.client.post(
            f"/api/v1/courses/{self.course}/offline-grades/import-file",
            files={"file": (filename, content, "application/octet-stream")},
            headers=self.headers(token or self.teacher),
        )

    def counts(self):
        db = sqlite3.connect(m.DB)
        result = (
            db.execute("SELECT COUNT(*) FROM offline_grades").fetchone()[0],
            db.execute("SELECT COUNT(*) FROM offline_grade_imports").fetchone()[0],
            db.execute("SELECT COUNT(*) FROM submissions").fetchone()[0],
        )
        db.close()
        return result

    def test_valid_json_import_saves_member_kp_score_and_source_without_online_submission(self):
        response = self.import_json(
            [
                {"student_username": "student", "knowledge_point": "排序", "score": 85},
                {"student_username": "student2", "knowledge_point": "二分查找", "score": 92.5},
            ]
        )
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data["template_version"], "offline-grades-v1")
        self.assertEqual(data["imported_rows"], 2)
        self.assertEqual(data["course_id"], self.course)
        self.assertEqual(data["source_type"], "offline_import")
        self.assertEqual(data["source_label"], "线下作业成绩（教师导入）")
        self.assertTrue(data["imported_at"])
        self.assertIsNone(data["filename"])
        self.assertEqual(
            [(row["student_username"], row["knowledge_point"], row["score"]) for row in data["records"]],
            [("student", "排序", 85), ("student2", "二分查找", 92.5)],
        )
        for record in data["records"]:
            self.assertEqual(record["source_type"], "offline_import")
            self.assertEqual(record["source_label"], "线下作业成绩（教师导入）")
            self.assertEqual(record["knowledge_point_id"], 1 if record["knowledge_point"] == "排序" else 2)

        listed = self.get(f"/courses/{self.course}/offline-grades", self.teacher)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()), 2)
        self.assertEqual(listed.json()[1]["score"], 92.5)
        self.assertEqual(listed.json()[0]["imported_by"], 1)
        # Imported grades do not masquerade as online submissions or tasks.
        self.assertEqual(self.counts(), (2, 1, 0))
        self.assertEqual(self.get(f"/courses/{self.course}/tasks", self.teacher).json(), [])
        # Knowledge points are readable by course members, never by outsiders.
        self.assertEqual(
            [row["name"] for row in self.get(f"/courses/{self.course}/knowledge-points", self.student).json()],
            ["排序", "二分查找"],
        )

    def test_any_invalid_row_rejects_whole_batch_and_reports_rows(self):
        response = self.import_json(
            [
                {"student_username": "student", "knowledge_point": "排序", "score": 80},
                {"student_username": "not_enrolled", "knowledge_point": "排序", "score": 70},
                {"student_username": "student", "knowledge_point": "未登记知识点", "score": 60},
            ]
        )
        self.assertEqual(response.status_code, 422)
        detail = response.json()["detail"]
        self.assertIn("errors", detail)
        self.assertEqual([issue["row"] for issue in detail["errors"]], [2, 3])
        self.assertIn("enrolled student", detail["errors"][0]["message"])
        self.assertIn("knowledge_point", detail["errors"][1]["message"])
        self.assertEqual(self.counts(), (0, 0, 0))
        # After fixing the two bad rows, the same valid row succeeds.
        fixed = self.import_json(
            [{"student_username": "student", "knowledge_point": "排序", "score": 80}]
        )
        self.assertEqual(fixed.status_code, 201)
        self.assertEqual(self.counts(), (1, 1, 0))

    def test_json_import_validates_template_fields_ranges_and_roles(self):
        good = [{"student_username": "student", "knowledge_point": "排序", "score": 80}]
        self.assertEqual(self.import_json(good, version="offline-grades-v0").status_code, 422)
        self.assertEqual(self.import_json([], version="offline-grades-v1").status_code, 422)
        self.assertEqual(self.import_json(good, token=self.student).status_code, 403)
        bad = dict(good[0]); bad["extra_column"] = "unknown"
        self.assertEqual(self.import_json([bad]).status_code, 422)
        for field, value in (("score", -1), ("score", 101), ("score", "not-a-number"), ("knowledge_point", "  ")):
            invalid = dict(good[0]); invalid[field] = value
            self.assertEqual(self.import_json([invalid]).status_code, 422)
        self.assertEqual(self.import_json(good, token=self.other).status_code, 403)
        self.assertEqual(self.get(f"/courses/{self.course}/offline-grades", self.student).status_code, 403)
        self.assertEqual(self.counts(), (0, 0, 0))

        duplicate = self.post(
            f"/courses/{self.course}/knowledge-points", {"name": "排序"}, self.teacher
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(
            self.post(f"/courses/{self.course}/knowledge-points", {"name": "   "}, self.teacher).status_code,
            422,
        )
        self.assertEqual(
            self.post(f"/courses/{self.course}/knowledge-points", {"name": "x"}, self.student).status_code,
            403,
        )
        # Unrelated students cannot list the course's knowledge points.
        db = sqlite3.connect(m.DB)
        db.execute(
            "INSERT INTO users(name,salt,password,role) VALUES (?,?,?,?)",
            ("student3", "salt", m.password_hash("student3-demo", "salt"), "student"),
        )
        db.commit(); db.close()
        outsider = self.login("student3", "student3-demo")
        self.assertEqual(self.get(f"/courses/{self.course}/knowledge-points", outsider).status_code, 403)

    def test_csv_file_import_accepts_template_and_rejects_unknown_or_bad_rows_atomically(self):
        valid_csv = (
            "student_username,knowledge_point,score\n"
            "student,排序,88\n"
            "student2,二分查找,76.5\n"
        ).encode("utf-8")
        response = self.upload("grades.csv", valid_csv)
        self.assertEqual(response.status_code, 201, response.text)
        data = response.json()
        self.assertEqual(data["filename"], "grades.csv")
        self.assertEqual(data["imported_rows"], 2)
        self.assertEqual(self.counts(), (2, 1, 0))

        bad_csv = (
            "student_username,knowledge_point,score\n"
            "student,排序,99\n"
            "outsider,排序,70\n"
        ).encode("utf-8")
        rejected = self.upload("bad.csv", bad_csv)
        self.assertEqual(rejected.status_code, 422)
        self.assertEqual(rejected.json()["detail"]["errors"][0]["row"], 2)
        self.assertEqual(self.counts(), (2, 1, 0))

        wrong_header = b"student,knowledge_point,score\nstudent,\xe6\x8e\x92\xe5\xba\x8f,99\n"
        self.assertEqual(self.upload("wrong.csv", wrong_header).status_code, 422)
        bad_number = (
            "student_username,knowledge_point,score\n"
            "student,排序,not-a-score\n"
        ).encode("utf-8")
        rejected_number = self.upload("bad-number.csv", bad_number)
        self.assertEqual(rejected_number.status_code, 422)
        self.assertEqual(rejected_number.json()["detail"]["errors"][0]["row"], 1)
        self.assertEqual(self.upload("grades.txt", valid_csv).status_code, 415)
        self.assertEqual(self.upload("grades.csv", valid_csv, token=self.student).status_code, 403)
        self.assertEqual(self.counts(), (2, 1, 0))

    def test_json_file_upload_and_file_size_limit(self):
        import json
        payload = self.payload(
            [{"student_username": "student", "knowledge_point": "排序", "score": 77}]
        )
        response = self.upload(
            "grades.json", json.dumps(payload, ensure_ascii=False).encode("utf-8")
        )
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["filename"], "grades.json")
        self.assertEqual(response.json()["imported_rows"], 1)
        too_large = self.upload("huge.csv", b"x" * (m.OFFLINE_GRADE_MAX_FILE_BYTES + 1))
        self.assertEqual(too_large.status_code, 413)
        self.assertEqual(self.upload("broken.json", b"{not json").status_code, 422)
        self.assertEqual(self.upload("bad.json", b"[]").status_code, 422)
        self.assertEqual(self.counts(), (1, 1, 0))


if __name__ == "__main__":
    unittest.main()
