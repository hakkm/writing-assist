# Agent workbench

## Routes

- Current task and handoff: [`agent_state.json`](agent_state.json)
- Task selection and acceptance: [`task_board.json`](task_board.json)
- Detailed rules: [`docs/agent-rules.md`](docs/agent-rules.md)

## Verification

From the repository root: `PYTHONPATH=src python3 -m unittest discover -s tests -v`
