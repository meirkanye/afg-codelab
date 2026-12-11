"""Run with python3 -m unittest -v from platform/. Uses a temporary database."""
import csv
import io
import re
import sqlite3
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from urllib.parse import urlencode

import app
import tutor
from content import TASKS
from engine import band, decide


class EngineTests(unittest.TestCase):
    def test_boundaries(self):
        for cut,level in [("0.40",2),("0.65",3),("0.85",4)]:
            self.assertEqual(band(Fraction(cut)),level)
            self.assertEqual(band(Fraction(cut)-Fraction(1,100000)),level-1)

    def test_learning_and_recovery(self):
        stage,streak = 1,0
        scores = []
        stages = []
        for r in [2]*8+[0]*10:
            stage,streak,_,_ = decide("afg",stage,streak,scores,r)
            scores.append(r)
            stages.append(stage)
        self.assertEqual(stages[:8],[1,1,1,2,2,3,3,4])
        self.assertEqual(stages[-1],1)
        self.assertTrue(all(abs(a-b)<=1 for a,b in zip(stages,stages[1:])))

    def test_confirmation(self):
        self.assertEqual(decide("afg",2,1,[0,0],0)[:2],(2,-1))
        self.assertEqual(decide("afg",2,1,[2,2],None)[:3],(2,0,None))
        self.assertEqual(decide("afg",4,0,[2,2],2)[:2],(4,0))
        self.assertEqual(decide("static",1,0,[2,2],2)[0],1)
        with self.assertRaises(ValueError):
            decide("afg",1,0,[],3)

    def test_authored_references(self):
        for task in TASKS:
            namespace = {}
            # Only the built-in teaching bank is executed here.
            exec(task.solution,namespace)
            for value,expected in task.cases:
                with self.subTest(task=task.title,value=value):
                    result = namespace["solve"](value)
                    self.assertEqual(type(result),type(expected))
                    self.assertEqual(result,expected)


class BrowserSession:
    def __init__(self):
        self.cookie = ""
        self.csrf = ""
        self.location = ""

    def get(self,path="/"):
        return self.request("GET",path,{})

    def post(self,action,**data):
        return self.request("POST","/",dict(action=action,csrf=self.csrf,**data))

    def request(self,method,path,data):
        encoded = urlencode(data).encode()
        env = {"REQUEST_METHOD":method,"PATH_INFO":path,"wsgi.input":io.BytesIO(encoded),
               "CONTENT_LENGTH":str(len(encoded)),"HTTP_COOKIE":self.cookie}
        response = {}
        def start(status,headers):
            response["code"] = int(status.split()[0])
            for key,val in headers:
                if key=="Set-Cookie":
                    self.cookie = val.split(";")[0]
                if key=="Location":
                    self.location = val
        body = b"".join(app.application(env,start)).decode("utf-8-sig")
        match = re.search(r'name="csrf" value="([^"]+)"',body)
        if match:
            self.csrf=match.group(1)
        return response["code"],body


class ClassroomTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        prior = app.DB
        self.addCleanup(setattr,app,"DB",prior)
        app.DB = Path(temp.name)/"pilot.db"
        self.conn = app.dbconnect()
        self.addCleanup(self.conn.close)
        self.conn.executescript(app.SCHEMA)
        self.conn.row_factory=sqlite3.Row
        self.teacher=self.login("ADMIN", app.setup_teacher(self.conn))
        self.assertIsNone(app.setup_teacher(self.conn))

    def login(self,pid,password):
        session=BrowserSession()
        self.assertEqual(session.post("login",username=pid,password=password)[0],303)
        self.assertEqual(session.get()[0],200)
        return session

    def student(self,pid,arm,research=True):
        with self.conn:
            token=app.enroll(self.conn,pid,arm,research)
        return self.login(pid,token)

    def test_old_account_and_credentials(self):
        with self.conn:
            app.enroll(self.conn, "OLD1", "static", False)
            self.conn.execute("UPDATE student SET token_hash=? WHERE pid='OLD1'", (app.digest("old-code"),))
        guest = BrowserSession()
        self.assertEqual(guest.post("login", username="OTHER", password="old-code")[0], 401)
        self.assertEqual(guest.post("login", username="OLD1", password="incorrect")[0], 401)
        self.assertEqual(guest.post("login", token="old-code")[0], 401)
        self.login("old1", "old-code")
        self.assertTrue(self.conn.execute("SELECT token_hash FROM student WHERE pid='OLD1'").fetchone()[0].startswith("pbkdf2$"))
        self.login("OLD1", "old-code")

    def test_hint_submission_receipt_and_enrollment(self):
        status, page = self.teacher.post("enroll", pid="new01", arm="static")
        self.assertEqual(status, 201)
        password = re.search(r'Пароль <code>([^<]+)', page)[1]
        client = self.login("NEW01", password)
        self.assertEqual(self.teacher.post("enroll", pid="NEW01", arm="static")[0], 400)
        self.assertEqual(client.post("enroll", pid="OTHER", arm="static")[0], 400)
        draft = dict(task=1, tries=0, code="pass", reflection="мысал")
        for n in range(1,4):
            self.assertEqual(client.post("hint", number=n, **draft)[0], 303)
            self.assertEqual(client.location, f"/lesson#hint-{n}")
            page = client.get("/lesson")[1]
            self.assertIn(f'id="hint-{n}"', page)
            self.assertIn('name="code" aria-describedby="code-error">pass', page)
        self.assertNotIn('value="hint"', page)
        self.assertEqual(client.post("submit", **draft)[0], 303)
        self.assertEqual(client.location, "/lesson#submission-state")
        self.assertIn("Решение отправлено", client.get("/lesson")[1])
        self.assertEqual(client.post("submit", **draft)[0], 400)
        self.assertIn("NEW01", self.teacher.get("/teacher/review")[1])

    def test_course(self):
        for pid,arm in (("P001","afg"),("P002","static")):
            client=self.student(pid,arm)
            self.assertEqual(client.get("/export")[0],403)
            for i,t in enumerate(TASKS,1):
                self.assertIn(t.title,client.get()[1])
                args=dict(task=i,tries=0)
                self.assertEqual(client.post("hint",number=1,**args)[0],303)
                self.assertEqual(client.post("hint",number=1,**args)[0],400)
                self.assertEqual(client.post("submit",code=t.solution,reflection="Тест өтті",**args)[0],303)
                review=dict(task=i,tries=1,pid=pid,verdict="accepted",feedback="Дұрыс")
                self.assertEqual(self.teacher.post("review",**review)[0],303)
                self.assertEqual(self.teacher.post("review",**review)[0],400)
                probe=dict(task=i,tries=1,a0=t.probe[0][1],a1=t.probe[1][1])
                self.assertEqual(client.post("probe",**probe)[0],303)
                self.assertEqual(client.post("probe",**probe)[0],400)
            self.assertIn("Курс аяқталды",client.get()[1])
        rows=list(csv.DictReader(io.StringIO(self.teacher.get("/records")[1])))
        self.assertEqual(len(rows),24)
        self.assertEqual([int(x["xp"]) for x in rows[:12]],[9]*4+[6]*2+[3]*2+[1]*4)
        self.assertEqual([int(x["xp"]) for x in rows[12:]],[9]*12)

    def test_retry_missing_privacy(self):
        client=self.student("P003","afg",False)
        args=dict(task=1,reflection="сынақ")
        self.assertEqual(client.post("submit",tries=0,code="def !",**args)[0],303)
        self.assertIn("Синтаксисті",client.get("/lesson")[1])
        self.assertEqual(client.post("submit",tries=1,code="pass",**args)[0],303)
        self.assertEqual(self.teacher.post("review",pid="P003",task=1,tries=2,verdict="retry",feedback="Түзет")[0],303)
        self.assertIn("Түзет",client.get("/lesson")[1])
        self.assertEqual(client.post("submit",tries=2,code="pass",**args)[0],303)
        self.assertEqual(self.teacher.post("review",pid="P003",task=1,tries=3,verdict="assisted",feedback="Талдадық")[0],303)
        self.assertEqual(self.teacher.post("missing",pid="P003",task=1,tries=3,why="technical")[0],303)
        self.assertNotIn("P003",self.teacher.get("/export")[1])
        self.assertNotIn("P003",self.teacher.get("/records")[1])
        row=self.conn.execute("SELECT * FROM work WHERE task=1").fetchone()
        self.assertEqual((row["score"],row["reason"],row["xp"]),(None,"missing",0))

    def enable_tutor(self, replies):
        calls = []
        def fake(system, messages):
            calls.append(messages)
            return next(replies)
        self.addCleanup(setattr, tutor, "call_model", tutor.call_model)
        tutor.call_model = fake
        prior = app.os.environ.get("ANTHROPIC_API_KEY")
        app.os.environ["ANTHROPIC_API_KEY"] = "test"
        self.addCleanup(lambda: app.os.environ.pop("ANTHROPIC_API_KEY") if prior is None else app.os.environ.update(ANTHROPIC_API_KEY=prior))
        return calls

    def test_tutor_hidden_without_key(self):
        app.os.environ.pop("ANTHROPIC_API_KEY", None)
        client = self.student("T000", "afg")
        self.assertNotIn("ИИ-тьютор", client.get("/lesson")[1])
        self.assertEqual(client.post("tutor", task=1, tries=0, question="?")[0], 400)

    def test_tutor_fades_and_stays_out_of_probe(self):
        calls = self.enable_tutor(iter(["Жауап A", "Жауап B", "Жауап C", "Жауап D", "Жауап E"]))
        client = self.student("T001", "afg")
        draft = dict(task=1, tries=0, code="def solve(n):\n    return n // 6", reflection="")
        self.assertEqual(client.post("tutor", question="", **draft)[0], 400)
        for n in range(1, 5):
            self.assertEqual(client.post("tutor", question=f"Неге қате {n}?", **draft)[0], 303)
            self.assertEqual(client.location, f"/lesson#tutor-{n}")
        page = client.get("/lesson")[1]
        self.assertIn("Жауап D", page)
        self.assertNotIn('value="tutor"', page)
        self.assertEqual(client.post("tutor", question="тағы?", **draft)[0], 400)
        self.assertIn("SUPPORT LEVEL 1", calls[0][-1]["content"])
        self.assertIn("return n // 6", calls[0][-1]["content"])
        self.assertEqual(len(calls[3]), 7)  # three earlier turns + the new question
        self.assertEqual(client.post("submit", code="pass", reflection="ok", task=1, tries=0)[0], 303)
        self.assertIn("ИИ-тьютором (4)", self.teacher.get("/teacher/review")[1])
        self.assertEqual(client.post("tutor", question="?", task=1, tries=1, code="pass", reflection="ok")[0], 400)
        self.teacher.post("review", pid="T001", task=1, tries=1, verdict="accepted", feedback="ok")
        probe_page = client.get("/lesson")[1]
        self.assertIn("Дербес тексеру", probe_page)
        self.assertNotIn("ИИ-тьютор", probe_page)
        self.assertEqual(client.post("tutor", question="?", task=1, tries=1)[0], 400)
        self.assertEqual(len(calls), 4)
        rows = list(csv.DictReader(io.StringIO(self.teacher.get("/tutor")[1])))
        self.assertEqual([r["n"] for r in rows], ["1", "2", "3", "4"])
        self.assertEqual(rows[0]["level"], "1")
        records = list(csv.DictReader(io.StringIO(self.teacher.get("/records")[1])))
        self.assertEqual(records[0]["tutor"], "4")
        kinds = [r["kind"] for r in csv.DictReader(io.StringIO(self.teacher.get("/export")[1]))]
        self.assertEqual(kinds.count("tutor"), 4)

    def test_tutor_limit_follows_level_and_failure(self):
        self.enable_tutor(iter([None, "Бір сұрақ?"]))
        client = self.student("T004", "afg")
        with self.conn:
            self.conn.execute("UPDATE work SET level=4 WHERE pid='T004'")
        self.assertIn("1 / 1", client.get("/lesson")[1])
        args = dict(task=1, tries=0, question="көмек")
        self.assertEqual(client.post("tutor", **args)[0], 400)  # model unavailable: nothing stored
        self.assertEqual(client.post("tutor", **args)[0], 303)
        self.assertEqual(client.post("tutor", **args)[0], 400)
        self.assertEqual([tutor.limit(k) for k in (1, 2, 3, 4)], [4, 3, 2, 1])


if __name__ == "__main__":
    unittest.main()

