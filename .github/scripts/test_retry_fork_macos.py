"""Regression tests for selective macOS reruns. No live API calls."""

import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("retry", Path(__file__).with_name("retry-fork-macos.py"))
retry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(retry)


class RetryTests(unittest.TestCase):
    def setUp(self):
        self.sha = "a" * 40
        self.run = dict(event="workflow_dispatch", path=".github/workflows/integration-artifact.yml",
                        head_branch="release/fork-0.175.0", head_sha=self.sha, run_attempt=5,
                        status="completed", conclusion="failure")
        self.branch = {"commit": {"sha": self.sha}}
        self.jobs = {name: {"name": name, "conclusion": "success"} for name in ("source", "verify")}
        self.arm = "aarch64-apple-darwin"
        self.intel = "x86_64-apple-darwin"
        artifacts = []
        for i, target in enumerate(sorted(retry.TARGETS)):
            name = retry.PREFIX + target
            self.jobs[name] = dict(id=i, name=name, status="completed", conclusion="success",
                                   head_sha=self.sha, runner_id=42, steps=[dict(
                                       name="Assemble and smoke-test native archived packages", conclusion="success")])
            if target != self.arm:
                artifacts.append(dict(name="fork-" + target, expired=False, size_in_bytes=10,
                                      workflow_run=dict(id=42, head_sha=self.sha)))
        self.artifacts = dict(artifacts=artifacts, total_count=len(artifacts))
        self.missed = self.jobs[retry.PREFIX + self.arm]
        self.missed.update(id=101, runner_id=0, conclusion="cancelled", steps=[])
        self.capacity = [dict(message=retry.CAPACITY + " even after multiple attempts")]
        self.response = dict(jobs=list(self.jobs.values()), total_count=len(self.jobs))

    def check(self, *more):
        responses = [self.run, self.branch, self.response, self.artifacts, self.capacity, *more]
        with patch.object(retry, "api", side_effect=responses), patch.object(retry.time, "sleep"):
            return retry.check(42, self.sha, apply=True)

    @patch.object(retry.subprocess, "run")
    def test_only_missing_job_and_confirm_new_attempt(self, submit):
        fresh = dict(self.run, run_attempt=6, status="queued")
        new = [dict(j, id=102, status="queued", conclusion=None) if j is self.missed else j
               for j in self.jobs.values()]
        result = self.check(self.run, self.branch, fresh, dict(jobs=new))
        submit.assert_called_once_with(["gh", "run", "rerun", "42", "-R", retry.REPO, "--job", "101"], check=True)
        self.assertIn("attempt 6", result)
        self.assertIn("102", result)

    @patch.object(retry.subprocess, "run")
    def test_dry_run_when_both_macs_are_missing(self, submit):
        self.jobs[retry.PREFIX + self.intel].update(id=103, runner_id=0, conclusion="cancelled", steps=[])
        with patch.object(retry, "api", side_effect=[self.run, self.branch, self.response, self.artifacts,
                                                     self.capacity, self.capacity]):
            result = retry.check(42, self.sha)
        self.assertIn(self.arm, result)
        self.assertIn(self.intel, result)
        submit.assert_not_called()

    @patch.object(retry.subprocess, "run")
    def test_active_or_racing_attempt(self, submit):
        self.assertTrue(self.check(dict(self.run, run_attempt=6), self.branch).startswith("WAIT"))
        self.run.update(status="in_progress")
        self.assertTrue(self.check().startswith("WAIT"))
        submit.assert_not_called()

    @patch.object(retry.subprocess, "run")
    def test_no_silent_success_if_github_does_not_advance(self, submit):
        with self.assertRaisesRegex(RuntimeError, "no new queued jobs"):
            self.check(self.run, self.branch, *([self.run] * 12))
        submit.assert_called_once()

    @patch.object(retry.subprocess, "run")
    def test_unassigned_without_capacity_evidence(self, submit):
        self.capacity.clear()
        with self.assertRaisesRegex(RuntimeError, "Unconfirmed capacity"):
            self.check()
        submit.assert_not_called()

    @patch.object(retry.subprocess, "run")
    def test_started_failure_or_invalid_artifact(self, submit):
        self.missed.update(steps=[dict(name="compile", conclusion="failure")])
        with self.assertRaisesRegex(RuntimeError, "Non-capacity"):
            self.check()
        self.missed.update(steps=[])
        self.artifacts["artifacts"][0]["expired"] = True
        with self.assertRaisesRegex(RuntimeError, "Missing valid artifact"):
            self.check()
        submit.assert_not_called()

    @patch.object(retry.subprocess, "run")
    def test_branch_moved(self, submit):
        self.branch["commit"]["sha"] = "b" * 40
        with self.assertRaisesRegex(RuntimeError, "branch moved"):
            self.check()
        submit.assert_not_called()

    @patch.object(retry.subprocess, "run")
    def test_success_continues_to_publication(self, submit):
        self.run.update(conclusion="success")
        self.assertTrue(self.check().startswith("VERIFY_RELEASE"))
        submit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
