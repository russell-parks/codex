"""Regression checks for the release publication trust boundary."""

import importlib.util
import json
import os
from pathlib import Path
import tempfile
import tomllib
from types import SimpleNamespace
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("fork_release", Path(__file__).with_name("fork-release.py"))
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class ArtifactValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dist = Path(self.temp.name)
        self.info = {"version": "0.167.1", "upstream_commit": "a" * 40}
        self.sha = "b" * 40
        for target in release.TARGETS:
            assets = {}
            for stem in ("codex-package", "codex-app-server-package"):
                for extension in ("tar.gz", "tar.zst"):
                    path = self.dist / f"{stem}-{target}.{extension}"
                    path.write_bytes(b"verified build artifact")
                    assets[path.name] = release.digest(path)
            release.write_json(self.dist / f"fork-release-artifact-{target}.json", {
                **self.info, "commit": self.sha, "run_id": "123", "assets": assets,
                "smoke_tests": [{"variant": v, "status": "passed"} for v in ("codex", "codex-app-server")],
            })

    def validate(self):
        return release.validate_assets(self.dist, self.info, self.sha, 123)

    def test_complete_six_platform_build_is_accepted(self):
        self.assertEqual(len(self.validate()), 30)

    def test_corrupted_download_cannot_be_published(self):
        next(self.dist.glob("*.tar.gz")).write_bytes(b"corrupted")
        with self.assertRaisesRegex(RuntimeError, "checksum"):
            self.validate()

    def test_missing_platform_is_rejected(self):
        next(self.dist.glob("fork-release-artifact-*.json")).unlink()
        with self.assertRaises(FileNotFoundError):
            self.validate()

    def test_other_build_commit_is_rejected(self):
        self.sha = "c" * 40
        with self.assertRaisesRegex(RuntimeError, "provenance"):
            self.validate()

    def test_unrecorded_asset_is_rejected(self):
        (self.dist / "unexpected.exe").write_bytes(b"unverified")
        with self.assertRaisesRegex(RuntimeError, "Unexpected"):
            self.validate()

    def test_duplicate_cli_smoke_test_does_not_replace_app_server_test(self):
        path = next(self.dist.glob("fork-release-artifact-*.json"))
        manifest = json.loads(path.read_text())
        manifest["smoke_tests"][1]["variant"] = "codex"
        release.write_json(path, manifest)
        with self.assertRaisesRegex(RuntimeError, "verification"):
            self.validate()


class ReleaseLookupTests(unittest.TestCase):
    def test_draft_without_tag_is_found_in_release_listing(self):
        draft = {"id": 123, "tag_name": "fork-v0.167.1", "draft": True, "assets": []}
        missing_tag = SimpleNamespace(returncode=1, stderr="gh: Not Found (HTTP 404)")
        with patch.object(release.subprocess, "run", return_value=missing_tag):
            with patch.object(release, "output", return_value=json.dumps([[draft]])):
                self.assertEqual(release.find_release("owner/repo", draft["tag_name"]), draft)

    def test_missing_tag_does_not_match_an_unrelated_draft(self):
        missing_tag = SimpleNamespace(returncode=1, stderr="gh: Not Found (HTTP 404)")
        with patch.object(release.subprocess, "run", return_value=missing_tag):
            with patch.object(release, "output", return_value=json.dumps([[{"tag_name": "fork-v0.167.0"}]])):
                self.assertIsNone(release.find_release("owner/repo", "fork-v0.167.1"))

    def test_other_commit_tag_is_rejected_when_resuming_a_draft(self):
        wrong_tag = SimpleNamespace(returncode=0, stdout=json.dumps({"object": {"type": "commit", "sha": "c" * 40}}))
        with patch.object(release.subprocess, "run", return_value=wrong_tag):
            with self.assertRaisesRegex(RuntimeError, "verified build"):
                release.verify_tag("owner/repo", "fork-v0.167.1", "b" * 40)

    def test_published_release_requires_its_tag(self):
        missing_tag = SimpleNamespace(returncode=1, stderr="gh: Not Found (HTTP 404)")
        with patch.object(release.subprocess, "run", return_value=missing_tag):
            with self.assertRaisesRegex(RuntimeError, "verify the fork tag"):
                release.verify_tag("owner/repo", "fork-v0.167.1", "b" * 40, required=True)

    def test_lookup_server_error_cannot_create_another_release(self):
        unavailable = SimpleNamespace(returncode=1, stderr="gh: Server Error (HTTP 503)")
        with patch.object(release.subprocess, "run", return_value=unavailable):
            with self.assertRaisesRegex(RuntimeError, "safely determine"):
                release.find_release("owner/repo", "fork-v0.167.1")


class IntegrationVersionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sha = "a" * 40
        self.version = "0.174.0+fork." + self.sha
        self.addCleanup(patch.stopall)
        patch.object(release, "ROOT", self.root).start()
        patch.object(release, "output", return_value=self.sha).start()
        patch.dict(os.environ, {"FORK_INTEGRATION_VERSION": self.version}).start()
        cargo = self.root / "codex-rs"
        cargo.mkdir()
        (cargo / "Cargo.toml").write_text('[workspace]\nmembers = ["cli", "app-server"]\n[workspace.package]\nversion = "0.0.0"\n[workspace.dependencies]\ntest_support = { path = "support" }\n')
        for folder, name in (("cli", "codex-cli"), ("app-server", "codex-app-server"), ("support", "test_support")):
            (cargo / folder).mkdir()
            (cargo / folder / "Cargo.toml").write_text(f'[package]\nname = "{name}"\nversion.workspace = true\n')
        (cargo / "Cargo.lock").write_text('version = 4\n\n[[package]]\nname = "codex-cli"\nversion = "0.0.0"\ndependencies = ["codex-app-server 0.0.0"]\n\n[[package]]\nname = "codex-app-server"\nversion = "0.0.0"\n\n[[package]]\nname = "test_support"\nversion = "0.0.0"\n\n[[package]]\nname = "external"\nversion = "0.0.0"\nsource = "registry+https://github.com/rust-lang/crates.io-index"\nchecksum = "unchanged"\n')

    def test_runtime_and_lock_stamp_keep_external_dependencies_unchanged(self):
        lock = self.root / "codex-rs/Cargo.lock"
        before = tomllib.loads(lock.read_text())["package"][-1]
        release.stamp_version()
        self.assertEqual(release.release_info()["version"], self.version)
        packages = tomllib.loads(lock.read_text())["package"]
        self.assertEqual(packages[-1], before)
        self.assertEqual([p["version"] for p in packages[:3]], [self.version] * 3)
        self.assertEqual(packages[0]["dependencies"], ["codex-app-server " + self.version])
        once = lock.read_bytes()
        release.stamp_version()
        self.assertEqual(lock.read_bytes(), once)

    def test_another_fork_commit_cannot_be_stamped(self):
        with patch.dict(os.environ, {"FORK_INTEGRATION_VERSION": "0.174.0+fork." + "b" * 40}):
            with self.assertRaisesRegex(RuntimeError, "exact fork commit"):
                release.stamp_version()

    def test_legacy_snapshot_can_still_be_published_without_relabeling(self):
        with patch.dict(os.environ, {"FORK_INTEGRATION_VERSION": ""}):
            self.assertEqual(release.release_info(), {"version": "0.0.0"})

    def test_stable_release_version_is_not_overridden(self):
        (self.root / ".codex").mkdir()
        release.write_json(self.root / ".codex/fork-release.json", {"version": "0.174.0", "upstream_tag": "rust-v0.174.0"})
        manifest = self.root / "codex-rs/Cargo.toml"
        manifest.write_text(manifest.read_text().replace('version = "0.0.0"', 'version = "0.174.0"'))
        self.assertEqual(release.release_info()["version"], "0.174.0")

    def test_only_stable_upstream_ancestors_select_the_display_version(self):
        remote = "b" * 40
        older = "c" * 40
        refs = f'{remote}\trefs/tags/rust-v0.175.0\n{older}\trefs/tags/rust-v0.174.0\n{remote}\trefs/tags/rust-v0.176.0-alpha.1\n'
        with patch.object(release, "output", side_effect=[refs, remote, older]), patch.object(release, "run") as fetch:
            with patch.object(release, "upstream_release_is_contained", side_effect=[False, True]):
                self.assertEqual(release.integration_version(self.sha), self.version)
        self.assertEqual(fetch.call_count, 2)

    def test_no_upstream_ancestor_fails_instead_of_reporting_zero(self):
        with patch.object(release, "output", return_value=""):
            with self.assertRaisesRegex(RuntimeError, "No stable upstream"):
                release.integration_version(self.sha)

    def test_upstream_version_only_release_accepts_contained_parent(self):
        parent = "c" * 40
        before = '[workspace.package]\nversion = "0.0.0"\n'
        after = before.replace('"0.0.0"', '"0.174.0"')
        with patch.object(release, "output", side_effect=[self.sha + " " + parent, "codex-rs/Cargo.toml", before, after]):
            with patch.object(release.subprocess, "run", side_effect=[SimpleNamespace(returncode=1), SimpleNamespace(returncode=0)]):
                self.assertTrue(release.upstream_release_is_contained(self.sha, "0.174.0", "b" * 40))

    def test_upstream_release_with_code_changes_is_not_a_version_only_commit(self):
        with patch.object(release, "output", side_effect=[self.sha + " " + "c" * 40, "codex-rs/Cargo.toml\ncodex-rs/cli/src/main.rs"]):
            with patch.object(release.subprocess, "run", return_value=SimpleNamespace(returncode=1)):
                self.assertFalse(release.upstream_release_is_contained(self.sha, "0.174.0", "b" * 40))

    def test_other_manifest_changes_cannot_disguise_a_version_only_commit(self):
        before = '[workspace.package]\nversion = "0.0.0"\n'
        after = before.replace('"0.0.0"', '"0.174.0"') + 'edition = "2024"\n'
        with patch.object(release, "output", side_effect=[self.sha + " " + "c" * 40, "codex-rs/Cargo.toml", before, after]):
            with patch.object(release.subprocess, "run", return_value=SimpleNamespace(returncode=1)):
                self.assertFalse(release.upstream_release_is_contained(self.sha, "0.174.0", "b" * 40))


if __name__ == "__main__":
    unittest.main()
