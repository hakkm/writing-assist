"""Unit tests for workbench scripts: generate_handoff, run_with_feedback, verify_agent."""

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
run_with_feedback = _load_script("run_with_feedback")
verify_agent = _load_script("verify_agent")


class GenerateHandoffTests(unittest.TestCase):
    def _write_json(self, path: Path, data: object) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def _write_jsonl(self, path: Path, rows: list[dict]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    def test_filters_commands_by_task_id_and_formats_with_shlex(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_json(
                root / "agent_state.json",
                {"next_action": "Run manual review on T-014", "blockers": []},
            )
            self._write_json(
                root / "outputs/verification/T-014.json",
                {"task_id": "T-014", "passed": True, "findings": []},
            )
            self._write_json(
                root / "outputs/review/T-014.json",
                {"verdict": "pass", "total": 10},
            )
            self._write_json(root / "outputs/diff_summary.json", {"touched": ["a.py"]})
            self._write_jsonl(
                root / "feedback_record.jsonl",
                [
                    {
                        "task_id": "T-010",
                        "agent_note": "T-014 mentioned in note but task_id is T-010",
                        "command": ["pytest", "old.py"],
                        "exit_code": 1,
                    },
                    {
                        "task_id": "T-014",
                        "agent_note": "tagged run",
                        "command": ["python3", "-m", "unittest", "tests/my test.py"],
                        "exit_code": 0,
                    },
                    {
                        "agent_note": "T-014 legacy note run",
                        "command": ["env", "PYTHONPATH=src", "python3", "scripts/e2e_replace_test.py"],
                        "exit_code": 1,
                    },
                    {
                        "agent_note": "T-0140 different task id prefix",
                        "command": ["echo", "nope"],
                        "exit_code": 0,
                    },
                    {
                        "agent_note": "T-014 timeout run",
                        "command": ["python3", "slow.py"],
                        "exit_code": None,
                        "error": "timeout after 30.0s",
                    },
                ],
            )

            with patch.object(generate_handoff, "ROOT", root):
                payload = generate_handoff.generate_handoff("T-014", session_id="sess-1")

            self.assertEqual(
                payload["commands_run"],
                [
                    "python3 -m unittest 'tests/my test.py'",
                    "env PYTHONPATH=src python3 scripts/e2e_replace_test.py",
                    "python3 slow.py",
                ],
            )
            self.assertEqual(
                payload["failed_attempts"],
                [
                    "env PYTHONPATH=src python3 scripts/e2e_replace_test.py -> exit 1",
                    "python3 slow.py -> error (timeout after 30.0s)",
                ],
            )

            session_json = root / "outputs/handoff/sess-1/handoff.json"
            session_md = root / "outputs/handoff/sess-1/handoff.md"
            latest_json = root / "outputs/handoff/latest.json"
            latest_md = root / "outputs/handoff/latest.md"
            self.assertTrue(session_json.exists())
            self.assertTrue(session_md.exists())
            self.assertEqual(latest_json.read_text(encoding="utf-8"), session_json.read_text(encoding="utf-8"))
            self.assertEqual(latest_md.read_text(encoding="utf-8"), session_md.read_text(encoding="utf-8"))
            self.assertIn("- python3 -m unittest 'tests/my test.py'", session_md.read_text(encoding="utf-8"))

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


class RunWithFeedbackTests(unittest.TestCase):
    def test_deterministic_tail_truncates_middle_lines(self) -> None:
        short = "\n".join(f"line {i}" for i in range(10))
        out, cut = run_with_feedback.deterministic_tail(short)
        self.assertEqual(out, short)
        self.assertEqual(cut, 0)

        long_text = "\n".join(f"line {i}" for i in range(50))
        out, cut = run_with_feedback.deterministic_tail(long_text)
        self.assertEqual(cut, 15)
        self.assertIn("...truncated 15 lines...", out)
        self.assertTrue(out.startswith("line 0\n"))
        self.assertTrue(out.endswith("line 49"))

    def test_records_success_failure_timeout_and_missing_binary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            record_path = Path(tmp) / "feedback_record.jsonl"
            with patch.object(run_with_feedback, "RECORD", record_path):
                ok = run_with_feedback.run_with_feedback(
                    [sys.executable, "-c", "print('hello')"], agent_note="ok test"
                )
                fail = run_with_feedback.run_with_feedback(
                    [sys.executable, "-c", "import sys; sys.exit(2)"], agent_note="fail test"
                )
                timed_out = run_with_feedback.run_with_feedback(
                    [sys.executable, "-c", "import time; time.sleep(5)"],
                    agent_note="timeout test",
                    timeout_s=0.1,
                )
                missing = run_with_feedback.run_with_feedback(
                    ["definitely_nonexistent_binary_xyz_123"], agent_note="missing test"
                )

            self.assertEqual(ok["exit_code"], 0)
            self.assertEqual(ok["stdout_tail"].strip(), "hello")
            self.assertEqual(fail["exit_code"], 2)
            self.assertIsNone(timed_out["exit_code"])
            self.assertIn("timeout", str(timed_out["error"]))
            self.assertIsNone(missing["exit_code"])
            self.assertTrue(missing.get("error"))

            lines = record_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 4)


class VerifyAgentTests(unittest.TestCase):
    def test_check_acceptance_detects_missing_failed_and_null_exit(self) -> None:
        feedback = [
            {"command": ["pytest", "-q"], "exit_code": 0},
            {"command": ["ruff", "check"], "exit_code": 1},
            {"command": ["sleep", "99"], "exit_code": None},
        ]
        findings = verify_agent.check_acceptance(["pytest -q", "ruff check", "mypy src"], feedback)
        codes = {f["code"] for f in findings}
        self.assertEqual(codes, {"acceptance.missing", "acceptance.failed", "feedback.null_exit"})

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

    def test_main_writes_verification_report_and_exit_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scope_dir = root / "outputs/scope/closed"
            scope_dir.mkdir(parents=True)
            (scope_dir / "T-100.json").write_text(
                json.dumps({"acceptance_criteria": ["echo ok"]}), encoding="utf-8"
            )
            (scope_dir / "T-100.report.json").write_text(
                json.dumps({"forbidden_writes": [], "off_scope_writes": []}), encoding="utf-8"
            )
            (root / "feedback_record.jsonl").write_text(
                json.dumps({"command": ["echo", "ok"], "exit_code": 0}) + "\n", encoding="utf-8"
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
            self.assertEqual(report["findings"], [])


if __name__ == "__main__":
    unittest.main()
