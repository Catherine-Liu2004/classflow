import hashlib, secrets, sqlite3, tempfile, unittest
from pathlib import Path
from fastapi.testclient import TestClient
import src.app as m

class SliceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        m.DB=str(Path(self.temp.name)/"test.db")
        self.client=TestClient(m.app); self.client.__enter__()
        self.teacher=self.login("teacher","teacher-demo")
        self.student=self.login("student","student-demo")
        self.outsider=self.login("student2","student2-demo")
        self.course=self.post("/courses",{"name":"Algorithms"},self.teacher).json()["id"]
        self.task=self.post(f"/courses/{self.course}/tasks",{"title":"Try a sorting example","deadline":"2026-12-31T23:59"},self.teacher).json()["id"]
    def tearDown(self):
        self.client.__exit__(None,None,None); self.temp.cleanup()
    def login(self,u,p):
        r=self.client.post("/api/v1/login",json={"username":u,"password":p}); self.assertEqual(r.status_code,200)
        return r.json()["token"]
    def post(self,url,data,token): return self.client.post("/api/v1"+url,json=data,headers={"Authorization":"Bearer "+token})
    def put(self,url,data,token): return self.client.put("/api/v1"+url,json=data,headers={"Authorization":"Bearer "+token})
    def get(self,url,token): return self.client.get("/api/v1"+url,headers={"Authorization":"Bearer "+token})
    def join(self): self.assertEqual(self.post(f"/courses/{self.course}/join",{},self.student).status_code,200)
    def student_id(self,name="student"):
        with m.db() as c: return c.execute("SELECT id FROM users WHERE name=?",(name,)).fetchone()["id"]
    def test_login_invalid(self): self.assertEqual(self.client.post("/api/v1/login",json={"username":"teacher","password":"bad"}).status_code,401)
    def test_course_visibility_and_roles(self):
        self.assertEqual(self.get(f"/courses/{self.course}/tasks",self.student).status_code,403)
        self.join(); self.join()
        self.assertEqual(len(self.get(f"/courses/{self.course}/tasks",self.student).json()),1)
        self.assertEqual(self.post("/courses",{"name":"bad"},self.student).status_code,403)
        self.assertEqual(self.get(f"/tasks/{self.task}/submissions",self.outsider).status_code,403)
    def test_submissions_idempotency_and_history(self):
        self.join(); path=f"/tasks/{self.task}/submissions"
        one=self.post(path,{"answer":"first","idempotency_key":"k1"},self.student).json()
        again=self.post(path,{"answer":"first","idempotency_key":"k1"},self.student).json()
        self.assertEqual(one["id"],again["id"]); self.assertTrue(again["replayed"])
        self.assertEqual(self.post(path,{"answer":"other","idempotency_key":"k1"},self.student).status_code,409)
        two=self.post(path,{"answer":"second","idempotency_key":"k2"},self.student).json()
        self.assertEqual(two["attempt"],2)
        self.assertEqual(len(self.get(path,self.student).json()),2)
        self.assertEqual(len(self.get(path,self.teacher).json()),2)
        self.assertEqual(self.get(f"/tasks/{self.task}/progress",self.teacher).json()["submitted"],1)
        self.assertEqual(self.get(f"/tasks/{self.task}/progress",self.student).status_code,403)
    def test_submission_receipt_has_owner_and_server_timestamp(self):
        self.join()
        path = f"/tasks/{self.task}/submissions"
        c = sqlite3.connect(m.DB)
        student_id = c.execute("SELECT id FROM users WHERE name='student'").fetchone()[0]
        c.close()
        # Client-supplied owner fields are ignored; owner is derived from the session.
        resp = self.post(
            path,
            {"answer": "my answer", "idempotency_key": "receipt-1", "student_id": 999},
            self.student,
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["student_id"], student_id)
        self.assertEqual(data["attempt"], 1)
        self.assertFalse(data["replayed"])
        self.assertRegex(data["submitted_at"], r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}")

        replay = self.post(path, {"answer": "my answer", "idempotency_key": "receipt-1"}, self.student)
        self.assertEqual(replay.status_code, 200)
        rdata = replay.json()
        self.assertTrue(rdata["replayed"])
        self.assertEqual(rdata["id"], data["id"])
        self.assertEqual(rdata["student_id"], data["student_id"])
        self.assertEqual(rdata["submitted_at"], data["submitted_at"])

        history = self.get(path, self.student).json()
        self.assertEqual(len(history), 1)
        self.assertNotIn("student_id", history[0])
        self.assertEqual(history[0]["submitted_at"], data["submitted_at"])
        self.assertEqual(self.get(path, self.outsider).status_code, 403)
    def test_student_isolation(self):
        self.join(); self.post(f"/courses/{self.course}/join",{},self.outsider)
        path=f"/tasks/{self.task}/submissions"
        self.post(path,{"answer":"private","idempotency_key":"a"},self.student)
        self.assertEqual(self.get(path,self.outsider).json(),[])
    def test_student_pending_tasks_only_authorized_courses(self):
        # Before joining, neither the per-course list nor the cross-course list leaks tasks.
        self.assertEqual(self.get(f"/courses/{self.course}/tasks", self.student).status_code, 403)
        self.assertEqual(self.get("/student/tasks", self.student).json(), [])
        self.join()
        # A second course owned by the same teacher is not visible before enrollment.
        other_course = self.post("/courses", {"name": "Databases"}, self.teacher).json()["id"]
        other_task = self.post(
            f"/courses/{other_course}/tasks",
            {"title": "Indexes", "deadline": "2027-01-01T08:00:00Z"},
            self.teacher,
        ).json()["id"]
        rows = self.get("/student/tasks", self.student).json()
        self.assertEqual([row["task_id"] for row in rows], [self.task])
        row = rows[0]
        self.assertEqual(row["title"], "Try a sorting example")
        self.assertEqual(row["status"], "Published")
        self.assertEqual(row["course_id"], self.course)
        self.assertEqual(row["course_name"], "Algorithms")
        self.assertEqual(row["deadline"], "2026-12-31T23:59")
        self.assertIsNotNone(row["lesson_id"])
        self.assertEqual(row["lesson_title"], "默认课时")
        # Joining the second course reveals only that course's published task as well.
        self.assertEqual(self.post(f"/courses/{other_course}/join", {}, self.student).status_code, 200)
        self.assertEqual(
            [item["task_id"] for item in self.get("/student/tasks", self.student).json()],
            [self.task, other_task],
        )
        # Another student without enrollments gets an empty list, and teachers cannot use this endpoint.
        self.assertEqual(self.get("/student/tasks", self.outsider).json(), [])
        self.assertEqual(self.get("/student/tasks", self.teacher).status_code, 403)
        # A task that is not Published (inserted directly for this negative case) stays hidden.
        c = sqlite3.connect(m.DB)
        c.execute("INSERT INTO tasks(course_id,title,status,lesson_id) VALUES (?,?,?,?)", (self.course, "Hidden draft", "Draft", row["lesson_id"]))
        c.commit(); c.close()
        self.assertEqual([item["task_id"] for item in self.get("/student/tasks", self.student).json()], [self.task, other_task])
    def test_publish_task_with_lesson_and_deadline_visible_to_enrolled_student(self):
        # 未加入课程：看不到任务
        self.assertEqual(self.get(f"/courses/{self.course}/tasks", self.student).status_code, 403)
        # 非教师不能发布
        self.assertEqual(
            self.post(f"/courses/{self.course}/tasks", {"title": "x", "deadline": "2026-12-31"}, self.student).status_code,
            403,
        )
        # 空标题非法
        self.assertEqual(
            self.post(f"/courses/{self.course}/tasks", {"title": "", "deadline": "2026-12-31"}, self.teacher).status_code,
            422,
        )
        # 教师可先创建课时，再在课时内带期限发布
        lesson_resp = self.post(
            f"/courses/{self.course}/lessons", {"title": "排序与查找"}, self.teacher
        )
        self.assertEqual(lesson_resp.status_code, 201)
        lesson_id = lesson_resp.json()["id"]
        resp = self.post(
            f"/courses/{self.course}/tasks",
            {"title": "作业一", "deadline": "2026-12-31T23:59", "lesson_id": lesson_id},
            self.teacher,
        )
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertEqual(data["status"], "Published")
        self.assertEqual(data["deadline"], "2026-12-31T23:59")
        self.assertEqual(data["lesson_id"], lesson_id)
        # 加入后学生可见且含期限、课时
        self.join()
        tasks = self.get(f"/courses/{self.course}/tasks", self.student).json()
        self.assertEqual(len(tasks), 2)
        titles = {t["title"]: t for t in tasks}
        self.assertIn("作业一", titles)
        self.assertEqual(titles["作业一"]["deadline"], "2026-12-31T23:59")
        self.assertEqual(titles["作业一"]["lesson_id"], lesson_id)
        self.assertEqual(titles["作业一"]["status"], "Published")
        lessons = self.get(f"/courses/{self.course}/lessons", self.student).json()
        self.assertEqual(
            {item["id"] for item in lessons},
            {lesson_id, titles["Try a sorting example"]["lesson_id"]},
        )
        self.assertIn("task_count", lessons[0])
    def test_publish_rejects_bad_deadline_and_foreign_lesson(self):
        self.assertEqual(
            self.post(
                f"/courses/{self.course}/tasks",
                {"title": "坏期限", "deadline": "not-a-date"},
                self.teacher,
            ).status_code,
            422,
        )
        other_course = self.post("/courses", {"name": "Other"}, self.teacher).json()["id"]
        other_lesson = self.post(f"/courses/{other_course}/lessons", {"title": "Other lesson"}, self.teacher).json()["id"]
        self.assertEqual(
            self.post(
                f"/courses/{self.course}/tasks",
                {"title": "错课时", "lesson_id": other_lesson},
                self.teacher,
            ).status_code,
            422,
        )
        self.assertEqual(self.post(f"/courses/{self.course}/lessons", {"title": "   "}, self.teacher).status_code, 422)
        self.assertEqual(self.post(f"/courses/{self.course}/lessons", {"title": "x"}, self.student).status_code, 403)
    def test_ai_hint_disabled_by_default(self):
        self.join()
        r=self.post(f"/activities/{self.task}/hints",{"prompt":"help","request_id":"r1"},self.student)
        self.assertEqual(r.status_code,403)
        rows=self.get(f"/activities/{self.task}/ai-interactions",self.teacher).json()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["status"],"Rejected")
        self.assertIsNone(rows[0]["response"])

    def test_ai_hint_enabled_returns_marked_response_and_logs(self):
        self.join()
        cfg=self.put(f"/activities/{self.task}/ai-config",{"enabled":True,"prompt":"hint only"},self.teacher)
        self.assertEqual(cfg.status_code,200)
        self.assertTrue(cfg.json()["enabled"])
        r=self.post(f"/activities/{self.task}/hints",{"prompt":"help me","request_id":"r2"},self.student)
        self.assertEqual(r.status_code,200)
        data=r.json()
        self.assertEqual(data["status"],"Responded")
        self.assertEqual(data["source_type"],"mock")
        self.assertTrue(data["ai_generated"])
        self.assertIn("[AI-MOCK]", data["response"])
        rows=self.get(f"/activities/{self.task}/ai-interactions",self.student).json()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["status"],"Responded")
        self.assertEqual(rows[0]["source_type"],"mock")
        teacher_rows=self.get(f"/activities/{self.task}/ai-interactions",self.teacher).json()
        self.assertEqual(len(teacher_rows),1)
        self.assertIn("student_id", teacher_rows[0])

    def test_ai_config_requires_teacher(self):
        self.join()
        r=self.put(f"/activities/{self.task}/ai-config",{"enabled":True,"prompt":"x"},self.student)
        self.assertEqual(r.status_code,403)
    def test_teacher_views_student_ai_interactions_with_times_and_source(self):
        self.join()
        self.assertEqual(self.put(f"/activities/{self.task}/ai-config",{"enabled":True,"prompt":"hint only"},self.teacher).status_code,200)
        r=self.post(f"/activities/{self.task}/hints",{"prompt":"help me","request_id":"r1"},self.student)
        self.assertEqual(r.status_code,200)
        all_rows=self.get(f"/activities/{self.task}/ai-interactions",self.teacher).json()
        self.assertEqual(len(all_rows),1)
        sid=all_rows[0]["student_id"]
        rows=self.get(f"/activities/{self.task}/ai-interactions?student_id={sid}",self.teacher).json()
        self.assertEqual(len(rows),1)
        row=rows[0]
        self.assertEqual(row["student_id"],sid)
        self.assertEqual(row["prompt"],"help me")
        self.assertIn("[AI-MOCK]",row["response"])
        self.assertEqual(row["status"],"Responded")
        self.assertEqual(row["source_type"],"mock")
        self.assertEqual(row["source_label"],"Mock AI（模拟）")
        self.assertTrue(row["asked_at"])
        self.assertTrue(row["replied_at"])
    def test_ai_interaction_filter_permissions(self):
        self.join()
        self.assertEqual(self.post(f"/courses/{self.course}/join",{},self.outsider).status_code,200)
        self.put(f"/activities/{self.task}/ai-config",{"enabled":True,"prompt":"hint only"},self.teacher)
        self.post(f"/activities/{self.task}/hints",{"prompt":"first","request_id":"r1"},self.student)
        self.post(f"/activities/{self.task}/hints",{"prompt":"second","request_id":"r2"},self.outsider)
        all_rows=self.get(f"/activities/{self.task}/ai-interactions",self.teacher).json()
        self.assertEqual(len(all_rows),2)
        ids={row["prompt"]:row["student_id"] for row in all_rows}
        self.assertEqual([r["prompt"] for r in self.get(f"/activities/{self.task}/ai-interactions?student_id={ids['second']}",self.teacher).json()],["second"])
        self.assertEqual(self.get(f"/activities/{self.task}/ai-interactions?student_id={ids['second']}",self.student).status_code,403)
        self.assertEqual(self.get(f"/activities/{self.task}/ai-interactions?student_id={ids['first']}",self.outsider).status_code,403)
        self.assertEqual(self.get(f"/activities/{self.task}/ai-interactions?student_id={ids['first']}",self.student).status_code,200)
        other_course=self.post("/courses",{"name":"Other"},self.teacher).json()["id"]
        other_task=self.post(f"/courses/{other_course}/tasks",{"title":"Other task"},self.teacher).json()["id"]
        self.assertEqual(self.get(f"/activities/{other_task}/ai-interactions?student_id={ids['first']}",self.teacher).status_code,403)
        self.assertEqual(self.get(f"/activities/{self.task}/ai-interactions?student_id=999999",self.teacher).status_code,404)
    def test_ai_interaction_filter_empty_and_rejected_history(self):
        self.join()
        sid=self.student_id("student")
        self.assertEqual(self.get(f"/activities/{self.task}/ai-interactions?student_id={sid}",self.teacher).json(),[])
        r=self.post(f"/activities/{self.task}/hints",{"prompt":"help","request_id":"r1"},self.student)
        self.assertEqual(r.status_code,403)
        rows=self.get(f"/activities/{self.task}/ai-interactions?student_id={sid}",self.teacher).json()
        self.assertEqual(len(rows),1)
        row=rows[0]
        self.assertEqual(row["status"],"Rejected")
        self.assertIsNone(row["response"])
        self.assertIsNone(row["replied_at"])
        self.assertTrue(row["asked_at"])
        self.assertEqual(row["source_label"],"Mock AI（模拟）")
    def test_old_ai_interactions_schema_is_migrated(self):
        old_db=str(Path(self.temp.name)/"old.db")
        original=m.DB
        try:
            old=sqlite3.connect(old_db)
            try:
                old.executescript("""
                    CREATE TABLE ai_interactions(id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL, student_id INTEGER NOT NULL, prompt TEXT NOT NULL, response TEXT, status TEXT NOT NULL, source_type TEXT NOT NULL DEFAULT 'mock', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                    INSERT INTO ai_interactions(id,task_id,student_id,prompt,response,status,source_type,created_at) VALUES (1,1,1,'old','old reply','Responded','mock','2026-12-24 10:00:00');
                """)
                old.commit()
            finally:
                old.close()
            m.DB=old_db
            m.initialize()
            with m.db() as c:
                columns={row["name"] for row in c.execute("PRAGMA table_info(ai_interactions)")}
                self.assertTrue({"asked_at","replied_at"} <= columns)
                row=c.execute("SELECT asked_at,replied_at,created_at FROM ai_interactions WHERE id=1").fetchone()
                self.assertEqual(row["asked_at"],row["created_at"])
                self.assertEqual(row["replied_at"],row["created_at"])
        finally:
            m.DB=original
    def test_health_and_ui(self):
        self.assertEqual(self.client.get("/health").json()["status"],"ok")
        self.assertIn("ClassFlow",self.client.get("/").text)
    def test_history_is_time_ordered_and_student_scoped(self):
        self.join()
        self.post(f"/courses/{self.course}/join", {}, self.outsider)
        path = f"/tasks/{self.task}/submissions"
        one = self.post(path, {"answer": "first", "idempotency_key": "h1"}, self.student).json()
        two = self.post(path, {"answer": "second", "idempotency_key": "h2"}, self.student)
        other = self.post(path, {"answer": "private other", "idempotency_key": "other"}, self.outsider)
        self.assertEqual(two.status_code, 200)
        self.assertEqual(other.status_code, 200)
        # Make the later-numbered record older; ordering must follow submitted_at.
        c = sqlite3.connect(m.DB)
        c.execute("UPDATE submissions SET submitted_at=? WHERE id=?", ("2026-01-01 00:00:02", one["id"]))
        c.execute("UPDATE submissions SET submitted_at=? WHERE id=?", ("2026-01-01 00:00:01", two.json()["id"]))
        c.commit(); c.close()
        rows = self.get(path, self.student).json()
        self.assertEqual([row["answer"] for row in rows], ["second", "first"])
        self.assertEqual([row["attempt"] for row in rows], [2, 1])
        for row in rows:
            self.assertNotIn("student_id", row)
            self.assertTrue(row["submitted_at"])
        teacher_rows = self.get(path, self.teacher).json()
        self.assertEqual(len(teacher_rows), 3)
        self.assertIn("student_id", teacher_rows[0])
        self.assertIn("private other", [row["answer"] for row in teacher_rows])
        self.assertEqual(self.get(path, self.outsider).json()[0]["answer"], "private other")


class MigrationTests(unittest.TestCase):
    def test_initialize_upgrades_first_slice_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_db = m.DB
            try:
                m.DB = str(Path(tmp) / "legacy.db")
                # First-slice schema (before deadline/lesson support), with one task.
                c = sqlite3.connect(m.DB)
                c.executescript(
                    """
                    CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, salt TEXT NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL);
                    CREATE TABLE sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id));
                    CREATE TABLE courses(id INTEGER PRIMARY KEY, name TEXT NOT NULL, teacher_id INTEGER NOT NULL REFERENCES users(id));
                    CREATE TABLE enrollments(course_id INTEGER REFERENCES courses(id), student_id INTEGER REFERENCES users(id), PRIMARY KEY(course_id,student_id));
                    CREATE TABLE tasks(id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id), title TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Published');
                    CREATE TABLE submissions(id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id), student_id INTEGER NOT NULL REFERENCES users(id), answer TEXT NOT NULL, idem TEXT NOT NULL, attempt INTEGER NOT NULL, submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(task_id,student_id,idem), UNIQUE(task_id,student_id,attempt));
                    """
                )
                salt = "legacy-salt"
                digest = hashlib.pbkdf2_hmac("sha256", b"teacher-demo", salt.encode(), 120000).hex()
                c.execute("INSERT INTO users(name,salt,password,role) VALUES (?,?,?,?)", ("teacher", salt, digest, "teacher"))
                c.execute("INSERT INTO courses(name,teacher_id) VALUES (?,?)", ("Legacy", 1))
                c.execute("INSERT INTO tasks(course_id,title) VALUES (?,?)", (1, "Old task"))
                c.commit(); c.close()
                m.initialize()
                c = sqlite3.connect(m.DB); c.row_factory = sqlite3.Row
                columns = {row["name"] for row in c.execute("PRAGMA table_info(tasks)")}
                self.assertTrue({"deadline", "lesson_id"} <= columns)
                task = c.execute("SELECT * FROM tasks WHERE id=1").fetchone()
                self.assertIsNone(task["deadline"])
                self.assertIsNotNone(task["lesson_id"])
                lesson = c.execute("SELECT * FROM lessons WHERE id=?", (task["lesson_id"],)).fetchone()
                self.assertEqual(lesson["title"], "默认课时")
                c.close()
            finally:
                m.DB = old_db

if __name__=="__main__": unittest.main()
