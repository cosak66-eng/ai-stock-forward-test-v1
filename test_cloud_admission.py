import base64, datetime as dt, threading, unittest
from concurrent.futures import ThreadPoolExecutor
from cloud_admission import KST, WORK, admit


class Admission(unittest.TestCase):
    def setUp(self):
        self.now=dt.datetime(2026,12,15,21,8,tzinfo=KST)
        self.files={}
        self.lock=threading.Lock()
        self.calls=[]
        self.lose=False
        self.busy=False
        self.created=self.now
        self.sha="a"*40

    def api(self,method,path,body=None):
        key=path.split("?")[0]
        if method=="PUT":
            with self.lock:
                if key in self.files: raise RuntimeError("conflict")
                self.files[key]=body
                if self.lose: raise TimeoutError()
                return {"commit":{"sha":"b"*40}}
        if "/branches/" in path: return {"commit":{"sha":self.sha}}
        if "/contents/" in path: return self.files[key]
        if "per_page" in path:
            return dict(total_count=2 if self.busy else 1,workflow_runs=[{"id":2}])
        n=int(path.split("/")[-1])
        role="full" if n==3 else ("v1" if "-v1/" in path else "v2")
        return dict(id=n,head_sha=self.sha,head_branch="main",run_attempt=1,
                    status="in_progress",path=".github/workflows/"+WORK[role],
                    event="workflow_dispatch" if n==3 else "schedule",
                    created_at=self.created.astimezone(dt.timezone.utc).isoformat())

    def go(self,role,n,**extra):
        env=dict(GITHUB_SHA=self.sha,GITHUB_RUN_ID=str(n),GITHUB_RUN_ATTEMPT="1",
                 GITHUB_EVENT_NAME="workflow_dispatch" if n==3 else "schedule",
                 GITHUB_REPOSITORY="cosak66-eng/ai-stock-forward-test-"+("v1" if role=="v1" else "v2"),
                 GITHUB_ACTOR="github-actions[bot]",GITHUB_REF="refs/heads/main",
                 PARENT_ID="1",SLOT=("7" if n==2 else "0")+" 12 * * 1-5")
        env.update(extra)
        try:
            day=admit(role,env,"a"*40,self.api,lambda:self.now)
        except (KeyError, RuntimeError, TimeoutError):
            return False
        self.calls.append((role,day))
        return True

    def test_race_and_restart(self):
        for role in ["v1","v2"]:
            with ThreadPoolExecutor(8) as ex:
                self.assertEqual(sum(ex.map(lambda i:self.go(role,i),[1,2]*8)),1)
            self.assertEqual(self.calls[-1],(role,"2026-12-15"))
            self.assertFalse(self.go(role,2))

    def test_lost_reply_consumes_day(self):
        self.lose=True
        self.assertFalse(self.go("v1",2))
        self.lose=False
        self.assertFalse(self.go("v1",1))
        self.assertFalse(self.calls)

    def test_parent_and_repeat(self):
        self.assertFalse(self.go("full",3))
        self.assertTrue(self.go("v2",1))
        self.assertFalse(self.go("full",3,PARENT_ID="2"))
        self.assertTrue(self.go("full",3))
        self.assertFalse(self.go("full",3))

    def test_windows(self):
        base=self.now
        for h,m in [(20,59),(21,20),(22,0),(0,1)]:
            self.now=self.created=base.replace(hour=h,minute=m)
            self.assertFalse(self.go("v2",1))
        self.now=base
        self.created=base-dt.timedelta(days=1)
        self.assertFalse(self.go("v1",1))
        self.created=base.replace(minute=6)
        self.assertFalse(self.go("v1",2))
        self.assertFalse(self.files)

    def test_busy_and_stale(self):
        self.busy=True
        self.assertFalse(self.go("v2",2))
        self.assertFalse(self.go("v2",1,GITHUB_RUN_ATTEMPT="2"))
        self.assertFalse(self.go("v2",1,GITHUB_SHA="b"*40))
        self.assertFalse(self.go("v2",1,GITHUB_REF="refs/heads/other"))
        self.assertFalse(self.files)
        self.busy=False
        self.assertTrue(self.go("v2",2))
        self.assertTrue(self.go("full",3,PARENT_ID="2"))

class ExternalClock(unittest.TestCase):
    def setUp(self):
        self.mock = Admission()
        self.mock.setUp()
        original = self.mock.api
        def api(method, path, body=None):
            row = original(method, path, body)
            if path.endswith('/actions/runs/2'):
                row.update(event="workflow_dispatch", actor={"login":"clock"})
            return row
        self.mock.api = api
        self.env = dict(CLOCK_MODE="external", CLOCK_ACTOR="clock",
                        SESSION_DAY="2026-12-15", APPROVED_SHA=self.mock.sha,
                        BUDGET_SECONDS="2400")
        self.inputs = dict(GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_ACTOR="clock",
                           INPUT_DAY=self.env["SESSION_DAY"], INPUT_SHA=self.mock.sha)
    def send(self, model):
        import json
        key = f"cosak66-eng/ai-stock-forward-test-{model}/contents/claims/{model}/2026-12-15/send.json"
        self.mock.api("PUT", key, dict(content=base64.b64encode(json.dumps(dict(
            owner="trusted-clock", trade_day="2026-12-15", code_sha=self.mock.sha)).encode())))
    def start(self, model, **changes):
        return self.mock.go(model, 2, **{**self.env, **self.inputs, **changes})
    def test_sender_required(self):
        self.assertFalse(self.start("v1"))
        self.send("v1")
        for change in [dict(CLOCK_MODE=""), dict(INPUT_DAY="2026-12-14"),
                       dict(INPUT_SHA="b"*40), dict(GITHUB_ACTOR="unknown"),
                       dict(SESSION_DAY=""), dict(BUDGET_SECONDS="3100"),
                       dict(GITHUB_RUN_ATTEMPT="2")]:
            self.assertFalse(self.start("v1", **change))
        self.assertTrue(self.start("v1"))
        self.assertFalse(self.mock.go("v1",1))
    def test_full_parent(self):
        self.send("v2")
        self.assertTrue(self.start("v2"))
        self.assertFalse(self.mock.go("full",3,PARENT_ID="1",**self.env))
        self.assertTrue(self.mock.go("full",3,PARENT_ID="2",**self.env))
        self.assertFalse(self.mock.go("full",3,PARENT_ID="2",**self.env))
    def test_race(self):
        for model in ("v1","v2"):
            self.send(model)
            with ThreadPoolExecutor(8) as pool:
                ok=list(pool.map(lambda n:self.start(model) if n else self.mock.go(model,1),[0,1]*6))
            self.assertEqual(sum(ok),1)
    def test_window_and_lost_response(self):
        self.send("v1")
        original=self.mock.now
        for minute in (6,20):
            self.mock.created=self.mock.now=original.replace(minute=minute)
            self.assertFalse(self.start("v1"))
        self.mock.created=self.mock.now=original
        self.mock.lose=True
        self.assertFalse(self.start("v1"))
        self.mock.lose=False
        self.assertFalse(self.start("v1"))
        self.assertFalse(self.mock.go("v1",1))

    def test_real_sender_to_cloud_receiver(self):
        from evening_bridge import run
        sent = []
        def transport(method, path, token, data=None):
            if method == "PUT":
                return 201, self.mock.api(method, path, data)
            if method == "POST":
                sent.append(data["inputs"])
                return 204, {}
            if "/contents/" in path:
                return 200, [{"name":k.split("/")[-2]} for k in self.mock.files
                             if k.startswith(path.split("?")[0] + "/")]
            if "/runs?" in path:
                return 200, dict(total_count=0,workflow_runs=[])
            return 200, dict(name="main",commit=dict(sha=self.mock.sha),state="active")
        config = dict(self.env, ACTIONS_TOKEN="fixture", CLAIM_TOKEN="fixture", GRACE_SECONDS="420")
        for model in ("v1", "v2"):
            run(model, "send", config, transport, lambda:self.mock.now)
            payload=sent[-1]
            self.assertTrue(self.start(model, INPUT_DAY=payload["trade_day"], INPUT_SHA=payload["code_sha"]))
            with self.assertRaises(RuntimeError):
                run(model, "send", config, transport, lambda:self.mock.now)
        self.assertEqual(len(sent),2)
        self.assertTrue(self.mock.go("full",3,PARENT_ID="2",**self.env))

class Wake(unittest.TestCase):
    def setUp(self):
        self.f = Admission()
        self.f.setUp()
        original = self.f.api
        self.actor = 338721708
        def api(method, path, body=None):
            if "per_page" in path and not self.f.busy:
                return dict(total_count=0, workflow_runs=[])
            row = original(method,path,body)
            if path.endswith("/runs/4"):
                row.update(event="push",head_branch="evening-wake/2026-12-15",
                           actor=dict(login="cosak66-eng",id=self.actor))
            return row
        self.f.api = api

    def wake(self,role="v2",**extra):
        env = dict(GITHUB_EVENT_NAME="push",GITHUB_ACTOR="cosak66-eng",
                   GITHUB_REF="refs/heads/evening-wake/2026-12-15",WAKE_CREATED="true")
        return self.f.go(role,4,**(env|extra))

    def test_handoff(self):
        self.assertTrue(self.wake("v1"))
        self.assertTrue(self.wake())
        self.assertFalse(self.f.go("full",3))
        self.assertTrue(self.f.go("full",3,PARENT_ID="4"))
        self.assertFalse(self.f.go("full",3,PARENT_ID="4"))

    def test_race(self):
        with ThreadPoolExecutor(8) as ex:
            results=list(ex.map(lambda i:self.wake() if i%2 else self.f.go("v2",1),range(16)))
        self.assertEqual(sum(results),1)

    def test_closed(self):
        for args in [dict(WAKE_CREATED="false"),dict(GITHUB_ACTOR="other"),
                     dict(GITHUB_REF="refs/heads/evening-wake/2026-12-14"),dict(GITHUB_RUN_ATTEMPT="2")]:
            self.assertFalse(self.wake(**args))
        self.actor=99
        self.assertFalse(self.wake())
        self.actor=338721708
        self.f.busy=True
        self.assertFalse(self.wake())
        self.assertFalse(self.f.files)

    def test_time(self):
        for m in (6,12,15):
            self.f.now=self.f.created=self.f.now.replace(minute=m)
            self.assertFalse(self.wake())
        self.assertFalse(self.f.files)

    def test_unknown_reply(self):
        self.f.lose=True
        self.assertFalse(self.wake())
        self.f.lose=False
        self.assertFalse(self.f.go("v2",1))
        self.assertFalse(self.wake())
