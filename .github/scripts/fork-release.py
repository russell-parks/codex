#!/usr/bin/env python3
"""Coordinate provenance, native package verification, and immutable fork releases."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile

ROOT = Path(os.environ.get("FORK_SOURCE_ROOT", Path(__file__).resolve().parents[2])).resolve()
TARGETS = (
    "aarch64-apple-darwin", "x86_64-apple-darwin",
    "x86_64-pc-windows-msvc", "aarch64-pc-windows-msvc",
    "x86_64-unknown-linux-musl", "aarch64-unknown-linux-musl",
)


def run(*args, **kwargs):
    return subprocess.run(args, check=True, text=True, **kwargs)


def output(*args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs).strip()


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def read_json(path):
    return json.loads(path.read_text())


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def release_info():
    path = ROOT / ".codex/fork-release.json"
    version = tomllib.loads((ROOT / "codex-rs/Cargo.toml").read_text())["workspace"]["package"]["version"]
    info = read_json(path) if path.exists() else {"version": version}
    runtime_version = os.environ.get("FORK_INTEGRATION_VERSION")
    if runtime_version and "upstream_tag" not in info:
        sha = output("git", "rev-parse", "HEAD")
        if not re.fullmatch(r"0\.[0-9]+\.[0-9]+\+fork\." + sha, runtime_version):
            raise RuntimeError("Integration version must identify the exact fork commit")
        info = {"version": runtime_version}
    if info["version"] != version and not (runtime_version and version == "0.0.0" and "upstream_tag" not in info):
        raise RuntimeError("Release provenance and Cargo workspace versions disagree")
    return info


def upstream_release_is_contained(commit, version, sha):
    result = subprocess.run(["git", "merge-base", "--is-ancestor", commit, sha])
    if result.returncode == 0:
        return True
    if result.returncode != 1:
        raise RuntimeError("Cannot verify the upstream release ancestry")
    # Upstream releases branch off main solely to bump the workspace version.
    parents = output("git", "rev-list", "--parents", "-n", "1", commit).split()
    if len(parents) != 2:
        return False
    parent = parents[1]
    if output("git", "diff", "--name-only", parent, commit) != "codex-rs/Cargo.toml":
        return False
    before = output("git", "show", parent + ":codex-rs/Cargo.toml")
    after = output("git", "show", commit + ":codex-rs/Cargo.toml")
    if tomllib.loads(before)["workspace"]["package"]["version"] != "0.0.0" or tomllib.loads(after)["workspace"]["package"]["version"] != version:
        return False
    normalized, count = re.subn(r'(\[workspace\.package\]\s*\nversion\s*=\s*)"[^"]+"', lambda match: match[1] + '"0.0.0"', after, count=1)
    if count != 1 or normalized != before:
        return False
    result = subprocess.run(["git", "merge-base", "--is-ancestor", parent, sha])
    if result.returncode not in (0, 1):
        raise RuntimeError("Cannot verify the upstream release parent ancestry")
    return result.returncode == 0


def integration_version(sha):
    """Use the newest stable upstream tag actually contained in this source."""
    remote = "https://github.com/openai/codex.git"
    tags = {}
    for line in output("git", "ls-remote", "--tags", remote, "refs/tags/rust-v0.*").splitlines():
        commit, ref = line.split()
        match = re.fullmatch(r"refs/tags/rust-v(0\.[0-9]+\.[0-9]+)(\^\{\})?", ref)
        if match:
            version = match[1]
            # Annotated tags must resolve to their peeled commit.
            if version not in tags or match[2]:
                tags[version] = commit
    for version in sorted(tags, key=lambda value: tuple(map(int, value.split("."))), reverse=True):
        run("git", "fetch", "--no-tags", remote, "refs/tags/rust-v" + version)
        commit = output("git", "rev-parse", "FETCH_HEAD^{}")
        if commit != tags[version]:
            raise RuntimeError("Upstream release tag changed during version resolution")
        if upstream_release_is_contained(commit, version, sha):
            return f"{version}+fork.{sha}"
    raise RuntimeError("No stable upstream release is an ancestor of this integration")


def stamp_version():
    """Stamp only workspace versions; preserve all locked external dependencies."""
    version = release_info()["version"]
    manifest = ROOT / "codex-rs/Cargo.toml"
    text = manifest.read_text()
    workspace = tomllib.loads(text)["workspace"]
    previous = workspace["package"]["version"]
    if previous == version:
        return
    if previous != "0.0.0":
        raise RuntimeError("Only development workspace versions may be stamped")
    names = set()
    members = set(workspace["members"])
    members.update(dependency["path"] for dependency in workspace.get("dependencies", {}).values() if isinstance(dependency, dict) and "path" in dependency)
    for member in members:
        for folder in manifest.parent.glob(member):
            package = tomllib.loads((folder / "Cargo.toml").read_text())["package"]
            if package.get("version") == {"workspace": True}:
                names.add(package["name"])
    lock = manifest.with_name("Cargo.lock")
    locked = lock.read_text()
    sections = re.split(r"(?m)(?=^\[\[package\]\]$)", locked)
    stamped = set()
    for index, section in enumerate(sections):
        if not section.startswith("[[package]]"):
            continue
        package = tomllib.loads(section)["package"][0]
        if package["name"] in names and "source" not in package:
            if package["version"] != previous:
                raise RuntimeError("Unexpected locked workspace version")
            sections[index] = section.replace(f'version = "{previous}"', f'version = "{version}"', 1)
            stamped.add(package["name"])
    if not {"codex-cli", "codex-app-server"}.issubset(stamped):
        raise RuntimeError("Runtime workspace packages are missing from the lockfile")
    updated = "".join(sections)
    for name in stamped:
        updated = updated.replace(f'"{name} {previous}"', f'"{name} {version}"')
    text, count = re.subn(r'(\[workspace\.package\]\s*\nversion\s*=\s*)"[^"]+"', lambda match: match[1] + json.dumps(version), text, count=1)
    if count != 1:
        raise RuntimeError("Cannot stamp the workspace package version")
    manifest.write_text(text)
    lock.write_text(updated)


def resolve():
    info = release_info()
    sha = output("git", "rev-parse", "HEAD")
    is_release = "upstream_tag" in info
    if is_release:
        if not re.fullmatch(r"0\.\d+\.\d+", info["version"]):
            raise RuntimeError("Only stable semantic versions may be published")
        if info["upstream_tag"] != "rust-v" + info["version"]:
            raise RuntimeError("Upstream tag/version mismatch")
        run("git", "fetch", "--no-tags", "--depth=1", "https://github.com/openai/codex.git", "refs/tags/" + info["upstream_tag"])
        if output("git", "rev-parse", "FETCH_HEAD^{}") != info["upstream_commit"]:
            raise RuntimeError("Upstream tag no longer matches its recorded peeled SHA")
        run("git", "merge-base", "--is-ancestor", info["upstream_commit"], sha)
    else:
        info["version"] = integration_version(sha)
    with open(os.environ["GITHUB_OUTPUT"], "a") as target:
        target.write(f"sha={sha}\nversion={info['version']}\nrelease={str(is_release).lower()}\n")


def package(target):
    if target not in TARGETS:
        raise RuntimeError("Unsupported target")
    info = release_info()
    suffix = ".exe" if "windows" in target else ""
    binaries = Path(os.environ["CARGO_TARGET_DIR"]) / target / "release"
    names = ["codex", "codex-app-server", "codex-code-mode-host", "codex-exec-server", "codex-responses-api-proxy"]
    if "windows" in target:
        names += ["codex-command-runner", "codex-windows-sandbox-setup", "codex-windows-sandbox-service"]
    if "linux" in target:
        names += ["bwrap"]
    for name in names:
        if not (binaries / (name + suffix)).is_file():
            raise RuntimeError("Missing fork-built executable: " + name)
    dist = ROOT / "dist" / target
    dist.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT / "scripts"))
    from codex_package.archive import write_archive
    from codex_package.layout import validate_package_dir
    from codex_package.targets import PACKAGE_VARIANTS, TARGET_SPECS
    results = []
    for variant in ("codex", "codex-app-server"):
        with tempfile.TemporaryDirectory(prefix="fork-package-") as temp:
            folder = Path(temp) / "package"
            args = [sys.executable, str(ROOT / "scripts/build_codex_package.py"), "--target", target,
                    "--variant", variant, "--package-version", info["version"], "--package-dir", str(folder),
                    "--entrypoint-bin", str(binaries / (variant + suffix)),
                    "--code-mode-host-bin", str(binaries / ("codex-code-mode-host" + suffix)),
                    "--exec-server-bin", str(binaries / ("codex-exec-server" + suffix)), "--strip", "none", "--force"]
            if "linux" in target:
                args += ["--bwrap-bin", str(binaries / "bwrap")]
            if "windows" in target:
                args += ["--codex-command-runner-bin", str(binaries / "codex-command-runner.exe"),
                         "--codex-windows-sandbox-setup-bin", str(binaries / "codex-windows-sandbox-setup.exe")]
            run(*args)
            if "windows" in target:
                shutil.copy2(binaries / "codex-windows-sandbox-service.exe", folder / "codex-resources/codex-windows-sandbox-service.exe")
            validate_package_dir(folder, PACKAGE_VARIANTS[variant], TARGET_SPECS[target])
            stem = "codex-package" if variant == "codex" else "codex-app-server-package"
            for extension in ("tar.gz", "tar.zst", "zip") if suffix else ("tar.gz", "tar.zst"):
                write_archive(folder, dist / f"{stem}-{target}.{extension}", force=True)
            # Verify the actual archived layout and executable permissions, rather than the build tree.
            extracted = Path(temp) / "extracted"
            extracted.mkdir()
            with tarfile.open(dist / f"{stem}-{target}.tar.gz") as archive:
                archive.extractall(extracted, filter="data")
            validate_package_dir(extracted, PACKAGE_VARIANTS[variant], TARGET_SPECS[target])
            executable = str(extracted / "bin" / (variant + suffix))
            version_text = output(executable, "--version")
            if info["version"] not in version_text:
                raise RuntimeError("Packaged executable version mismatch")
            if variant == "codex":
                if "--worktree-name" not in output(executable, "--help"):
                    raise RuntimeError("Named worktree patch missing from packaged runtime")
                run(executable, "telemetry", "--help")
                run(executable, "telemetry", "status")
            else:
                run(executable, "--help")
            run(str(extracted / "codex-path" / ("rg" + suffix)), "--version")
            results.append({"variant": variant, "version_output": version_text, "status": "passed"})
    # Windows users also receive each fork-built executable directly, matching upstream naming.
    if suffix:
        for name in names:
            asset = f"{name}-{target}.exe"
            shutil.copy2(binaries / (name + suffix), dist / asset)
            with zipfile.ZipFile(dist / (asset + ".zip"), "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.write(dist / asset, asset)
    assets = {p.name: digest(p) for p in sorted(dist.iterdir()) if p.is_file()}
    metadata = {**info, "commit": output("git", "rev-parse", "HEAD"), "target": target,
                "run_id": os.environ["GITHUB_RUN_ID"], "smoke_tests": results, "assets": assets}
    write_json(dist / f"fork-release-artifact-{target}.json", metadata)


def validate_assets(dist, info, sha, run_id):
    recorded = {}
    for target in TARGETS:
        manifest = read_json(dist / f"fork-release-artifact-{target}.json")
        if (manifest["commit"], manifest.get("upstream_commit"), manifest["version"], manifest["run_id"]) != (sha, info.get("upstream_commit"), info["version"], str(run_id)):
            raise RuntimeError("Artifact provenance does not match the selected build")
        if len(manifest["smoke_tests"]) != 2 or {t.get("variant") for t in manifest["smoke_tests"]} != {"codex", "codex-app-server"} or any(t["status"] != "passed" for t in manifest["smoke_tests"]):
            raise RuntimeError("Native runtime verification is incomplete")
        required = {f"{stem}-{target}.{extension}" for stem in ("codex-package", "codex-app-server-package") for extension in ("tar.gz", "tar.zst")}
        if not required.issubset(manifest["assets"]):
            raise RuntimeError("CLI or app-server package is missing")
        for name, expected in manifest["assets"].items():
            if Path(name).name != name or digest(dist / name) != expected:
                raise RuntimeError("Artifact checksum mismatch: " + name)
            recorded[name] = expected
    files = sorted(p for p in dist.iterdir() if p.is_file())
    expected_files = set(recorded) | {f"fork-release-artifact-{t}.json" for t in TARGETS}
    if {p.name for p in files} != expected_files:
        raise RuntimeError("Unexpected or missing release assets")
    return files


def verify_published_assets(release, dist):
    assets = {a["name"]: a for a in release["assets"]}
    if set(assets) != {p.name for p in dist.iterdir()}:
        raise RuntimeError("Published release asset set does not match the verified build")
    for path in dist.iterdir():
        if assets[path.name]["size"] != path.stat().st_size or assets[path.name].get("digest") != "sha256:" + digest(path):
            raise RuntimeError("Published asset checksum verification failed: " + path.name)


def list_releases(repo):
    pages = json.loads(output("gh", "api", "--paginate", "--slurp", f"repos/{repo}/releases?per_page=100"))
    return [release for page in pages for release in page]


def find_release(repo, tag):
    result = subprocess.run(["gh", "api", f"repos/{repo}/releases/tags/{tag}"], capture_output=True, text=True)
    if result.returncode == 0:
        return json.loads(result.stdout)
    if "404" not in result.stderr:
        raise RuntimeError("Could not safely determine whether the release already exists")
    # Drafts without a created tag can be absent from the tag endpoint.
    matches = [release for release in list_releases(repo) if release["tag_name"] == tag]
    if len(matches) > 1:
        raise RuntimeError("Multiple releases claim the selected fork tag")
    return matches[0] if matches else None


def verify_tag(repo, tag, sha, *, required=False):
    result = subprocess.run(["gh", "api", f"repos/{repo}/git/ref/tags/{tag}"], capture_output=True, text=True)
    if result.returncode == 0:
        tag_object = json.loads(result.stdout)["object"]
        if tag_object["type"] != "commit" or tag_object["sha"] != sha:
            raise RuntimeError("Fork tag does not reference the verified build")
    elif "404" not in result.stderr or required:
        raise RuntimeError("Unable to verify the fork tag")


def publish(run_id):
    info = release_info()
    if "upstream_tag" not in info:
        raise RuntimeError("Integration builds cannot be published as stable releases")
    repo = os.environ["GITHUB_REPOSITORY"]
    build = json.loads(output("gh", "api", f"repos/{repo}/actions/runs/{run_id}"))
    sha = output("git", "rev-parse", "HEAD")
    if build["status"] != "completed" or build["conclusion"] != "success" or build["head_sha"] != sha:
        raise RuntimeError("Publication requires a successful complete build of this exact SHA")
    if build["path"] != ".github/workflows/integration-artifact.yml":
        raise RuntimeError("Unexpected build workflow")
    dist = ROOT / "release-assets"
    files = validate_assets(dist, info, sha, run_id)
    checksums = "".join(f"{digest(p)}  {p.name}\n" for p in files)
    (dist / "SHA256SUMS").write_text(checksums)
    upstream = json.loads(output("gh", "api", "repos/openai/codex/releases/tags/" + info["upstream_tag"]))
    if upstream["draft"] or upstream["prerelease"]:
        raise RuntimeError("Upstream release is not stable and published")
    notes = upstream["body"] or ""
    notes += "\n\n## Fork features and fixes\n\n"
    notes += "- Reusable named worktrees (`--worktree-name`).\n- External account recovery before idle turns.\n- Local telemetry capture, reporting, and skill provenance.\n- Temporary workaround: persistent SQLite log sink disabled.\n\n"
    notes += "Unsigned fork-built CLI and app-server packages for macOS Intel/Apple Silicon, Windows x64/ARM64, and Linux musl x64/ARM64. Required runtime helpers are included.\n\n"
    notes += f"Upstream: `{info['upstream_tag']}` at `{info['upstream_commit']}`. Fork source: `{sha}`.\n\n"
    notes += f"[Verified six-platform GitHub build](https://github.com/{repo}/actions/runs/{run_id}).\n"
    notes_path = ROOT / "fork-release-notes.md"
    notes_path.write_text(notes)
    tag = "fork-v" + info["version"]
    verify_tag(repo, tag, sha)
    existing = find_release(repo, tag)
    if existing is not None:
        release = existing
        if release["target_commitish"] != sha or release["prerelease"]:
            raise RuntimeError("Existing release has a different source or release type")
        if not release["draft"]:
            verify_published_assets(release, dist)
            verify_tag(repo, tag, sha, required=True)
            print(release["html_url"])
            return
        for asset in release["assets"]:
            path = dist / asset["name"]
            if Path(asset["name"]).name != asset["name"] or not path.is_file() or asset.get("digest") != "sha256:" + digest(path):
                raise RuntimeError("Existing draft asset differs; refusing replacement")
    all_releases = list_releases(repo)
    ver = lambda v: tuple(map(int, v.split(".")))
    newer = any(re.fullmatch(r"fork-v0\.\d+\.\d+", r["tag_name"]) and not r["draft"] and not r["prerelease"] and ver(r["tag_name"][6:]) > ver(info["version"]) for r in all_releases)
    if existing is None:
        # The create response is authoritative even before tag/list lookups see a draft.
        payload = {"tag_name": tag, "target_commitish": sha, "name": info["version"],
                   "body": notes, "draft": True, "prerelease": False}
        release = json.loads(output("gh", "api", "--method", "POST", f"repos/{repo}/releases",
                                    "--input", "-", input=json.dumps(payload)))
    release_id = release["id"]
    uploaded = {a["name"] for a in release["assets"]}
    missing = [str(p) for p in sorted(dist.iterdir()) if p.name not in uploaded]
    if missing:
        run("gh", "release", "upload", tag, "--repo", repo, *missing)
    release = json.loads(output("gh", "api", f"repos/{repo}/releases/{release_id}"))
    verify_published_assets(release, dist)
    run("gh", "release", "edit", tag, "--repo", repo, "--draft=false", "--prerelease=false", "--latest=" + str(not newer).lower())
    release = json.loads(output("gh", "api", f"repos/{repo}/releases/{release_id}"))
    verify_tag(repo, tag, sha, required=True)
    if release["draft"] or release["prerelease"] or release["name"] != info["version"] or release["body"] != notes:
        raise RuntimeError("Published release metadata verification failed")
    print(release["html_url"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("resolve", "stamp-version", "package", "publish"))
    parser.add_argument("--target")
    parser.add_argument("--run-id", type=int)
    args = parser.parse_args()
    if os.environ.get("GITHUB_ACTIONS") != "true":
        parser.error("Release build, package, and publication operations run on GitHub Actions only")
    if args.command == "resolve":
        resolve()
    elif args.command == "stamp-version":
        stamp_version()
    elif args.command == "package":
        package(args.target)
    else:
        publish(args.run_id)


if __name__ == "__main__":
    main()
