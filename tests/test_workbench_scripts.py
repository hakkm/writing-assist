"""Unit tests for workbench scripts: verify_agent."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"


def _load_script(name: str):
    path = SCRIPTS_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"workbench_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


verify_agent = _load_script("verify_agent")


class VerifyAgentTests(unittest.TestCase):
    def test_run_acceptance_executes_commands_and_detects_failure_and_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ok_cmd = f"{sys.executable} -c \"print('ok')\""
            fail_cmd = f"{sys.executable} -c \"import sys; sys.exit(2)\""
            slow_cmd = f"{sys.executable} -c \"import time; time.sleep(5)\""
            findings, commands_run, failed_attempts = verify_agent.run_acceptance(
                [ok_cmd, fail_cmd, slow_cmd],
                cwd=Path(tmp),
                timeout_s=0.1,
            )
            self.assertEqual(commands_run, [ok_cmd, fail_cmd, slow_cmd])
            self.assertEqual(len(failed_attempts), 2)
            self.assertEqual({f["code"] for f in findings}, {"acceptance.failed", "acceptance.timeout"})

    def test_check_scope_and_rules(self) -> None:
        scope_findings = verify_agent.check_scope(
            {"forbidden_writes": ["pyproject.toml"], "off_scope_writes": ["README.md"]}
        )
        self.assertEqual(
            {(f["code"], f["severity"]) for f in scope_findings},
            {("scope.forbidden", "block"), ("scope.off_scope", "warn")},
        )
        rule_findings = verify_agent.check_rules(
            [{"slug": "tests_pass", "passed": True}, {"slug": "state_fresh", "passed": False}]
        )
        self.assertEqual(len(rule_findings), 1)
        self.assertEqual(rule_findings[0]["code"], "rule.failed")

    def test_main_runs_acceptance_and_writes_verification_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scope_dir = root / "outputs/scope/closed"
            scope_dir.mkdir(parents=True)
            cmd = f"{sys.executable} -c \"print('ok')\""
            (scope_dir / "T-100.json").write_text(
                json.dumps({"acceptance_criteria": [cmd]}), encoding="utf-8"
            )
            (scope_dir / "T-100.report.json").write_text(
                json.dumps({"forbidden_writes": [], "off_scope_writes": []}), encoding="utf-8"
            )
            with (
                patch.object(verify_agent, "ROOT", root),
                patch.object(sys, "argv", ["verify_agent.py", "T-100"]),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                code = verify_agent.main()

            self.assertEqual(code, 0)
            report_path = root / "outputs/verification/T-100.json"
            self.assertTrue(report_path.exists())
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertTrue(report["passed"])
            self.assertEqual(report["commands_run"], [cmd])
            self.assertEqual(report["failed_attempts"], [])
            self.assertEqual(report["findings"], [])


if __name__ == "__main__":
    unittest.main()
