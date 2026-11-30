#!/usr/bin/env python3
"""End-of-session handoff packet generator. See Phase 14 · 40."""

from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def format_command(cmd: object) -> str:
    if isinstance(cmd, list):
        return shlex.join(str(part) for part in cmd)
    return str(cmd)


def filter_feedback_for_task(feedback: list[dict], task_id: str) -> list[dict]:
    pattern = re.compile(rf"\b{re.escape(task_id)}\b")
    matched: list[dict] = []
    for record in feedback:
        record_task_id = record.get("task_id")
        if record_task_id is not None:
            if str(record_task_id) == task_id:
                matched.append(record)
            continue
        note = str(record.get("agent_note") or "")
        if pattern.search(note):
            matched.append(record)
    return matched


def _format_failed_attempt(record: dict) -> str:
    cmd = format_command(record.get("command", ""))
    exit_code = record.get("exit_code")
    if exit_code is None:
        error = record.get("error") or "null exit"
        return f"{cmd} -> error ({error})"
    return f"{cmd} -> exit {exit_code}"


def derive_risks(verdict: dict, state: dict, review: dict) -> list[dict[str, str]]:
    risks: list[dict[str, str]] = []
    for f in verdict.get("findings", []) or []:
        if isinstance(f, dict) and f.get("severity") in ("warn", "block"):
            risks.append({"severity": str(f.get("severity")), "detail": str(f.get("detail"))})
    for blocker in state.get("blockers") or []:
        risks.append({"severity": "warn", "detail": f"open blocker: {blocker}"})
    try:
        total = int(review.get("total", 10))
    except (TypeError, ValueError):
        total = 10
    if total < 7:
        risks.append({"severity": "warn", "detail": f"review total {review.get('total')} below 7"})
    return risks


def _validate_required(task_id: str, state: dict, verdict_path: Path, verdict: dict) -> None:
    missing: list[str] = []
    if not verdict_path.exists() or "passed" not in verdict:
        missing.append(f"verification receipt (outputs/verification/{task_id}.json)")
    next_action = state.get("next_action")
    if not isinstance(next_action, str) or not next_action.strip():
        missing.append("agent_state.json:next_action")
    if missing:
        raise ValueError(f"missing required handoff fields: {', '.join(missing)}")


def generate_handoff(task_id: str, session_id: str | None = None) -> dict[str, object]:
    state = _load_json(ROOT / "agent_state.json", {})
    verdict_path = ROOT / "outputs" / "verification" / f"{task_id}.json"
    verdict = _load_json(verdict_path, {})
    _validate_required(task_id, state, verdict_path, verdict)

    review = _load_json(ROOT / "outputs" / "review" / f"{task_id}.json", {})
    feedback = filter_feedback_for_task(_load_jsonl(ROOT / "feedback_record.jsonl"), task_id)
    diff = _load_json(ROOT / "outputs" / "diff_summary.json", {})
    changed_files = list(diff.get("touched") or state.get("touched_files") or [])

    payload = {
        "session_id": session_id or str(int(time.time())),
        "timestamp": time.time(),
        "task_id": task_id,
        "summary": f"task {task_id}: gate={verdict.get('passed')} review={review.get('verdict')}",
        "changed_files": changed_files,
        "commands_run": [format_command(r.get("command", "")) for r in feedback],
        "failed_attempts": [
            _format_failed_attempt(r)
            for r in feedback if r.get("exit_code") != 0
        ],
        "open_risks": derive_risks(verdict, state, review),
        "next_action": str(state["next_action"]).strip(),
        "verdict_pointer": {
            "verdict": f"outputs/verification/{task_id}.json",
            "review": f"outputs/review/{task_id}.json",
        },
    }
    handoff_root = ROOT / "outputs" / "handoff"
    out = handoff_root / payload["session_id"]
    out.mkdir(parents=True, exist_ok=True)
    rendered_json = json.dumps(payload, indent=2) + "\n"
    rendered_md = _render_markdown(payload)
    (out / "handoff.json").write_text(rendered_json, encoding="utf-8")
    (out / "handoff.md").write_text(rendered_md, encoding="utf-8")
    (handoff_root / "latest.json").write_text(rendered_json, encoding="utf-8")
    (handoff_root / "latest.md").write_text(rendered_md, encoding="utf-8")
    return payload


def _render_markdown(p: dict[str, object]) -> str:
    def bullets(items):
        return [f"- {x}" for x in items] or ["- none"]
    lines = [
        f"# Handoff: {p['task_id']}",
        "",
        f"**Summary.** {p['summary']}",
        "",
        "## Changed files",
        *bullets(p["changed_files"]),
        "",
        "## Commands run",
        *bullets(p["commands_run"]),
        "",
        "## Failed attempts",
        *bullets(p["failed_attempts"]),
        "",
        "## Open risks",
        *bullets([f"[{r['severity']}] {r['detail']}" for r in p["open_risks"]]),
        "",
        "## Next action",
        str(p["next_action"]),
        "",
        "## Receipts",
        f"- verdict: `{p['verdict_pointer']['verdict']}`",
        f"- review:  `{p['verdict_pointer']['review']}`",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("task_id")
    ap.add_argument("--session-id", default=None)
    args = ap.parse_args()
    try:
        payload = generate_handoff(args.task_id, args.session_id)
    except Exception as exc:
        print(f"handoff failed: {exc}", file=sys.stderr)
        return 1
    print(f"wrote outputs/handoff/{payload['session_id']}/{{handoff.json,handoff.md}}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
