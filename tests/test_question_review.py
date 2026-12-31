import secrets
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import src.app as m


class QuestionReviewTests(unittest.TestCase):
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
        token = "other-teacher-review-session"
        with m.db() as c:
            salt = secrets.token_hex(16)
            uid = c.execute(
                "INSERT INTO users(name,salt,password,role) VALUES (?,?,?,?)",
                ("teacher2", salt, m.password_hash("teacher2-demo", salt), "teacher"),
            ).lastrowid
            c.execute("INSERT INTO sessions(token,user_id) VALUES (?,?)", (token, uid))
        return token

    def make_draft(self, question_type="single_choice"):
        response = self.post(
            f"/activities/{self.task}/variants",
            {
                "knowledge_point": "快速排序",
                "level": "medium",
                "count": 1,
                "question_type": question_type,
                "request_id": f"gen-{question_type}",
            },
            self.teacher,
        )
        self.assertEqual(response.status_code, 201)
        return response.json()["drafts"][0]

    def edit(self, question_id, base_version, content, **overrides):
        payload = {"base_version": base_version, "content": content}
        payload.update(overrides)
        return self.post(f"/questions/{question_id}/versions", payload, self.teacher)

    def review(self, question_id, version, decision, comment="审阅意见"):
        return self.post(
            f"/questions/{question_id}/review",
            {"version": version, "decision": decision, "comment": comment},
            self.teacher,
        )

    def bank(self):
        response = self.get(f"/courses/{self.course}/question-bank", self.teacher)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_edit_creates_draft_and_only_approval_publishes(self):
        draft = self.make_draft()
        question_id = draft["question_id"]
        edited_content = dict(draft["content"])
        edited_content["stem"] = "教师修改后的题目：快速排序的最坏时间复杂度？"
        edited_content["answer"] = "B"

        first_edit = self.edit(
            question_id,
            1,
            edited_content,
            knowledge_point="  快速排序最坏情况  ",
            level="hard",
        )
        self.assertEqual(first_edit.status_code, 201)
        v2 = first_edit.json()
        self.assertEqual(v2["version"], 2)
        self.assertEqual(v2["parent_version_id"], draft["version_id"])
        self.assertEqual(v2["content"], edited_content)
        self.assertEqual(v2["knowledge_point"], "快速排序最坏情况")
        self.assertEqual(v2["level"], "hard")
        self.assertEqual(v2["review_status"], "Draft")
        self.assertFalse(v2["publishable"])
        self.assertEqual(v2["source_type"], "teacher_edited")
        self.assertIn("教师编辑", v2["source_label"])
        self.assertEqual(v2["generation_batch_id"], None)
        self.assertEqual(self.bank(), [])

        detail = self.get(f"/questions/{question_id}", self.teacher)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["latest_version"], 2)
        self.assertEqual([v["version"] for v in detail.json()["versions"]], [1, 2])
        self.assertIsNone(detail.json()["publishable_version"])
        latest_drafts = self.get(f"/courses/{self.course}/questions?review_status=Draft", self.teacher)
        self.assertEqual(len(latest_drafts.json()), 1)
        self.assertEqual(latest_drafts.json()[0]["version"], 2)

        approved = self.review(question_id, 2, "approve", "  可以发布  ")
        self.assertEqual(approved.status_code, 200)
        result = approved.json()
        self.assertEqual(result["decision"], "approve")
        self.assertEqual(result["reviewed_version"]["review_status"], "Approved")
        self.assertTrue(result["reviewed_version"]["publishable"])
        self.assertEqual(result["reviewed_version"]["review_comment"], "可以发布")
        self.assertIsNotNone(result["reviewed_version"]["reviewed_at"])
        self.assertEqual(result["publishable_version"]["version"], 2)
        bank = self.bank()
        self.assertEqual(len(bank), 1)
        self.assertEqual(bank[0]["question_id"], question_id)
        self.assertEqual(bank[0]["version"], 2)
        self.assertEqual(bank[0]["content"]["stem"], edited_content["stem"])

        third_content = dict(edited_content)
        third_content["stem"] = "再次修改：快速排序的平均时间复杂度？"
        v3 = self.edit(question_id, 2, third_content)
        self.assertEqual(v3.status_code, 201)
        self.assertEqual(v3.json()["version"], 3)
        self.assertEqual(v3.json()["parent_version_id"], v2["version_id"])
        self.assertEqual(len(self.bank()), 1)
        self.assertEqual(self.bank()[0]["version"], 2)

        third_approval = self.review(question_id, 3, "approve")
        self.assertEqual(third_approval.status_code, 200)
        self.assertEqual(third_approval.json()["publishable_version"]["version"], 3)
        detail = self.get(f"/questions/{question_id}", self.teacher).json()
        statuses = {v["version"]: (v["review_status"], v["publishable"]) for v in detail["versions"]}
        self.assertEqual(statuses[1], ("Draft", False))
        self.assertEqual(statuses[2], ("Superseded", False))
        self.assertEqual(statuses[3], ("Approved", True))
        bank = self.bank()
        self.assertEqual([item["version"] for item in bank], [3])

    def test_reject_stays_out_of_bank_and_stale_or_repeated_review_conflicts(self):
        draft = self.make_draft()
        question_id = draft["question_id"]
        rejected = self.review(question_id, 1, "reject", "与知识点不匹配")
        self.assertEqual(rejected.status_code, 200)
        self.assertEqual(rejected.json()["reviewed_version"]["review_status"], "Rejected")
        self.assertFalse(rejected.json()["reviewed_version"]["publishable"])
        self.assertIsNone(rejected.json()["publishable_version"])
        self.assertEqual(self.bank(), [])

        repeated_approve = self.review(question_id, 1, "approve")
        self.assertEqual(repeated_approve.status_code, 409)
        repeated_reject = self.review(question_id, 1, "reject")
        self.assertEqual(repeated_reject.status_code, 409)
        self.assertEqual(self.get(f"/courses/{self.course}/questions?review_status=Rejected", self.teacher).json()[0]["version"], 1)

        edited_content = dict(draft["content"])
        edited_content["stem"] = "拒绝后重新编辑的草稿"
        edited = self.edit(question_id, 1, edited_content)
        self.assertEqual(edited.status_code, 201)
        self.assertEqual(edited.json()["version"], 2)
        stale_review = self.review(question_id, 1, "approve")
        self.assertEqual(stale_review.status_code, 409)
        self.assertIn("latest version is 2", stale_review.json()["detail"])
        stale_edit = self.edit(question_id, 1, edited_content)
        self.assertEqual(stale_edit.status_code, 409)
        self.assertIn("latest version is 2", stale_edit.json()["detail"])

        approved = self.review(question_id, 2, "approve")
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(self.bank()[0]["version"], 2)
        repeated = self.review(question_id, 2, "approve")
        self.assertEqual(repeated.status_code, 409)
        self.assertEqual(self.bank()[0]["version"], 2)

    def test_validates_content_metadata_and_short_answer(self):
        draft = self.make_draft()
        question_id = draft["question_id"]
        content = dict(draft["content"])
        invalid_cases = [
            {**content, "stem": "   "},
            {**content, "options": ["A only"]},
            {**content, "options": ["A", ""]},
            {**content, "answer": "F"},
            {**content, "answer": "AB"},
        ]
        for invalid in invalid_cases:
            response = self.edit(question_id, 1, invalid)
            self.assertEqual(response.status_code, 422, invalid)
        self.assertEqual(self.edit(question_id, 1, content, level="impossible").status_code, 422)
        detail = self.get(f"/questions/{question_id}", self.teacher).json()
        self.assertEqual(detail["latest_version"], 1)

        short = self.make_draft("short_answer")
        short_question = short["question_id"]
        missing_answer = self.edit(short_question, 1, {"stem": "简述快速排序思想"})
        self.assertEqual(missing_answer.status_code, 422)
        short_content = dict(short["content"])
        short_content["stem"] = "  请简述快速排序的分区思想。  "
        short_content["reference_answer"] = "选择基准并将数组划分为两部分。"
        edited = self.edit(
            short_question, 1, short_content, question_type="short_answer"
        )
        self.assertEqual(edited.status_code, 201)
        self.assertEqual(edited.json()["question_type"], "short_answer")
        self.assertEqual(edited.json()["content"]["stem"], short_content["stem"].strip())
        self.assertEqual(self.review(short_question, 2, "approve").status_code, 200)
        bank = self.bank()
        self.assertEqual(len(bank), 1)
        self.assertEqual(bank[0]["question_id"], short_question)

    def test_permissions_and_missing_targets(self):
        draft = self.make_draft()
        question_id = draft["question_id"]
        content = dict(draft["content"])
        other_teacher = self.make_other_teacher()
        student_get = self.get(f"/questions/{question_id}", self.student)
        self.assertEqual(student_get.status_code, 403)
        student_edit = self.post(
            f"/questions/{question_id}/versions", {"base_version": 1, "content": content}, self.student
        )
        self.assertEqual(student_edit.status_code, 403)
        student_review = self.post(
            f"/questions/{question_id}/review", {"version": 1, "decision": "approve"}, self.student
        )
        self.assertEqual(student_review.status_code, 403)
        foreign_get = self.get(f"/questions/{question_id}", other_teacher)
        self.assertEqual(foreign_get.status_code, 403)
        foreign_edit = self.post(
            f"/questions/{question_id}/versions", {"base_version": 1, "content": content}, other_teacher
        )
        self.assertEqual(foreign_edit.status_code, 403)
        foreign_review = self.post(
            f"/questions/{question_id}/review", {"version": 1, "decision": "approve"}, other_teacher
        )
        self.assertEqual(foreign_review.status_code, 403)
        foreign_list = self.get(f"/courses/{self.course}/questions", other_teacher)
        self.assertEqual(foreign_list.status_code, 403)
        student_list = self.get(f"/courses/{self.course}/questions", self.student)
        self.assertEqual(student_list.status_code, 403)
        self.assertEqual(self.get(f"/courses/{self.course}/questions?review_status=Unknown", self.teacher).status_code, 422)
        self.assertEqual(self.get("/questions/99999", self.teacher).status_code, 404)
        self.assertEqual(self.edit(99999, 1, content).status_code, 404)
        self.assertEqual(self.review(99999, 1, "approve").status_code, 404)
        self.assertEqual(self.review(question_id, 99, "approve").status_code, 404)
        self.assertEqual(self.bank(), [])
        self.assertEqual(self.get(f"/questions/{question_id}", self.teacher).json()["latest_version"], 1)


if __name__ == "__main__":
    unittest.main()
