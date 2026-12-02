"""Regression checks for the release publication trust boundary."""

import importlib.util
import json
from pathlib import Path
import tempfile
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


if __name__ == "__main__":
    unittest.main()
