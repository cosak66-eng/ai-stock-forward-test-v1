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
