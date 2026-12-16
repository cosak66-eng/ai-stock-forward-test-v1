import contextlib
import datetime as dt
import io
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

from evening_bridge import run, KST


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.env = dict(SESSION_DAY="2026-12-14", APPROVED_SHA="a"*40, BUDGET_SECONDS="2400", GRACE_SECONDS="120",
                        ACTIONS_TOKEN="mock", CLAIM_TOKEN="mock", GITHUB_RUN_ID="11",
                        GITHUB_REPOSITORY="cosak66-eng/ai-stock-forward-test-v2",
                        GITHUB_REF="refs/heads/main", GITHUB_SHA="a"*40, GITHUB_RUN_ATTEMPT="1",
                        GITHUB_EVENT_NAME="schedule", SCHEDULE="0 12 * * 1-5", CLOCK_ACTOR="clock",
                        GITHUB_ACTOR="clock", INPUT_DAY="2026-12-14", INPUT_SHA="a"*40)
        self.now = dt.datetime(2026,12,14,12,5,tzinfo=dt.timezone.utc)
        self.writes = {}
        self.calls = []
        self.ctx = threading.local()
        self.lock = threading.Lock()
        self.lost = False
        self.busy = False
        self.delay = False
        self.out = contextlib.redirect_stdout(io.StringIO())
        self.out.__enter__()
        self.addCleanup(self.out.__exit__, None,None,None)

    def api(self,method,path,token,data=None):
        with self.lock:
            if method=="GET":
                if "/actions/runs/" in path:
                    return 200,self.ctx.run
                if path.endswith("/branches/main"):
                    return 200, dict(name="main", commit=dict(sha="a"*40))
                if "/runs?" in path:
                    return 200, dict(total_count=int(self.busy),workflow_runs=[])
                if "/contents/" in path:
                    self.assertTrue(path.endswith("?ref=evening-execution-rights"))
                    if not path.split("?")[0].endswith(".json"):
                        return 200, [dict(name=k.split("/")[-2]) for k in self.writes if k.startswith(path.split("?")[0]+"/")]
                    return 200,self.writes[path.split("?")[0]]
                return 200,dict(state="active")
            if method=="PUT":
                self.assertEqual(data["branch"],"evening-execution-rights")
                self.assertIn("/contents/claims/",path)
                self.assertNotIn("sha",data)
                if path in self.writes:
                    raise RuntimeError("collision")
                self.writes[path]=data
                if self.delay:
                    self.now+=dt.timedelta(minutes=20)
                return 201,dict(commit=dict(sha="d"*40))
            self.assertEqual(method,"POST")
            self.calls.append((path,data))
            if self.lost:
                raise TimeoutError
            return 204,{}

    def go(self,phase="send",model="v2",**changes):
        env=dict(self.env,**changes)
        from evening_bridge import WORKFLOWS
        job="full_universe_v2.yml" if phase=="full" else WORKFLOWS[model]
        self.ctx.run=dict(created_at=env.get("RUN_CREATED","2026-12-14T12:01:00Z"),
                          id=int(env["GITHUB_RUN_ID"]),run_attempt=1,head_sha="a"*40,
                          head_branch="main",event=env["GITHUB_EVENT_NAME"],
                          path=".github/workflows/"+job)
        run(model,phase,env,self.api,lambda:self.now)

    def test_single_dispatch_after_racing_and_lost_response(self):
        self.lost=True
        def invoke(_):
            with self.assertRaises((RuntimeError,TimeoutError)):
                self.go()
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(invoke,range(24)))
        self.assertEqual(len(self.calls),1)
        self.assertEqual(self.calls[0][1]["inputs"]["trade_day"],"2026-12-14")

    def test_scheduler_and_rescue_race(self):
        self.go()
        def compete(i):
            try:
                self.go("start",GITHUB_EVENT_NAME=["schedule","workflow_dispatch"][i%2],
                        GITHUB_RUN_ID=str(i+1))
                return True
            except RuntimeError:
                return False
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(compete,range(24))),1)

    def test_current_run_blocks_send(self):
        self.busy=True
        with self.assertRaises(RuntimeError): self.go()
        self.assertFalse(self.writes)

    def test_claim_too_slow(self):
        self.delay=True
        with self.assertRaises(RuntimeError): self.go()
        self.assertFalse(self.calls)

    def test_clock_boundaries(self):
        for stamp in ("2026-12-14T20:59:59","2026-12-14T21:20:00","2026-12-14T22:00:00","2026-12-15T00:01:00","2026-12-15T21:01:00"):
            self.now=dt.datetime.fromisoformat(stamp).replace(tzinfo=KST)
            with self.assertRaises(RuntimeError): self.go()
        self.assertFalse(self.writes)

    def test_bad_session_budget_or_sha(self):
        for change in (dict(SESSION_DAY="2026-12-13"),dict(BUDGET_SECONDS="0"),
                       dict(APPROVED_SHA="b"*40),dict(SESSION_DAY="")):
            with self.assertRaises((ValueError,RuntimeError)): self.go(**change)
        self.assertFalse(self.writes)

    def test_bad_origin(self):
        for change in (dict(GITHUB_RUN_ATTEMPT="2"),dict(GITHUB_ACTOR="x"),dict(INPUT_DAY="2026-12-11"),
                       dict(INPUT_SHA="b"*40),dict(GITHUB_REF="refs/heads/dev")):
            with self.assertRaises(RuntimeError): self.go("start",GITHUB_EVENT_NAME="workflow_dispatch",**change)
        self.assertFalse(self.writes)

    def test_full_parent_and_replay(self):
        self.go("start")
        args=dict(GITHUB_EVENT_NAME="workflow_dispatch",GITHUB_ACTOR="github-actions[bot]",GITHUB_RUN_ID="22")
        with self.assertRaises(RuntimeError): self.go("full",PARENT_ID="12",**args)
        self.go("full",PARENT_ID="11",**args)
        with self.assertRaises(RuntimeError): self.go("full",PARENT_ID="11",**args)

    def test_native_first_blocks_rescue(self):
        self.go("start")
        with self.assertRaises(RuntimeError): self.go()
        self.assertFalse(self.calls)

    def test_grace(self):
        with self.assertRaises(RuntimeError): self.go(GRACE_SECONDS="301")
        self.assertFalse(self.writes)

    def test_rescue_to_full_then_delayed_native(self):
        self.go()
        self.assertEqual(self.calls[0][1]["ref"],"main")
        data=self.calls[0][1]["inputs"]
        self.go("start", GITHUB_EVENT_NAME="workflow_dispatch",
                INPUT_DAY=data["trade_day"],INPUT_SHA=data["code_sha"])
        self.go("full", GITHUB_EVENT_NAME="workflow_dispatch",
                GITHUB_ACTOR="github-actions[bot]",GITHUB_RUN_ID="22",PARENT_ID="11")
        with self.assertRaises(RuntimeError): self.go("start", GITHUB_RUN_ID="33")
        self.assertEqual(len(self.writes),3)

    def test_independent_models(self):
        for model in ("v1","v2"):
            self.go(model=model)
            self.go("start",model,GITHUB_REPOSITORY="cosak66-eng/ai-stock-forward-test-"+model)
        self.assertEqual(len(self.writes),4)
        self.assertEqual(len(self.calls),2)

    def test_pending_before_window_blocks_fallback(self):
        def api(method,path,*args):
            if "status=queued" in path:
                return 200, dict(total_count=1,workflow_runs=[{}])
            return self.api(method,path,*args)
        with self.assertRaises(RuntimeError):
            run("v2","send",self.env,api,lambda:self.now)
        self.assertFalse(self.calls)

    def test_terminal_pre_window_failure_does_not_consume_today(self):
        def api(method,path,*args):
            if "/runs?" in path and "status=" not in path and "T12:00:00Z" not in path:
                return 200, dict(total_count=1,workflow_runs=[{}])
            return self.api(method,path,*args)
        run("v2","send",self.env,api,lambda:self.now)
        self.assertEqual(len(self.calls),1)

    def test_stale_native_cannot_take_another_day(self):
        with self.assertRaises(RuntimeError):
            self.go("start",RUN_CREATED="2026-12-13T12:00:00Z")
        self.assertFalse(self.writes)

    def test_read_only_deployment_preflight(self):
        from evening_bridge import preflight, CLAIM_BRANCH
        from pathlib import Path
        import base64
        protected = True
        installed = True
        def get(method,path,token):
            self.assertEqual(method,"GET")
            if path.endswith("/branches/main"):
                return 200,dict(commit=dict(sha="a"*40))
            if path.endswith("/branches/"+CLAIM_BRANCH):
                return 200,dict(name=CLAIM_BRANCH,protected=protected)
            if "/actions/workflows/" in path:
                return 200,dict(state="active",path=".github/workflows/"+path.split("/")[-1])
            name=path.split("/contents/")[1].split("?")[0]
            if name in ("evening_bridge.py", "cloud_admission.py"):
                body=Path(__file__).with_name(name).read_bytes()
            else:
                phase="full" if name.endswith("/full_universe_v2.yml") else "start"
                body=("workflow_dispatch:\n  inputs:\n    trade_day:\n    code_sha:\nCLOCK_MODE: ${{ vars.EVENING_CLOCK_MODE }}\nrun: python3 -I cloud_admission.py "+("v2" if phase=="start" else "full")).encode() if installed else b"# missing"
            return 200,dict(path=name,encoding="base64",content=base64.b64encode(body).decode())
        self.assertEqual(preflight("v2",self.env,get)["write_permission"],"NOT_TESTED")
        installed=False
        with self.assertRaisesRegex(RuntimeError,"not installed"):
            preflight("v2",self.env,get)
        protected=False
        with self.assertRaisesRegex(RuntimeError,"unprotected"):
            preflight("v2",self.env,get)
