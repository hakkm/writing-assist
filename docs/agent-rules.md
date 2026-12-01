# Agent Rules

## startup/state-file-fresh
- category: startup
- check: state_file_fresh
Agent must read agent_state.json before any tool call.

## startup/active-task-required
- category: startup
- check: active_task_required
Never edit repository files while `active_task_id` in `agent_state.json` is `null`. For every new user request (including small bugfixes), first append a `T-XXX` entry to `task_board.json` with `status: "in_progress"` and explicit `acceptance` commands (including `python3 scripts/verify_agent.py T-XXX`), and set `"active_task_id": "T-XXX"` in `agent_state.json` before modifying any files.

## forbidden/no-out-of-scope-writes
- category: forbidden
- check: no_out_of_scope_writes
Never edit a file outside the active task's scope contract.

## done/tests-pass
- category: definition_of_done
- check: tests_pass
A task is done only when `python3 scripts/verify_agent.py <task_id>` runs every acceptance command, exits zero, and writes `outputs/verification/<task_id>.json` before committing. For capture/daemon/replace changes, acceptance must include the real GUI E2E harness (`PYTHONPATH=src python3 scripts/e2e_replace_test.py`), not unit tests alone.

## done/followup-review-or-human
- category: definition_of_done
- check: followup_owners_queued
Default new tasks to `"owner": "builder"`. On completion, append a follow-up `"status": "todo"` task to `task_board.json` only when triggered:
- `"owner": "reviewer"` — for large refactors or core capture/portal/clipboard changes (>3 files or >200 changed lines), evaluated against `docs/reviewer-rubric.md`.
- `"owner": "human"` — when verification requires a manual OS/desktop check that automated tests cannot cover (e.g., GNOME shortcut feel, first-time portal permission dialog, or cross-app testing).

## uncertainty/open-question-note
- category: uncertainty
- check: opened_question_when_unsure
When confidence is below threshold, open a question note instead of guessing.

## approval/new-dependency
- category: approval
- check: new_dependency_approved
Adding a runtime dependency requires explicit human approval.
