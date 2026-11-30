# Agent workbench

## Startup

Before editing or launching the app, run:

```bash
python3 scripts/init_agent.py
```

This checks the Python runtime, dependencies, GTK4/Libadwaita bindings, and an active GUI display session (so headless/VPS environments fail fast instead of breaking at launch), don't continue reading files.

## Read Before Acting

1. [`agent_state.json`](agent_state.json) — where the last session stopped.
2. [`task_board.json`](task_board.json) — what is in flight, what is next.
3. [`docs/agent-rules.md`](docs/agent-rules.md) — startup, forbidden, done, uncertainty, approval.
4. [`docs/reliability-policy.md`](docs/reliability-policy.md) — failure modes this workbench is designed to absorb.
5. [`docs/handoff-protocol.md`](docs/handoff-protocol.md) — what session end must produce.
6. [`docs/reviewer-rubric.md`](docs/reviewer-rubric.md) — how completed work is judged.

## Scripts & Schemas

- Startup probe: [`scripts/init_agent.py`](scripts/init_agent.py)
- Command runner (logs to `feedback_record.jsonl`): [`scripts/run_with_feedback.py`](scripts/run_with_feedback.py)
- Verification gate: [`scripts/verify_agent.py`](scripts/verify_agent.py)
- Handoff generator: [`scripts/generate_handoff.py`](scripts/generate_handoff.py)
- Schemas: [`schemas/`](schemas/)

## Verification

From the repository root:
- Unit tests: `PYTHONPATH=src python3 -m unittest discover -s tests -v`
- Real GUI E2E (Wayland/GTK4 multi-run capture + in-place replace): `python3 scripts/run_with_feedback.py --note "E2E replace" -- env PYTHONPATH=src python3 scripts/e2e_replace_test.py`

For any change affecting selection capture, daemon activation, clipboard handling, or in-place replacement, **both** unit tests and the E2E harness must pass before handing off for human review.

Pack version: 1.0.0
