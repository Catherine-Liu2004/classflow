import sqlite3, tempfile, unittest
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
        self.task=self.post(f"/courses/{self.course}/tasks",{"title":"Try a sorting example"},self.teacher).json()["id"]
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
    def test_student_isolation(self):
        self.join(); self.post(f"/courses/{self.course}/join",{},self.outsider)
        path=f"/tasks/{self.task}/submissions"
        self.post(path,{"answer":"private","idempotency_key":"a"},self.student)
        self.assertEqual(self.get(path,self.outsider).json(),[])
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
if __name__=="__main__": unittest.main()
