import tempfile, unittest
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
    def get(self,url,token): return self.client.get("/api/v1"+url,headers={"Authorization":"Bearer "+token})
    def join(self): self.assertEqual(self.post(f"/courses/{self.course}/join",{},self.student).status_code,200)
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
    def test_progress_shows_counts_and_latest_record(self):
        self.join()
        self.post(f"/courses/{self.course}/join",{},self.outsider)
        # 尚无提交：已交 0，未交 2，无最新记录
        p0=self.get(f"/tasks/{self.task}/progress",self.teacher).json()
        self.assertEqual(p0["total"],2)
        self.assertEqual(p0["submitted"],0)
        self.assertEqual(p0["pending"],2)
        self.assertIsNone(p0["last_submitted_at"])
        self.assertEqual(p0["latest_submissions"],[])
        # 学生提交后：已交 1，未交 1，返回最新记录
        self.post(f"/tasks/{self.task}/submissions",{"answer":"a1","idempotency_key":"p1"},self.student)
        p1=self.get(f"/tasks/{self.task}/progress",self.teacher).json()
        self.assertEqual(p1["submitted"],1)
        self.assertEqual(p1["pending"],1)
        self.assertIsNotNone(p1["last_submitted_at"])
        self.assertEqual(len(p1["latest_submissions"]),1)
        self.assertEqual(p1["latest_submissions"][0]["student_id"], p1["latest_submissions"][0]["student_id"])
        self.assertEqual(p1["latest_submissions"][0]["attempt"],1)
        # 另一学生提交后，最新记录为 2 条
        self.post(f"/tasks/{self.task}/submissions",{"answer":"a2","idempotency_key":"p2"},self.outsider)
        p2=self.get(f"/tasks/{self.task}/progress",self.teacher).json()
        self.assertEqual(p2["submitted"],2)
        self.assertEqual(p2["pending"],0)
        self.assertEqual(len(p2["latest_submissions"]),2)
        # 学生访问监控 403
        self.assertEqual(self.get(f"/tasks/{self.task}/progress",self.student).status_code,403)
    def test_health_and_ui(self):
        self.assertEqual(self.client.get("/health").json()["status"],"ok")
        self.assertIn("ClassFlow",self.client.get("/").text)
if __name__=="__main__": unittest.main()
