"""Unit tests for workbench scripts: generate_handoff and verify_agent."""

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


generate_handoff = _load_script("generate_handoff")
verify_agent = _load_script("verify_agent")


class GenerateHandoffTests(unittest.TestCase):
    def _write_json(self, path: Path, data: object) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def test_reads_commands_from_verification_receipt_and_writes_latest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_json(
                root / "agent_state.json",
                {"next_action": "Run manual review on T-014", "blockers": []},
            )
            self._write_json(
                root / "outputs/verification/T-014.json",
                {
                    "task_id": "T-014",
                    "passed": False,
                    "commands_run": ["python3 -m unittest", "python3 scripts/e2e_replace_test.py"],
                    "failed_attempts": ["python3 scripts/e2e_replace_test.py -> exit 1"],
                    "findings": [{"code": "acceptance.failed", "severity": "block", "detail": "exit 1"}],
                },
            )
            self._write_json(
                root / "outputs/review/T-014.json",
                {"verdict": "pass", "total": 10},
            )
            self._write_json(root / "outputs/diff_summary.json", {"touched": ["a.py"]})

            with patch.object(generate_handoff, "ROOT", root):
                payload = generate_handoff.generate_handoff("T-014", session_id="sess-1")

            self.assertEqual(
                payload["commands_run"],
                ["python3 -m unittest", "python3 scripts/e2e_replace_test.py"],
            )
            self.assertEqual(
                payload["failed_attempts"],
                ["python3 scripts/e2e_replace_test.py -> exit 1"],
            )

            session_json = root / "outputs/handoff/sess-1/handoff.json"
            session_md = root / "outputs/handoff/sess-1/handoff.md"
            latest_json = root / "outputs/handoff/latest.json"
            latest_md = root / "outputs/handoff/latest.md"
            self.assertTrue(session_json.exists())
            self.assertTrue(session_md.exists())
            self.assertEqual(latest_json.read_text(encoding="utf-8"), session_json.read_text(encoding="utf-8"))
            self.assertEqual(latest_md.read_text(encoding="utf-8"), session_md.read_text(encoding="utf-8"))
            self.assertIn("- python3 -m unittest", session_md.read_text(encoding="utf-8"))

    def test_fails_closed_when_verification_receipt_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_json(root / "agent_state.json", {"next_action": "Proceed"})
            with (
                patch.object(generate_handoff, "ROOT", root),
                patch.object(sys, "argv", ["generate_handoff.py", "T-099"]),
                redirect_stderr(io.StringIO()) as err,
            ):
                code = generate_handoff.main()
            self.assertEqual(code, 1)
            self.assertIn("outputs/verification/T-099.json", err.getvalue())

    def test_fails_closed_when_next_action_missing_or_blank(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_json(root / "agent_state.json", {"next_action": "   "})
            self._write_json(
                root / "outputs/verification/T-014.json",
                {"task_id": "T-014", "passed": True, "findings": []},
            )
            with patch.object(generate_handoff, "ROOT", root):
                with self.assertRaises(ValueError) as ctx:
                    generate_handoff.generate_handoff("T-014")
            self.assertIn("agent_state.json:next_action", str(ctx.exception))

    def test_falls_back_to_state_touched_files_when_diff_summary_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_json(
                root / "agent_state.json",
                {
                    "next_action": "Review changes",
                    "touched_files": ["scripts/generate_handoff.py"],
                    "blockers": ["waiting on token"],
                },
            )
            self._write_json(
                root / "outputs/verification/T-015.json",
                {
                    "task_id": "T-015",
                    "passed": True,
                    "findings": [{"severity": "warn", "detail": "off-scope write"}],
                },
            )
            self._write_json(
                root / "outputs/review/T-015.json",
                {"verdict": "soft_fail", "total": 6},
            )
            with patch.object(generate_handoff, "ROOT", root):
                payload = generate_handoff.generate_handoff("T-015", session_id="sess-2")
            self.assertEqual(payload["changed_files"], ["scripts/generate_handoff.py"])
            self.assertEqual(len(payload["open_risks"]), 3)

    def test_zero_arg_resolves_from_active_task_id_then_task_board(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_json(
                root / "agent_state.json",
                {"active_task_id": "T-020", "next_action": "Continue T-020"},
            )
            self._write_json(
                root / "outputs/verification/T-020.json",
                {"task_id": "T-020", "passed": True, "findings": []},
            )
            with (
                patch.object(generate_handoff, "ROOT", root),
                patch.object(sys, "argv", ["generate_handoff.py", "--session-id", "sess-active"]),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(generate_handoff.main(), 0)
            latest = json.loads((root / "outputs/handoff/latest.json").read_text(encoding="utf-8"))
            self.assertEqual(latest["task_id"], "T-020")

            self._write_json(
                root / "agent_state.json",
                {"active_task_id": None, "next_action": "Review T-021"},
            )
            self._write_json(
                root / "task_board.json",
                [
                    {"id": "T-020", "status": "done"},
                    {"id": "T-021", "status": "in_progress"},
                    {"id": "T-022", "status": "todo"},
                ],
            )
            self._write_json(
                root / "outputs/verification/T-021.json",
                {"task_id": "T-021", "passed": True, "findings": []},
            )
            with patch.object(generate_handoff, "ROOT", root):
                payload = generate_handoff.generate_handoff(session_id="sess-board")
            self.assertEqual(payload["task_id"], "T-021")

            (root / "task_board.json").unlink()
            with patch.object(generate_handoff, "ROOT", root):
                with self.assertRaises(ValueError):
                    generate_handoff.resolve_task_id(None)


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
