"""Unit tests for scripts/compact_task_board.py."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "compact_task_board.py"
_SPEC = importlib.util.spec_from_file_location("compact_task_board", SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
compact_mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(compact_mod)


class CompactTaskBoardTests(unittest.TestCase):
    def test_keeps_active_tasks_and_recent_done_tasks_and_archives_older_done(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            board = root / "task_board.json"
            archive = root / "outputs" / "archive" / "task_board_archive.jsonl"
            tasks = [
                {"id": "T-001", "status": "done"},
                {"id": "T-002", "status": "done"},
                {"id": "T-003", "status": "todo"},
                {"id": "T-004", "status": "done"},
                {"id": "T-005", "status": "done"},
                {"id": "T-006", "status": "done"},
                {"id": "T-007", "status": "in_progress"},
            ]
            board.write_text(json.dumps(tasks), encoding="utf-8")

            res = compact_mod.compact_task_board(board, archive, keep_done=3)
            self.assertEqual(res["archived_count"], 2)
            self.assertEqual(res["archived_ids"], ["T-001", "T-002"])
            self.assertEqual(res["kept_done"], 3)
            self.assertEqual(res["kept_active"], 2)

            kept = json.loads(board.read_text(encoding="utf-8"))
            self.assertEqual([t["id"] for t in kept], ["T-003", "T-004", "T-005", "T-006", "T-007"])

            archived = [
                json.loads(line)
                for line in archive.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual([t["id"] for t in archived], ["T-001", "T-002"])

            # Second run is a clean no-op and does not duplicate archive entries
            res2 = compact_mod.compact_task_board(board, archive, keep_done=3)
            self.assertEqual(res2["archived_count"], 0)
            self.assertEqual(len(archive.read_text(encoding="utf-8").splitlines()), 2)

    def test_dry_run_does_not_modify_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            board = root / "task_board.json"
            archive = root / "outputs" / "archive" / "task_board_archive.jsonl"
            tasks = [{"id": f"T-{i:03d}", "status": "done"} for i in range(1, 6)]
            original = json.dumps(tasks)
            board.write_text(original, encoding="utf-8")

            res = compact_mod.compact_task_board(board, archive, keep_done=2, dry_run=True)
            self.assertEqual(res["archived_count"], 3)
            self.assertEqual(res["archived_ids"], ["T-001", "T-002", "T-003"])
            self.assertEqual(board.read_text(encoding="utf-8"), original)
            self.assertFalse(archive.exists())


if __name__ == "__main__":
    unittest.main()
