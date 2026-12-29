"""Skip duplicate native work without treating verify-only runs as builds."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess

spec = importlib.util.spec_from_file_location("release", Path(__file__).with_name("fork-release.py"))
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def api(path):
    return json.loads(subprocess.check_output(["gh", "api", path], text=True))


def reusable_build(repo, sha, branch, tag):
    base = f"repos/{repo}"
    published = api(f"{base}/releases?per_page=100")
    for item in published:
        if item["tag_name"] != tag:
            continue
        if item["target_commitish"] != sha:
            raise RuntimeError("Existing release refers to a different source")
        if not item["draft"]:
            release.verify_tag(repo, tag, sha, required=True)
            return item["html_url"]

    runs = api(f"{base}/actions/workflows/integration-artifact.yml/runs?head_sha={sha}&status=success&per_page=100")
    required = {"fork-" + target for target in release.TARGETS}
    for run in runs["workflow_runs"]:
        if run["head_sha"] != sha or run["head_branch"] != branch:
            continue
        assets = api(f"{base}/actions/runs/{run['id']}/artifacts?per_page=100")
        available = {a["name"] for a in assets["artifacts"] if not a["expired"] and a["size_in_bytes"] > 0}
        if required <= available:
            return run["html_url"]
    return None


def main():
    env = os.environ
    sha = env["SOURCE_SHA"]
    branch = env["GITHUB_REF_NAME"]
    stable = env["STABLE_SOURCE"] == "true"
    expected = "release/fork-" + env["SOURCE_VERSION"] if stable else "integration/latest"
    if sha != env["GITHUB_SHA"] or branch != expected or env["GITHUB_REF_TYPE"] != "branch":
        raise RuntimeError(f"Dispatch the build from {expected} at the exact source commit")
    tag = "fork-v" + env["SOURCE_VERSION"] if stable else "integration-" + sha
    existing = reusable_build(env["GITHUB_REPOSITORY"], sha, branch, tag)
    if existing:
        with open(env["GITHUB_OUTPUT"], "a") as outputs:
            print("reuse=true", file=outputs)
        with open(env["GITHUB_STEP_SUMMARY"], "a") as summary:
            print(f"Skipped duplicate build. [Existing release or complete build]({existing})", file=summary)


if __name__ == "__main__":
    main()
