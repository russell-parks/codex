"""Exercise the exact-source and artifact reuse checks without GitHub."""

import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("check", Path(__file__).with_name("check-fork-build.py"))
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


class BuildReuseTests(unittest.TestCase):
    def setUp(self):
        self.branch = "release/fork-0.175.0"
        self.sha = "a" * 40
        self.tag = "fork-v0.175.0"
        self.run = dict(head_sha=self.sha, head_branch=self.branch, id=5, html_url="run")
        self.assets = [dict(name="fork-" + t, expired=False, size_in_bytes=1) for t in check.release.TARGETS]

    def lookup(self, published=None):
        with patch.object(check, "api", side_effect=[
            published or [], {"workflow_runs": [self.run]}, {"artifacts": self.assets}
        ]):
            return check.reusable_build("owner/fork", self.sha, self.branch, self.tag)

    def test_reuse_all_six_from_one_success(self):
        self.assertEqual(self.lookup(), "run")

    def test_expired_partial_empty_or_verification_only(self):
        self.assets[0]["expired"] = True
        self.assertIsNone(self.lookup())
        self.assets[0].update(expired=False, size_in_bytes=0)
        self.assertIsNone(self.lookup())
        self.assets.pop(0)
        self.assertIsNone(self.lookup())
        self.assets.clear()
        self.assertIsNone(self.lookup())

    def test_wrong_source_or_branch(self):
        self.run["head_sha"] = "b" * 40
        self.assertIsNone(self.lookup())
        self.run.update(head_sha=self.sha, head_branch="main")
        self.assertIsNone(self.lookup())

    def test_published_release_requires_matching_tag(self):
        item = dict(tag_name=self.tag, target_commitish=self.sha, draft=False, html_url="published")
        with patch.object(check.release, "verify_tag") as verify:
            self.assertEqual(self.lookup([item]), "published")
            verify.assert_called_once_with("owner/fork", self.tag, self.sha, required=True)
        item["target_commitish"] = "b" * 40
        with self.assertRaisesRegex(RuntimeError, "different source"):
            self.lookup([item])

    def test_wrong_workflow_ref_rejected_before_build(self):
        with patch.dict(os.environ, SOURCE_SHA=self.sha, GITHUB_SHA=self.sha,
                        GITHUB_REF_NAME="ci/integration-artifact", GITHUB_REF_TYPE="branch",
                        SOURCE_VERSION="0.175.0", STABLE_SOURCE="true"):
            with self.assertRaisesRegex(RuntimeError, "release/fork-0.175.0"):
                check.main()
