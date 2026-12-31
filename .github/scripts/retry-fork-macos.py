#!/usr/bin/env python3
"""Retry only unassigned macOS jobs of an exact stable fork build."""

import argparse
import json
import re
import subprocess
import time

REPO = "russell-parks/codex"
TARGETS = {
    "aarch64-apple-darwin", "x86_64-apple-darwin",
    "aarch64-pc-windows-msvc", "x86_64-pc-windows-msvc",
    "aarch64-unknown-linux-musl", "x86_64-unknown-linux-musl",
}
PREFIX = "Build and smoke-test "
CAPACITY = "The job was not acquired by Runner of type hosted"


def api(path):
    return json.loads(subprocess.check_output(["gh", "api", f"repos/{REPO}/{path}"], text=True))


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def check_run(run, sha):
    branch = run["head_branch"]
    require(run["event"] == "workflow_dispatch" and
            run["path"] == ".github/workflows/integration-artifact.yml" and
            re.fullmatch(r"release/fork-0\.\d+\.\d+", branch) and
            run["head_sha"] == sha, "Unexpected run, branch or source")
    require(api(f"branches/{branch}")["commit"]["sha"] == sha, "Release branch moved")


def jobs_for(path, attempt):
    result = api(f"{path}/attempts/{attempt}/jobs?per_page=100")
    jobs = {j["name"]: j for j in result["jobs"]}
    require(len(jobs) == result["total_count"], "Duplicate or missing jobs")
    return jobs


def retry_candidates(jobs, artifacts, run_id, sha):
    for name in ("source", "verify"):
        require(jobs[name]["conclusion"] == "success", f"{name} did not pass")
    require({name for name in jobs if name.startswith(PREFIX)} ==
            {PREFIX + t for t in TARGETS}, "Unexpected native matrix")
    require(artifacts["total_count"] == len(artifacts["artifacts"]), "Incomplete artifact list")
    valid = {a["name"] for a in artifacts["artifacts"]
             if not a["expired"] and a["size_in_bytes"] > 0 and
             a["workflow_run"]["id"] == run_id and a["workflow_run"]["head_sha"] == sha}
    retry = {}
    for target in sorted(TARGETS):
        job = jobs[PREFIX + target]
        require(job["head_sha"] == sha and job["status"] == "completed", f"Unexpected job for {target}")
        if job["conclusion"] == "success":
            require("fork-" + target in valid, f"Missing valid artifact for {target}")
            require(any(s["name"] == "Assemble and smoke-test native archived packages" and
                        s["conclusion"] == "success" for s in job["steps"]), f"No smoke test for {target}")
            continue
        require(target.endswith("-apple-darwin") and job["conclusion"] in ("cancelled", "failure")
                and not job["runner_id"] and not job["steps"], f"Non-capacity failure for {target}")
        notes = api(f"check-runs/{job['id']}/annotations")
        require(any(CAPACITY in note["message"] for note in notes), f"Unconfirmed capacity failure for {target}")
        retry[target] = job["id"]
    for name, job in jobs.items():
        if not name.startswith(PREFIX):
            require(job["conclusion"] in ("success", "skipped"), f"Unexpected failed job: {name}")
    require(retry, "No retryable macOS jobs")
    return retry


def check(run_id, sha, apply=False):
    path = f"actions/runs/{run_id}"
    run = api(path)
    check_run(run, sha)
    attempt = run["run_attempt"]
    if run["status"] != "completed":
        return f"WAIT run {run_id} attempt {attempt} is {run['status']}"
    if run["conclusion"] == "success":
        return f"VERIFY_RELEASE run {run_id} attempt {attempt} succeeded"
    jobs = jobs_for(path, attempt)
    retry = retry_candidates(jobs, api(f"{path}/artifacts?per_page=100"), run_id, sha)
    if not apply:
        return f"WOULD_RETRY {retry}"
    # Do not race a manual retry. Select one specific job if only one is missing.
    latest = api(path)
    check_run(latest, sha)
    if latest["run_attempt"] != attempt or latest["status"] != "completed":
        return "WAIT another attempt has started"
    args = ["--job", str(next(iter(retry.values())))] if len(retry) == 1 else ["--failed"]
    subprocess.run(["gh", "run", "rerun", str(run_id), "-R", REPO, *args], check=True)
    for _ in range(12):
        time.sleep(5)
        fresh = api(path)
        if fresh["run_attempt"] <= attempt:
            continue
        result = api(f"{path}/attempts/{fresh['run_attempt']}/jobs?per_page=100")
        native = {j["name"][len(PREFIX):]: j for j in result["jobs"] if j["name"].startswith(PREFIX)}
        if set(native) != TARGETS:
            continue
        pending = {t for t, j in native.items() if j["conclusion"] != "success"}
        require(pending <= set(retry), "Unexpected native jobs restarted")
        if all(native[t]["id"] != old and native[t]["status"] in ("queued", "waiting", "in_progress", "pending")
               for t, old in retry.items()):
            return f"RETRIED run {run_id} attempt {fresh['run_attempt']} jobs " + str({t: native[t]["id"] for t in retry})
    raise RuntimeError("Retry request sent but no new queued jobs confirmed. Check GitHub before retrying.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", type=int)
    parser.add_argument("sha")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print(check(args.run_id, args.sha, args.apply))
