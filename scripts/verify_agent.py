#!/usr/bin/env python3
"""Deterministic verification gate. Runs acceptance commands directly."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TIMEOUT_S = 120.0


def _load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve_acceptance(task_id: str) -> list[str]:
    scope = _load_json(ROOT / f"outputs/scope/closed/{task_id}.json", {})
    criteria = list(scope.get("acceptance_criteria", []) or [])
    if criteria:
        return [str(c) for c in criteria if "verify_agent.py" not in str(c)]
    board = _load_json(ROOT / "task_board.json", [])
    if isinstance(board, list):
        for item in board:
            if isinstance(item, dict) and str(item.get("id")) == task_id:
                return [
                    str(c)
                    for c in (item.get("acceptance") or [])
                    if "verify_agent.py" not in str(c)
                ]
    return []


def run_acceptance(
    accept: list[str],
    *,
    cwd: Path | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> tuple[list[dict], list[str], list[str]]:
    findings: list[dict] = []
    commands_run: list[str] = []
    failed_attempts: list[str] = []
    run_cwd = cwd or ROOT

    for cmd in accept:
        commands_run.append(cmd)
        try:
            completed = subprocess.run(
                cmd,
                shell=True,
                cwd=run_cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
            )
            if completed.returncode != 0:
                failed_attempts.append(f"{cmd} -> exit {completed.returncode}")
                findings.append(
                    {
                        "code": "acceptance.failed",
                        "severity": "block",
                        "detail": f"exit {completed.returncode} on {cmd}",
                    }
                )
        except subprocess.TimeoutExpired:
            failed_attempts.append(f"{cmd} -> timeout after {timeout_s}s")
            findings.append(
                {
                    "code": "acceptance.timeout",
                    "severity": "block",
                    "detail": f"timeout after {timeout_s}s on {cmd}",
                }
            )
    return findings, commands_run, failed_attempts


def check_scope(scope_report: dict) -> list[dict]:
    findings: list[dict] = []
    if scope_report.get("forbidden_writes"):
        findings.append(
            {
                "code": "scope.forbidden",
                "severity": "block",
                "detail": f"forbidden writes: {scope_report['forbidden_writes']}",
            }
        )
    if scope_report.get("off_scope_writes"):
        findings.append(
            {
                "code": "scope.off_scope",
                "severity": "warn",
                "detail": f"off-scope writes: {scope_report['off_scope_writes']}",
            }
        )
    return findings


def check_rules(rule_report: list[dict]) -> list[dict]:
    return [
        {
            "code": "rule.failed",
            "severity": "block",
            "detail": f"rule failed: {row.get('slug')}",
        }
        for row in rule_report
        if not row.get("passed")
    ]


def run_checks(task_id: str, *, timeout_s: float = DEFAULT_TIMEOUT_S) -> dict[str, object]:
    accept = _resolve_acceptance(task_id)
    scope_report = _load_json(ROOT / f"outputs/scope/closed/{task_id}.report.json", {})
    rule_report = _load_json(ROOT / "outputs/rule_report.json", [])
    accept_findings, commands_run, failed_attempts = run_acceptance(
        accept, cwd=ROOT, timeout_s=timeout_s
    )
    findings = accept_findings + check_scope(scope_report) + check_rules(rule_report)
    return {
        "task_id": task_id,
        "passed": not any(f["severity"] == "block" for f in findings),
        "commands_run": commands_run,
        "failed_attempts": failed_attempts,
        "findings": findings,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("task_id")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S)
    args = ap.parse_args()
    report = run_checks(args.task_id, timeout_s=args.timeout)
    out = ROOT / "outputs" / "verification" / f"{args.task_id}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if not report["passed"]:
        print("verification failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
