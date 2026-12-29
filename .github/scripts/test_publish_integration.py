"""Reject integration promotion without complete native verification."""

import copy
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("publish_integration", Path(__file__).with_name("publish-integration.py"))
integration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(integration)


class IntegrationPublicationTests(unittest.TestCase):
    def setUp(self):
        self.sha = "a" * 40
        self.build = {"status": "completed", "conclusion": "success", "head_sha": self.sha, "head_branch": "integration/latest", "path": ".github/workflows/integration-artifact.yml"}
        self.jobs = [{"name": name, "conclusion": "success"} for name in ("source", "verify")]
        self.jobs += [{"name": "Build and smoke-test " + target, "conclusion": "success", "runner_id": 1, "steps": [{"name": "Assemble and smoke-test native archived packages", "conclusion": "success"}]} for target in integration.release.TARGETS]

    def test_complete_native_integration_is_accepted(self):
        integration.validate_build(self.build, self.jobs, self.sha)

    def test_other_sha_or_branch_cannot_be_promoted(self):
        for field, value in (("head_sha", "b" * 40), ("head_branch", "release/fork-0.174.0"), ("conclusion", "failure"), ("status", "in_progress")):
            build = {**self.build, field: value}
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                integration.validate_build(build, self.jobs, self.sha)

    def test_missing_failed_or_unallocated_platform_cannot_be_promoted(self):
        variants = [self.jobs[:-1]]
        for changes in ({"conclusion": "cancelled"}, {"runner_id": 0}, {"steps": []}):
            jobs = copy.deepcopy(self.jobs)
            jobs[-1].update(changes)
            variants.append(jobs)
        for jobs in variants:
            with self.subTest(jobs=jobs[-1]), self.assertRaises(RuntimeError):
                integration.validate_build(self.build, jobs, self.sha)


if __name__ == "__main__":
    unittest.main()
