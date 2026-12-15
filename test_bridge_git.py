"""Offline only. Git object storage + ref CAS; GitHub delivery is simulated."""
import base64
import datetime as dt
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from evening_bridge import run, WORKFLOWS, CLAIM_BRANCH, KST

REF = "refs/heads/" + CLAIM_BRANCH
DAY = "2026-12-15"


def git(root, *args, stdin=None):
    return subprocess.run(["git","-c","user.name=fixture","-c","user.email=test@example.invalid",*args],
                          cwd=root,input=stdin,capture_output=True,check=True).stdout.strip().decode()


def participant(root, model, phase, index):
    repo="cosak66-eng/ai-stock-forward-test-"+model
    sha="a"*40
    rescue=index%2==1 or phase=="full"
    event="workflow_dispatch" if rescue else "schedule"
    actor="github-actions[bot]" if phase=="full" else "clock"
    job="full_universe_v2.yml" if phase=="full" else WORKFLOWS[model]
    def proof(phase):
        raw=git(root,"show",REF+":"+phase+".json")
        return json.loads(raw)
    def api(method,path,token,data=None):
        if method=="GET":
            if "/contents/" in path:
                if ".json?" in path:
                    return 200,proof(path.split("/")[-1].split(".")[0])
                names=git(root,"ls-tree","--name-only",REF)
                return 200,[{"name":DAY}] if names else []
            if path.endswith("branches/main"):
                return 200,dict(name="main",commit=dict(sha=sha))
            if "/runs?" in path:
                return 200,dict(total_count=0,workflow_runs=[])
            if "/actions/runs/" in path:
                return 200,dict(created_at=DAY+"T12:02:00Z",id=index,run_attempt=1,
                                head_sha=sha,head_branch="main",event=event,path=".github/workflows/"+job)
            return 200,dict(state="active")
        if method=="POST":
            with (Path(root)/"requests").open("a") as f:
                f.write("request\n")
            raise TimeoutError("response lost after dispatch")
        assert method=="PUT" and data["branch"]==CLAIM_BRANCH and "sha" not in data
        parent=git(root,"rev-parse",REF)
        entries=git(root,"ls-tree",parent).splitlines()
        if any(line.endswith("\t"+phase+".json") for line in entries):
            raise RuntimeError("occupied")
        blob=git(root,"hash-object","-w","--stdin",stdin=json.dumps(data).encode())
        entries.append("100644 blob "+blob+"\t"+phase+".json")
        tree=git(root,"mktree",stdin=("\n".join(entries)+"\n").encode())
        commit=git(root,"commit-tree",tree,"-p",parent,"-m",phase)
        try:
            git(root,"update-ref",REF,commit,parent)
        except subprocess.CalledProcessError as exc:
            raise RuntimeError("compare-and-swap lost") from exc
        return 201,dict(commit=dict(sha=commit))
    env=dict(SESSION_DAY=DAY,APPROVED_SHA=sha,BUDGET_SECONDS="2100",GRACE_SECONDS="60",
             ACTIONS_TOKEN="mock",CLAIM_TOKEN="mock",GITHUB_RUN_ID=str(index),GITHUB_EVENT_NAME=event,
             GITHUB_REPOSITORY=repo,GITHUB_REF="refs/heads/main",GITHUB_SHA=sha,GITHUB_RUN_ATTEMPT="1",
             CLOCK_ACTOR="clock",GITHUB_ACTOR=actor,INPUT_DAY=DAY,INPUT_SHA=sha,SCHEDULE="0 12 * * 1-5")
    if phase=="full":
        env["PARENT_ID"]=json.loads(base64.b64decode(proof("start")["content"]))["owner"]
    try:
        run(model,phase,env,api,lambda:dt.datetime(2026,12,15,21,5,tzinfo=KST))
        return 1
    except (RuntimeError,TimeoutError):
        return 0


class DurableClaims(TestCase):
    def test_process_race_and_cold_restart(self):
        for model in ("v1","v2"):
            with TemporaryDirectory() as root:
                git(root,"init","--bare")
                tree=git(root,"mktree",stdin=b"")
                git(root,"update-ref",REF,git(root,"commit-tree",tree,"-m","empty"))
                phases=["send","start"]+(["full"] if model=="v2" else [])
                for phase in phases:
                    with ProcessPoolExecutor(4) as pool:
                        jobs=[pool.submit(participant,root,model,phase,i) for i in range(1,9)]
                        self.assertEqual(sum(j.result() for j in jobs),int(phase!="send"))
                    self.assertEqual(participant(root,model,phase,99),0)
                self.assertEqual((Path(root)/"requests").read_text().count("request"),1)
                self.assertEqual(git(root,"rev-list","--count",REF),str(len(phases)+1))
