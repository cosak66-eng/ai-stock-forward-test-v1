"""Single-use daily admission for GitHub-hosted collectors. No long-lived secrets."""
import base64
import datetime as dt
import http.client
import json
import os
import re
import subprocess
import sys
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
RIGHTS = "evening-execution-rights"
WORK = {"v1": "shared_evening_collection.yml", "v2": "v2_schedule_full_universe.yml",
        "full": "full_universe_v2.yml"}


def require(value, reason):
    if not value:
        raise RuntimeError(reason)


def api(method, path, data=None):
    conn = http.client.HTTPSConnection("api.github.com", timeout=10)
    try:
        conn.request(method, "/repos/" + path, json.dumps(data) if data else None,
                     {"Authorization": "Bearer " + os.environ["CLOUD_TOKEN"],
                      "User-Agent": "evening-admission", "Content-Type": "application/json"})
        res = conn.getresponse()
        require(res.status == (201 if method == "PUT" else 200),
                f"admission HTTP {res.status}; do not retry")
        return json.loads(res.read())
    finally:
        conn.close()


def admit(kind, env, checkout, call=api, clock=lambda: dt.datetime.now(KST)):
    model = "v1" if kind == "v1" else "v2"
    repo = "cosak66-eng/ai-stock-forward-test-" + model
    owner, sha = env["GITHUB_RUN_ID"], env["GITHUB_SHA"]
    rescue = kind != "full" and env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
    wake = kind != "full" and env["GITHUB_EVENT_NAME"] == "push"
    day = clock().astimezone(KST).date().isoformat()
    branch = "evening-wake/" + day
    event = "push" if wake else "workflow_dispatch" if kind == "full" or rescue else "schedule"
    require(env["GITHUB_REPOSITORY"] == repo and env["GITHUB_REF"] == "refs/heads/" + (branch if wake else "main")
            and env["GITHUB_RUN_ATTEMPT"] == "1" and env["GITHUB_EVENT_NAME"] == event
            and re.fullmatch("[1-9][0-9]*", owner) and re.fullmatch("[a-f0-9]{40}", sha)
            and sha == checkout, "untrusted event, attempt or checkout")
    now = clock().astimezone(KST)
    require(day == now.date().isoformat(), "day changed")
    start = now.replace(hour=21, minute=0, second=0, microsecond=0)
    latest = start + dt.timedelta(minutes=15 if wake else 20 if kind != "full" else 25)
    def check():
        t = clock().astimezone(KST)
        require(start.weekday() < 5 and start <= t < latest, "outside admission budget")
        return t
    check()
    def check_clock(actor, created):
        require(env.get("CLOCK_MODE") == "external" and actor
                and actor == env.get("CLOCK_ACTOR")
                and actor != "github-actions[bot]"
                and env.get("SESSION_DAY") == day and env.get("APPROVED_SHA") == sha
                and start + dt.timedelta(minutes=7) <= created < latest,
                "unapproved clock, day, SHA or time")
        budget = int(env.get("BUDGET_SECONDS") or "0")
        require(budget >= 1800 and check() + dt.timedelta(seconds=budget)
                < start + dt.timedelta(minutes=59), "insufficient rescue budget")
        require(read("send") == proof("trusted-clock"), "missing sender proof")

    def run(rid, role, trigger):
        row = call("GET", repo + "/actions/runs/" + rid)
        created = dt.datetime.fromisoformat(row["created_at"].replace("Z", "+00:00"))
        require(row["id"] == int(rid) and row["run_attempt"] == 1
                and row["head_sha"] == sha and row["head_branch"] == (branch if trigger == "push" else "main")
                and row["event"] == trigger and row["status"] == "in_progress"
                and row["path"] == ".github/workflows/" + WORK[role]
                and start <= created <= check(), "wrong run, date or source")
        if trigger == "push":
            require(row["actor"]["id"] == 338721708 and row["actor"]["login"] == "cosak66-eng"
                    and start + dt.timedelta(minutes=7) <= created < start + dt.timedelta(minutes=12),
                    "wrong wake actor or window")
        if trigger == "workflow_dispatch" and role != "full":
            check_clock(row["actor"]["login"], created)
        return created
    root = repo + "/contents/claims/" + model + "/" + day + "/"
    def read(phase):
        row = call("GET", root + phase + ".json?ref=" + RIGHTS)
        return json.loads(base64.b64decode(row["content"]))
    def proof(rid):
        return dict(owner=rid, trade_day=day, code_sha=sha)
    created = run(owner, kind, event)
    if kind == "full":
        parent = env["PARENT_ID"]
        require(env["GITHUB_ACTOR"] == "github-actions[bot]" and re.fullmatch("[1-9][0-9]*", parent), "invalid scheduler parent")
        record = read("start")
        via_clock = record == dict(proof(parent), trigger="workflow_dispatch")
        via_wake = record == dict(proof(parent), trigger="push")
        require(via_wake or via_clock or record == proof(parent), "wrong parent claim")
        require(run(parent, model, "push" if via_wake else "workflow_dispatch" if via_clock else "schedule")
                <= created, "parent created after Full")
        phase = "full"
    elif wake:
        require(env.get("WAKE_CREATED") == "true" and env.get("GITHUB_ACTOR") == "cosak66-eng"
                and env.get("CLOCK_MODE") != "external", "not a fresh automatic wake")
        history = call("GET", repo + "/actions/workflows/" + WORK[model] +
                       "/runs?branch=main&event=schedule&per_page=100&created=" +
                       day + "T12:00:00Z.." + day + "T12:59:59Z")
        require(history["total_count"] == 0 and history["workflow_runs"] == [],
                "native run already present or ambiguous")
        phase = "start"
    elif rescue:
        require(env["GITHUB_ACTOR"] == env["CLOCK_ACTOR"]
                and env.get("INPUT_DAY") == day and env.get("INPUT_SHA") == sha,
                "wrong dispatch inputs")
        phase = "start"
    else:
        cron = env["SLOT"]
        require(cron in ("0 12 * * 1-5", "7 12 * * 1-5"), "unknown schedule")
        if cron.startswith("7 "):
            require(env.get("CLOCK_MODE") != "external", "external fallback selected")
            require(created >= start + dt.timedelta(minutes=7), "early fallback")
            history = call("GET", repo + "/actions/workflows/" + WORK[model] +
                           "/runs?branch=main&event=schedule&per_page=100&created=" +
                           day + "T12:00:00Z.." + day + "T12:59:59Z")
            require(history["total_count"] == 1 and
                    [r["id"] for r in history["workflow_runs"]] == [int(owner)],
                    "existing schedule or ambiguous history")
        phase = "start"
    require(call("GET", repo + "/branches/main")["commit"]["sha"] == sha, "main advanced")
    check()
    # Single create without a file SHA. Conflicts and lost replies are terminal.
    claim = proof(owner)
    if wake:
        claim["trigger"] = event
    if rescue:
        check_clock(env["GITHUB_ACTOR"], created)
        claim["trigger"] = event
    body = dict(branch=RIGHTS, message=f"{model} {day} {phase} {owner}",
                content=base64.b64encode(json.dumps(claim).encode()).decode())
    result = call("PUT", root + phase + ".json", body)
    require(result["commit"]["sha"] and read(phase) == claim, "claim not verified")
    print(json.dumps(dict(claim, kind=kind, checked=check().isoformat(),
                          created=created.isoformat(), claim=result["commit"]["sha"])))
    return day


if __name__ == "__main__":
    head = subprocess.check_output(["git","rev-parse","HEAD"], text=True).strip()
    day = admit(sys.argv[1], os.environ, head)
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print("day=" + day, file=out)
