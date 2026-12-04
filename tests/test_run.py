import json
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import run


class TestCAROrchestrator(unittest.TestCase):

    def setUp(self):

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

        self.root = Path(self.tmp.name)
        self.run_dir = self.root / "execution"
        self.run_dir.mkdir()

        self.metadata = {
            "run_dir": str(self.run_dir),
            "project": "mock-project",
            "historical_commit": "abc123",
        }

        self.arguments = {
            "benchmark_root": self.root,
            "project": "mock-project",
            "commit": "abc123",
            "smell": "HM",
            "target_name": "example.Target",
            "agent": "codex",
            "output_root": self.root,
            "model": "mock-model",
            "timeout": 600,
        }

    def execute_scenario(
        self,
        agent_result,
        evaluation_result,
        expected,
    ):

        with (
            patch.object(
                run,
                "prepare_environment",
                return_value=self.metadata,
            ) as environment,

            patch.dict(
                run.AGENTS,
                {
                    "codex": unittest.mock.Mock(
                        return_value=agent_result
                    )
                },
            ),

            patch.object(
                run,
                "run_evaluation",
                return_value=evaluation_result,
            ) as evaluation,
        ):

            result = run.run_experiment(
                **self.arguments
            )

            self.assertEqual(
                result["status"],
                expected,
            )

            environment.assert_called_once()

            run.AGENTS["codex"].assert_called_once_with(
                self.metadata,
                "HM",
                "example.Target",
                model="mock-model",
                timeout=600,
            )

            if agent_result["status"] == "completed":
                evaluation.assert_called_once_with(
                    self.metadata,
                    "HM",
                    "example.Target",
                )
            else:
                evaluation.assert_not_called()

            summary = self.run_dir / "summary.json"
            config = self.run_dir / "experiment.json"

            self.assertTrue(summary.is_file())
            self.assertTrue(config.is_file())

            saved = json.loads(summary.read_text())
            self.assertEqual(saved, result)

            configuration = json.loads(
                config.read_text()
            )

            self.assertEqual(
                configuration["model"],
                "mock-model",
            )

            self.assertEqual(
                configuration["timeout_seconds"],
                600,
            )

            return result

    def test_success(self):

        result = self.execute_scenario(
            agent_result={
                "status": "completed",
            },
            evaluation_result={
                "status": "success",
                "evaluation_valid": True,
                "refactoring_success": True,
            },
            expected="success",
        )

        self.assertTrue(result["refactoring_success"])

    def test_target_smell_persisted(self):

        result = self.execute_scenario(
            agent_result={
                "status": "completed",
            },
            evaluation_result={
                "status": "target_smell_persisted",
                "evaluation_valid": True,
                "refactoring_success": False,
            },
            expected="target_smell_persisted",
        )

        self.assertTrue(result["evaluation_valid"])
        self.assertFalse(result["refactoring_success"])

    def test_agent_failure(self):

        self.execute_scenario(
            agent_result={
                "status": "agent_failed",
                "timed_out": False,
            },
            evaluation_result=None,
            expected="agent_failed",
        )

    def test_agent_timeout(self):

        self.execute_scenario(
            agent_result={
                "status": "timeout",
                "timed_out": True,
            },
            evaluation_result=None,
            expected="agent_timeout",
        )

    def test_environment_failure(self):

        with (
            patch.object(
                run,
                "prepare_environment",
                side_effect=RuntimeError(
                    "Mock environment failure"
                ),
            ),
            patch.object(
                run,
                "run_evaluation",
            ) as evaluation,
            patch("run.traceback.print_exc"),
        ):

            result = run.run_experiment(
                **self.arguments
            )

            self.assertEqual(
                result["status"],
                "execution_failed",
            )

            self.assertEqual(
                result["failed_step"],
                "environment",
            )

            self.assertFalse(
                result["refactoring_success"]
            )

            evaluation.assert_not_called()

            self.assertFalse(
                (self.run_dir / "summary.json").exists()
            )

            summary = Path(result["summary_path"])

            self.assertTrue(summary.is_file())

            self.assertEqual(
                json.loads(summary.read_text()),
                result,
            )

            self.assertEqual(
                summary.parent.parent,
                self.root / "_failures",
            )




class TestRetentionPolicy(unittest.TestCase):

    setUp = TestCAROrchestrator.setUp
    execute_scenario = TestCAROrchestrator.execute_scenario

    def check_retention(
        self,
        status,
        policy="artifacts",
        agent_status="completed",
        cleanup_error=False,
    ):

        self.arguments["retention"] = policy

        evaluation_dir = self.run_dir / "evaluation"
        evaluation_dir.mkdir()

        setup = {
            "historical_commit": "abc123",
            "before_tree": "mock-before",
            "after_tree": "mock-after",
        }

        (evaluation_dir / "setup.json").write_text(
            json.dumps(setup)
        )

        eligible = (
            policy == "artifacts"
            and status in {
                "success",
                "target_smell_persisted",
                "refactoring_failed",
            }
        )

        with patch.object(
            run,
            "cleanup_snapshots",
            return_value={
                "ok": True,
                "dry_run": False,
                "removed": ["workspace", "environment"],
            },
        ) as cleanup:

            if cleanup_error:
                cleanup.side_effect = RuntimeError(
                    "Mock cleanup failure"
                )

            result = self.execute_scenario(
                agent_result={
                    "status": agent_status,
                    "timed_out": agent_status == "timeout",
                },
                evaluation_result={
                    "status": status,
                    "evaluation_valid": status in {
                        "success",
                        "target_smell_persisted",
                    },
                    "refactoring_success": status == "success",
                },
                expected=status,
            )

            if eligible:

                cleanup.assert_called_once_with(
                    self.metadata,
                    setup,
                    dry_run=False,
                )

                if cleanup_error:

                    self.assertEqual(
                        result["retention"]["status"],
                        "cleanup_failed",
                    )

                    self.assertTrue(
                        (
                            self.run_dir
                            / "retention_error.log"
                        ).is_file()
                    )

                else:

                    self.assertEqual(
                        result["retention"]["status"],
                        "cleaned",
                    )

                    self.assertEqual(
                        result["retention"]["removed"],
                        ["workspace", "environment"],
                    )

            else:

                cleanup.assert_not_called()

                self.assertEqual(
                    result["retention"]["status"],
                    "preserved",
                )

                self.assertFalse(
                    result["retention"]["removed"]
                )

            self.assertEqual(
                result["retention"]["policy"],
                policy,
            )

            self.assertGreaterEqual(
                result["retention"]["elapsed_seconds"],
                0,
            )

            self.assertEqual(
                result["refactoring_success"],
                status == "success",
            )

            configuration = json.loads(
                (self.run_dir / "experiment.json").read_text()
            )

            self.assertEqual(
                configuration["retention"],
                policy,
            )

    def test_retention_success(self):
        self.check_retention("success")

    def test_retention_smell_persisted(self):
        self.check_retention("target_smell_persisted")

    def test_retention_refactoring_failed(self):
        self.check_retention("refactoring_failed")

    def test_retention_full(self):
        self.check_retention(
            "success",
            policy="full",
        )

    def test_retention_evaluation_failed(self):
        self.check_retention("evaluation_failed")

    def test_retention_agent_timeout(self):
        self.check_retention(
            "agent_timeout",
            agent_status="timeout",
        )

    def test_retention_cleanup_failed(self):
        self.check_retention(
            "success",
            cleanup_error=True,
        )


if __name__ == "__main__":
    unittest.main()
