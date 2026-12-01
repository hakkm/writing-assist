#!/usr/bin/env python3
"""Compact task_board.json by archiving older done tasks to cold JSONL storage.

Keeps all non-done tasks (todo, in_progress, blocked, etc.) plus the most
recent ``--keep-done`` done tasks in ``task_board.json`` so startup context
stays bounded while preserving the highest ``T-XXX`` task ID.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BOARD_PATH = ROOT / "task_board.json"
ARCHIVE_PATH = ROOT / "outputs" / "archive" / "task_board_archive.jsonl"
DEFAULT_KEEP_DONE = 3


def _load_archived_ids(archive_path: Path) -> set[str]:
    if not archive_path.exists():
        return set()
    ids: set[str] = set()
    for line in archive_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        task_id = row.get("id")
        if isinstance(task_id, str):
            ids.add(task_id)
    return ids


def compact_task_board(
    board_path: Path = BOARD_PATH,
    archive_path: Path = ARCHIVE_PATH,
    *,
    keep_done: int = DEFAULT_KEEP_DONE,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Archive older done tasks beyond ``keep_done`` and rewrite the hot board."""
    if keep_done < 0:
        raise ValueError("keep_done must be >= 0")

    tasks = json.loads(board_path.read_text(encoding="utf-8"))
    if not isinstance(tasks, list):
        raise ValueError(f"{board_path} must contain a JSON array of tasks")

    done_indices = [idx for idx, row in enumerate(tasks) if row.get("status") == "done"]
    if keep_done == 0:
        to_archive_indices = set(done_indices)
    elif len(done_indices) > keep_done:
        to_archive_indices = set(done_indices[:-keep_done])
    else:
        to_archive_indices = set()

    archived_rows = [tasks[idx] for idx in range(len(tasks)) if idx in to_archive_indices]
    kept_rows = [tasks[idx] for idx in range(len(tasks)) if idx not in to_archive_indices]

    newly_archived_ids: list[str] = []
    if archived_rows and not dry_run:
        existing_ids = _load_archived_ids(archive_path)
        archive_path.parent.mkdir(parents=True, exist_ok=True)
        with archive_path.open("a", encoding="utf-8") as fh:
            for row in archived_rows:
                tid = row.get("id")
                if isinstance(tid, str) and tid in existing_ids:
                    continue
                fh.write(json.dumps(row) + "\n")
                if isinstance(tid, str):
                    existing_ids.add(tid)
                    newly_archived_ids.append(tid)
        board_path.write_text(json.dumps(kept_rows, indent=2) + "\n", encoding="utf-8")
    elif archived_rows:
        newly_archived_ids = [
            str(row.get("id")) for row in archived_rows if row.get("id") is not None
        ]

    return {
        "archived_count": len(archived_rows),
        "archived_ids": newly_archived_ids,
        "kept_total": len(kept_rows),
        "kept_done": sum(1 for row in kept_rows if row.get("status") == "done"),
        "kept_active": sum(1 for row in kept_rows if row.get("status") != "done"),
        "dry_run": dry_run,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Compact task_board.json into cold archive.")
    ap.add_argument(
        "--keep-done",
        type=int,
        default=DEFAULT_KEEP_DONE,
        help=f"Number of most recent done tasks to keep in task_board.json (default: {DEFAULT_KEEP_DONE}).",
    )
    ap.add_argument("--dry-run", action="store_true", help="Report what would be archived without writing.")
    args = ap.parse_args()

    result = compact_task_board(keep_done=args.keep_done, dry_run=args.dry_run)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
