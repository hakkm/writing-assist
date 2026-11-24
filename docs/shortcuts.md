# Keyboard shortcuts

Use the keyboard button in the header or Ctrl+? to open shortcut help.

| Shortcut | Action |
| --- | --- |
| Ctrl+Enter | Run the active mode |
| Ctrl+1 / 2 / 3 / 4 | Grammar / Style / Summarize / Compose |
| Ctrl+L | Focus the active editor |
| Ctrl+Shift+V | Import selected text, falling back to clipboard |
| Ctrl+Shift+C | Copy the primary result when available |
| Ctrl+, | Open settings |
| Ctrl+? | Show keyboard shortcuts |
| Escape | Dismiss the window |

Selection import uses the same behavior as the header's clipboard button and updates the source text. Compose has a separate prompt editor. Ordinary Ctrl+V retains the editor's native paste behavior.

## Scope checks

Run `python3 tools/scope_check.py scope_contract.json <touched paths...>` on each agent diff. Use `--files-from` with a NUL-separated path list for arbitrary filenames. Include deleted paths and both paths of renames. Forbidden patterns take precedence; `*` matches within a directory and `**` spans directories.

CI checks the PR merge-base diff, or the push diff. The contract and checker are reviewable policy: changes to their boundaries require human approval. Runtime tool approvals are unavailable, so the agent must explicitly stop before approval-required actions.

Closed contracts ship at `outputs/scope/closed/<task_id>.json`. Copy the final contract there after verification and retain it when a new active task replaces `scope_contract.json`.

What to read next: Lesson 37 for runtime feedback linking commands to the contract; Lesson 38 for the verification gate consuming the scope report; Lesson 39 for reviewer audits of the closed archive.
