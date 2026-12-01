#!/usr/bin/env python3
"""End-of-session handoff packet generator. See Phase 14 · 40."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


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


def resolve_task_id(task_id: str | None) -> str:
    if task_id and task_id.strip():
        return task_id.strip()
    state = _load_json(ROOT / "agent_state.json", {})
    active = state.get("active_task_id") if isinstance(state, dict) else None
    if isinstance(active, str) and active.strip():
        return active.strip()
    board = _load_json(ROOT / "task_board.json", [])
    if isinstance(board, list) and board:
        in_progress = [t for t in board if isinstance(t, dict) and t.get("status") == "in_progress" and t.get("id")]
        if in_progress:
            return str(in_progress[-1]["id"])
        with_ids = [t for t in board if isinstance(t, dict) and t.get("id")]
        if with_ids:
            return str(with_ids[-1]["id"])
    raise ValueError("could not resolve task_id from arguments, agent_state.json, or task_board.json")


def generate_handoff(task_id: str | None = None, session_id: str | None = None) -> dict[str, object]:
    resolved_task_id = resolve_task_id(task_id)
    state = _load_json(ROOT / "agent_state.json", {})
    verdict_path = ROOT / "outputs" / "verification" / f"{resolved_task_id}.json"
    verdict = _load_json(verdict_path, {})
    _validate_required(resolved_task_id, state, verdict_path, verdict)

    review = _load_json(ROOT / "outputs" / "review" / f"{resolved_task_id}.json", {})
    diff = _load_json(ROOT / "outputs" / "diff_summary.json", {})
    changed_files = list(diff.get("touched") or state.get("touched_files") or [])
    commands_run = [str(c) for c in (verdict.get("commands_run") or [])]
    failed_attempts = [str(f) for f in (verdict.get("failed_attempts") or [])]

    payload = {
        "session_id": session_id or str(int(time.time())),
        "timestamp": time.time(),
        "task_id": resolved_task_id,
        "summary": f"task {resolved_task_id}: gate={verdict.get('passed')} review={review.get('verdict')}",
        "changed_files": changed_files,
        "commands_run": commands_run,
        "failed_attempts": failed_attempts,
        "open_risks": derive_risks(verdict, state, review),
        "next_action": str(state["next_action"]).strip(),
        "verdict_pointer": {
            "verdict": f"outputs/verification/{resolved_task_id}.json",
            "review": f"outputs/review/{resolved_task_id}.json",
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
    ap.add_argument("task_id", nargs="?", default=None)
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
