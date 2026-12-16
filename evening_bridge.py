"""Review-only adapter. No scheduler installed. Run only on a trusted host/main.
Requires a protected, isolated claims branch per repository, never main or ledger.
No retries: timeouts, collisions and unknown outcomes consume the slot.
"""
import base64
import datetime as dt
import http.client
import json
import os
import re
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
CLAIM_BRANCH = "evening-execution-rights"
WORKFLOWS = {
    "v1": "shared_evening_collection.yml",
    "v2": "v2_schedule_full_universe.yml",
}


def request(method, path, token, data=None):
    if not token:
        raise ValueError("missing credential")
    conn = http.client.HTTPSConnection("api.github.com", timeout=8)
    try:
        headers = {"Authorization": "Bearer " + token, "User-Agent": "evening-gate",
                   "Accept": "application/vnd.github+json", "Content-Type": "application/json"}
        conn.request(method, "/repos/" + path, None if data is None else json.dumps(data), headers)
        response = conn.getresponse()
        status = response.status
        if status not in (200, 201, 204):
            raise RuntimeError(f"GitHub HTTP {status}; stop, reconcile before any action")
        return status, json.loads(response.read() or b"{}")
    finally:
        conn.close()


def preflight(model, env, api=request):
    """GET only. Never infer dispatch or write permission from read access."""
    repo = "cosak66-eng/ai-stock-forward-test-" + model
    sha = env["APPROVED_SHA"]
    if not re.fullmatch("[a-f0-9]{40}", sha):
        raise ValueError("invalid release SHA")
    def get(path, credential="ACTIONS_TOKEN"):
        status, data = api("GET", repo + "/" + path, env[credential])
        if status != 200:
            raise RuntimeError("missing installation evidence")
        return data
    if get("branches/main")["commit"]["sha"] != sha:
        raise RuntimeError("release SHA differs from main")
    branch = get("branches/" + CLAIM_BRANCH, "CLAIM_TOKEN")
    if branch["name"] != CLAIM_BRANCH or branch["protected"] is not True:
        raise RuntimeError("execution rights branch absent or unprotected")
    workflows = [(WORKFLOWS[model], "start")]
    if model == "v2":
        workflows.append(("full_universe_v2.yml","full"))
    def source(path):
        blob = get("contents/" + path + "?ref=" + sha)
        if blob.get("encoding") != "base64" or blob.get("path") != path:
            raise RuntimeError("unverified source")
        return base64.b64decode(blob["content"]).decode()
    if source("evening_bridge.py").encode() != Path(__file__).read_bytes():
        raise RuntimeError("sender and receiver code differ")
    for name, phase in workflows:
        path = ".github/workflows/" + name
        info = get("actions/workflows/" + name)
        if info["state"] != "active" or info["path"] != path:
            raise RuntimeError("inactive workflow or wrong path")
        body = source(path)
        if phase == "start" and ("7 12 * * 1-5" in body or
                not all(x in body for x in ("workflow_dispatch:", "inputs:", "trade_day:", "code_sha:"))):
            raise RuntimeError("external clock receiver not installed")
        role = "full" if phase == "full" else model
        lines = {line.strip() for line in body.splitlines()}
        if (f"run: python3 -I cloud_admission.py {role}" not in lines
                or "CLOCK_MODE: ${{ vars.EVENING_CLOCK_MODE }}" not in lines
                or "run: python evening_bridge.py " + model + " " + phase in lines):
            raise RuntimeError("execution guard not installed")
    if source("cloud_admission.py").encode() != Path(__file__).with_name("cloud_admission.py").read_bytes():
        raise RuntimeError("admission code differs")
    return {"model":model, "sha":sha, "read_check":"PASS", "write_permission":"NOT_TESTED"}


def run(model, phase, env, api=request, clock=lambda: dt.datetime.now(KST)):
    repo = "cosak66-eng/ai-stock-forward-test-" + model
    workflow = WORKFLOWS[model]
    if phase not in ("send", "start", "full") or (phase == "full" and model != "v2"):
        raise ValueError("invalid path")
    day = dt.date.fromisoformat(env["SESSION_DAY"])
    sha = env["APPROVED_SHA"]
    budget = int(env["BUDGET_SECONDS"])
    if (day.weekday() >= 5 or not re.fullmatch("[0-9a-f]{40}", sha)
            or not 0 < budget < 3600 or env["SESSION_DAY"] != day.isoformat()):
        raise ValueError("missing certified session, deployment or runtime budget")
    start = dt.datetime.combine(day, dt.time(21), KST)
    end = start + dt.timedelta(hours=1)

    def check():
        now = clock()
        if now.utcoffset() is None or not start <= now < end - dt.timedelta(seconds=budget):
            raise RuntimeError("wrong day or insufficient time")
        return now.astimezone(KST)

    current = check()
    root = repo + "/actions/workflows/" + workflow
    token = env["ACTIONS_TOKEN"]
    if phase == "send" and env.get("CLOCK_MODE") == "external":
        if (env["GRACE_SECONDS"] != "420" or budget < 1800 or
                current >= start + dt.timedelta(minutes=20) or
                current + dt.timedelta(seconds=budget+60) >= end):
            raise RuntimeError("outside rescue budget")
    # A distinct private orphan branch; absence is a hard stop, never initialize implicitly.
    claims = repo + "/contents/claims/" + model
    ref = "?ref=" + CLAIM_BRANCH
    expected = {"trade_day": day.isoformat(), "code_sha": sha}
    if phase == "send":
        grace = int(env["GRACE_SECONDS"])
        if not 0 < grace < 3600 - budget or current < start + dt.timedelta(seconds=grace):
            raise RuntimeError("native scheduler grace not elapsed")
        # No dispatch if a native start already holds the shared collection right.
        status, entries = api("GET", claims + ref, env["CLAIM_TOKEN"])
        if status != 200 or not isinstance(entries, list) or len(entries) >= 1000:
            raise RuntimeError("claim directory not verifiable")
        if any(entry["name"] == day.isoformat() for entry in entries):
            raise RuntimeError("day already reserved")
        for path, field, value in [(repo + "/branches/main", "name", "main"), (root, "state", "active")]:
            status, row = api("GET", path, token)
            if status != 200 or row[field] != value or (field == "name" and row["commit"]["sha"] != sha):
                raise RuntimeError("inactive workflow or moved main")
        # A previous day's delayed failure may be created in this UTC day.
        # Block outstanding work of any age and all runs in the actual window.
        checks = ["status=" + state for state in
                  ("queued", "in_progress", "waiting", "pending", "requested")]
        checks.append(f"created={day}T12:00:00Z..{day}T12:59:59Z")
        for query in checks:
            status, runs = api("GET", root + "/runs?branch=main&per_page=1&" + query, token)
            if status != 200 or runs["total_count"] != 0 or runs["workflow_runs"] != []:
                raise RuntimeError("existing run or ambiguous history")
        owner = "trusted-clock"
    else:
        owner = env["GITHUB_RUN_ID"]
        event = env["GITHUB_EVENT_NAME"]
        if (env["GITHUB_REPOSITORY"] != repo or env["GITHUB_REF"] != "refs/heads/main"
                or env["GITHUB_SHA"] != sha or env["GITHUB_RUN_ATTEMPT"] != "1"
                or not re.fullmatch("[1-9][0-9]*", owner)):
            raise RuntimeError("untrusted run")
        status, info = api("GET", repo + "/actions/runs/" + owner, token)
        created = dt.datetime.fromisoformat(info["created_at"].replace("Z", "+00:00"))
        target = "full_universe_v2.yml" if phase == "full" else workflow
        if (status != 200 or created.utcoffset() is None or not start <= created <= check()
                or info["id"] != int(owner) or info["run_attempt"] != 1
                or info["head_sha"] != sha or info["head_branch"] != "main"
                or info["event"] != event or info["path"] != ".github/workflows/" + target):
            raise RuntimeError("run identity or creation window mismatch")
        if phase == "full":
            parent = env["PARENT_ID"]
            if (event != "workflow_dispatch" or env["GITHUB_ACTOR"] != "github-actions[bot]"
                    or not re.fullmatch("[1-9][0-9]*", parent)):
                raise RuntimeError("untrusted Full")
            status, record = api("GET", claims + f"/{day}/start.json" + ref,
                                 env["CLAIM_TOKEN"])
            proof = json.loads(base64.b64decode(record["content"]))
            if status != 200 or proof != dict(expected, owner=parent):
                raise RuntimeError("wrong scheduler")
        elif event == "workflow_dispatch":
            if (not env["CLOCK_ACTOR"] or env["GITHUB_ACTOR"] != env["CLOCK_ACTOR"]
                    or env["INPUT_DAY"] != day.isoformat() or env["INPUT_SHA"] != sha):
                raise RuntimeError("unauthorized or stale fallback")
            status, record = api("GET", claims + f"/{day}/send.json" + ref,
                                 env["CLAIM_TOKEN"])
            if status != 200 or json.loads(base64.b64decode(record["content"])) != dict(expected, owner="trusted-clock"):
                raise RuntimeError("unverified fallback sender")
        elif event != "schedule":
            raise RuntimeError("unexpected trigger")
        elif env.get("SCHEDULE") != "0 12 * * 1-5":
            raise RuntimeError("unknown schedule")
    check()
    proof = json.dumps(dict(expected, owner=owner), sort_keys=True).encode()
    # No sha: create only. Never delete a claim, even on failure.
    status, result = api("PUT", claims + f"/{day}/{phase}.json",
                         env["CLAIM_TOKEN"], {"message": f"{day} {model} {phase}", "branch": CLAIM_BRANCH,
                         "content": base64.b64encode(proof).decode()})
    if status != 201 or not result["commit"]["sha"]:
        raise RuntimeError("claim not confirmed")
    now = check()
    if phase == "send":
        if env.get("CLOCK_MODE") == "external" and (now.minute >= 20 or
                now + dt.timedelta(seconds=budget+60) >= end):
            raise RuntimeError("dispatch budget expired")
        status, _ = api("POST", root + "/dispatches", token, {"ref": "main", "inputs": expected})
        if status not in (200, 204):
            raise RuntimeError("unknown dispatch outcome")
    print(json.dumps(dict(expected, model=model, phase=phase, owner=owner,
                          checked_at=now.isoformat(), claim=result["commit"]["sha"])))


if __name__ == "__main__":
    model, phase = sys.argv[1:]
    if phase not in ("preflight", "send"):
        raise ValueError("use cloud_admission.py for receiver claims")
    if phase == "send":
        if (os.environ.get("CLOCK_MODE") != "external" or os.environ.get("GRACE_SECONDS") != "420"
                or int(os.environ["BUDGET_SECONDS"]) < 1800):
            raise RuntimeError("external clock disabled or budget missing")
        now = dt.datetime.now(KST)
        if now.hour != 21 or not 7 <= now.minute < 20:
            raise RuntimeError("outside rescue window")
    if phase in ("preflight", "send"):
        print(json.dumps(preflight(model, os.environ)))
    if phase != "preflight":
        run(model, phase, os.environ)
