#!/usr/bin/env python3
"""Publish immutable integration packages after all six native checks pass."""

import importlib.util
import json
import os
from pathlib import Path
import sys
import time

spec = importlib.util.spec_from_file_location("fork_release", Path(__file__).with_name("fork-release.py"))
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def validate_build(build, jobs, sha):
    if (build["status"], build["conclusion"], build["head_sha"], build["head_branch"], build["path"]) != (
        "completed", "success", sha, "integration/latest", ".github/workflows/integration-artifact.yml"
    ):
        raise RuntimeError("Integration publication requires a successful exact-SHA integration build")
    checks = {job["name"]: job for job in jobs}
    for name in ("source", "verify", *("Build and smoke-test " + target for target in release.TARGETS)):
        if checks.get(name, {}).get("conclusion") != "success":
            raise RuntimeError("Missing successful integration check: " + name)
        if name.startswith("Build and smoke-test "):
            job = checks[name]
            if not job.get("runner_id") or not any(step["name"] == "Assemble and smoke-test native archived packages" and step["conclusion"] == "success" for step in job["steps"]):
                raise RuntimeError("Native archived package smoke test is required")


def publish(run_id):
    repo = os.environ["GITHUB_REPOSITORY"]
    sha = release.output("git", "rev-parse", "HEAD")
    info = release.release_info()
    if "upstream_tag" in info:
        raise RuntimeError("Stable sources must use stable publication")
    # The requesting workflow may still be completing its dispatch step.
    for attempt in range(12):
        build = json.loads(release.output("gh", "api", f"repos/{repo}/actions/runs/{run_id}"))
        if build["status"] == "completed":
            break
        time.sleep(5)
    response = json.loads(release.output("gh", "api", f"repos/{repo}/actions/runs/{run_id}/attempts/{build['run_attempt']}/jobs?per_page=100"))
    if response["total_count"] != len(response["jobs"]):
        raise RuntimeError("Incomplete integration job response")
    validate_build(build, response["jobs"], sha)
    dist = release.ROOT / "release-assets"
    files = release.validate_assets(dist, info, sha, run_id)
    (dist / "SHA256SUMS").write_text("".join(f"{release.digest(path)}  {path.name}\n" for path in files))
    tag = "integration-" + sha
    title = "Integration " + sha[:12]
    notes = f"Verified integration/latest snapshot `{sha}`.\n\n"
    notes += "Unsigned fork-built CLI and app-server packages for macOS Intel/ARM64, Windows x64/ARM64, and Linux musl x64/ARM64. Includes named worktrees, external-account recovery, local telemetry, and the temporary SQLite log-sink workaround.\n\n"
    notes += f"[Source checks and all six native package smoke tests]({build['html_url']}).\n"
    release.verify_tag(repo, tag, sha)
    existing = release.find_release(repo, tag)
    if existing:
        if existing["target_commitish"] != sha or not existing["prerelease"]:
            raise RuntimeError("Existing integration release has conflicting provenance")
        if not existing["draft"]:
            release.verify_published_assets(existing, dist)
            release.verify_tag(repo, tag, sha, required=True)
            print(existing["html_url"])
            return
        for asset in existing["assets"]:
            path = dist / asset["name"]
            if Path(asset["name"]).name != asset["name"] or not path.is_file() or asset.get("digest") != "sha256:" + release.digest(path):
                raise RuntimeError("Conflicting draft integration asset; refusing replacement")
    else:
        payload = {"tag_name": tag, "target_commitish": sha, "name": title, "body": notes, "draft": True, "prerelease": True, "make_latest": "false"}
        existing = json.loads(release.output("gh", "api", "--method", "POST", f"repos/{repo}/releases", "--input", "-", input=json.dumps(payload)))
    uploaded = {asset["name"] for asset in existing["assets"]}
    missing = [str(path) for path in sorted(dist.iterdir()) if path.name not in uploaded]
    if missing:
        release.run("gh", "release", "upload", tag, "--repo", repo, *missing)
    published = json.loads(release.output("gh", "api", f"repos/{repo}/releases/{existing['id']}"))
    release.verify_published_assets(published, dist)
    release.run("gh", "release", "edit", tag, "--repo", repo, "--draft=false", "--prerelease=true", "--latest=false")
    published = json.loads(release.output("gh", "api", f"repos/{repo}/releases/{existing['id']}"))
    release.verify_tag(repo, tag, sha, required=True)
    if published["draft"] or not published["prerelease"] or published["name"] != title or published["body"] != notes:
        raise RuntimeError("Published integration metadata differs")
    print(published["html_url"])


if __name__ == "__main__":
    if os.environ.get("GITHUB_ACTIONS") != "true":
        sys.exit("Integration publication runs on GitHub Actions only")
    publish(int(sys.argv[1]))
